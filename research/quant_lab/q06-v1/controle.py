import os
from q02 import ROOT, MANIFEST, verified, HOUR
from pathlib import Path
import json
from collections import Counter

zones = {
    z["id"]: z
    for z in map(json.loads, open(Path(os.environ["Q_LAB_OUTPUT"]) / "q02-v1/a.jsonl"))
}
manifest = verified(ROOT / "history.json", MANIFEST)
found = {r["id"]: r for r in map(json.loads, open("mesures.jsonl"))}
counts = Counter()
symbol = None
n = 0
for sym, uid, t, *_, label in map(
    json.loads, open(Path(os.environ["Q_LAB_OUTPUT"]) / "q05-v1/observations.jsonl")
):
    if sym != symbol:
        symbol = sym
        m = manifest["files"][sym]
        data = {
            b["ts_ms"]: b
            for b in verified(ROOT / m["file"], m["sha256"])["timeframes"]["1h"]
        }
    z = zones[uid]
    past = [data[t - j * HOUR] for j in range(1, 8)]
    recent, middle, old = [past[j]["close"] for j in (0, 3, 6)]
    direction = 1 if z["side"] == "resistance" else -1
    if (recent - middle) * direction <= 0:
        assert uid not in found
        continue
    n += 1
    r = found[uid]
    slow = abs(recent - middle) * old < abs(middle - old) * middle
    up = sum(b["volume"] for b in past[:3]) > sum(b["volume"] for b in past[3:6])
    assert (up, slow) == (r["up"], r["slow"])
    broken = direction * (data[t]["close"] - z["bounds"][int(direction == 1)]) > 0
    assert broken == r["y"] == label
    if up:
        counts[(t - z["recognized_ms"] >= 6 * HOUR, slow, broken)] += 1
assert n == len(found)
print(n, counts)
