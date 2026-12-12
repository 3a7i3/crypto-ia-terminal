import os
import json
import datetime
import statistics
from q02 import ROOT, verified, MANIFEST, HOUR
from pathlib import Path

zones = {
    z["id"]: z
    for z in map(json.loads, open(Path(os.environ["Q_LAB_OUTPUT"]) / "q02-v1/a.jsonl"))
}
manifest = verified(ROOT / "history.json", MANIFEST)
seen = set()
diff = []
previous = None
for p in map(json.loads, open("pairs.jsonl")):
    z = zones[p["id"]]
    sym = p["symbol"]
    assert sym == z["symbol"] and not z["stablecoin"]
    if previous != sym:
        meta = manifest["files"][sym]
        rows = verified(ROOT / meta["file"], meta["sha256"])["timeframes"]["1h"]
        cutoff = rows[-1440]["ts_ms"]
        bars = {b["ts_ms"]: b for b in rows[:-1440]}
        previous = sym
    a, b = p["real_ms"], p["control_ms"]
    assert abs(a - b) >= 5 * HOUR
    for t, start in [(a, z["recognized_ms"]), (b, p["control_start"])]:
        assert (sym, t) not in seen and start <= t < start + 72 * HOUR
        seen.add((sym, t))
        scale = bars[start - HOUR]["close"] / z["close"]
        lo, hi = [x * scale for x in z["bounds"]]
        assert (
            next(
                k
                for k in range(start, t + HOUR, HOUR)
                if bars[k]["low"] <= hi and bars[k]["high"] >= lo
            )
            == t
        )
    for h in (1, 4, 24):
        if str(h) in p:
            for t, val in zip((a, b), p[str(h)]):
                assert t + h * HOUR < cutoff
                ref = bars[t]["close"]
                sign = 1 if z["side"] == "support" else -1
                assert (
                    abs(val - sign * 10000 * (bars[t + h * HOUR]["close"] - ref) / ref)
                    < 1e-7
                )
    diff.append(p["4"][0] - p["4"][1])
print(
    len(diff),
    statistics.mean(diff),
    statistics.median(diff),
    datetime.datetime.fromtimestamp(cutoff / 1000, datetime.timezone.utc),
)
