"""Resources of MEM-1 on dense SYNTHETIC days (varied ages at 1 Hz, so that a day is about as heavy as a real one)."""
from __future__ import annotations

import json
import random
import resource
import threading
import time
from pathlib import Path

from observability.meo_observatory import archive as arc, source as src
from observability.meo_observatory.timing import Observatory
from observability.perp_depth import ASSETS, VENUES
from research.ex_mkt_02_mem0 import recompute, vault as vlt
from research.mem1_conservation import bench, day as d
from tests.meo_observatory.helpers import hist_doc, hist_row


def _dense_minutes(count, reads):
    """``count`` different minute records with random ages; days are then built by shifting their minute."""
    rng, out = random.Random(1), []
    for k in range(count):
        o, m = Observatory(src.HISTORICAL, bench.SYN, None), d.at("20261220", "00:00") + k * bench.MIN
        for r in range(reads):
            pub = m + 500 + r * (60_000 // reads)
            rows = {(a, v): hist_row(pub - (lag := int(rng.expovariate(1 / 400))), pub - lag - int(rng.expovariate(1 / 80)))
                    for a in ASSETS for v in VENUES}
            o.ingest(src.classify(hist_doc(pub, rows), src.HISTORICAL), pub + 50, 0)
        out.append(o.record())
    return out


def _tree(path):
    total = 0
    for p in Path(path).rglob("*"):
        try:
            total += p.stat().st_size if p.is_file() else 0
        except FileNotFoundError:                  # removed meanwhile by the role being measured
            pass
    return total


def _in_child(fn):
    """Seconds taken by fn in its own process."""
    t = time.monotonic()
    assert bench.child(fn) == 0
    return round(time.monotonic() - t, 2)


def run(out):
    out = Path(out).resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    pool = _dense_minutes(120, 30)
    w, rows = bench.World(out / "dense"), []
    (w.base / "minutes").mkdir(parents=True)
    events, days = [], d.expected_days(bench.START, d.at("20261227", "00:00"))
    for n, day in enumerate(days):                  # seven waiting days: the most that I1 retention allows
        lines = [vlt.canonical(dict(pool[(k * 7 + n) % len(pool)], minute_start_ms=d.at(day, "00:00") + k * bench.MIN)) + b"\n"
                 for k in range(1440)]
        raw = b"".join(lines)
        gz = arc.gzip_bytes(raw)
        w.sealed(day).write_bytes(gz)
        events.append({"event": "SEALED", "at_ms": d.at(d.next_day(day), "00:01"), "day": day, "sha256": vlt.sha256(gz),
                       "bytes": len(gz), "lines": 1440, "raw_sha256": vlt.sha256(raw)})
        rows.append({"day": day, "raw_bytes": len(raw), "gz_bytes": len(gz)})
    w.ledger().write_bytes(b"".join(vlt.canonical(e) + b"\n" for e in events))
    del lines, raw
    w.now = d.at("20261227", "00:15")
    doc = {"nature": bench.SYN, "days": rows}
    doc["catch_up_7_days"] = {}
    for role in ("producer", "verifier"):
        r = out / f"rss-{role}"

        def job():
            before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            w.run(role)
            r.write_text(json.dumps([before, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss]))
        seconds = _in_child(job)
        doc["catch_up_7_days"][role] = {"seconds": seconds, "rss_kib_before_after": json.loads(r.read_text())}
    doc["store_bytes"] = {p: _tree(w.store.root / "objects" / p) for p in ("lots", "mirror", "receipts", "status")}
    w.now += 1
    t = time.monotonic()
    w.run("verifier")
    doc["verifier_nothing_new_seconds"] = round(time.monotonic() - t, 2)
    t = time.monotonic()
    state = w.run("monitor")
    doc["monitor_seconds"], doc["all_conserved"] = round(time.monotonic() - t, 2), state["all_conserved"]
    t = time.monotonic()
    recompute.recompute(w.vault)
    doc["recompute_7_days_seconds"] = round(time.monotonic() - t, 2)
    doc["objects"] = len(w.store.list(""))
    (out / "mesures.json").write_text(json.dumps(doc, indent=1))
    print(json.dumps(doc, indent=1))
    return 0


def run_remote(out, horizons=(1, 7, 30)):
    """P3-12, dense days: seconds, memory and temporary space of each role of one night, in its own process, on the
    simulated service (no network time). The 30 days are of one month, the longest a vault can get."""
    from research.mem1_conservation import remote_bench, simulated
    out = Path(out).resolve()
    if d.ROOT in out.parents:
        raise SystemExit("REFUS : la sortie doit rester hors du dépôt")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    bench.forbid_network()
    start = "20261201"
    pool, rows, events = _dense_minutes(120, 30), {}, []
    w = remote_bench.World(out / "w", start=start)
    (w.base / "minutes").mkdir(parents=True)
    for n in range(max(horizons)):
        day = d.expected_days(start, d.at("20270101", "00:00"))[n]
        raw = b"".join(vlt.canonical(dict(pool[(k * 7 + n) % len(pool)], minute_start_ms=d.at(day, "00:00") + k * bench.MIN)) + b"\n"
                       for k in range(1440))
        gz = arc.gzip_bytes(raw)
        w.sealed(day).write_bytes(gz)
        events.append({"event": "SEALED", "at_ms": d.at(d.next_day(day), "00:01"), "day": day, "sha256": vlt.sha256(gz),
                       "bytes": len(gz), "lines": 1440, "raw_sha256": vlt.sha256(raw)})
        w.ledger().write_bytes(b"".join(vlt.canonical(e) + b"\n" for e in events))
        del raw
        measured = n + 1 in horizons
        for hhmm, role in (("00:15", "producer"), ("00:20", "verifier"), ("05:40", "restore"), ("06:00", "monitor")):
            w.now = d.at(d.next_day(day), hhmm)
            if measured:
                rows.setdefault(n + 1, {})[role] = _cost(w, role, out)
            if role != "restore":                  # measured only: the result of a child is not kept
                w.run(role)
        if measured:
            print(n + 1, json.dumps(rows[n + 1]), flush=True)
    doc = {"nature": bench.SYN, "service": "SIMULATED", "nights": rows, "gz_bytes_per_day": len(gz),
           "bucket_bytes": sum(len(it["data"]) for it in w.google.objects.values()), "page": simulated.PAGE}
    (out / "mesures-p3.json").write_text(json.dumps(doc, indent=1))
    return 0


def _cost(w, role, out):
    """One role in a child process. Memory excludes the simulated bucket, which the child inherits."""
    note = out / "cost.json"

    def job():
        w.google.calls.clear()
        base, peak, stop = _rss(), [0, 0], threading.Event()

        def watch():
            while not stop.wait(0.05):
                peak[0] = max(peak[0], _rss() - base)
                peak[1] = max(peak[1], sum(_tree(p) for p in w.root.glob("tmp*")))
        t = threading.Thread(target=watch)
        t.start()
        w.run(role)
        stop.set()
        t.join()
        children = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        note.write_text(json.dumps({"extra_rss_mib": round(peak[0] / 1024), "restore_child_rss_mib": round(children / 1024),
                                    "temporary_mib": round(peak[1] / 2**20), "calls": sum(w.google.calls.values())}))
    seconds = _in_child(job)
    return dict(json.loads(note.read_text()), seconds=seconds)


def _rss():
    return int(Path("/proc/self/statm").read_text().split()[1]) * resource.getpagesize() // 1024
