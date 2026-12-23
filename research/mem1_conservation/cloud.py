"""The three MEM-1 roles over a remote store, without any durable local directory.

The rules are those of ``producer``, ``verifier`` and ``monitor``; this module only chooses the months and days to
look at, rebuilds the vault of a month from the store, closes finished months and keeps the monitor's memory in the
store. ``monitor/<seq>.json`` is an append-only journal: a number can be created once, so two monitors running
together cannot both speak, and a lost working directory loses nothing.
"""
from __future__ import annotations

import uuid
from pathlib import Path

from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation import day as d, monitor, months as mth, producer, verifier
from research.mem1_conservation.store import EXISTS, no_hook

SOURCE_DAYS = 10                   # I1 keeps seven sealed days; older ones can only be waiting in the store
DECLARED_DAYS = 45                 # a purge stays declared until its month is closed
STATUS_SINCE_MS = 3 * d.DAY_MS
ROTATION_DAYS = 30                 # every byte of the closed months is read again within this time
JOURNAL = "cat-mem1-monitor-journal/1"
LEDGER_LEVELS = ((95, "LEDGER_FULL"), (50, "LEDGER_HALF_FULL"))
LINKS = ("LINK_LOST", "LINK_ALTERED")


def produce(base, store, *, start, nature, now_ms, hook=no_hook):
    expected = d.expected_days(start, now_ms)
    recent = set(expected[-SOURCE_DAYS:])
    waiting = {n.split("/")[1] for n in store.list("waiting/")}
    handled = [x for x in expected if x in recent | waiting]
    declared = [x for x in expected[-DECLARED_DAYS:] if x not in handled]
    return producer.run(base, store, start=start, nature=nature, now_ms=now_ms, hook=hook, days=handled, declared=declared)


def _latest(store, role, now_ms):
    """Last readable status of a role; the whole list only if it has said nothing for three days."""
    prefix = f"status/{role}/"
    for since in (f"{prefix}{max(0, now_ms - STATUS_SINCE_MS):013d}", None):
        for it in reversed(store.list_items(prefix, since)):
            doc, _bad = d.load_signed(store, it["name"])
            if doc:
                return doc
    return None


def _by_month(expected):
    return {m: [x for x in expected if mth.month_of(x) == m] for m in mth.months(expected)}


# ---- verifier ---------------------------------------------------------------------------------------

def verify(store, work, *, start, nature, now_ms, replay=False, hook=no_hook, clock_ms=None):
    """One pass over the open months. ``replay``: also restore each of them and close those that are finished."""
    work, parts = Path(work), {}
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    closed = [n[len("inventory/"):-len(".json")] for n in store.list("inventory/")]
    for month, days in _by_month(d.expected_days(start, now_ms)).items():
        if month in closed:
            continue
        for attempt in (1, 2):                     # another verifier was first: forget this vault, start from its result
            _view, vault, part = _pass(store, work / f"{month}-{attempt}", month, days, nature, now_ms, hook, clock_ms)
            if verifier.MIRROR_DIVERGENT not in str(part):
                break
        parts[month] = part
        if replay and vault is not None and part["vault"]["ok"]:
            parts[month]["replay"], parts[month]["closed"] = _restore_and_close(
                store, work, month, days, part, vault, closed, start, now_ms)
    doc = {"schema": "cat-mem1-verifier-status/2", "at_ms": now_ms, "months": parts}
    store.put_new(f"status/verifier/{now_ms:013d}.json", d.signed(doc))
    return doc


def _pass(store, dest, month, days, nature, now_ms, hook, clock_ms):
    view = mth.MonthView(mth.Snapshot(store, mth.prefixes(month)), month).role(hook=hook)
    try:
        vault = mth.open_vault(view, dest, nature, clock_ms)
        for f in sorted((dest / "accessions").iterdir()):    # GPT-MEM1-04: named as the mirror's fault, nothing is added
            if vlt.incomplete(f.read_bytes()):
                raise vlt.Refusal(verifier.MIRROR_INCOMPLETE, f"{d.accession_name(int(f.stem))}:{f.stat().st_size}_BYTES")
    except vlt.Refusal as exc:
        refused = [{"day": x, "state": exc.category, "detail": exc.detail} for x in days]
        return view, None, {"days": refused, "reports": [], "vault": {"ok": False, "refusal": str(exc)}}
    return view, vault, verifier.run_days(view, vault, days, now_ms, hook)


def _restore_and_close(store, work, month, days, part, vault, closed, start, now_ms):
    view = mth.MonthView(mth.Snapshot(store, mth.prefixes(month)), month)
    mth.fetch(view, work / f"{month}-mirror")      # a second, independent download: what is restored is the store's copy
    if not vault.accessions():
        return None, False
    done = verifier.replay(view, vault, work / f"{month}-replay", now_ms=now_ms, mirror_dir=work / f"{month}-mirror")
    earliest = vlt.day_start_ms(days[-1]) + (1 + mth.GRACE_DAYS) * d.DAY_MS
    whole = mth.month_of(d.next_day(days[-1])) != month
    if done["status"] not in monitor.REPLAY_OK or not whole or now_ms < earliest:
        return done["status"], False
    previous = {x for x in _by_month(d.expected_days(start, now_ms)) if x < month}
    held, _bad = mth.read_inventories(store)       # in order: a month that waits for a decision holds the next ones open
    if previous != set(held) or set(closed) - previous:
        return done["status"], False
    kept, absent, states = {}, {}, {x["day"]: x["state"] for x in part["days"]}
    said = _latest(store, "producer", now_ms) or {"days": []}
    for day in days:
        receipt, _damaged = d.load_signed(view, f"receipts/{day}.json")
        if receipt and states[day] == "VERIFIED":
            kept[day] = receipt["gz_sha256"]
        elif receipt or states[day] != "NO_LOT" or view.list(f"waiting/{day}/"):
            return done["status"], False
        else:
            absent[day] = next((x["state"] for x in said["days"] if x["day"] == day), "ABSENT_CAUSE_UNKNOWN")
    last = held[max(held)][1] if held else None
    made = mth.close(store, month, days=kept, absent=absent, head=done["head"], previous_sha256=last, now_ms=now_ms)
    return done["status"], made != EXISTS


# ---- monitor ----------------------------------------------------------------------------------------

def _journal(store):
    """Last entry (or None), and its SHA-256. An entry that cannot be believed stops the monitor: it never restarts
    from an empty memory."""
    names = store.list("monitor/")
    if not names:
        return None, None
    raw = store.read(names[-1])
    entry = d.unsign(raw or b"")
    if entry.get("schema") != JOURNAL or names[-1] != f"monitor/{entry.get('seq'):08d}.json" or len(names) != entry["seq"]:
        raise vlt.Refusal(vlt.CHAIN_BROKEN, f"MONITOR_JOURNAL:{names[-1]}")
    return entry, vlt.sha256(raw)


def check(store, notify, *, start, now_ms):
    """Same questions as ``monitor.check``. ``notify(note)`` sends one message; it may be asked again for a note
    whose sending was not recorded (same ``id``), never forgets one."""
    before, sha = _journal(store)
    if before and before["outbox"]:                # written, perhaps not sent
        before, sha = _deliver(store, notify, before, sha, now_ms)
        if before is None:
            return {"schema": "cat-mem1-monitor/2", "at_ms": now_ms, "superseded": True}
    before = before or {"seq": 0, "open": {}, "heads": {}, "inventories": {}, "rotated_day": None}
    seen = _look(store, before, start, now_ms)
    if any(r in LINKS for r in seen["open"].values()):  # a verifier may be writing right now: look once more
        seen = _look(store, before, start, now_ms)
    book, outbox = monitor.transition(before["open"], seen["open"], seen["closable"], seen["restored_ms"].get, now_ms)
    state = dict(monitor.summary(seen["days"]), schema="cat-mem1-monitor/2", at_ms=now_ms, start=start,
                 last_seen=seen["last_seen"], silent=seen["silent"], months=seen["months"], incidents=book,
                 superseded=False)
    state["unresolved"] = sorted(state["unresolved"] + [x for m in seen["months"].values() for x in m.get("absent", ())])
    state.update(monitor.verdict(seen["days"] or list(seen["months"]), book))
    entry = {"schema": JOURNAL, "seq": before["seq"] + 1, "previous_sha256": sha, "run": uuid.uuid4().hex,
             "at_ms": now_ms, "open": book, "outbox": outbox, "heads": seen["heads"], "inventories": seen["inventories"],
             "rotated_day": seen["rotated_day"],
             "summary": {k: state[k] for k in ("all_clear", "all_conserved", "unresolved", "last_verified_day", "silent")}}
    sha = _append(store, entry)
    if sha is None:                                # another monitor wrote this number: its message is the only one
        return dict(state, superseded=True)
    if outbox:
        _deliver(store, notify, entry, sha, now_ms)
    return state


def _append(store, entry):
    raw = d.signed(entry)
    return None if store.put_new(f"monitor/{entry['seq']:08d}.json", raw) == EXISTS else vlt.sha256(raw)


def _deliver(store, notify, entry, sha, now_ms):
    for note in entry["outbox"]:
        notify(note)
    after = dict(entry, seq=entry["seq"] + 1, previous_sha256=sha, run=uuid.uuid4().hex, at_ms=now_ms, outbox=[])
    sha = _append(store, after)
    return (after, sha) if sha else (None, None)


def _look(store, before, start, now_ms):
    expected = _by_month(d.expected_days(start, now_ms))
    said = {r: _latest(store, r, now_ms) for r in ("producer", "verifier")}   # before the lists: a head announced is there
    silent = monitor.silent_roles(said, now_ms)
    snap = mth.Snapshot(store, ("report-receipts/", "receipts/", "inventory/", "lots/", "waiting/", "reports/",
                                "rejects/", "mirror/", "replays/"))
    held, bad = mth.read_inventories(snap)
    out = {"days": [], "open": {f"SILENCE/{r}": r.upper() + "_SILENT" for r in silent}, "closable": set(), "restored_ms": {},
           "heads": {}, "months": {}, "silent": silent, "last_seen": {r: (said[r] or {}).get("at_ms") for r in said},
           "inventories": dict(before["inventories"]), "rotated_day": now_ms // d.DAY_MS}
    for month, sha in before["inventories"].items():
        if held.get(month, (None, None))[1] != sha:
            bad[month] = "INVENTORY_LOST"
    for month, reason in bad.items():
        out["open"][f"ARCHIVE/{month}"] = reason
    for month, days in expected.items():
        if month in held and month not in bad:
            _closed(snap, month, held[month], before, out)
        elif month not in bad:
            _open(snap, month, days, said, silent, before, out)
    ledger = (said["producer"] or {}).get("ledger")
    level = next((name for pct, name in LEDGER_LEVELS if ledger and ledger["bytes"] * 100 >= pct * ledger["budget"]), None)
    if level:
        out["open"]["LEDGER/I1"] = level
    return out


def _open(snap, month, days, said, silent, before, out):
    part = ((said["verifier"] or {}).get("months") or {}).get(month) or {"days": [], "reports": [], "vault": None}
    seen = monitor.observe(mth.MonthView(snap, month), days, dict(said, verifier=part), silent)
    problems = {k if "/" in k else f"{k}/{month}": r for k, r in seen["open"].items()}
    known, shas = before["heads"].get(month), seen["shas"]
    if known and f"CHAIN/{month}" not in problems:   # what this monitor saw once must still be there
        if known["seq"] > len(shas):
            problems[f"CHAIN/{month}"] = "LINK_LOST"
        elif shas[known["seq"] - 1] != known["sha256"]:
            problems[f"CHAIN/{month}"] = "LINK_ALTERED"
    if f"CHAIN/{month}" in problems:
        out["heads"].update({month: known} if known else {})
    elif shas:
        out["heads"][month] = {"seq": len(shas), "sha256": shas[-1]}
    out["days"] += seen["days"]
    out["open"].update(problems)
    out["closable"] |= seen["closable"]
    out["restored_ms"][month] = seen["restored_ms"]
    out["months"][month] = {"closed": False, "chain": seen["chain"], "last_replay": seen["replay"]}


def _closed(snap, month, inventory, before, out):
    doc, sha = inventory
    listed = {it["name"]: it for it in doc["objects"]}
    there = {n: it for n, it in snap.items.items() if n.startswith(mth.prefixes(month))}
    reason = None
    if set(listed) - set(there):
        reason = "ARCHIVE_OBJECT_LOST"
    elif any(there[n]["md5"] != it["md5"] or there[n]["bytes"] != it["bytes"] for n, it in listed.items()):
        reason = "ARCHIVE_OBJECT_ALTERED"
    elif [n for n in set(there) - set(listed) if "/result-" not in n]:
        reason = "LATE_AFTER_CLOSE"
    # one part a day; everything if this month has an incident or has just been closed
    everything = f"ARCHIVE/{month}" in before["open"] or month not in before["inventories"]
    turn = None if before["rotated_day"] == out["rotated_day"] else out["rotated_day"] % ROTATION_DAYS
    for name, it in listed.items():
        if reason in ("ARCHIVE_OBJECT_LOST", "ARCHIVE_OBJECT_ALTERED"):
            break
        if everything or int(vlt.sha256(name.encode())[:8], 16) % ROTATION_DAYS == turn:
            if vlt.sha256(snap.read(name) or b"") != it["sha256"]:
                reason = "ARCHIVE_OBJECT_ALTERED"
    known = before["heads"].get(month)
    if known and known["seq"] > doc["head"]["seq"]:
        reason = reason or "INVENTORY_LOST"
    if reason:
        out["open"][f"ARCHIVE/{month}"] = reason
    else:
        out["closable"] |= {f"ARCHIVE/{month}", f"CHAIN/{month}"} | {f"{k}/{x}" for x in doc["days"] for k in ("DAY", "LOSS")}
        out["restored_ms"][month] = doc["closed_at_ms"]  # closing required a complete restoration in the same run
    for day, why in doc["absent"].items():
        lost = why == "PURGED_AT_SOURCE"
        out["open"][f"{'LOSS' if lost else 'DAY'}/{day}"] = why
    out["inventories"][month] = sha
    out["months"][month] = {"closed": True, "days": len(doc["days"]), "absent": sorted(doc["absent"]), "head": doc["head"]}

