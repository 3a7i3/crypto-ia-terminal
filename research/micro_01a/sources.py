"""Strict adapters for CAT's USDT swap tape and the pilot's Kraken spot candles."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone

MINUTE = 60_000
HOUR = 60 * MINUTE
ASSETS = ("ADA", "BTC", "DOGE", "ETH", "LINK", "SOL", "XRP")


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def integer(x):
    return type(x) is int and 0 <= x < 2**53


def number(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def unique(items):
    out = {}
    for k, v in items:
        check(k not in out, "DUPLICATE_KEY")
        out[k] = v
    return out


def finite_float(s):
    value = float(s)
    check(math.isfinite(value), "NON_FINITE")
    return value


def decode(raw):
    return json.loads(
        raw, object_pairs_hook=unique, parse_float=finite_float, parse_constant=invalid
    )


def invalid(_):
    raise ValueError("NON_FINITE")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def prices(o, h, low, c):
    check(
        all(number(x) and x > 0 for x in (o, h, low, c))
        and low <= min(o, c) <= max(o, c) <= h,
        "OHLC",
    )


def minute(row, start):
    o, high, low, c, n, levels, big = row
    prices(o, high, low, c)
    check(
        integer(n) and n > 0 and isinstance(levels, list) and 0 < len(levels) <= n,
        "COUNT",
    )
    buys, sells, seen = [], [], set()
    for tick, buy, sell in levels:
        check(integer(tick) and tick not in seen, "DUPLICATE_OR_BAD_LEVEL")
        check(number(buy) and number(sell), "AMOUNT")
        seen.add(tick)
        buys.append(buy)
        sells.append(sell)
    check(isinstance(big, list) and len(big) <= min(5, n), "GROUP_COUNT")
    top = None
    for ts, price, amount, side in big:
        check(integer(ts) and start <= ts < start + MINUTE, "GROUP_TIME")
        check(
            number(price)
            and price > 0
            and number(amount)
            and integer(side)
            and side in (0, 1),
            "GROUP",
        )
        top = max(top or 0, amount)
    buy, sell = math.fsum(buys), math.fsum(sells)
    # Levels and groups were rounded separately to cents by the producer.
    if top is not None:
        check(top <= buy + sell + 0.01 * (len(levels) + 1), "GROUP_AMOUNT")
    return buy, sell, n, top


def okx(doc, asset, t):
    """Inspect only the closed quarter. No price interpolation on silent minutes."""
    check(
        doc["schema"] == "market-tape-hour/1" and doc["symbol"] == asset + "_USDT",
        "TAPE_ID",
    )
    check(integer(doc["hour_ms"]) and doc["hour_ms"] == t - HOUR, "TAPE_HOUR")
    check(number(doc["tick"]) and doc["tick"] > 0, "TICK")
    check("OKX" in doc["venues"], "NO_OKX")
    venue = doc["venues"]["OKX"]
    end, covered = t - HOUR, False
    for lo, hi in venue["cover"]:
        check(integer(lo) and integer(hi) and end <= lo < hi <= t, "COVER")
        end = hi
        covered |= lo <= t - 15 * MINUTE and hi == t
    check(covered, "GAP")
    rows = venue["minutes"]
    check(isinstance(rows, dict) and all(k in MINUTE_KEYS for k in rows), "MINUTE_KEY")
    bars, sums = [], []
    for i in range(45, 60):
        if str(i) in rows:
            row = rows[str(i)]
            sums.append(minute(row, t - HOUR + i * MINUTE))
            bars.append(row)
    a = math.fsum(v[0] for v in sums)
    b = math.fsum(v[1] for v in sums)
    v = math.fsum((a, b))
    count = sum(x[2] for x in sums)
    peak = (
        max((x[3] for x in sums), default=None)
        if all(x[3] is not None for x in sums)
        else None
    )
    full = len(bars) == 15
    return {
        "okx_minutes": len(bars),
        "volume_usdt": v,
        "return_15m": bars[-1][3] / bars[0][0] - 1 if full else None,
        "range_15m": (max(r[1] for r in bars) - min(r[2] for r in bars)) / bars[0][0]
        if full
        else None,
        "delta_norm": (a - b) / v if v else None,
        "trades": count,
        "log_trades": math.log1p(count),
        "peak_share": peak / v if v and peak is not None and peak <= v else None,
    }


MINUTE_KEYS = frozenset(map(str, range(60)))


def kraken(doc, asset, t, *, target=False):
    """Return closed 1h inputs through t, or just the label endpoint."""
    check(
        doc["schema"] == "decision-lab-candles/1"
        and doc["source"] == "KRAKEN_PUBLIC_OHLC"
        and doc["symbol"] == asset + "/USDT",
        "REFERENCE_ID",
    )
    pair = {"BTC": "XBT", "DOGE": "XDG"}.get(asset, asset) + "USDT"
    fetched = doc["fetched_at_s"]
    check(integer(fetched) and t <= fetched * 1000 < t + HOUR, "REFERENCE_AGE")
    stamp = datetime.fromtimestamp(fetched, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    check(
        doc["provenance"]
        == f"GET /0/public/OHLC pair={pair} at {stamp}, closed candles only",
        "PROVENANCE",
    )
    need = 1 if target else 25
    rows = {}
    for bar in doc["timeframes"]["1h"]:
        k = bar["ts_ms"]
        check(integer(k) and k % HOUR == 0, "CANDLE_TIME")
        if k < t - need * HOUR:
            continue
        check(k < t, "OPEN_OR_FUTURE_CANDLE")
        check(k not in rows, "DUPLICATE_CANDLE")
        prices(bar["open"], bar["high"], bar["low"], bar["close"])
        check(number(bar["volume"]), "REFERENCE_VOLUME")
        rows[k] = bar
    check(len(rows) == need, "REFERENCE_GAP")
    last = rows[t - HOUR]
    close = last["close"]
    if target:
        return close
    return {
        "close": close,
        "volume_base": last["volume"],
        "range_1h": (last["high"] - last["low"]) / last["open"],
        **{
            f"return_{k}h": close / rows[t - (k + 1) * HOUR]["close"] - 1
            for k in (1, 4, 24)
        },
    }
