"""Temporal quality only. No claim about producer locks or book identity."""
import math

MAX_AGE_MS = 2000


def _number(value):
    return type(value) in (float, int) and 0 <= value <= 2**53 - 1 and math.isfinite(value)


def qualify(row, published, now):
    """Return verdict and inclusive remaining life at the server's read time."""
    if not isinstance(row, dict):
        return "INVALID", 0
    state = row.get("status")
    if state != "ok":
        if isinstance(state, str) and state.isidentifier() and len(state) <= 64:
            return "UNAVAILABLE", 0
        return "INVALID", 0
    received = row.get("received_ms")
    if type(received) is not int or received <= 0:
        return "INVALID", 0
    if received > published or published > now:
        return "FUTURE", 0
    if now - received > MAX_AGE_MS:
        return "STALE", 0
    source = row.get("exchange_ms")
    if source is not None:
        if not _number(source) or not source:
            return "INVALID", 0
        if source > received:
            return "FUTURE", 0
        if now - source > MAX_AGE_MS:
            return "STALE", 0
    if not all(_number(row.get(k)) for k in ("bid", "ask", "spread_bp")):
        return "INVALID", 0
    if not 0 < row["bid"] < row["ask"] or not row["spread_bp"]:
        return "INVALID", 0
    if any(k not in row or (row[k] is not None and not _number(row[k]))
           for k in ("buy", "sell")):
        return "INVALID", 0
    basis = received if source is None else source
    return ("RECEIPT_ONLY" if source is None else "FRESH"), MAX_AGE_MS - (now - basis)


def annotate(doc, now):
    if not isinstance(doc, dict) or not isinstance(doc.get("assets"), dict):
        raise ValueError("invalid snapshot")
    published = doc.get("published_ms")
    if type(published) is not int or not 0 < published <= now:
        raise ValueError("invalid publication clock")
    assets = {}
    for asset, rows in doc["assets"].items():
        if not isinstance(rows, dict):
            raise ValueError("invalid asset")
        assets[asset] = {}
        for venue, row in rows.items():
            verdict, ttl = qualify(row, published, now)
            raw = row if isinstance(row, dict) else {"status": "invalid"}
            assets[asset][venue] = dict(raw, freshness=verdict, remaining_ms=ttl)
    return dict(doc, assets=assets, assessed_ms=now)
