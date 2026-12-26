"""MICRO-01B. One prospective hour per invocation. Never backfill."""

import argparse
import fcntl
import hashlib
import os
import shutil
import tempfile
import time
from collections import defaultdict, Counter
from datetime import datetime, timezone
from pathlib import Path

from .panel import freeze, fingerprint
from .sources import ASSETS, HOUR, MINUTE, check, decode, encode, kraken, okx

LIMIT = 1024**3
DELAYS = (120000, 240000)


def read_version(root, asset, t, feed):
    spot = feed == "kraken"
    if spot:
        code = {"BTC": "XBT", "DOGE": "XDG"}.get(asset, asset)
        prefix = datetime.fromtimestamp(t // 1000, timezone.utc).strftime("%Y%m%dT%H")
        files = list(
            root.glob(f"{prefix}????Z/candles-kraken-{code.lower()}usdt-*.json")
        )
        check(len(files) == 1, "NO_UNIQUE_RUN")
        path = files[0]
    else:
        path = root / f"{asset}_USDT.{t - HOUR}.json"
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    doc = decode(raw)
    if spot:
        check(Path(str(path) + ".sha256").read_text().split()[0] == digest, "CHECKSUM")
        kraken(doc, asset, t)
        doc["timeframes"] = {
            "1h": [r for r in doc["timeframes"]["1h"] if r["ts_ms"] >= t - 25 * HOUR]
        }
    else:
        okx(doc, asset, t)
        venue = doc["venues"]["OKX"]
        venue["minutes"] = {k: v for k, v in venue["minutes"].items() if int(k) >= 45}
        doc["venues"] = {"OKX": venue}
    return dict(
        asset=asset,
        t_ms=t,
        feed=feed,
        source_sha256=digest,
        evidence="observed",
        instrument=asset + ("/USDT:spot" if spot else "-USDT-SWAP"),
        unit=asset if spot else "USDT",
        doc=doc,
    )


def capture(t, tape, universe, now, sleep, reader=read_version):
    start = now()
    check(t % HOUR == 0 and t <= start <= t + 110000, "MISSED_START")
    last = start
    groups = defaultdict(lambda: defaultdict(list))
    faults = Counter()
    first = {}
    polls = Counter()
    failed = Counter()
    while last < t + DELAYS[-1]:
        for a in ASSETS:
            for feed, root in (("okx", tape), ("kraken", universe)):
                try:
                    v = reader(root, a, t, feed)
                except (
                    OSError,
                    ValueError,
                    TypeError,
                    IndexError,
                    KeyError,
                    ArithmeticError,
                ) as exc:
                    v = None
                    faults[f"{a}.{feed}.{type(exc).__name__}"] += 1
                seen = now()
                check(last <= seen <= last + 10000, "CLOCK_REVERSED")
                last = seen
                if seen > t + DELAYS[-1]:
                    break
                key = f"{a}.{feed}"
                for delay in DELAYS:
                    if seen <= t + delay:
                        polls[key, delay] = seen
                        failed[key, delay] = v is None
                if v is None:
                    continue
                first.setdefault(key, seen)
                seq = groups[a][feed]
                if (
                    not seq
                    or seq[-1]["source_sha256"] != v["source_sha256"]
                    or (
                        seq[-1]["observed_ms"] <= t + 120000 < seen
                        and failed[key, 120000]
                    )
                ):
                    seq.append(dict(v, observed_ms=seen))
            if last > t + DELAYS[-1]:
                break
        if last < t + DELAYS[-1]:
            sleep(3)
            tick = now()
            check(last < tick <= last + 10000, "CLOCK_OR_STALL")
            last = tick
    for delay in DELAYS:
        for a in ASSETS:
            for f in ("okx", "kraken"):
                key = f"{a}.{f}"
                check(polls[key, delay] >= t + delay - 10000, "INCOMPLETE_SCAN")
                if failed[key, delay] and any(
                    v["observed_ms"] <= t + delay for v in groups[a][f]
                ):
                    groups[a][f].append(
                        dict(
                            asset=a,
                            feed=f,
                            t_ms=t,
                            evidence="observed",
                            observed_ms=polls[key, delay],
                            source_sha256=None,
                            doc=None,
                        )
                    )
    for values in groups.values():
        for versions in values.values():
            versions.sort(key=lambda v: v["observed_ms"])
    return compare(t, groups, last, first, faults, start)


def compare(t, groups, calculated, first, faults, start):
    arms = {}
    retained = {}
    for delay in DELAYS:
        rows = [freeze(a, t, groups[a], calculated, delay=delay) for a in ASSETS]
        arms[str(delay // MINUTE)] = rows
        for r in rows:
            for feed, stamp in r["inputs"].items():
                if stamp:
                    seq = groups[r["asset"]][feed]
                    retained[stamp["sha256"]] = next(
                        v for v in seq if v["observed_ms"] == stamp["observed_ms"]
                    )
    changes = Counter()
    for x, y in zip(arms["2"], arms["4"]):
        changes[
            {
                (True, True): "both",
                (False, True): "only4",
                (True, False): "only2",
                (False, False): "neither",
            }[x["eligible"], y["eligible"]]
        ] += 1
    return dict(
        schema="micro-01b/1",
        t_ms=t,
        start_ms=start,
        first_valid_ms=first,
        faults=dict(faults),
        arms=arms,
        versions=retained,
        paired=dict(changes),
    )


def archive(folder, doc, limit=LIMIT):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = (encode(doc) + "\n").encode()
    dest = folder / f"{doc['t_ms']}.json"
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        check(not dest.exists(), "ALREADY_FROZEN")
        used = sum(p.stat().st_size for p in folder.iterdir())
        check(
            used + len(data) <= limit
            and shutil.disk_usage(folder).free > 2 * LIMIT + len(data),
            "SATURATED",
        )
        with tempfile.NamedTemporaryFile(dir=folder) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(tmp.name, dest)
        fd = os.open(folder, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def main():
    parser = argparse.ArgumentParser()
    for name in ("tape", "universe", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    for src in (args.tape, args.universe):
        check(
            src.is_dir() and not args.out.resolve().is_relative_to(src.resolve()),
            "PATH",
        )
    wall = time.time_ns()
    mono = time.monotonic_ns()

    def now():
        current = time.time_ns()
        check(
            abs(current - wall - (time.monotonic_ns() - mono)) < 500000000, "CLOCK_STEP"
        )
        return current // 1000000

    t = now() // HOUR * HOUR
    doc = capture(t, args.tape, args.universe, now, time.sleep)
    archive(args.out, doc)
    print(encode(doc["paired"]))


if __name__ == "__main__":
    main()


def coverage(folder, first, last):
    """Count missing runs independently from missing market inputs."""
    check(first % HOUR == last % HOUR == 0 and 0 <= last - first < 1680 * HOUR, "GRID")
    totals = Counter()
    missing = []
    for t in range(first, last + 1, HOUR):
        path = folder / f"{t}.json"
        if not path.exists():
            missing.append(t)
            continue
        doc = decode(path.read_bytes())
        check(doc["schema"] == "micro-01b/1" and doc["t_ms"] == t, "IDENTITY")
        groups = defaultdict(lambda: defaultdict(list))
        for digest, v in doc["versions"].items():
            check(fingerprint(v) == digest and v["t_ms"] == t, "VERSION")
            groups[v["asset"]][v["feed"]].append(v)
        replay = compare(
            t,
            groups,
            doc["arms"]["2"][0]["calculated_ms"],
            doc["first_valid_ms"],
            doc["faults"],
            doc["start_ms"],
        )
        check(replay == doc, "REPLAY")
        totals.update(doc["paired"])
    return dict(
        expected=((last - first) // HOUR + 1) * len(ASSETS),
        missing_hours=missing,
        paired=dict(totals),
    )
