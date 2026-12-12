import os
import gzip
import json
import random
from pathlib import Path
from collections import defaultdict
from statistics import fmean
from q02 import ROOT, MANIFEST, HOUR, verified, digest

cut = 1791860400000
archive = Path(os.environ["Q_LAB_OUTPUT"]) / "q03-v1/registre.jsonl.gz"
assert (
    digest(archive.read_bytes())
    == "035ba9ebbd4c8db2ff4e9693966ea66a3fc64da93d311d46a40efa9b5e826a0a"
)
manifest = verified(ROOT / "history.json", MANIFEST)
groups = defaultdict(list)
primary = []
symbol = None
with gzip.open(archive) as f, open("observations.jsonl", "w") as out:
    for row in map(json.loads, f):
        z = row["zone"]
        if z["stablecoin"]:
            continue
        if symbol != z["symbol"]:
            symbol = z["symbol"]
            m = manifest["files"][symbol]
            bars = verified(ROOT / m["file"], m["sha256"])["timeframes"]["1h"]
            base = bars[0]["ts_ms"]
            assert bars[-1440]["ts_ms"] == cut
            c = [b["close"] for b in bars]
            v = [b["volume"] for b in bars]
        sign = 1 if z["side"] == "support" else -1
        lo, hi = z["bounds"]
        previous = None
        for e in row["events"]:
            if "touch" in e["flags"]:
                t = e["bar_open_ms"]
                i = (t - base) // HOUR
                first = e["touch_n"] == 1
                assert bars[i - 1]["ts_ms"] + HOUR == t and e["known_ms"] == t + HOUR
                amplitude = fmean(b["high"] - b["low"] for b in bars[i - 24 : i])
                y = int(c[i] < lo if sign == 1 else c[i] > hi)
                assert y == int("break_close" in e["flags"])
                if t >= cut:
                    groups["contacts"].append((first, y))
                    if previous and i >= previous[0] + 5:
                        j, a = previous
                        extreme = max(
                            sign * (b["high" if sign == 1 else "low"] - c[j])
                            for b in bars[j + 1 : j + 5]
                        )
                        groups["rebond"].append((extreme >= a, y))
                previous = (i, amplitude)
                if first and t - z["recognized_ms"] < 72 * HOUR and i >= 27:
                    ratio = fmean(v[i - 3 : i]) / fmean(v[i - 27 : i - 3])
                    high = ratio >= 1.5
                    acc = sign * (c[i - 2] - c[i - 1] - (c[i - 4] - c[i - 2]) / 2) > 0
                    near = abs(c[i - 1] - (hi if sign == 1 else lo)) <= amplitude / 2
                    rising = v[i - 1] > v[i - 3]
                    phase = "reserve" if t >= cut else "initial"
                    groups[phase].append((high, y))
                    print(
                        json.dumps([symbol, z["id"], t, ratio, rising, acc, near, y]),
                        file=out,
                    )
                    if t >= cut:
                        primary.append((symbol, t, z["id"], high, y))
                        for name, x in [
                            ("hausse", rising),
                            ("acceleration", acc),
                            ("proche", near),
                        ]:
                            groups[name].append((x, y))
            if "break_close" in e["flags"]:
                break


def diff(rows):
    return fmean(y for x, y in rows if x) - fmean(y for x, y in rows if not x)


blocks = [[0, 0, 0, 0] for _ in range(10)]
assets = defaultdict(list)
seen = set()
for sym, t, uid, x, y in sorted(primary):
    if (sym, t) not in seen:
        groups["unique"].append((x, y))
        seen.add((sym, t))
    assets[sym].append((x, y))
    b = blocks[(t - cut) // (144 * HOUR)]
    b[2 * x] += 1
    b[2 * x + 1] += y
for name, rows in groups.items():
    print(
        name,
        [
            (
                sum(y for x, y in rows if x == k),
                sum(x == k for x, y in rows),
                round(100 * fmean(y for x, y in rows if x == k), 3),
            )
            for k in (True, False)
        ],
        round(100 * diff(rows), 3),
    )
effects = [diff(rows) for rows in assets.values() if len(set(x for x, y in rows)) == 2]
print("assets", len(effects), sum(e > 0 for e in effects), 100 * fmean(effects))
rng = random.Random(505)
draws = []
for _ in range(5000):
    n0, s0, n1, s1 = map(sum, zip(*rng.choices(blocks, k=10)))
    draws.append(100 * (s1 / n1 - s0 / n0))
draws.sort()
print("interval", draws[124], draws[4874], "blocks", blocks)
