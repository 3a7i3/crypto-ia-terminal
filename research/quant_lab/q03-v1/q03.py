"""Q03. Offline MEXC spot 1h. Each JSON line follows one immutable Q02 zone.
A touch starts a run of overlapping hourly ranges. Breaks use closing prices.
Response windows start AFTER the touch bar closes. All times UTC milliseconds.
"""

import gzip
import json
import os
from collections import Counter
from pathlib import Path
from statistics import fmean

from q02 import ROOT, MANIFEST, HOUR, verified, digest, encode, check, detect

ZONE_HASH = "7ce8b9770cac51588ff78d427c94b5141976edd568d47318fc863706efb9de8e"
HORIZONS = (1, 4, 24)


def responses(bars, i):
    anchor = bars[i]["close"]
    result = {}
    for h in HORIZONS:
        if i + h >= len(bars):
            result[str(h)] = None
            continue
        window = bars[i + 1 : i + h + 1]
        result[str(h)] = {
            "known_ms": bars[i + h]["ts_ms"] + HOUR,
            "return_bp": round(10000 * (window[-1]["close"] / anchor - 1), 6),
            "up_bp": round(
                10000 * (max(anchor, max(b["high"] for b in window)) / anchor - 1), 6
            ),
            "down_bp": round(
                10000 * (min(anchor, min(b["low"] for b in window)) / anchor - 1), 6
            ),
        }
    return result


def features(bars):
    out = {}
    for i in range(25, len(bars)):
        row = bars[i]
        baseline = fmean(b["volume"] for b in bars[i - 24 : i])
        out[i] = dict(
            approach_bp_per_h=round(
                10000 * (bars[i - 1]["close"] / bars[i - 4]["close"] - 1) / 3, 6
            ),
            volume_ratio=round(row["volume"] / baseline, 6) if baseline else None,
            anchor_close=row["close"],
            outcomes=responses(bars, i),
        )
    return out


def trace(zone, bars, metrics):
    lo, hi = zone["bounds"]
    support = zone["side"] == "support"
    start = (zone["recognized_ms"] - bars[0]["ts_ms"]) // HOUR
    events = []
    touches = 0
    first = None
    previous = "origin"
    overlapping = False
    last_outside = "origin"
    broken = False
    for i in range(start, len(bars)):
        bar = bars[i]
        low, high, close = bar["low"], bar["high"], bar["close"]
        hit = low <= hi and high >= lo
        if lo <= close <= hi:
            state = "inside"
        elif (close > hi) == support:
            state = "origin"
        else:
            state = "beyond"
        entry = hit and not overlapping
        change = state != previous
        if entry or change:
            flags = []
            event = dict(
                known_ms=bar["ts_ms"] + HOUR,
                state=state,
                flags=flags,
                high=high,
                low=low,
                close=close,
                overlap=hit,
            )
            if entry:
                touches += 1
                if first is None:
                    first = i - start
                flags.append("touch")
                if broken and last_outside == "beyond":
                    flags.append("retest")
                event.update(metrics[i])
                event["from"] = last_outside
                event["touch_n"] = touches
                event["bar_open_ms"] = bar["ts_ms"]
                event["both_sides"] = low < lo and high > hi
                depth = hi - low if (last_outside == "origin") == support else high - lo
                event["penetration_fraction"] = round(
                    min(1, max(0, depth / (hi - lo))), 6
                )
                if last_outside == "origin" and state == "origin":
                    flags.append("rejection_close")
            if state == "beyond" and last_outside == "origin":
                flags.append("break_close")
                broken = True
            if state == "origin" and last_outside == "beyond":
                flags.append("reclaim_close")
            if change and not hit:
                flags.append("gap_no_overlap")
            events.append(event)
        if state != "inside":
            last_outside = state
        previous = state
        overlapping = hit
    return dict(
        zone=zone,
        observed_hours=len(bars) - start,
        end_ms=bars[-1]["ts_ms"] + HOUR,
        first_touch_bar_offset_h=first,
        touches=touches,
        events=events,
        final_state=previous,
        right_censored=True,
    )


def build(target):
    manifest = verified(ROOT / "history.json", MANIFEST)
    raw = (Path(os.environ["Q_LAB_OUTPUT"]) / "q02-v1/a.jsonl").read_bytes()
    check(digest(raw) == ZONE_HASH, "Q02 hash")
    zones = [json.loads(line) for line in raw.splitlines()]
    check(len(set(z["id"] for z in zones)) == len(zones) == 11485, "ids")
    total = Counter()
    tmp = target.with_suffix(".tmp")
    with (
        tmp.open("wb") as stream,
        gzip.GzipFile(
            filename="", fileobj=stream, mode="wb", mtime=0, compresslevel=1
        ) as output,
    ):
        for symbol, record in sorted(manifest["files"].items()):
            doc = verified(ROOT / record["file"], record["sha256"])
            bars = doc["timeframes"]["1h"]
            selected = [z for z in zones if z["symbol"] == symbol]
            check(
                selected == list(detect(symbol, bars, manifest["fetched_at_s"] * 1000)),
                symbol,
            )
            metrics = features(bars)
            for zone in selected:
                row = trace(zone, bars, metrics)
                total["zones"] += 1
                total["touches"] += row["touches"]
                output.write((encode(row) + "\n").encode())
    check(total["zones"] == 11485, "coverage")
    os.replace(tmp, target)
    print(total, flush=True)


if __name__ == "__main__":
    import sys

    build(Path(sys.argv[1]))
