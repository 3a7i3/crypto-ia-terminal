"""EX-MKT-01 I1 bench (outside CI): the real producer code on fake exchanges, the observatory beside it.

    python research/ex_mkt_01_i1/run_examples.py example --format HISTORICAL --out DIR [--seconds 200]
    python research/ex_mkt_01_i1/run_examples.py example --format B03 --out DIR [--seconds 200]
    python research/ex_mkt_01_i1/run_examples.py synthetic-day --out DIR

``example`` runs the collector of d5049bd (extracted with ``git show`` and checked against the SHA-256 seen on
the host) or the collector of the checked-out main, fed by tests/perp_depth_v04/fakes.py (no socket), stops it
half way and starts it again, while the observatory runs in a separate process without network
(``unshare -rn``). The data are SYNTHETIC: real producer code, fake exchanges. Never present them as real.
``synthetic-day`` feeds 86 400 reads of a seeded synthetic publication to the pure observatory: full-day
storage, CPU per read and a readable daily report example.
"""
import argparse
import asyncio
import hashlib
import importlib.util
import json
import random
import resource
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

HISTORICAL_SHA = "eddd219bfbe09bba85ccac316e5737b22bda75092f057f2477ae3bb68da638cd"


def scripts():
    from tests.perp_depth_v04.fakes import Script
    import ccxt
    return {
        "okx": Script(period=0.1, lag_ms=20),
        "bitget": Script(period=0.2, lag_ms=60),
        "gate": Script(period=0.1, lag_ms=700),
        "kucoinfutures": Script(period=0.3, lag_ms=40, break_after=150, break_count=2),
        "htx": Script(period=0.5, lag_ms=2600),
        "bitfinex": Script(period=0.2, timestamp=False),
        "mexc": Script(period=2.6, lag_ms=100),
        "binanceusdm": Script(load_failures=10**6, load_exc=ccxt.ExchangeNotAvailable),
    }


def historical_module(work):
    raw = subprocess.run(["git", "-C", str(ROOT), "show", "d5049bd:observability/perp_depth.py"],
                         check=True, capture_output=True).stdout
    sha = hashlib.sha256(raw).hexdigest()
    if sha != HISTORICAL_SHA:
        raise SystemExit(f"collecteur historique inattendu : {sha}")
    path = work / "perp_depth_d5049bd.py"
    path.write_bytes(raw)
    spec = importlib.util.spec_from_file_location("perp_depth_d5049bd", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, sha


async def produce(fmt, books, seconds, work):
    from tests.perp_depth_v04.fakes import Feeds
    feeds = Feeds(scripts())
    if fmt == "HISTORICAL":
        mod, sha = historical_module(work)
        import ccxt
        sys.modules["ccxt.pro"] = feeds          # the historical code imports ccxt.pro inside collect()
        ccxt.pro = feeds
        await mod.collect(books, seconds)
        return sha
    from observability import perp_depth
    await perp_depth.collect(books, seconds, feeds=feeds)
    return hashlib.sha256((ROOT / "observability/perp_depth.py").read_bytes()).hexdigest()


def example(fmt, out, seconds):
    out.mkdir(parents=True, exist_ok=False)
    work = out / "work"
    work.mkdir()
    books = work / "books.json"
    base = out / "observatory"
    half = seconds // 2
    obs = subprocess.Popen(["unshare", "-rn", sys.executable, "-B", "-m", "observability.meo_observatory", "run",
                            "--input", str(books), "--input-format", fmt, "--base", str(base),
                            "--nature", "SYNTHETIC", "--seconds", str(seconds + 15)], cwd=ROOT)
    t0 = time.time()
    sha = asyncio.run(produce(fmt, books, half, work))
    time.sleep(5)                                           # the producer is stopped: a real gap
    asyncio.run(produce(fmt, books, seconds - half, work))
    obs.wait()
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    wall = time.time() - t0
    days = sorted(p.name[:8] for p in (base / "minutes").iterdir())
    for day in days:
        subprocess.run([sys.executable, "-B", "-m", "observability.meo_observatory", "report", "--base", str(base),
                        "--day", day], cwd=ROOT, check=True)
    lines = [x for d in (base / "minutes").iterdir() for x in d.read_bytes().split(b"\n") if x]
    meas = {"format": fmt, "producer_sha256": sha, "observatory_exit": obs.returncode,
            "observatory_cpu_s": round(usage.ru_utime + usage.ru_stime, 3), "wall_s": round(wall, 1),
            "observatory_cpu_share_of_one_vcpu": round((usage.ru_utime + usage.ru_stime) / wall, 5),
            "observatory_max_rss_kib": usage.ru_maxrss, "minute_lines": len(lines),
            "bytes_per_minute_line": round(sum(len(x) + 1 for x in lines) / max(1, len(lines))),
            "network": "unshare -rn (no network namespace)"}
    (out / "measures.json").write_text(json.dumps(meas, indent=1) + "\n")
    print(json.dumps(meas, indent=1))


def synthetic_day(out):
    from observability.meo_observatory import report as rep
    from observability.meo_observatory import source as src
    from observability.meo_observatory.archive import gzip_bytes
    from observability.meo_observatory.policy import canonical
    from observability.meo_observatory.timing import Observatory
    from observability.perp_depth import ASSETS, VENUES
    from tests.meo_observatory.helpers import b03_row

    out.mkdir(parents=True, exist_ok=False)
    rng = random.Random(20261220)
    day0 = 1_797_638_400_000                          # 2026-12-19 00:00 UTC
    lag = {"okx": (20, 15), "bitget": (60, 40), "gate": (700, 150), "kucoinfutures": (40, 30),
           "htx": (2600, 400), "bitfinex": (None, 0), "mexc": (100, 80), "binanceusdm": (30, 10)}
    obs = Observatory(src.B03, "SYNTHETIC")
    seq = {(a, v): 1 for a in ASSETS for v in VENUES}
    records = []
    t_cpu = time.process_time()
    for s in range(86_400):
        now = day0 + s * 1000
        if 36_000 <= s < 37_800:                    # 30 min observatory outage: no read at all
            continue
        assets = {}
        for a in ASSETS:
            assets[a] = {}
            for v in VENUES:
                if v == "binanceusdm" and 7_200 <= s < 9_000:
                    assets[a][v] = b03_row(a, v, now, status="NetworkError")
                    continue
                seq[(a, v)] += rng.randint(1, 12) if v != "mexc" else rng.choice((0, 0, 1))
                rcv = now - rng.randint(5, 400) - (2_500 if v == "mexc" and rng.random() < .2 else 0)
                m, sd = lag[v]
                stamp = None if m is None else rcv - max(-50, int(rng.gauss(m, sd)))
                assets[a][v] = b03_row(a, v, rcv, stamp, seq=seq[(a, v)])
        stats = {v: {"connects": 1, "arrivals": s * 10, "accepted": s * 10, "rejected": 0, "errors": 0}
                 for v in VENUES}
        raw = json.dumps({"published_ms": now - 300, "assets": assets, "stats": stats}).encode()
        records += obs.ingest(src.classify(raw, src.B03), now + 200, s * 1000)
    records += obs.ingest(src.Reading("MISSING"), day0 + 86_400_000, 86_400_000)
    cpu = time.process_time() - t_cpu
    raw = b"".join(canonical(r).encode() + b"\n" for r in records)
    packed = gzip_bytes(raw)
    (out / "20261219.jsonl.gz").write_bytes(packed)
    report = rep.build("20261219", records)
    (out / "20261219.json").write_text(canonical(report))
    (out / "20261219.md").write_text(rep.markdown(report))
    meas = {"reads": 86_400 - 1_800, "minutes": len(records), "cpu_s_including_json_generation": round(cpu, 2),
            "raw_bytes_per_day": len(raw), "gzip_bytes_per_day": len(packed),
            "gzip_bytes_7_days": 7 * len(packed)}
    (out / "measures.json").write_text(json.dumps(meas, indent=1) + "\n")
    print(json.dumps(meas, indent=1))


def bench_reads(out, n=3600):
    """CPU of one read (file read + strict parse + aggregation) on a 40-pair publication, both formats."""
    from observability.meo_observatory import source as src
    from observability.meo_observatory.timing import Observatory
    from tests.meo_observatory.helpers import b03_doc, hist_doc
    out.mkdir(parents=True, exist_ok=True)
    res = {}
    for fmt, make in (("HISTORICAL", hist_doc), ("B03", b03_doc)):
        path = out / f"bench-{fmt}.json"
        obs = Observatory(fmt, "SYNTHETIC")
        t = time.process_time()
        for i in range(n):
            now = 1_766_000_000_000 + i * 1000
            path.write_bytes(make(now, **({"seq": i + 1} if fmt == "B03" else {})))
            if fmt == "B03":
                import fcntl
                with open(path, "rb") as held:
                    fcntl.flock(held, fcntl.LOCK_EX)
                    reading = src.read(path, fmt)
            else:
                reading = src.read(path, fmt)
            obs.ingest(reading, now + 200, i * 1000)
        res[fmt] = {"reads": n, "cpu_ms_per_read_incl_fixture_write": round((time.process_time() - t) / n * 1000, 3),
                    "file_bytes": path.stat().st_size}
    res["max_rss_kib_process"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    (out / "bench_reads.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("example")
    e.add_argument("--format", choices=("HISTORICAL", "B03"), required=True)
    e.add_argument("--out", type=Path, required=True)
    e.add_argument("--seconds", type=int, default=200)
    d = sub.add_parser("synthetic-day")
    d.add_argument("--out", type=Path, required=True)
    b = sub.add_parser("bench-reads")
    b.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    if a.cmd == "example":
        example(a.format, a.out, a.seconds)
    elif a.cmd == "synthetic-day":
        synthetic_day(a.out)
    else:
        bench_reads(a.out)
