"""Read-only F01 measurements. One atomic, expiring snapshot for CAT."""

import hashlib
import time
from collections import defaultdict
from pathlib import Path

from .observe import ASSETS, compare
from .panel import fingerprint
from .sources import HOUR, check, decode, encode, integer, number

ROOT = Path("/var/lib/cat-micro-01b-24h")
TAPE = Path("/run/cat-market-tape")
FIRST = 1798329600000
REV = "16dc835f31435fa68cd65a4b0a34d71b8e58d8e3"


def now():
    return time.time_ns() // 1000000


def live(d, a, t):
    check(
        d["symbol"] == a + "_USDT" and d["schema"] == "market-tape-live/1", "identity"
    )
    w = d["written_ms"]
    check(integer(w) and 0 < w <= t, "clock")
    events = []
    for ts, venue, p, q, side in d["recent"]:
        check(
            integer(ts)
            and 0 < ts <= w
            and isinstance(venue, str)
            and number(p)
            and p > 0
            and number(q)
            and integer(side)
            and side <= 1,
            "row",
        )
        if venue == "OKX":
            events.append((ts, p, q, side))
    last = max((x[0] for x in events), default=None)
    return dict(
        w=w,
        e=last,
        n=len(events),
        repeats=len(events) - len(set(events)),
        state="unknown" if not last else "old" if t - last > 60000 else "recent",
    )


def sample(a):
    try:
        d = decode((TAPE / (a + "_USDT.json")).read_bytes())
        return live(d, a, now())
    except Exception as exc:
        return dict(state="unknown", error=type(exc).__name__)


def verify(doc, t, clock):
    check(doc["schema"] == "micro-01b/1" and doc["t_ms"] == t, "identity")
    groups = defaultdict(lambda: defaultdict(list))
    for key, v in doc["versions"].items():
        check(
            fingerprint(v) == key
            and v["t_ms"] == t
            and v["asset"] in ASSETS
            and v["feed"] in ("okx", "kraken"),
            "version",
        )
        groups[v["asset"]][v["feed"]].append(v)
    calc = doc["arms"]["2"][0]["calculated_ms"]
    check(integer(calc) and t + 240000 <= calc <= clock, "time")
    replay = compare(
        t, groups, calc, doc["first_valid_ms"], doc["faults"], doc["start_ms"]
    )
    check(encode(replay) == encode(doc), "replay")
    result = {}
    for k in ("2", "4"):
        for r in replay["arms"][k]:
            stamps = {
                f: s["observed_ms"] if s else None for f, s in r["inputs"].items()
            }
            check(
                all(x is None or t <= x <= r["cutoff_ms"] for x in stamps.values()),
                "cutoff",
            )
            result.setdefault(r["asset"], {})[k] = dict(
                ok=r["eligible"], issues=r["issues"], seen=stamps
            )
    return result


cache = {}


def hour(t, clock):
    obj = dict(t=t)
    if clock < t + 240000:
        return dict(obj, status="pending")
    try:
        path = ROOT / f"{t}.json"
        stat = path.stat()
        key = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        if cache.get(t, (None,))[0] != key or clock < cache[t][3]:
            check(stat.st_size <= 64000000, "size")
            raw = path.read_bytes()
            rows = verify(decode(raw), t, clock)
            cache[t] = (key, rows, hashlib.sha256(raw).hexdigest(), clock)
        return dict(obj, status="verified", rows=cache[t][1], digest=cache[t][2])
    except FileNotFoundError:
        return dict(obj, status="missing" if clock > t + 310000 else "pending")
    except Exception:
        return dict(obj, status="invalid")


def history(clock):
    try:
        p = decode((ROOT / "plan.json").read_bytes())
        check(
            p["commit"] == REV
            and p["first"] * 1000 == FIRST
            and p["last"] * 1000 == FIRST + 23 * HOUR,
            "plan",
        )
    except Exception:
        return None
    return [hour(FIRST + i * HOUR, clock) for i in range(24)]


def snapshot():
    hist = history(now())
    data = {a: sample(a) for a in ASSETS}
    return dict(
        schema="cat.quality/1",
        asof=now(),
        threshold_ms=60000,
        trade_authorized=False,
        live=data,
        hours=hist,
        revision=REV,
    )


def publish(folder):
    tmp = folder / ".snapshot.tmp"
    tmp.write_text(encode(snapshot()), encoding="utf-8")
    tmp.replace(folder / "quality.json")


if __name__ == "__main__":
    while True:
        publish(Path("/run/cat-f01"))
        time.sleep(10)
