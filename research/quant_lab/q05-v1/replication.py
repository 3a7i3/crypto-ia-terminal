import os
import gzip
import json
import math
import random
from collections import Counter, defaultdict
from statistics import fmean
from pathlib import Path
from q02 import ROOT, MANIFEST, HOUR, verified, digest

registry = Path(os.environ["Q_LAB_OUTPUT"]) / "q03-v1/registre.jsonl.gz"
assert (
    digest(registry.read_bytes())
    == "035ba9ebbd4c8db2ff4e9693966ea66a3fc64da93d311d46a40efa9b5e826a0a"
)
manifest = verified(ROOT / "history.json", MANIFEST)
zones = defaultdict(list)
with gzip.open(registry) as stream:
    for line in stream:
        row = json.loads(line)
        z = row["zone"]
        if not z["stablecoin"]:
            zones[z["symbol"]].append((z, row["events"]))
assert len(zones) == 30
pairs = []
groups = defaultdict(list)
counts = Counter()


def age_class(age):
    return (age >= 1) + (age >= 6) + (age >= 24)


def first_hit(bars, start, lo, hi, sign):
    for i in range(start, min(start + 72, len(bars))):
        b = bars[i]
        if b["low"] <= hi and b["high"] >= lo:
            return i
        if b["high"] < lo if sign == 1 else b["low"] > hi:
            return None
    return None


def run(symbol, records):
    meta = manifest["files"][symbol]
    bars = verified(ROOT / meta["file"], meta["sha256"])["timeframes"]["1h"][-1440:]
    base = bars[0]["ts_ms"]
    n = len(bars)
    assert n == 1440
    close = [b["close"] for b in bars]

    def start_index(z):
        return (z["recognized_ms"] - base) // HOUR

    formed = {start_index(z) for z, _ in records}
    vol = {}
    trend = {}
    for i in range(25, n):
        vol[i] = fmean((b["high"] - b["low"]) / b["close"] for b in bars[i - 24 : i])
        trend[i] = close[i - 1] / close[i - 25] - 1
    used = set()
    eligible = []
    for z, events in records:
        start = start_index(z)
        if start < 25 or start >= n:
            continue
        sign = 1 if z["side"] == "support" else -1
        lo, hi = z["bounds"]
        for e in events:
            i = (e["known_ms"] - base) // HOUR - 1
            if i + 4 >= n:
                break
            if "touch" in e["flags"]:
                move = sign * e["outcomes"]["4"]["return_bp"]
                broken = int("break_close" in e["flags"])
                groups["premier" if e["touch_n"] == 1 else "suivant"].append(
                    (move, broken)
                )
                if e["touch_n"] == 1:
                    speed = sign * (1 - close[i - 1] / close[i - 4])
                    groups["rapide" if speed >= vol[i] else "autre_vitesse"].append(
                        (move, broken)
                    )
                    groups[
                        "haut_volume" if e["volume_ratio"] >= 1.5 else "autre_volume"
                    ].append((move, broken))
                    groups["ancienne" if i - start >= 24 else "recente"].append(
                        (move, broken)
                    )
            if "break_close" in e["flags"]:
                break
        i = first_hit(bars, start, lo, hi, sign)
        if i is not None and i + 4 < n and vol[i] > 0:
            assert events[0]["bar_open_ms"] == bars[i]["ts_ms"]
            eligible.append((i, start, z["id"], lo, hi, sign))
    counts["eligible"] += len(eligible)
    for i, start, uid, lo, hi, sign in sorted(eligible):
        if i in used:
            continue
        block = i // 168
        best = None
        for s in range(max(25, 168 * block - 71), min(n - 4, 168 * (block + 1))):
            if s in formed:
                continue
            scale = close[s - 1] / close[start - 1]
            j = first_hit(bars, s, lo * scale, hi * scale, sign)
            if (
                j is None
                or j // 168 != block
                or j in used
                or abs(i - j) < 5
                or j + 4 >= n
            ):
                continue
            if age_class(i - start) != age_class(j - s):
                continue
            ratio = vol[j] / vol[i]
            delta = abs(trend[j] - trend[i]) / vol[i]
            if not 2 / 3 <= ratio <= 1.5 or delta > 1:
                continue
            candidate = (delta + abs(math.log(ratio)), j, s)
            if best is None or candidate < best:
                best = candidate
        if best is None:
            continue
        score, j, s = best
        used.update((i, j))
        pair = dict(
            symbol=symbol,
            id=uid,
            block=block,
            real_ms=bars[i]["ts_ms"],
            control_ms=bars[j]["ts_ms"],
            control_start=bars[s]["ts_ms"],
            score=score,
        )
        for h in (1, 4, 24):
            if max(i, j) + h < n:
                pair[str(h)] = [
                    sign * 10000 * (close[k + h] / close[k] - 1) for k in (i, j)
                ]
        pairs.append(pair)
    return base, base + n * HOUR


periods = {run(sym, records) for sym, records in sorted(zones.items())}
assert len(periods) == 1
print(periods, counts, len(pairs), flush=True)
with open("pairs.jsonl", "w") as f:
    for p in pairs:
        print(json.dumps(p, sort_keys=True), file=f)
for key, rows in sorted(groups.items()):
    print(
        key,
        len(rows),
        round(fmean(x for x, y in rows), 2),
        round(100 * fmean(y for x, y in rows), 2),
    )
for h in ("1", "4", "24"):
    blocks = defaultdict(list)
    assets = defaultdict(list)
    values = []
    for p in pairs:
        if h in p:
            a, b = p[h]
            blocks[p["block"]].append(a - b)
            assets[p["symbol"]].append(a - b)
            values.append((a, b))
    stats = [(sum(v), len(v)) for v in blocks.values()]
    rng = random.Random(404)
    samples = []
    for _ in range(2000):
        draw = rng.choices(stats, k=len(stats))
        samples.append(sum(x for x, y in draw) / sum(y for x, y in draw))
    samples.sort()
    a, b = map(fmean, zip(*values))
    print(
        h,
        len(values),
        len(stats),
        len(assets),
        [
            round(x, 3)
            for x in (
                a,
                b,
                a - b,
                samples[49],
                samples[1949],
                fmean(map(fmean, assets.values())),
            )
        ],
        sum(sum(v) > 0 for v in assets.values()),
    )
