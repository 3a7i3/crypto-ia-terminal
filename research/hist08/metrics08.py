"""Shared HIST-07 validation and metrics, adapted to explicit venues."""

from __future__ import annotations

import json
import math
from statistics import median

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


M = MINUTE
H = HOUR
DAY = 24 * H
FIELDS = ("volume", "frequency", "mean", "dominance", "peak_share")


def aggregate(rows, end, n):
    xs = [rows.get(end - M * i) for i in range(1, n + 1)]
    if any(x is None for x in xs):
        return None
    b, s = [round(math.fsum(x[i] for x in xs), 2) for i in (0, 1)]
    count = sum(x[2] for x in xs)
    vol = round(b + s, 2)
    peak = (
        max((x[3] for x in xs if x[2]), default=None)
        if all(x[3] is not None or not x[2] for x in xs)
        else None
    )
    return dict(
        volume=vol,
        buy=b,
        sell=s,
        delta=round(b - s, 2),
        count=count,
        frequency=count / (60 * n),
        mean=vol / count if count else None,
        dominance=b / vol if vol else None,
        peak_share=peak / vol if peak is not None and peak <= vol and vol else None,
    )


def classify(x, prior):
    ref = [v for v in prior if v is not None and math.isfinite(v)]
    n = len(ref)
    out = dict(value=x, valid=n, expected=len(prior), side=None)
    if x is None or not math.isfinite(x):
        return dict(out, status="NO_TARGET")
    if n < 60:
        return dict(out, status="SHORT")
    if n * 10 < 9 * len(prior):
        return dict(out, status="GAPS")
    med = median(ref)
    mad = median(abs(v - med) for v in ref)
    rank = (sum(v < x for v in ref) + ref.count(x) / 2) / n
    out.update(median=med, mad=mad, rank=rank)
    if not mad:
        return dict(out, status="FLAT")
    z = 0.67448975 * (x - med) / mad
    side = 1 if z >= 3.5 and rank >= 0.975 else -1 if z <= -3.5 and rank <= 0.025 else 0
    return dict(out, status="CANDIDATE" if side else "NORMAL", side=side, z=z)


def parse(d, a, h, venue):
    check(
        d["schema"] == "market-tape-hour/1"
        and d["symbol"] == a + "_USDT"
        and d["hour_ms"] == h
        and h % H == 0,
        "IDENTITY",
    )
    check(number(d["tick"]) and d["tick"] > 0, "TICK")
    v = d["venues"][venue]
    spans = []
    rows = v["minutes"]
    for left, r in v["cover"]:
        check(
            integer(left)
            and integer(r)
            and h <= left < r <= h + H
            and (not spans or spans[-1][1] <= left),
            "COVER",
        )
        if spans and left == spans[-1][1]:
            spans[-1][1] = r
        else:
            spans.append([left, r])
    check(isinstance(rows, dict) and set(rows) <= set(map(str, range(60))), "KEY")
    result = []
    for i in range(60):
        m = h + i * M
        vals = minute(rows[str(i)], m) if str(i) in rows else (0, 0, 0, None)
        if any(left <= m and m + M <= r for left, r in spans):
            result.append(
                (
                    m,
                    *vals,
                    rows.get(str(i), [None] * 4)[0],
                    rows.get(str(i), [None] * 4)[3],
                )
            )
    return result


def outcome(rows, n):
    if len(rows) != n or any(
        s not in ("NORMAL", "CANDIDATE", "UNRATED") for s, o, c in rows
    ):
        return "GAP", None
    if any(o is None or c is None for s, o, c in rows):
        return "NO_PRICE", None
    return "OK", 10000 * (rows[-1][2] / rows[0][1] - 1)
