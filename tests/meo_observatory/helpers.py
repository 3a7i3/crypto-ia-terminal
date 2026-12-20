"""Synthetic publications in the two producer formats (test fixtures, never presented as real)."""
import json

from observability.perp_depth import ASSETS, VENUES

SESSION = "a" * 32


def hist_row(rcv, src=None, status="ok"):
    if status != "ok":
        return {"status": status}
    return {"status": "ok", "bid": 99.0, "ask": 101.0, "spread_bp": 200.0, "buy": 1.0, "sell": None,
            "exchange_ms": src, "received_ms": rcv}


def b03_row(asset, venue, rcv, src=None, seq=1, gen=1, session=SESSION, status="ok"):
    if status != "ok":
        return {"status": status, "phase": "watch", "since_ms": rcv, "error_ms": rcv}
    ref = json.dumps(["book/1", venue, asset + "/USDT:USDT", session, gen, seq, None], separators=(",", ":"))
    return {"status": "ok", "bid": 99.0, "ask": 101.0, "spread_bp": 200.0, "buy": 1.0, "sell": None,
            "exchange_ms": src, "received_ms": rcv, "book_ref": ref, "since_ms": rcv,
            "fresh_at_receipt": True}


def stats(n=0):
    return {v: {"connects": 1, "arrivals": n, "accepted": n, "rejected": 0, "errors": 0} for v in VENUES}


def hist_doc(pub, rows=None, rcv_lag=100, src_lag=30):
    """rows: optional {(asset, venue): row}; default every pair ok received rcv_lag ms before pub."""
    assets = {a: {v: hist_row(pub - rcv_lag, pub - rcv_lag - src_lag) for v in VENUES} for a in ASSETS}
    for (a, v), row in (rows or {}).items():
        assets[a][v] = row
    return json.dumps({"published_ms": pub, "assets": assets}).encode()


def b03_doc(pub, seq=1, rows=None, rcv_lag=100, src_lag=30, counters=0):
    assets = {a: {v: b03_row(a, v, pub - rcv_lag, pub - rcv_lag - src_lag, seq=seq) for v in VENUES}
              for a in ASSETS}
    for (a, v), row in (rows or {}).items():
        assets[a][v] = row
    return json.dumps({"published_ms": pub, "assets": assets, "stats": stats(counters)}).encode()
