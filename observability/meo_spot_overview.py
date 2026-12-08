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
URLS = {
    "Kraken": "https://api.kraken.com/0/public/Ticker",
    "MEXC": "https://api.mexc.com/api/v3/ticker/bookTicker",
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


def market_maps(docs, ticks):
    kraken, mexc = {}, {}
    for key, row in docs[0]["result"].items():
        if row.get("status") != "online" or "/" not in row.get("wsname", ""):
            continue
        # Only translate Kraken's documented legacy tickers, never merge quote currencies.
        base, currency = row["wsname"].split("/")
        pair = {"XBT": "BTC", "XDG": "DOGE"}.get(base, base) + "/" + currency
        t = ticks[0]["result"].get(key, {})
        kraken[pair] = quote(t["b"][0], t["a"][0]) if t.get("b") and t.get("a") else None
    prices = {t["symbol"]: t for t in ticks[1]}
    for row in docs[1]["symbols"]:
        if str(row.get("status")) != "1" or not row.get("isSpotTradingAllowed"):
            continue
        t = prices.get(row["symbol"], {})
        mexc[row["baseAsset"] + "/" + row["quoteAsset"]] = quote(t.get("bidPrice"), t.get("askPrice"))
    return kraken, mexc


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
    if any(r["error"] for r in replies):
        raise ValueError("QUOTE_FETCH_FAILED")
    ticks = [json.loads(r["raw"]) for r in replies]
    if ticks[0]["error"] or not ticks[0]["result"] or not isinstance(ticks[1], list) or not ticks[1]:
        raise ValueError("QUOTE_SOURCE_INVALID")
    received = {venue: r["received_ms"] for venue, r in zip(URLS, replies)}
    end = max(received.values())
    previous = {}
    if output.exists():
        old = json.loads(output.read_bytes())
        if old.get("schema") == SCHEMA and 0 < start - old["received_ms"] <= 90000:
            previous = {r["pair"]: r for r in old["rows"]}
    aligned = 0 <= end - start <= 5000
    rows = compare(market_maps(docs, ticks), aligned, previous)
    doc = dict(schema=SCHEMA, catalogue=run, started_ms=start, received_ms=end,
               receipt_by_venue=received, receipt_skew_ms=max(received.values())-min(received.values()),
               aligned=aligned, rows=rows, comparable=sum("gap_bp" in r for r in rows))
    _atomic_write(output, encode(doc))
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalogues", type=Path, default=CATALOGUES)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    doc = collect(args.catalogues, args.output)
    print(json.dumps({k: v for k, v in doc.items() if k != "rows"}))
