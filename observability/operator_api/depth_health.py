"""Read-only assessment of the local Linux depth publication (V04-FINAL strict reader).

Origin: R4 reader (kit V04-FINAL, candidat/depth_health.py), adapted:
- no chain-health link is produced: the seven existing links stay as they are (mandate §2.4);
- coverage and per-pair states are published next to ``assets`` in the perp-depth response, from
  the same snapshot, without changing the shape of ``assets``;
- OK rows are rebuilt from a field whitelist; non OK rows never carry prices;
- an unlocked file read just as the producer replaced it is re-read once (inode changed), instead of
  reporting a false "no producer";
- server ages (``age_ms``) let a client expire a row without comparing its own clock to the server's.
"""
import json
import math
import os
import time

from observability.perp_depth import ASSETS, MAX_AGE_MS, SAFE_REASONS, VENUES

MAX_BYTES = 128_000
PHASES = ("connect", "watch")
UNAVAILABLE = "DEPTH_UNAVAILABLE"


class Unavailable(Exception):
    """The publication cannot be served: the HTTP layer answers 503 DEPTH_UNAVAILABLE."""

    def __init__(self, cause):
        super().__init__(cause)
        self.cause = cause


def _valid_number(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def _stamp(x):
    return type(x) is int and x > 0


def _since(row, limit):
    since = row.get("since_ms")
    return since if _stamp(since) and since <= limit else None


def _reference_ok(ref, asset, venue):
    if not isinstance(ref, str) or len(ref) > 512:
        return False
    try:
        items = json.loads(ref)
    except ValueError:
        return False
    if not isinstance(items, list) or len(items) != 7:
        return False
    tag, name, market, session, gen, seq, nonce = items
    return ((tag, name, market) == ("book/1", venue, asset + "/USDT:USDT")
            and isinstance(session, str) and len(session) == 32
            and all(c in "0123456789abcdef" for c in session)
            and all(type(i) is int and i > 0 for i in (gen, seq))
            and type(nonce) in (str, int, type(None)))


def assess_row(row, asset, venue, published, now):
    """Status of one pair. Only an "ok" result exposes prices; every other result is reason + times."""
    if not isinstance(row, dict):
        return {"status": "missing"}
    state = row.get("status")
    if state != "ok":
        out = {"status": state if isinstance(state, str) and state in SAFE_REASONS else "invalid"}
        since = _since(row, published)
        if since is not None:
            out["since_ms"] = since
        if row.get("phase") in PHASES:
            out["phase"] = row["phase"]
        attempt = row.get("attempt")
        if type(attempt) is int and 1 <= attempt <= 3 and type(row.get("exhausted")) is bool:
            out.update(attempt=attempt, exhausted=row["exhausted"])
        return out
    received = row.get("received_ms")
    if not _stamp(received):
        return {"status": "invalid"}
    if received > published:
        return {"status": "future"}
    source = row.get("exchange_ms")
    if source is not None:
        if not _valid_number(source) or not source:
            return {"status": "invalid"}
        if source > received:
            return {"status": "future"}
    basis = source if source is not None else received
    if now - received > MAX_AGE_MS or now - basis > MAX_AGE_MS:
        lagged = row.get("fresh_at_receipt") is False and now - received <= MAX_AGE_MS
        since = _since(row, received) if lagged else None
        # Lagged source: since = start of the lagged run published by the producer. Silent feed: the
        # first millisecond past the threshold of its oldest clock.
        return {"status": "stale", "since_ms": since if since is not None else int(basis) + MAX_AGE_MS + 1}
    if not all(_valid_number(row.get(k)) for k in ("bid", "ask", "spread_bp")):
        return {"status": "invalid"}
    if not 0 < row["bid"] < row["ask"] or row["spread_bp"] <= 0:
        return {"status": "invalid"}
    # Relative tolerance admits rounded basis points, never a different scale.
    spread = (row["ask"] - row["bid"]) / ((row["bid"] + row["ask"]) / 2) * 10_000
    if not math.isclose(row["spread_bp"], spread, rel_tol=1e-6):
        return {"status": "invalid"}
    if any(k not in row or (row[k] is not None and not _valid_number(row[k])) for k in ("buy", "sell")):
        return {"status": "invalid"}
    if not _reference_ok(row.get("book_ref"), asset, venue):
        return {"status": "unverified"}
    out = {k: row[k] for k in ("bid", "ask", "spread_bp", "buy", "sell", "received_ms", "book_ref")}
    out.update(status="ok", exchange_ms=source,
               time_basis="exchange" if source is not None else "receipt",
               age_ms=now - basis)
    since = _since(row, received)
    if since is not None:
        out["since_ms"] = since
    return out


def _locked(stream):
    import fcntl
    try:
        fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    fcntl.flock(stream, fcntl.LOCK_UN)
    return False


def _read(path):
    """Bytes of a publication whose producer holds its lock. Retries once if the inode was replaced."""
    for _ in range(2):
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
            if _locked(stream):
                return raw
            opened = os.fstat(stream.fileno()).st_ino
        try:
            if path.stat().st_ino == opened:
                break
        except FileNotFoundError:
            break
    raise Unavailable("UNLOCKED")


def _serve(row):
    """Keep status safe even for consumers that ignore freshness."""
    state = row["status"]
    if state == "ok":
        remaining = MAX_AGE_MS - row["age_ms"]
        if row["time_basis"] == "receipt":
            # No market price in the actionable projection.
            return dict(status="receipt_only", freshness="RECEIPT_ONLY",
                        time_basis="receipt", received_ms=row["received_ms"],
                        age_ms=row["age_ms"], remaining_ms=remaining)
        return dict(row, freshness="FRESH", remaining_ms=remaining)
    quality = {"future": "FUTURE", "stale": "STALE", "invalid": "INVALID",
               "unverified": "UNVERIFIED"}.get(state, "UNAVAILABLE")
    return dict(row, freshness=quality, remaining_ms=0)


def coverage(assets):
    """Counts over the fixed universe of 40 pairs. Never drops a venue from the denominator."""
    total = len(ASSETS) * len(VENUES)
    states, by_venue, by_asset = {}, {}, {}
    ok = receipt = partial = 0
    for asset in ASSETS:
        for venue in VENUES:
            row = assets[asset][venue]
            states[row["status"]] = states.get(row["status"], 0) + 1
            good = row["status"] == "ok"
            by_venue.setdefault(venue, {"ok": 0, "of": len(ASSETS)})["ok"] += good
            by_asset.setdefault(asset, {"ok": 0, "of": len(VENUES)})["ok"] += good
            receipt += row["status"] == "receipt_only"
            if good:
                ok += 1
                partial += row["buy"] is None or row["sell"] is None
    return {"universe": total, "ok": ok, "receipt_only": receipt, "partial_band": partial,
            "verdict": "COMPLETE" if ok == total else "PARTIAL" if ok else "NONE",
            "states": dict(sorted(states.items())), "by_venue": by_venue, "by_asset": by_asset,
            "venues_without_ok": [v for v in VENUES if not by_venue[v]["ok"]]}


def assess(path, *, clock=lambda: time.time_ns() // 1_000_000):
    """Return the served document or raise Unavailable. One read, one clock reading, one snapshot."""
    try:
        raw = _read(path)
        if len(raw) > MAX_BYTES:
            raise Unavailable("OVERSIZE")
        doc = json.loads(raw)
        now = clock()
        pub = doc["published_ms"]
        if not _stamp(pub):
            raise Unavailable("INVALID")
        if pub > now:
            raise Unavailable("FUTURE")
        if now - pub > MAX_AGE_MS:
            raise Unavailable("STALE")
        assets = doc["assets"]
        if not isinstance(assets, dict):
            raise Unavailable("INVALID")
    except FileNotFoundError:
        raise Unavailable("MISSING") from None
    except Unavailable:
        raise
    except (ImportError, OSError, TypeError, KeyError, ValueError, OverflowError, RecursionError):
        raise Unavailable("INVALID") from None
    result = {}
    for asset in ASSETS:
        result[asset] = {}
        for venue in VENUES:
            try:
                group = assets.get(asset)
                row = assess_row(group.get(venue) if isinstance(group, dict) else None,
                                 asset, venue, pub, now)
                json.dumps(row, allow_nan=False)
            except (ValueError, TypeError, ArithmeticError, RecursionError):
                row = {"status": "invalid"}
            result[asset][venue] = _serve(row)
    return {"schema": "perp-depth/3", "published_ms": pub, "served_ms": now, "age_ms": now - pub,
            "max_age_ms": MAX_AGE_MS, "assets": result, "coverage": coverage(result)}
