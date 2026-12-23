"""What a closed I1 day must prove before it is called conserved. Shared rules, applied separately by each role."""
from __future__ import annotations

import calendar
import gzip
import hashlib
import io
import re
import tarfile
import time
from pathlib import Path

from observability.meo_observatory.archive import day_of
from research.ex_mkt_02_mem0 import bundle, vault as vlt
from research.ex_mkt_02_mem0.recompute import _next as next_day, _ranges

Refusal = vlt.Refusal
DAY_MS = 86_400_000
MINUTES_PER_DAY = 1440

# Reasons specific to MEM-1 (the MEM-0 categories are kept as they are).
LEDGER_ABSENT = "LEDGER_ABSENT"
NO_SEALED_EVENT = "NO_SEALED_EVENT"
SEALED_NOT_UNIQUE = "SEALED_NOT_UNIQUE"
DAY_NOT_CLOSED = "DAY_NOT_CLOSED"
LEDGER_INCOMPATIBLE = "LEDGER_INCOMPATIBLE"
AWAITING_PROOF = (LEDGER_ABSENT, NO_SEALED_EVENT)

ROOT = Path(__file__).resolve().parents[2]
CODE = tuple(f"research/mem1_conservation/{m}.py" for m in ("store", "day", "producer", "verifier", "monitor", "remote", "months", "cloud")) + (
    "research/ex_mkt_02_mem0/vault.py", "research/ex_mkt_02_mem0/bundle.py")


def code_sha256():
    return vlt.sha256(vlt.canonical({f: vlt.sha256((ROOT / f).read_bytes()) for f in CODE}))


def expected_days(start, now_ms):
    """Every UTC day from ``start`` to yesterday, oldest first. The open day is never expected."""
    vlt.day_start_ms(start)
    out, today = [], day_of(now_ms)
    while start < today:
        out.append(start)
        start = next_day(start)
    return out


def ledger_events(raw):
    if raw and not raw.endswith(b"\n"):
        raise Refusal(vlt.INPUT_REFUSED, "LEDGER_PARTIAL_LAST_LINE")
    return [e for e in (vlt.strict_json(x) for x in raw.splitlines()) if isinstance(e, dict)]


def check_day(day, gz, ledger, nature, now_ms):
    """Facts proven by the bytes of one closed day and the I1 ledger, or a typed refusal. Nothing is repaired."""
    if day >= day_of(now_ms):
        raise Refusal(DAY_NOT_CLOSED, day)
    try:
        raw = gzip.decompress(gz)
    except (OSError, EOFError, ValueError):
        raise Refusal(vlt.INPUT_REFUSED, f"I1_GZIP_UNREADABLE:{day}") from None
    except Exception as exc:                       # zlib.error is not an OSError
        raise Refusal(vlt.INPUT_REFUSED, f"I1_GZIP_UNREADABLE:{day}:{exc.__class__.__name__}") from None
    summary = vlt.i1_lines(raw, day, nature)
    if not summary["minutes"]:
        raise Refusal(vlt.INPUT_REFUSED, f"I1_EMPTY_DAY:{day}")
    if ledger is None:
        raise Refusal(LEDGER_ABSENT, day)
    sealed = [e for e in ledger_events(ledger) if e.get("event") == "SEALED" and e.get("day") == day]
    if not sealed:
        raise Refusal(NO_SEALED_EVENT, day)
    if len(sealed) > 1:
        same = len({(e.get("sha256"), e.get("raw_sha256"), e.get("lines"), e.get("bytes")) for e in sealed}) == 1
        raise Refusal(SEALED_NOT_UNIQUE, f"{day}:{len(sealed)}:{'IDENTICAL' if same else 'CONTRADICTORY'}")
    e, got = sealed[0], {"sha256": vlt.sha256(gz), "raw_sha256": vlt.sha256(raw), "bytes": len(gz),
                         "lines": summary["minutes"]}
    wrong = sorted(k for k, v in got.items() if e.get(k) != v)
    if wrong:
        raise Refusal(vlt.SEALED_HASH_MISMATCH, f"{day}:" + ",".join(wrong))
    return {"day": day, "nature": nature, "gz_sha256": got["sha256"], "gz_bytes": len(gz),
            "raw_sha256": got["raw_sha256"], "raw_bytes": len(raw), "coverage": coverage(day, raw),
            "sealed_event_sha256": vlt.sha256(vlt.canonical(e)), "t_sealed_ms": e.get("at_ms")}


def coverage(day, raw):
    """Recorded minutes, holes between the first and last one, and minutes before / after them (never filled)."""
    mins = [vlt.strict_json(x)["minute_start_ms"] for x in raw.splitlines()]
    start = vlt.day_start_ms(day)
    holes = _ranges(sorted(set(range(mins[0], mins[-1], 60_000)) - set(mins)))
    return {"recorded": len(mins), "expected": MINUTES_PER_DAY, "complete": len(mins) == MINUTES_PER_DAY,
            "first_minute_ms": mins[0], "last_minute_ms": mins[-1], "inner_holes": holes,
            "inner_missing": sum(h["minutes"] for h in holes), "before_first": (mins[0] - start) // 60_000,
            "after_last": (start + DAY_MS - 60_000 - mins[-1]) // 60_000}


def lot_bytes(nature, files, now_ms, tmp):
    """A MEM-0 bundle ({path: (role, bytes)}) as bytes, through the MEM-0 writer."""
    path = Path(tmp) / "lot.tar.gz"
    path.unlink(missing_ok=True)
    bundle.write(path, "I1", nature, files, extracted_at_ms=now_ms, extracted_at_basis="HOST_WALL_CLOCK_UNATTESTED",
                 extractor={"name": "mem1_conservation", "code_sha256": code_sha256()})
    data = path.read_bytes()
    path.unlink()
    return data


def open_lot(data, nature):
    """{path: bytes} of a verified lot. Same checks as the vault: hashes, sizes, names, regular files."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            members = tar.getmembers()
            if len(members) > 8 or any(not m.isreg() or m.size > vlt.MAX_FILE_BYTES for m in members):
                raise Refusal(vlt.BUNDLE_CORRUPT, "UNEXPECTED_MEMBER")
            files = {m.name: tar.extractfile(m).read() for m in members}
            if len(files) != len(members):
                raise Refusal(vlt.BUNDLE_CORRUPT, "DUPLICATE_MEMBER")
    except Refusal:
        raise
    except Exception as exc:                       # any unreadable archive is a corrupt lot, whatever zlib raises
        raise Refusal(vlt.BUNDLE_CORRUPT, f"LOT_UNREADABLE:{exc.__class__.__name__}") from None
    vlt.parse_bundle(files, nature)
    return files


_LOT = re.compile(r"lots/(20[0-9]{6})/([0-9a-f]{64})-([1-9])\.tar\.gz")


def lot_name(day, gz_sha, copy=1):
    return f"lots/{day}/{gz_sha}-{copy}.tar.gz"


def split_lot(name):
    m = _LOT.fullmatch(name)
    if not m:
        raise Refusal(vlt.INPUT_REFUSED, f"LOT_NAME:{name}")
    return m.group(1), m.group(2), int(m.group(3))


def signed(doc):
    """Add the SHA-256 of the document itself: a damaged receipt or state is recognised as such."""
    return vlt.canonical(dict(doc, self_sha256=hashlib.sha256(vlt.canonical(doc)).hexdigest()))


def unsign(raw):
    doc = vlt.strict_json(raw, vlt.OBJECT_CORRUPT)
    claimed = doc.pop("self_sha256", None) if isinstance(doc, dict) else None
    if claimed != hashlib.sha256(vlt.canonical(doc)).hexdigest():
        raise Refusal(vlt.OBJECT_CORRUPT, "SELF_SHA256")
    return doc


def load_signed(store, name):
    """(document or None, damaged?)"""
    raw = store.read(name)
    if raw is None:
        return None, False
    try:
        return unsign(raw), False
    except Refusal:
        return None, True


def accession_name(seq):
    return f"mirror/accessions/{seq:08d}.json"


def read_chain(store):
    """([sha256 of each mirrored accession], [record], reason): the unbroken part, and why it stops if it does."""
    shas, records = [], []
    for name in store.list("mirror/accessions/"):
        raw = store.read(name)
        if raw is None or name != accession_name(len(shas) + 1):     # listed, then gone or replaced: not there any more
            return shas, records, "LINK_LOST"
        if vlt.incomplete(raw):
            return shas, records, "LINK_INCOMPLETE"
        try:
            rec = vlt.strict_json(raw, vlt.CHAIN_BROKEN)
        except Refusal:
            rec = None
        if not isinstance(rec, dict) or rec.get("seq") != len(shas) + 1 \
                or rec.get("predecessor_sha256") != (shas[-1] if shas else None):
            return shas, records, "LINK_ALTERED"
        shas.append(vlt.sha256(raw))
        records.append(rec)
    return shas, records, None


def receipted_links(store):
    """{seq: sha256} of every accession that a day or report receipt names: what the chain must still hold."""
    out = {}
    for name in store.list("receipts/") + store.list("report-receipts/"):
        doc, _damaged = load_signed(store, name)
        if doc:
            out[doc["vault"]["seq"]] = doc["vault"]["accession_sha256"]
    return out


def latest_state(store, prefix):
    for name in reversed(store.list(prefix)):
        doc, _bad = load_signed(store, name)
        if doc:
            return doc
    return None


def iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms // 1000)) if ms is not None else None


def at(day, hhmm):
    h, m = hhmm.split(":")
    return calendar.timegm(time.strptime(day, "%Y%m%d")) * 1000 + (int(h) * 60 + int(m)) * 60_000
