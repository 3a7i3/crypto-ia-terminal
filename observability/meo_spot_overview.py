"""Compare public spot BBO snapshots by listed symbol. No execution authority."""
import argparse
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from pathlib import Path

from observability.scanner_universe.collect import _atomic_write, encode, fetch

OUTPUT = Path("/var/lib/cat-meo-overview/overview.json")
CATALOGUES = Path("/var/lib/cat-scanner-universe/runs")
SCHEMA = "meo-spot-overview/1"
HISTORY_SCHEMA = "meo-spot-history/1"
HISTORY_WINDOW_MS = 24 * 3600 * 1000
DIRECTIONS = {"Kraken → MEXC": "K>M", "MEXC → Kraken": "M>K"}
URLS = {
    "Kraken": "https://api.kraken.com/0/public/Ticker",
    "MEXC": "https://api.mexc.com/api/v3/ticker/24hr",
}


def now_ms():
    return time.time_ns() // 1_000_000


def catalogues(root):
    runs = sorted(p for p in root.iterdir() if re.fullmatch(r"\d{8}T\d{6}Z", p.name)
                  and (p / "manifest.json").is_file())
    if not runs:
        raise ValueError("CATALOGUE_MISSING")
    run = runs[-1]
    manifest = json.loads((run / "manifest.json").read_bytes())
    docs = []
    for key in ("kraken_asset_pairs", "mexc_spot_exchange_info"):
        info = manifest["documents"][key]
        raw = (run / (key + ".json")).read_bytes()
        if not 0 <= now_ms() - info["received_ms"] <= 2_100_000:
            raise ValueError("CATALOGUE_STALE")
        if hashlib.sha256(raw).hexdigest() != info["sha256"]:
            raise ValueError("CATALOGUE_HASH")
        docs.append(json.loads(raw))
    return run.name, docs


def quote(bid, ask):
    try:
        b, a = Decimal(bid), Decimal(ask)
        if b.is_finite() and a.is_finite() and 0 < b <= a:
            return b, a
    except (TypeError, ValueError, InvalidOperation):
        pass
    return None


def number(value, *, zero=False):
    try:
        result = Decimal(str(value))
        if result.is_finite() and (result > 0 or zero and result == 0):
            return result
    except InvalidOperation:
        pass
    return None


def observe(book, last, volume, low, high):
    """Spot overview facts; input period for range and base volume is the venue's rolling 24h."""
    last = number(last)
    volume = number(volume, zero=True)
    low, high = number(low), number(high)
    reasons = []
    if book is None:
        reasons.append("BBO_UNAVAILABLE")
    if last is None:
        reasons.append("LAST_UNAVAILABLE")
    if volume is None:
        reasons.append("VOLUME_UNAVAILABLE")
    if low is None or high is None or low > high:
        amplitude = None
        reasons.append("RANGE_UNAVAILABLE")
    else:
        amplitude = float(round((high / low - 1) * 100, 4))
    return {
        "last": str(last) if last is not None else None,
        "spread_bp": float(round(20000 * (book[1] - book[0]) / sum(book), 4)) if book else None,
        "volume_base_24h": str(volume) if volume is not None else None,
        "range_pct_24h": amplitude,
        "missing": reasons,
    }


def rolling(ticker, key):
    values = ticker.get(key)
    return values[1] if isinstance(values, list) and len(values) > 1 else None


def market_maps(docs, ticks):
    kraken, mexc = {}, {}
    observations = {}
    for key, row in docs[0]["result"].items():
        if row.get("status") != "online" or "/" not in row.get("wsname", ""):
            continue
        # Only translate Kraken's documented legacy tickers, never merge quote currencies.
        base, currency = row["wsname"].split("/")
        pair = {"XBT": "BTC", "XDG": "DOGE"}.get(base, base) + "/" + currency
        t = ticks[0]["result"].get(key, {})
        kraken[pair] = quote(t["b"][0], t["a"][0]) if t.get("b") and t.get("a") else None
        last = t.get("c") or [None]
        observations.setdefault(pair, {})["Kraken"] = observe(
            kraken[pair], last[0], rolling(t, "v"), rolling(t, "l"), rolling(t, "h"))
    prices = {t["symbol"]: t for t in ticks[1]}
    for row in docs[1]["symbols"]:
        if str(row.get("status")) != "1" or not row.get("isSpotTradingAllowed"):
            continue
        t = prices.get(row["symbol"], {})
        pair = row["baseAsset"] + "/" + row["quoteAsset"]
        mexc[pair] = quote(t.get("bidPrice"), t.get("askPrice"))
        observations.setdefault(pair, {})["MEXC"] = observe(
            mexc[pair], t.get("lastPrice"), t.get("volume"), t.get("lowPrice"), t.get("highPrice"))
    return (kraken, mexc), observations


def compare(markets, aligned, previous):
    kraken, mexc = markets
    rows = []
    for pair in sorted(kraken.keys() | mexc.keys()):
        books = {venue: [str(p) for p in book] if book else None
                 for venue, market in zip(URLS, markets) if pair in market
                 for book in [market[pair]]}
        row = {"pair": pair, "books": books}
        k, m = kraken.get(pair), mexc.get(pair)
        if k and m and aligned:
            gap, direction = max(((m[0] / k[1] - 1, "Kraken → MEXC"),
                                  (k[0] / m[1] - 1, "MEXC → Kraken")))
            old = previous.get(pair, {})
            count = old.get("streak", 0) if old.get("direction") == direction else 0
            row.update(gap_bp=float(round(gap * 10000, 4)), direction=direction,
                       streak=count + 1 if gap > 0 else 0)
        rows.append(row)
    return rows


def collect(root, output):
    run, docs = catalogues(root)
    start = now_ms()
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(fetch, URLS.values()))
    ticks = []
    failures = {}
    received = {}
    for (venue, _), reply in zip(URLS.items(), replies):
        try:
            if reply["error"]:
                raise ValueError(reply["error"])
            values = json.loads(reply["raw"])
            if venue == "Kraken":
                valid = isinstance(values, dict) and values.get("error") == [] and bool(values.get("result"))
            else:
                valid = isinstance(values, list) and bool(values)
            if not valid:
                raise ValueError("QUOTE_SOURCE_INVALID")
            received[venue] = reply["received_ms"]
        except (ValueError, TypeError):
            failures[venue] = reply["error"] or "QUOTE_SOURCE_INVALID"
            values = {"result": {}} if venue == "Kraken" else []
        ticks.append(values)
    end = max(r["received_ms"] for r in replies)
    previous = {}
    if output.exists():
        old = json.loads(output.read_bytes())
        if old.get("schema") == SCHEMA and 0 < start - old["received_ms"] <= 90000:
            previous = {r["pair"]: r for r in old["rows"]}
    aligned = len(received) == 2 and 0 <= end - start <= 5000
    markets, observations = market_maps(docs, ticks)
    rows = compare(markets, aligned, previous)
    for row in rows:
        row["observations"] = observations[row["pair"]]
    coverage = {
        venue: {"listed": len(market), "valid_bbo": sum(bool(book) for book in market.values())}
        for venue, market in zip(URLS, markets)
    }
    doc = dict(schema=SCHEMA, catalogue=run, started_ms=start, received_ms=end,
               receipt_by_venue=received, receipt_skew_ms=(max(received.values()) - min(received.values()) if len(received) == 2 else None),
               coverage=coverage, source_errors=failures, aggressor_flow="UNAVAILABLE_FROM_TICKERS",
               aligned=aligned, rows=rows, comparable=sum("gap_bp" in r for r in rows))
    _atomic_write(output, encode(doc))
    update_history(output.parent / "history.json", doc)
    return doc


def append_history(history, doc):
    """Keeps 24 h of cross-venue gaps per pair: [received_ms, gap_bp, direction code].

    Only comparable observations are kept. A missing minute stays missing (no fill)."""
    cutoff = doc["received_ms"] - HISTORY_WINDOW_MS
    old = history.get("points", {}) if history.get("schema") == HISTORY_SCHEMA else {}
    points = {}
    for pair, series in old.items():
        kept = [p for p in series if cutoff < p[0] < doc["received_ms"]]
        if kept:
            points[pair] = kept
    for row in doc["rows"]:
        if "gap_bp" in row:
            points.setdefault(row["pair"], []).append(
                [doc["received_ms"], row["gap_bp"], DIRECTIONS[row["direction"]]])
    return {"schema": HISTORY_SCHEMA, "window_ms": HISTORY_WINDOW_MS,
            "updated_ms": doc["received_ms"], "points": points}


def update_history(path, doc):
    try:
        history = json.loads(path.read_bytes()) if path.exists() else {}
    except ValueError:
        history = {}
    _atomic_write(path, encode(append_history(history, doc)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalogues", type=Path, default=CATALOGUES)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    doc = collect(args.catalogues, args.output)
    print(json.dumps({k: v for k, v in doc.items() if k != "rows"}))
