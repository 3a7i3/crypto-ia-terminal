"""CLI.

    python3 -m observability.meo_observatory run --input FILE --input-format HISTORICAL|B03 \
        --base DIR --nature OBSERVATION|SYNTHETIC [--seconds N]
    python3 -m observability.meo_observatory report --base DIR [--day AAAAMMJJ]   (default: yesterday UTC)

``run`` reads FILE (never writes it), needs no network and writes only under DIR.
``report`` reads DIR/minutes and writes DIR/reports/AAAAMMJJ.{json,md}.
Exit codes: 0 ok, 2 usage, 3 report refused (no data, mixed nature, duplicate minute).
"""
import argparse
import gzip
import json
import sys
import time
from pathlib import Path

from observability.meo_observatory import archive as arc
from observability.meo_observatory import report as rep
from observability.meo_observatory import sampler
from observability.meo_observatory import source as src
from observability.meo_observatory.policy import canonical
from observability.meo_observatory.timing import NATURES


def load_day(base, day):
    minutes = Path(base) / "minutes"
    for name in (day + ".jsonl.gz", day + ".jsonl"):
        path = minutes / name
        if path.exists():
            raw = path.read_bytes()
            if name.endswith(".gz"):
                raw = gzip.decompress(raw)
            return [json.loads(x) for x in raw.split(b"\n") if x]
    return None


def write_report(base, day):
    records = load_day(base, day)
    if not records:
        print(f"REFUS : aucune minute enregistrée pour {day}", file=sys.stderr)
        return 3
    try:
        doc = rep.build(day, records)
    except ValueError as exc:
        print(f"REFUS : {exc}", file=sys.stderr)
        return 3
    out = Path(base) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    arc.write_atomic(out / (day + ".json"), canonical(doc).encode())
    arc.write_atomic(out / (day + ".md"), rep.markdown(doc).encode())
    # Retention of reports (30 days) is applied by the running observatory, the only ledger writer.
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="meo_observatory")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--input", type=Path, required=True)
    r.add_argument("--input-format", choices=src.FORMATS, required=True)
    r.add_argument("--base", type=Path, required=True)
    r.add_argument("--nature", choices=NATURES, required=True)
    r.add_argument("--seconds", type=int, default=0)
    r.add_argument("--cap-mib", type=int, default=arc.CAP_BYTES // (1024 * 1024))
    g = sub.add_parser("report")
    g.add_argument("--base", type=Path, required=True)
    g.add_argument("--day")
    a = p.parse_args(argv)
    if a.cmd == "run":
        return sampler.run(a.input, a.input_format, a.base, a.nature, seconds=a.seconds,
                           cap_bytes=a.cap_mib * 1024 * 1024)
    day = a.day or time.strftime("%Y%m%d", time.gmtime(time.time() - 86400))
    return write_report(a.base, day)


if __name__ == "__main__":
    sys.exit(main())
