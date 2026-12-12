"""Q02 v1. Python 3.10+. Replay the pinned MEXC spot hourly archive offline.
Run python3 q02.py > zones.jsonl or python3 q02.py --test.
Timestamps are UTC milliseconds. Recognition assumes availability at bar close.
"""

import os
import argparse
import hashlib
import json
import math
from collections import deque
from pathlib import Path

ROOT = Path(
    os.environ.get(
        "Q_LAB_DATA", Path.home() / "mdl/datasets/history/history-20261212T032003Z"
    )
)
MANIFEST = "326e3eca9f7c792e241f96ddc361faca1bc2b430319b1f9a2206d14f9cd714b1"
HOUR = 3600000
RULE = "MEXC-SPOT-1h-reentry24-v1"


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verified(path, expected):
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError(f"Empreinte incorrecte : {path.name}")
    return json.loads(raw)


def detect(symbol, bars, as_of):
    """Consume closed bars sequentially. The event contains only local evidence."""
    history = deque(maxlen=24)
    for bar in bars:
        start = bar["ts_ms"]
        if start + HOUR > as_of:
            break
        if start % HOUR or (history and start != history[-1]["ts_ms"] + HOUR):
            raise ValueError(f"{symbol}: trou ou doublon à {start}")
        low, high = bar["low"], bar["high"]
        price = bar["close"]
        if not (
            0 < low <= price <= high
            and low <= bar["open"] <= high
            and math.isfinite(high)
            and 0 <= bar["volume"] < math.inf
        ):
            raise ValueError(f"{symbol}: OHLCV invalide à {start}")
        if len(history) == 24:
            floor = min(row["low"] for row in history)
            ceiling = max(row["high"] for row in history)
            down = low < floor
            up = high > ceiling
            # Double sweep: hourly data cannot establish the order of extremes.
            if down != up and floor < price < ceiling:
                evidence = digest(encode([*history, bar]).encode())
                event = dict(
                    rule=RULE,
                    symbol=symbol,
                    market="MEXC spot",
                    stablecoin=symbol in {"USDC/USDT", "USAT/USDT"},
                    side="support" if down else "resistance",
                    bounds=[low, floor] if down else [ceiling, high],
                    previous_range=[floor, ceiling],
                    close=price,
                    first_input_ms=history[0]["ts_ms"],
                    bar_open_ms=start,
                    recognized_ms=start + HOUR,
                    evidence_sha256=evidence,
                )
                event["id"] = digest(encode(event).encode())
                yield event
        history.append(bar)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def test_edges():
    bars = [
        dict(ts_ms=i * HOUR, open=10, close=10, low=9, high=11, volume=1)
        for i in range(25)
    ]
    for low, high, close, expected in [
        (8, 11, 10, "support"),
        (9, 12, 10, "resistance"),
        (8, 12, 10, None),
        (9, 11, 10, None),
        (8, 11, 9, None),
    ]:
        bars[-1].update(low=low, high=high, close=close)
        result = list(detect("TEST", bars, 25 * HOUR))
        check([e["side"] for e in result] == ([expected] if expected else []), "edge")
        check(not list(detect("TEST", bars, 25 * HOUR - 1)), "early")
    for broken in (bars[:5] + bars[6:], bars[:5] + bars[4:]):
        try:
            list(detect("TEST", broken, 25 * HOUR))
        except ValueError:
            continue
        raise ValueError("gap accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true")
    args = parser.parse_args()
    if args.test:
        test_edges()
    manifest = verified(ROOT / "history.json", MANIFEST)
    end = manifest["fetched_at_s"] * 1000
    for symbol, record in sorted(manifest["files"].items()):
        doc = verified(ROOT / record["file"], record["sha256"])
        check(
            doc["source"] == "MEXC_PUBLIC_KLINES"
            and doc["symbol"] == symbol
            and doc["schema"] == "decision-lab-candles/1",
            symbol,
        )
        bars = doc["timeframes"]["1h"]
        check(len(bars) == record["n_1h"] and bars[-1]["ts_ms"] + HOUR <= end, symbol)
        events = list(detect(symbol, bars, end))
        if args.test:
            for i in (len(bars) // 3, 2 * len(bars) // 3):
                cutoff = bars[i]["ts_ms"]
                past = [e for e in events if e["recognized_ms"] <= cutoff]
                check(list(detect(symbol, bars[:i], cutoff)) == past, "prefix")
                altered = bars[:i] + [dict(b, high=b["high"] * 2) for b in bars[i:]]
                replay = [
                    e
                    for e in detect(symbol, altered, end)
                    if e["recognized_ms"] <= cutoff
                ]
                check(replay == past, "future")
            print(symbol, len(events), "OK", flush=True)
        else:
            for event in events:
                print(encode(event))


if __name__ == "__main__":
    main()
