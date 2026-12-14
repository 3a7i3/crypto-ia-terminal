"""F08 — full simulated bench of the integrated collector (offline fakes), optionally under a CPU quota
equivalent to the production unit (CPUQuota=75 %), with cost and freshness reported separately.

    python research/v04_final/bench_full.py --seconds 60 [--quota 0.75] [--kit DIR] --out DIR

Rates per venue reproduce the arrival counts of R5.1C (30 924 watch returns in ~70 s); books carry
400 levels per side (OKX capture). Binance fails its three loads; MEXC sources lag 1 400 ms.
What this bench does NOT reproduce (stays open): WebSocket framing, TLS, JSON decoding, zlib, ccxt
delta application and resynchronisation, real network jitter, the production host's other services.
"""
import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from observability.operator_api.depth_health import Unavailable, assess  # noqa: E402

# R5.1C arrivals over ~70 s → per-symbol period in seconds (5 symbols per venue).
R51C_ARRIVALS = {"kucoinfutures": 16884, "htx": 4710, "bitget": 3008, "okx": 2552, "gate": 2265,
                 "bitfinex": 1076, "mexc": 429}
WINDOW_S = 70.0
CGROUP = Path("/sys/fs/cgroup/cpu/v04bench")


def venues_config(levels):
    cfg = {v: {"period": round(5 * WINDOW_S / n, 4), "levels": levels, "pool": 8} for v, n in R51C_ARRIVALS.items()}
    cfg["mexc"]["lag_ms"] = 1400
    cfg["bitfinex"]["timestamp"] = False
    cfg["binanceusdm"] = {"load_failures": 10**6}
    return cfg


def pct(values, q):
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(len(s) * q) - 1)]


def proc_cpu_s(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def proc_hwm_kib(pid):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    return None


def setup_quota(quota):
    if quota is None:
        return None
    try:
        CGROUP.mkdir(exist_ok=True)
        (CGROUP / "cpu.cfs_period_us").write_text("100000")
        (CGROUP / "cpu.cfs_quota_us").write_text(str(int(quota * 100000)))
        return CGROUP
    except OSError as exc:
        print(f"quota non reproduite : {exc}", file=sys.stderr)
        return None


def throttle_stats():
    try:
        return dict(line.split() for line in (CGROUP / "cpu.stat").read_text().splitlines())
    except OSError:
        return None


def spawn(path, cfg, cgroup):
    env = {**os.environ, "PYTHONPATH": str(REPO), "PYTHONDONTWRITEBYTECODE": "1"}
    argv = [sys.executable, "-m", "tests.perp_depth_v04.fake_collector", str(path), json.dumps(cfg)]
    if cgroup:
        argv = ["sh", "-c", f'echo $$ > {cgroup}/cgroup.procs && exec "$@"', "sh", *argv]
    return subprocess.Popen(argv, cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def bench(seconds, quota, levels, workdir):
    path = workdir / "books.json"
    cgroup = setup_quota(quota)
    before = throttle_stats() if cgroup else None
    cfg = {"period": 1.0, "venues": venues_config(levels), "CONNECT_DELAYS": [1, 3]}
    proc = spawn(path, cfg, cgroup)
    launched = time.monotonic()
    first_valid = None
    pubs, inode = [], None
    samples = []
    cpu0 = wall0 = None
    next_read = time.monotonic()
    end = launched + seconds
    while time.monotonic() < end:
        now = time.monotonic()
        try:
            st = path.stat()
            if st.st_ino != inode:
                inode = st.st_ino
                pubs.append(now)
        except FileNotFoundError:
            pass
        if now >= next_read:
            next_read += 1.0
            try:
                doc = assess(path)
                samples.append(doc)
                if first_valid is None:
                    first_valid = now - launched
                    cpu0, wall0 = proc_cpu_s(proc.pid), now      # cost measured after start-up
            except Unavailable as exc:
                samples.append(exc.cause)
        time.sleep(0.01)
    cpu1, wall1 = proc_cpu_s(proc.pid), time.monotonic()
    hwm = proc_hwm_kib(proc.pid)
    stats = json.loads(path.read_text())["stats"]
    t0 = time.monotonic()
    proc.send_signal(signal.SIGTERM)
    out, err = proc.communicate(timeout=60)
    exit_s = time.monotonic() - t0
    after = throttle_stats() if cgroup else None
    docs = [s for s in samples if isinstance(s, dict)]
    states, ages, by_venue = {}, [], {}
    for d in docs:
        for venue_rows in d["assets"].values():
            for venue, row in venue_rows.items():
                states[row["status"]] = states.get(row["status"], 0) + 1
                v = by_venue.setdefault(venue, {"ok": 0, "of": 0})
                v["of"] += 1
                if row["status"] == "ok":
                    v["ok"] += 1
                    ages.append(row["age_ms"])
    gaps = [round((b - a) * 1000, 1) for a, b in zip(pubs, pubs[1:])]
    arrivals = sum(v["arrivals"] for v in stats.values())
    return {
        "config": {"seconds": seconds, "quota_cores": quota if cgroup else None,
                   "quota_reproduced": bool(cgroup), "levels_per_side": levels,
                   "python": sys.version.split()[0], "cpus_visible": os.cpu_count()},
        "startup": {"first_valid_publication_s": round(first_valid, 3) if first_valid else None},
        "cost": {"cpu_s": round(cpu1 - cpu0, 3), "wall_s": round(wall1 - wall0, 3),
                 "cores": round((cpu1 - cpu0) / (wall1 - wall0), 3), "rss_peak_kib": hwm,
                 "throttled": ({k: int(after[k]) - int(before.get(k, 0)) for k in ("nr_periods", "nr_throttled", "throttled_time")}
                               if after and before is not None else None)},
        "flow": {"arrivals": arrivals, "accepted": sum(v["accepted"] for v in stats.values()),
                 "rejected": sum(v["rejected"] for v in stats.values()),
                 "errors": sum(v["errors"] for v in stats.values()), "by_venue": stats,
                 "note": "arrivals counted since process start; publication keeps only the last state"},
        "publication": {"count": len(pubs), "interval_ms_p50_p95_p99": [pct(gaps, .5), pct(gaps, .95), pct(gaps, .99)],
                        "max_ms": max(gaps) if gaps else None},
        "freshness": {"reads": len(samples), "unavailable": len(samples) - len(docs),
                      "pair_observations": sum(states.values()), "states": dict(sorted(states.items())),
                      "ok_age_ms_p50_p95_p99": [pct(ages, .5), pct(ages, .95), pct(ages, .99)],
                      "ok_by_venue": by_venue},
        "shutdown": {"sigterm_exit_s": round(exit_s, 3), "returncode": proc.returncode,
                     "counters": json.loads(out.strip().splitlines()[-1]) if out.strip() else None,
                     "stderr_tail": err.strip().splitlines()[-2:]},
    }


def race(kit, seconds, workdir):
    """Reads during replacement at 200 Hz: integrated reader vs the kit's R4 reader (no retry)."""
    path = workdir / "race.json"
    proc = spawn(path, {"period": 0.005}, None)
    r4 = None
    if kit:
        import importlib.util
        spec = importlib.util.spec_from_file_location("r4_health", kit / "candidat" / "depth_health.py")
        r4 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r4)
    end = time.monotonic() + 2
    while time.monotonic() < end:
        try:
            assess(path)
            break
        except Unavailable:
            time.sleep(0.02)
    counts = {"reads": 0, "v04_unlocked": 0, "r4_no_collector": 0}
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        counts["reads"] += 1
        try:
            assess(path)
        except Unavailable as exc:
            counts["v04_unlocked"] += exc.cause == "UNLOCKED"
        if r4:
            _, link = r4.assess(path)
            counts["r4_no_collector"] += link["detail"] == "Publication sans collecteur actif"
    proc.send_signal(signal.SIGTERM)
    proc.communicate(timeout=30)
    if not r4:
        counts.pop("r4_no_collector")
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--quota", type=float)
    parser.add_argument("--levels", type=int, default=400)
    parser.add_argument("--kit", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    work = args.out / "work"
    work.mkdir(exist_ok=True)
    result = {"bench": bench(args.seconds, args.quota, args.levels, work), "race": race(args.kit, 5, work)}
    name = f"f08_bench_{'quota' + str(args.quota) if args.quota else 'free'}.json"
    (args.out / name).write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps(result, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
