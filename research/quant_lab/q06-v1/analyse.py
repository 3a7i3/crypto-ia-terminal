import os
import json
import random
import statistics
from collections import defaultdict
from pathlib import Path
from q02 import ROOT, MANIFEST, HOUR, verified, digest

mean = statistics.fmean
home = Path(os.environ["Q_LAB_OUTPUT"])
manifest = verified(ROOT / "history.json", MANIFEST)
zones = {z["id"]: z for z in map(json.loads, open(home / "q02-v1/a.jsonl"))}
raw = (home / "q05-v1/observations.jsonl").read_bytes()
assert digest(raw) == "f7f6ef3990af986e1bcc7201d606247cd039fee05cf6ebd05c8778dbd6d2136b"
cut = 1791860400000


def features(past, direction, width):
    assert len(past) == 24

    def segment(end, length):
        start = end - length
        volume = sum(x["volume"] for x in past[start:end])
        move = (
            10000 * direction * (past[end - 1]["close"] / past[start - 1]["close"] - 1)
        )
        return volume, move

    v1, r1 = segment(21, 3)
    v2, r2 = segment(24, 3)
    sv, sr = zip(*(segment(i, 2) for i in (20, 22, 24)))
    persistent = sv[0] < sv[1] < sv[2] and abs(sr[0]) > abs(sr[1]) > abs(sr[2])
    amp = mean(b["high"] - b["low"] for b in past)
    vol = mean((b["high"] - b["low"]) / b["close"] for b in past)
    return dict(
        v1=v1,
        v2=v2,
        r1=r1,
        r2=r2,
        up=v2 > v1,
        slow=abs(r2) < abs(r1),
        efficiency=abs(r2 / r1) * v1 / v2 if r1 else None,
        persistent=persistent,
        volatility=vol,
        width=width / amp,
    )


rows = []
symbol = None
for sym, uid, t, *_, y in map(json.loads, raw.splitlines()):
    if sym != symbol:
        symbol = sym
        m = manifest["files"][sym]
        bars = verified(ROOT / m["file"], m["sha256"])["timeframes"]["1h"]
        base = bars[0]["ts_ms"]
    i = (t - base) // HOUR
    z = zones[uid]
    lo, hi = z["bounds"]
    sign = -1 if z["side"] == "support" else 1
    assert z["recognized_ms"] <= t and bars[i - 1]["ts_ms"] + HOUR == t
    f = features(bars[i - 24 : i], sign, hi - lo)
    if f["r2"] <= 0:
        continue
    assert y == int(bars[i]["close"] < lo if sign < 0 else bars[i]["close"] > hi)
    after = None
    if i + 4 < len(bars) and (t >= cut or t + 4 * HOUR < cut):
        after = 10000 * sign * (bars[i + 4]["close"] / bars[i]["close"] - 1)
    rows.append(
        dict(**f, sym=sym, id=uid, t=t, block=i // 144, sign=sign, y=y, after=after)
    )
with open("mesures.jsonl", "w") as out:
    for r in rows:
        print(json.dumps(r, sort_keys=True), file=out)


def summary(rs):
    return len(rs), sum(r["y"] for r in rs), round(100 * mean(r["y"] for r in rs), 3)


def contrast(name, rs, flag="slow"):
    a, b = ([r for r in rs if r[flag] == x] for x in (True, False))
    delta = 100 * (mean(r["y"] for r in a) - mean(r["y"] for r in b))
    print(name, summary(a), summary(b), round(delta, 3))
    return delta


print("total", len(rows))
main = [r for r in rows if r["up"]]
contrast("principal", main)
contrast("volume_non_croissant", [r for r in rows if not r["up"]])
contrast("initial", [r for r in main if r["t"] < cut])
contrast("recent", [r for r in main if r["t"] >= cut])
contrast("deux_approches", [r for r in main if r["r1"] > 0])
contrast("persistant", rows, "persistent")
unique = {
    (r["sym"], r["t"]): r for r in sorted(main, key=lambda r: r["id"], reverse=True)
}
contrast("unique", list(unique.values()))
strata = defaultdict(lambda: [[], []])
blocks = defaultdict(lambda: [0, 0, 0, 0])
for r in main:
    key = (
        r["sym"],
        r["sign"],
        r["volatility"] < 0.01,
        r["width"] < 0.25,
        r["v2"] / r["v1"] < 1.5,
    )
    strata[key][r["slow"]].append(r["y"])
    b = blocks[r["block"]]
    k = 2 * r["slow"]
    b[k] += 1
    b[k + 1] += r["y"]
pairs = [
    (min(len(a), len(b)), mean(a) - mean(b)) for b, a in strata.values() if a and b
]
print(
    "standardise",
    len(pairs),
    sum(n for n, d in pairs),
    100 * sum(n * d for n, d in pairs) / sum(n for n, d in pairs),
)
rng = random.Random(606)
draws = []
for _ in range(5000):
    nb, sb, na, sa = map(sum, zip(*rng.choices(list(blocks.values()), k=len(blocks))))
    draws.append(100 * (sa / na - sb / nb))
draws.sort()
print("blocs", len(blocks), draws[124], draws[4874])
for x in (True, False):
    vals = [r["after"] for r in main if r["slow"] == x and r["after"] is not None]
    print("4h", x, len(vals), mean(vals), statistics.median(vals))
