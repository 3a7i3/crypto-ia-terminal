from q02 import ROOT, HOUR, MANIFEST, verified, detect
import json
from collections import Counter

data = verified(ROOT / "history.json", MANIFEST)
observed = {r[1]: r for r in map(json.loads, open("observations.jsonl"))}
n = 0
stats = Counter()
for sym, m in data["files"].items():
    if sym in ("USAT/USDT", "USDC/USDT"):
        continue
    bars = verified(ROOT / m["file"], m["sha256"])["timeframes"]["1h"]
    for z in detect(sym, bars, data["fetched_at_s"] * 1000):
        start = (z["recognized_ms"] - bars[0]["ts_ms"]) // HOUR
        lo, hi = z["bounds"]
        support = z["side"] == "support"
        for i in range(start, min(start + 72, len(bars))):
            b = bars[i]
            broken = int(b["close"] < lo if support else b["close"] > hi)
            if b["low"] <= hi and b["high"] >= lo:
                if i >= 27:
                    r = observed[z["id"]]
                    ratio = (
                        8
                        * sum(a["volume"] for a in bars[i - 3 : i])
                        / sum(a["volume"] for a in bars[i - 27 : i - 3])
                    )
                    assert (
                        r[0] == sym
                        and r[2] == b["ts_ms"]
                        and abs(ratio - r[3]) < 1e-9
                        and r[-1] == broken
                    )
                    n += 1
                    if i >= len(bars) - 1440:
                        stats[ratio >= 1.5, broken] += 1
                break
            if broken:
                break
assert n == len(observed)
print(n, stats)
