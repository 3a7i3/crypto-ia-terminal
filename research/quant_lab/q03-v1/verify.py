import json
import gzip
from collections import Counter
from q03 import HOUR, ROOT, MANIFEST, verified, trace, features


def synthetic(side):
    bars = []
    for i, (low, h, c) in enumerate(
        [(11, 13, 12)] * 25
        + [
            (9, 12, 11),
            (9, 12, 10),
            (11, 12, 11),
            (7, 8, 8),
            (7, 11, 8),
            (7, 8, 8),
            (8, 12, 11),
        ]
    ):
        if side == "resistance":
            low, h, c = 20 - h, 20 - low, 20 - c
        bars.append(dict(ts_ms=i * HOUR, low=low, high=h, close=c, volume=1))
    z = dict(
        bounds=[9, 10] if side == "support" else [10, 11],
        side=side,
        recognized_ms=25 * HOUR,
    )
    row = trace(z, bars, features(bars))
    assert row["touches"] == 3 and row["first_touch_bar_offset_h"] == 0
    events = row["events"]
    assert "rejection_close" in events[0]["flags"]
    assert any(
        "break_close" in e["flags"] and "gap_no_overlap" in e["flags"] for e in events
    )
    assert "retest" in events[-1]["flags"] and "reclaim_close" in events[-1]["flags"]
    assert events[-1]["both_sides"] and events[-1]["outcomes"]["1"] is None
    assert trace(z, bars[:25], {})["observed_hours"] == 0
    assert not trace(z, bars[:25], {})["events"]


for side in ("support", "resistance"):
    synthetic(side)
print("synthetic OK", flush=True)
manifest = verified(ROOT / "history.json", MANIFEST)
stats = Counter()
symbol = None
ids = set()
with gzip.open("registre.jsonl.gz") as f:
    for line in f:
        r = json.loads(line)
        z = r["zone"]
        assert z["id"] not in ids
        ids.add(z["id"])
        if z["symbol"] != symbol:
            symbol = z["symbol"]
            entry = manifest["files"][symbol]
            bars = verified(ROOT / entry["file"], entry["sha256"])["timeframes"]["1h"]
        lo, hi = z["bounds"]
        start = (z["recognized_ms"] - bars[0]["ts_ms"]) // HOUR
        times = [e["known_ms"] for e in r["events"]]
        assert times == sorted(set(times)) and all(
            z["recognized_ms"] < t <= r["end_ms"] for t in times
        )
        hits = [e for e in r["events"] if "touch" in e["flags"]]
        expected = []
        prev = False
        for b in bars[start:]:
            hit = b["high"] >= lo and b["low"] <= hi
            if hit and not prev:
                expected.append(b["ts_ms"])
            prev = hit
        assert len(hits) == r["touches"] and expected == [
            e["bar_open_ms"] for e in hits
        ]
        stats[
            "touched" if hits else "unseen" if r["observed_hours"] else "no_followup"
        ] += 1
        stats["zones_retest"] += any("retest" in e["flags"] for e in hits)
        stats["zones_break"] += any("break_close" in e["flags"] for e in r["events"])
        stats["first_24h"] += bool(hits and hits[0]["outcomes"]["24"])
        for e in hits:
            stats["touches"] += 1
            stats["both"] += e["both_sides"]
            for h in (1, 4, 24):
                outcome = e["outcomes"][str(h)]
                t = e["known_ms"] + h * HOUR
                assert (outcome is None) == (t > r["end_ms"])
                if outcome:
                    stats[str(h)] += 1
                    i = (t - bars[0]["ts_ms"]) // HOUR - 1
                    assert outcome["known_ms"] == t
                    assert outcome["return_bp"] == round(
                        10000 * (bars[i]["close"] / e["close"] - 1), 6
                    )
assert len(ids) == 11485
print(stats)
