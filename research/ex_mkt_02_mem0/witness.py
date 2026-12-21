"""MEM-0 Kraken BTC/USDT witness (M4): a rule fixed before the data, then verification and offline replay.

Selection rule (``WITNESS_RULE``, in the source before any slice exists): for UTC day D,
``seed = SHA-256("EX-MKT-02-KRAKEN-WITNESS/1|D")``, ``slot = int(seed) mod 96``; the witness is the first sealed
slice of day D whose id (start time) is at or after ``D 00:00 + 15 min × slot``. The commitment document is a
recomputation of that rule; it is accessioned before the capture, and the selection is checked against the listing
of the day's slices taken at extraction. An extracted slice that is not the rule's choice is an INCIDENT witness:
kept and replayable, never counted as a random witness.

Replay reuses the sealed-capture code unchanged: ``kraken_book_replay.read_capture`` + ``sample`` (state at t from
events received at or before t, CRC32 on every message) and ``kraken_trades.verify_journal``. Kraken spot
BTC/USDT, top 10 levels: no queue position can ever be rebuilt from it, and it is not a perpetual.
"""
from __future__ import annotations

import calendar
import hashlib
import time

from research.ex_mkt_02_mem0 import vault as vlt

COMMIT_SCHEMA = "cat-mem0-witness-commitment/1"
SALT = "EX-MKT-02-KRAKEN-WITNESS/1"
SLOTS = 96
SLOT_S = 900
WITNESS_RULE = "FIRST_SEALED_SLICE_OF_DAY_STARTING_AT_OR_AFTER_SLOT"
WITNESS_SCHEMA = "cat-mem0-witness-replay/1"
SAMPLE_STEP_NS = 1_000_000_000


def _slice_s(sid):
    return calendar.timegm(time.strptime(sid, "%Y%m%dT%H%M%SZ"))


def commitment(day):
    seed = hashlib.sha256(f"{SALT}|{day}".encode()).hexdigest()
    slot = int(seed, 16) % SLOTS
    start = calendar.timegm(time.strptime(day, "%Y%m%d")) + slot * SLOT_S
    return {"schema": COMMIT_SCHEMA, "day": day, "salt": SALT, "seed_sha256": seed, "slot": slot,
            "slot_start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start)), "rule": WITNESS_RULE}


def check_commitment(doc, day):
    if doc != commitment(day):
        raise vlt.Refusal(vlt.INPUT_REFUSED, f"COMMITMENT_DOES_NOT_MATCH_RULE:{day}")
    return {"slot": doc["slot"], "slot_start": doc["slot_start"]}


def select(listing, day):
    """The rule's slice among the day's listed sealed slices, or None."""
    c = commitment(day)
    start = calendar.timegm(time.strptime(c["slot_start"], "%Y-%m-%dT%H:%M:%SZ"))
    cands = sorted(s for s in listing if s[:8] == day and _slice_s(s) >= start)
    return cands[0] if cands else None


def _members(v, keys, sid, channel):
    out = {}
    for n in vlt.KRAKEN_FILES:
        revs = keys.get(f"KRAKEN/{sid}/{channel}/{n}")
        if not revs:
            return None
        out[n] = v.read_object(revs[-1]["sha256"])
    return out, max(keys[f"KRAKEN/{sid}/{channel}/{n}"][-1]["t_known_ms"] for n in vlt.KRAKEN_FILES)


def replay(v: vlt.Vault, sid, as_of_ms=None):
    """Verify and replay one slice known at as_of. Returns a canonical result with its SHA-256."""
    from observability.market_flow import kraken_trades as kt
    from observability.radar_composite import kraken_book_replay as kbr
    keys, _used = v.knowledge(as_of_ms)
    day = sid[:8]
    res = {"schema": WITNESS_SCHEMA, "slice_id": sid, "nature": v.nature, "instrument": "kraken spot BTC/USDT",
           "selection": "INCIDENT", "selection_reason": None}
    lst = keys.get(f"KRAKEN_LISTING/{day}")
    com = keys.get(f"WITNESS_COMMITMENT/{day}")
    book = _members(v, keys, sid, "book")
    trades = _members(v, keys, sid, "trades")
    if book is None and trades is None:
        raise vlt.Refusal(vlt.OBJECT_MISSING, f"KRAKEN_SLICE_NOT_KNOWN:{sid}")
    first_capture = min(x[1] for x in (book, trades) if x)
    if not com:
        res["selection_reason"] = "NO_COMMITMENT_KNOWN"
    elif com[-1]["t_known_ms"] > first_capture:
        res["selection_reason"] = "COMMITMENT_ACCESSIONED_AFTER_CAPTURE"
    elif not lst:
        res["selection_reason"] = "NO_LISTING_KNOWN"
    else:
        import json
        listing = json.loads(v.read_object(lst[-1]["sha256"]))["slices"]
        chosen = select(listing, day)
        if chosen == sid:
            res["selection"], res["selection_reason"] = "RANDOM", "RULE_MATCH"
        else:
            res["selection_reason"] = f"RULE_CHOSE:{chosen}"
    if book:
        try:
            manifest, events = kbr.read_capture(book[0])
        except kbr.JournalRefusal as exc:
            raise vlt.Refusal(vlt.OBJECT_CORRUPT, f"KRAKEN_BOOK:{exc}") from None
        recv = [e["recv_wall_ns"] for e in events]
        t0 = -(-min(recv) // SAMPLE_STEP_NS) * SAMPLE_STEP_NS
        instants = list(range(t0, max(recv) + 1, SAMPLE_STEP_NS))
        samples, counters = kbr.sample(events, instants)
        lines = b"".join(vlt.canonical(s) + b"\n" for s in samples)
        states = {}
        for s in samples:
            k = s["state"] if s["state"] == "VALID" else f"UNKNOWN:{s['reason']}"
            states[k] = states.get(k, 0) + 1
        res["book"] = {"events": len(events), "evidence_kind": manifest.get("evidence_kind"),
                       "code_digest": (manifest.get("code") or {}).get("digest"),
                       "samples_1hz": len(samples), "states": dict(sorted(states.items())),
                       "counters": counters, "samples_sha256": hashlib.sha256(lines).hexdigest(),
                       "first_recv_ns": min(recv), "last_recv_ns": max(recv)}
    else:
        res["book"] = None
    if trades:
        try:
            manifest = vlt.strict_json(trades[0]["manifest.json"])
            events = kt.verify_journal(manifest, trades[0]["events.jsonl"], trades[0]["frames.bin"])
        except kt.JournalRefusal as exc:
            raise vlt.Refusal(vlt.OBJECT_CORRUPT, f"KRAKEN_TRADES:{exc}") from None
        kinds = {}
        for e in events:
            kinds[e.get("kind")] = kinds.get(e.get("kind"), 0) + 1
        res["trades"] = {"events": len(events), "kinds": dict(sorted(kinds.items())),
                         "evidence_kind": manifest.get("evidence_kind"),
                         "events_sha256": manifest["sealed"]["events_sha256"]}
    else:
        res["trades"] = None
    res["limits"] = ["Kraken spot BTC/USDT, carnet top 10 agrégé par prix : aucune position dans la file n'est "
                     "reconstructible ; ce n'est pas un perpétuel.",
                     "Axe de rejeu = réception par l'hôte (horloge murale, non attestée) ; temps natif non qualifié."]
    return {"result": res, "result_sha256": hashlib.sha256(vlt.canonical(res)).hexdigest()}
