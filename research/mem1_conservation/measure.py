"""Resources of MEM-1 on dense SYNTHETIC days (varied ages at 1 Hz, so that a day is about as heavy as a real one)."""
from __future__ import annotations

import json
import random
import resource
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
    return sum(p.stat().st_size for p in Path(path).rglob("*") if p.is_file())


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
