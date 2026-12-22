"""Producer role (would run beside I1): copies closed days into the store. Never overwrites, deletes or validates.

It reads the I1 directory, the receipts, the verifier's rejections and its own waiting bytes; it creates lots,
waiting bytes and one status per run. A day without proof is kept under ``waiting/`` and is not a deposit.
"""
from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

from observability.meo_observatory.archive import CAP_BYTES, budgets
from research.ex_mkt_02_mem0 import vault as vlt
from research.mem1_conservation import day as d
from research.mem1_conservation.remote import StoreError
from research.mem1_conservation.store import no_hook

RIGHTS = {"create": ("lots/", "waiting/", "reports/", "status/producer/"),
          "read": ("receipts/", "report-receipts/", "rejects/", "waiting/")}
MAX_COPIES = 3
# Bounded and spaced attempts of one night (UTC). An unresolved day is taken up again the next night.
ATTEMPTS = ("00:15", "00:30", "01:30", "05:30")


def read_regular(path):
    """Bytes of a regular file (never through a symlink), or None if it is absent."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError(f"NOT_A_REGULAR_FILE:{path}")
        return f.read(vlt.MAX_FILE_BYTES)


def run(base, store, *, start, nature, now_ms, hook=no_hook, days=None, declared=()):
    """``days``: the days to handle (all by default). ``declared``: older days for which only a purge already
    written in the I1 ledger is reported, without any store access."""
    base, handled, days = Path(base), d.expected_days(start, now_ms) if days is None else days, []
    store = store.role(**RIGHTS, hook=hook)
    readable = (base / "minutes").is_dir()
    ledger = read_regular(base / "ledger.jsonl") if readable else None
    if ledger is not None:                         # I1 may be appending: keep complete lines only
        ledger = ledger[:ledger.rfind(b"\n") + 1]
    with tempfile.TemporaryDirectory(prefix="mem1-") as tmp:
        for day in handled:
            try:
                state, detail = _day(base, store, day, ledger, readable, nature, now_ms, tmp, hook)
            except vlt.Refusal as exc:
                state, detail = "REFUSED", str(exc)
            except StoreError as exc:
                state, detail = "STORE_UNREACHABLE", str(exc)
            except OSError as exc:
                state, detail = "SOURCE_UNREADABLE", exc.__class__.__name__
            days.append({"day": day, "state": state, "detail": detail})
    for day in declared:
        state, detail = _absent(base, day, ledger, readable)
        if state == "PURGED_AT_SOURCE":
            days.append({"day": day, "state": state, "detail": detail})
    doc = {"schema": "cat-mem1-producer-status/1", "at_ms": now_ms, "source_readable": readable, "days": days,
           "ledger": {"bytes": len(ledger or b""), "budget": budgets(CAP_BYTES)["ledger"]}}
    store.put_new(f"status/producer/{now_ms:013d}.json", d.signed(doc))
    return dict(doc, bytes_put=store.bytes_put)


def _day(base, store, day, ledger, readable, nature, now_ms, tmp, hook):
    receipt, _damaged = d.load_signed(store, f"receipts/{day}.json")
    source = read_regular(base / "minutes" / f"{day}.jsonl.gz") if readable else None
    if receipt and (source is None or vlt.sha256(source) == receipt["gz_sha256"]):
        attached = _report(base, store, day, nature, now_ms, tmp)
        if not _rejected(store, day, receipt["gz_sha256"]) or source is None:
            return "RECEIPTED", attached
    waiting = [] if receipt else [store.read(n) for n in store.list(f"waiting/{day}/")]
    candidates = ([source] if source is not None else []) + [w for w in waiting if w != source]
    if not candidates:
        return _absent(base, day, ledger, readable)
    refusal = None
    for gz in candidates:
        try:
            facts = d.check_day(day, gz, ledger, nature, now_ms)
        except vlt.Refusal as exc:
            refusal = refusal or exc
            continue
        copy = 1 + len(_rejected(store, day, facts["gz_sha256"]))
        if copy > MAX_COPIES:
            return "REDEPOSIT_EXHAUSTED", facts["gz_sha256"]
        files = {f"minutes/{day}.jsonl.gz": ("I1_SEALED_DAY", gz), "ledger.jsonl": ("I1_LEDGER", ledger)}
        name = d.lot_name(day, facts["gz_sha256"], copy)
        made = store.put_new(name, d.lot_bytes(nature, files, now_ms, tmp))
        hook("after_copy:" + day)
        return "DEPOSITED" if made == "CREATED" else "ALREADY_DEPOSITED", name
    if source is not None:                         # keep the bytes before I1 purges them; this is not a deposit
        store.put_new(f"waiting/{day}/{vlt.sha256(source)}.jsonl.gz", source)
    return "AWAITING_PROOF" if refusal.category in d.AWAITING_PROOF else "REFUSED", str(refusal)


def _rejected(store, day, gz_sha):
    return store.list(f"rejects/{day}/{gz_sha}-")


def _absent(base, day, ledger, readable):
    if not readable:
        return "SOURCE_UNREADABLE", "I1_DIRECTORY_ABSENT"
    if os.path.lexists(base / "minutes" / f"{day}.jsonl"):
        return "NOT_SEALED_YET", None
    for e in d.ledger_events(ledger or b""):
        if e.get("event") in ("PURGED", "PURGED_CAP") and e.get("file") == f"{day}.jsonl.gz":
            return "PURGED_AT_SOURCE", f"{e['event']}:{e.get('sha256')}"
    return "ABSENT_CAUSE_UNKNOWN", None


def _report(base, store, day, nature, now_ms, tmp):
    """Attach the daily report once, after the day itself is receipted. A late report never delays the minutes."""
    held, _damaged = d.load_signed(store, f"report-receipts/{day}.json")
    parts = {f"reports/{day}.{ext}": read_regular(base / "reports" / f"{day}.{ext}") for ext in ("json", "md")}
    if None in parts.values():
        return "REPORT_ATTACHED" if held else "REPORT_NOT_AVAILABLE"
    # sent as it is, even if it looks wrong: judging it belongs to the verifier, and the evidence must be kept
    name = f"reports/{day}/{vlt.sha256(vlt.canonical({p: vlt.sha256(b) for p, b in parts.items()}))}.tar.gz"
    if held and held["lot"] == name:
        return "REPORT_ATTACHED"
    store.put_new(name, d.lot_bytes(nature, {p: ("I1_REPORT", b) for p, b in parts.items()}, now_ms, tmp))
    return "REPORT_DEPOSITED"
