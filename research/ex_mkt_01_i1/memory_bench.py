"""GPT-I1-03 memory bench (outside CI): sealing and daily report on the GPT counter-example day.

    python research/ex_mkt_01_i1/memory_bench.py --out DIR [--code ROOT]

Day = 1 440 copies of one B-03 minute (40 pairs, 60 reads, rcv_lag = i·29 ms and src_lag = i·23 ms for i = 1..59,
so the histograms vary inside the minute), minute_start_ms adapted. SYNTHETIC. Each phase runs in its own Python
process and reports its own peak RSS (ru_maxrss): continuous observatory (60 reads), sealing of the day, report
from the sealed day, report from the raw day. ``--code`` points to another checkout (e.g. the previous commit) to
measure it on the same day file.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
DAY = "20261219"
DAY0 = 1_797_638_400_000

MAKE_DAY = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from observability.meo_observatory import source as src
from observability.meo_observatory.policy import canonical
from observability.meo_observatory.timing import Observatory
from tests.meo_observatory.helpers import b03_doc
o = Observatory(src.B03, "SYNTHETIC")
t0 = %d
for i in range(60):
    o.ingest(src.classify(b03_doc(t0 + i * 1000, seq=i + 1, rcv_lag=(i + 1) * 29, src_lag=(i + 1) * 23), src.B03),
             t0 + i * 1000 + 300, i * 1000)
rec = o.ingest(src.Reading("MISSING"), t0 + 60_000, 60_000)[0]
with open(sys.argv[2], "wb") as f:
    for k in range(1440):
        rec["minute_start_ms"] = t0 + k * 60_000
        f.write(canonical(rec).encode() + b"\n")
""" % DAY0

PHASE = r"""
import resource, sys, time
sys.path.insert(0, sys.argv[1])
phase, base = sys.argv[2], sys.argv[3]
t = time.process_time()
if phase == "seal":
    from observability.meo_observatory import archive as arc
    a = arc.Archive(base, clock_ms=lambda: 0).open()
    a.seal_before("20261220")
    a.close()
elif phase == "report":
    from observability.meo_observatory.__main__ import write_report
    rc = write_report(base, "%s")
    assert rc == 0, rc
elif phase == "observe":
    from observability.meo_observatory import source as src
    from observability.meo_observatory.timing import Observatory
    from tests.meo_observatory.helpers import b03_doc
    o = Observatory(src.B03, "SYNTHETIC")
    for i in range(600):
        o.ingest(src.classify(b03_doc(%d + i * 1000, seq=i + 1, rcv_lag=(i %% 60 + 1) * 29,
                                      src_lag=(i %% 60 + 1) * 23), src.B03), %d + i * 1000 + 300, i * 1000)
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, round(time.process_time() - t, 2))
""" % (DAY, DAY0, DAY0)


def phase(code, name, base):
    out = subprocess.run([sys.executable, "-B", "-c", PHASE, str(code), name, str(base)], check=True,
                         capture_output=True, text=True).stdout.split()
    return {"max_rss_kib": int(out[0]), "cpu_s": float(out[1])}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--code", type=Path, default=HERE)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    raw = a.out / "day.jsonl"
    subprocess.run([sys.executable, "-B", "-c", MAKE_DAY, str(a.code), str(raw)], check=True)
    res = {"code": str(a.code), "python": sys.version.split()[0], "raw_day_bytes": raw.stat().st_size}
    base_raw, base_gz = a.out / "raw", a.out / "gz"
    for b in (base_raw, base_gz):
        (b / "minutes").mkdir(parents=True)
        (b / "reports").mkdir()
        shutil.copy(raw, b / "minutes" / (DAY + ".jsonl"))
    res["observe_600_reads"] = phase(a.code, "observe", base_raw)
    res["seal"] = phase(a.code, "seal", base_gz)
    gz = base_gz / "minutes" / (DAY + ".jsonl.gz")
    res["sealed_day_bytes"] = gz.stat().st_size if gz.exists() else None
    res["report_from_sealed"] = phase(a.code, "report", base_gz)
    res["report_from_raw"] = phase(a.code, "report", base_raw)
    raw.unlink()
    (a.out / "memory.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
