"""Strict reading of the depth collector's publication, in one explicitly configured format.

Two formats, never mixed and never guessed (EX-MKT-I1-01):

HISTORICAL  the collector of d5049bd (SHA-256 eddd219b… observed on the host). Top level exactly
            {published_ms, assets}; an OK row has exactly the eight fields of that code; any other row is
            {status: <exception name>}. It takes no lock, carries no book identity and no session: the
            reading is experimental, the lock guarantee is NONE, the observation identity is the pair of
            times (received_ms, exchange_ms), and no restart or continuity can be proven from it.
B03         the collector of main (V04-FINAL / B-03). Top level exactly {published_ms, assets, stats}; OK
            rows carry a book_ref checked with the API's own strict rule; the producer's exclusive lock on
            the current inode is mandatory (an unlocked file is UNLOCKED, nothing is observed).

A document that does not satisfy the configured format is refused for that read. A B-03 document is never
accepted as historical, and an invalid B-03 document is never downgraded to historical.
This module never writes and never takes an exclusive lock.
"""
import json
import os
import re

from observability.operator_api.depth_health import _reference_ok
from observability.perp_depth import ASSETS, SAFE_REASONS, VENUES

HISTORICAL = "HISTORICAL"
B03 = "B03"
FORMATS = (HISTORICAL, B03)
MAX_BYTES = 128_000

HIST_OK_KEYS = frozenset({"status", "bid", "ask", "spread_bp", "buy", "sell", "exchange_ms", "received_ms"})
B03_OK_KEYS = HIST_OK_KEYS | {"book_ref", "since_ms", "fresh_at_receipt"}
B03_FAIL_KEYS = frozenset({"status", "phase", "since_ms", "error_ms", "attempt", "exhausted"})
B03_ONLY_ROW_KEYS = frozenset({"book_ref", "since_ms", "fresh_at_receipt", "phase", "error_ms", "attempt",
                               "exhausted"})
STAT_KEYS = ("connects", "arrivals", "accepted", "rejected", "errors")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")

# Publication-level states of one read. Only OK lets pairs be observed.
OK = "OK"
PUBLICATION_STATES = ("OK", "MISSING", "UNREADABLE", "OVERSIZE", "INVALID", "FORMAT_MISMATCH", "UNLOCKED")


class Reading:
    """One read of the publication. ``rows[(asset, venue)]`` is a RowView, only when state is OK."""

    __slots__ = ("state", "published_ms", "rows", "stats")

    def __init__(self, state, published_ms=None, rows=None, stats=None):
        self.state = state
        self.published_ms = published_ms
        self.rows = rows or {}
        self.stats = stats


class RowView:
    """What the observatory keeps of a row: status and times. Prices are never kept."""

    __slots__ = ("kind", "status", "received_ms", "exchange_ms", "source_valid", "session", "generation",
                 "sequence")

    def __init__(self, kind, status=None, received_ms=None, exchange_ms=None, source_valid=True,
                 session=None, generation=None, sequence=None):
        self.kind = kind                # "ok" | "not_ok" | "invalid"
        self.status = status
        self.received_ms = received_ms
        self.exchange_ms = exchange_ms
        self.source_valid = source_valid
        self.session, self.generation, self.sequence = session, generation, sequence

    def identity(self):
        if self.kind != "ok":
            return None
        if self.session is not None:
            return (self.session, self.generation, self.sequence)
        return (self.received_ms, self.exchange_ms)


def _int_ms(x):
    return type(x) is int and x > 0


def _numbers(row):
    for k in ("bid", "ask", "spread_bp"):
        if type(row.get(k)) not in (int, float):
            return False
    return all(row.get(k) is None or type(row.get(k)) in (int, float) for k in ("buy", "sell"))


def _source(row):
    """(exchange_ms, valid). Absent is (None, True): a known absence. Malformed is (None, False)."""
    src = row.get("exchange_ms")
    if src is None:
        return None, True
    if type(src) is int and src > 0:
        return src, True
    if type(src) is float and src > 0 and src.is_integer():
        return int(src), True
    return None, False


def historical_row(row):
    if not isinstance(row, dict):
        return RowView("invalid")
    if row.get("status") == "ok":
        if set(row) != HIST_OK_KEYS or not _int_ms(row["received_ms"]) or not _numbers(row):
            return RowView("invalid")
        src, valid = _source(row)
        return RowView("ok", "ok", row["received_ms"], src, valid)
    status = row.get("status")
    if set(row) == {"status"} and isinstance(status, str) and _NAME.match(status):
        return RowView("not_ok", status)
    return RowView("invalid")


def b03_row(row, asset, venue):
    if not isinstance(row, dict):
        return RowView("invalid")
    if row.get("status") == "ok":
        if (set(row) != B03_OK_KEYS or not _int_ms(row["received_ms"]) or not _numbers(row)
                or type(row["fresh_at_receipt"]) is not bool or not _int_ms(row["since_ms"])
                or not _reference_ok(row["book_ref"], asset, venue)):
            return RowView("invalid")
        src, valid = _source(row)
        _tag, _v, _i, session, gen, seq, _nonce = json.loads(row["book_ref"])
        return RowView("ok", "ok", row["received_ms"], src, valid, session, gen, seq)
    status = row.get("status")
    if (isinstance(status, str) and status in SAFE_REASONS and "status" in row
            and set(row) <= B03_FAIL_KEYS):
        return RowView("not_ok", status)
    return RowView("invalid")


def _stats(raw):
    if not isinstance(raw, dict):
        return None
    out = {}
    for venue in VENUES:
        s = raw.get(venue)
        if not isinstance(s, dict) or set(s) != set(STAT_KEYS):
            return None
        if not all(type(s[k]) is int and s[k] >= 0 for k in STAT_KEYS):
            return None
        out[venue] = {k: s[k] for k in STAT_KEYS}
    return out


def _looks_b03(doc):
    if "stats" in doc:
        return True
    assets = doc.get("assets")
    if isinstance(assets, dict):
        for group in assets.values():
            if isinstance(group, dict):
                for row in group.values():
                    if isinstance(row, dict) and B03_ONLY_ROW_KEYS & set(row):
                        return True
    return False


def classify(raw, fmt):
    """Bytes of one publication -> Reading, for the configured format. Pure (no I/O, no clock)."""
    if fmt not in FORMATS:
        raise ValueError("unknown input format")
    if len(raw) > MAX_BYTES:
        return Reading("OVERSIZE")
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError):
        return Reading("INVALID")
    if (not isinstance(doc, dict) or not _int_ms(doc.get("published_ms"))
            or not isinstance(doc.get("assets"), dict)):
        return Reading("INVALID")
    b03 = _looks_b03(doc)
    if fmt == HISTORICAL:
        if b03:
            return Reading("FORMAT_MISMATCH")
        if set(doc) != {"published_ms", "assets"}:
            return Reading("INVALID")
        stats = None
    else:
        if not b03:
            return Reading("FORMAT_MISMATCH" if set(doc) == {"published_ms", "assets"} else "INVALID")
        stats = _stats(doc.get("stats"))
        if set(doc) != {"published_ms", "assets", "stats"} or stats is None:
            return Reading("INVALID")
    rows = {}
    for asset in ASSETS:
        group = doc["assets"].get(asset)
        for venue in VENUES:
            row = group.get(venue) if isinstance(group, dict) else None
            if row is None:
                continue
            rows[(asset, venue)] = historical_row(row) if fmt == HISTORICAL else b03_row(row, asset, venue)
    return Reading(OK, doc["published_ms"], rows, stats)


def _locked(stream):
    import fcntl
    try:
        fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    fcntl.flock(stream, fcntl.LOCK_UN)
    return False


def read(path, fmt):
    """One read of the file. B-03: the producer's lock is checked on the inode actually read."""
    try:
        for _attempt in range(2):
            with open(path, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
                reading = classify(raw, fmt)
                # The content is judged first (a historical file is FORMAT_MISMATCH, not UNLOCKED); a valid
                # B-03 document is accepted only if its own inode is locked by the producer.
                if fmt == HISTORICAL or reading.state != OK or _locked(stream):
                    return reading
                opened = os.fstat(stream.fileno()).st_ino
            try:
                if os.stat(path).st_ino == opened:
                    break
            except FileNotFoundError:
                break
        return Reading("UNLOCKED")
    except FileNotFoundError:
        return Reading("MISSING")
    except OSError:
        return Reading("UNREADABLE")
