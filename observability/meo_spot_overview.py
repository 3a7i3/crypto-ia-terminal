"""Compare public spot BBO snapshots by listed symbol. No execution authority."""
import argparse
import hashlib
import json
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from pathlib import Path

from observability.scanner_universe.collect import _atomic_write, encode, fetch

OUTPUT = Path("/var/lib/cat-meo-overview/overview.json")
CATALOGUES = Path("/var/lib/cat-scanner-universe/runs")
SCHEMA = "meo-spot-overview/1"
HISTORY_SCHEMA = "meo-spot-history/1"
STATE_SCHEMA = "meo-market-state/1"
STATE_EVERY_MS = 5 * 60 * 1000
STATE_RETENTION_DAYS = 7
PERSISTENT_STREAK = 5          # descriptive count only ("depuis au moins 5 relevés"), not a selection rule
IDENTITY_CHECK_BP = 100        # a gross gap of 1 % or more is first an identity question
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


def observe(book, last, volume, low, high, *, bbo_qty=(None, None), volume_quote=None, quote_volume_method=None,
            source_time_ms=None):
    """Spot overview facts; input period for range and base volume is the venue's rolling 24h.

    bbo_qty: quantities shown at the best bid / ask (base units), as the venue sent them.
    volume_quote: 24h volume in the quote currency, with the method that produced it."""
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
        "bbo_qty": [str(q) if q is not None else None for q in (number(bbo_qty[0]), number(bbo_qty[1]))],
        "volume_quote_24h": str(number(volume_quote, zero=True)) if number(volume_quote, zero=True) is not None else None,
        "volume_quote_method": quote_volume_method if number(volume_quote, zero=True) is not None else None,
        "source_time_ms": source_time_ms if isinstance(source_time_ms, int) and source_time_ms > 0 else None,
        "missing": reasons,
    }


def rolling(ticker, key):
    values = ticker.get(key)
    return values[1] if isinstance(values, list) and len(values) > 1 else None


def lot(side):
    return side[2] if isinstance(side, list) and len(side) > 2 else None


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
        volume, vwap = number(rolling(t, "v"), zero=True), number(rolling(t, "p"))
        observations.setdefault(pair, {})["Kraken"] = observe(
            kraken[pair], last[0], rolling(t, "v"), rolling(t, "l"), rolling(t, "h"),
            # Kraken b/a = [price, whole lot volume, lot volume]: index 2 is the quantity at that price.
            bbo_qty=(lot(t.get("b")), lot(t.get("a"))),
            volume_quote=(volume * vwap) if volume is not None and vwap is not None else None,
            quote_volume_method="BASE_VOLUME_X_VWAP_24H")
    prices = {t["symbol"]: t for t in ticks[1]}
    for row in docs[1]["symbols"]:
        if str(row.get("status")) != "1" or not row.get("isSpotTradingAllowed"):
            continue
        t = prices.get(row["symbol"], {})
        pair = row["baseAsset"] + "/" + row["quoteAsset"]
        mexc[pair] = quote(t.get("bidPrice"), t.get("askPrice"))
        observations.setdefault(pair, {})["MEXC"] = observe(
            mexc[pair], t.get("lastPrice"), t.get("volume"), t.get("lowPrice"), t.get("highPrice"),
            bbo_qty=(t.get("bidQty"), t.get("askQty")), volume_quote=t.get("quoteVolume"),
            quote_volume_method="VENUE_QUOTE_VOLUME_24H", source_time_ms=t.get("closeTime"))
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
    for row in rows:
        enrich_comparison(row)
    doc["state"] = market_state(rows)
    _atomic_write(output, encode(doc))
    update_history(output.parent / "history.json", doc)
    seal_state(output.parent / "states", doc)
    return doc


def _mid(book):
    bid, ask = (Decimal(x) for x in book)
    return (bid + ask) / 2


def enrich_comparison(row):
    """Adds the signed mid difference (MEXC vs Kraken) and the quantity shown on both legs of the direction."""
    if "gap_bp" not in row:
        return
    k, m = row["books"]["Kraken"], row["books"]["MEXC"]
    row["mid_diff_bp"] = float(round((_mid(m) / _mid(k) - 1) * 10000, 4))
    obs = row.get("observations", {})
    kq, mq = (obs.get(v, {}).get("bbo_qty") or [None, None] for v in ("Kraken", "MEXC"))
    # Kraken → MEXC: lift the Kraken ask, hit the MEXC bid (and the reverse).
    legs = (kq[1], mq[0], k[1]) if row["direction"] == "Kraken → MEXC" else (mq[1], kq[0], m[1])
    if legs[0] is None or legs[1] is None:
        row["top_qty_base"] = row["top_notional_quote"] = None
        return
    qty = min(Decimal(legs[0]), Decimal(legs[1]))
    row["top_qty_base"] = str(qty)
    row["top_notional_quote"] = str(round(qty * Decimal(legs[2]), 8))


def _quantile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def _summary(rows):
    diffs = [r["mid_diff_bp"] for r in rows]
    if not rows:
        return {"comparable": 0}
    return {
        "comparable": len(rows),
        "mexc_above": sum(d > 0 for d in diffs),
        "mexc_above_pct": round(100 * sum(d > 0 for d in diffs) / len(rows), 1),
        "median_mid_diff_bp": round(_quantile(diffs, 0.5), 2),
        "p90_abs_mid_diff_bp": round(_quantile([abs(d) for d in diffs], 0.9), 2),
        "positive_gaps": sum(r["gap_bp"] > 0 for r in rows),
        "persistent_gaps": sum(r["gap_bp"] > 0 and r["streak"] >= PERSISTENT_STREAK for r in rows),
        "identity_checks": sum(r["gap_bp"] >= IDENTITY_CHECK_BP for r in rows),
    }


def _fr(value):
    return f"{value:+.1f}".replace(".", ",")


def market_state(rows):
    """Deterministic description of the cross-venue state, overall and by quote currency (never merged)."""
    comparable = [r for r in rows if "mid_diff_bp" in r]
    by_quote = {}
    for row in comparable:
        by_quote.setdefault(row["pair"].split("/")[1], []).append(row)
    overall = _summary(comparable)
    if not comparable:
        sentence = "Aucune paire comparable sur ce relevé : pas d'état inter-plateformes."
    else:
        sentence = (f"Sur {overall['comparable']} paires comparables, MEXC cote au-dessus de Kraken pour "
                    f"{str(overall['mexc_above_pct']).replace('.', ',')} % (milieu de fourchette). "
                    f"Écart médian {_fr(overall['median_mid_diff_bp'])} pb, 90 % des écarts sous "
                    f"{_fr(overall['p90_abs_mid_diff_bp']).lstrip('+')} pb. "
                    f"{overall['positive_gaps']} écart(s) brut(s) positif(s), dont {overall['persistent_gaps']} "
                    f"depuis au moins {PERSISTENT_STREAK} relevés ; {overall['identity_checks']} à vérifier (≥ 1 %).")
    return {"overall": overall, "sentence": sentence, "persistent_streak": PERSISTENT_STREAK,
            "identity_check_bp": IDENTITY_CHECK_BP,
            "by_quote": {q: _summary(v) for q, v in sorted(by_quote.items(), key=lambda kv: (-len(kv[1]), kv[0]))}}


def _stamp(ms):
    return time.strftime("%Y%m%dT%H%MZ", time.gmtime(ms // 1000))


def seal_state(root, doc):
    """Write-once sealed state per 5-minute bucket (HISTORICAL input for the future decision domain).

    The first collection of a bucket seals it; later ones never overwrite. Each file's sha256 goes to
    ledger.jsonl. Day folders older than 7 days are deleted with their ledger lines."""
    bucket = doc["received_ms"] // STATE_EVERY_MS * STATE_EVERY_MS
    stamp = _stamp(bucket)
    path = root / stamp[:8] / f"meo-market-state-{stamp}.json"
    if path.exists():
        return None
    keep = ("pair", "gap_bp", "direction", "streak", "mid_diff_bp", "top_qty_base", "top_notional_quote")
    body = {"schema": STATE_SCHEMA, "nature": "HISTORICAL", "execution_authority": False,
            "bucket_start_ms": bucket, "received_ms": doc["received_ms"], "catalogue": doc["catalogue"],
            "aligned": doc["aligned"], "source_errors": doc["source_errors"], "coverage": doc["coverage"],
            "receipt_skew_ms": doc["receipt_skew_ms"], "state": doc["state"],
            "rows": [{k: r[k] for k in keep if k in r} for r in doc["rows"] if "mid_diff_bp" in r]}
    data = encode(body)
    _atomic_write(path, data)
    entry = {"bucket_start_ms": bucket, "file": f"{stamp[:8]}/{path.name}", "sha256": hashlib.sha256(data).hexdigest()}
    cutoff = _stamp(bucket - STATE_RETENTION_DAYS * 86_400_000)[:8]
    ledger = root / "ledger.jsonl"
    lines = ledger.read_text().splitlines() if ledger.exists() else []
    lines = [line for line in lines if json.loads(line)["file"][:8] >= cutoff] + [json.dumps(entry, sort_keys=True)]
    _atomic_write(ledger, ("\n".join(lines) + "\n").encode())
    # Small JSON index for the Operator API (which never reads JSON-lines ledgers): the last 24 h of entries.
    _atomic_write(root / "index.json", encode({"schema": "meo-market-states-index/1",
                                               "entries": [json.loads(line) for line in lines[-288:]]}))
    for day in root.iterdir():
        if day.is_dir() and re.fullmatch(r"\d{8}", day.name) and day.name < cutoff:
            shutil.rmtree(day)
    return entry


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
