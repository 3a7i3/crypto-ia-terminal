"""CLI.

    python3 -m observability.meo_observatory run --input FILE --input-format HISTORICAL|B03 \
        --base DIR --nature OBSERVATION|SYNTHETIC [--seconds N]
    python3 -m observability.meo_observatory report --base DIR [--day AAAAMMJJ]   (default: yesterday UTC)

``run`` reads FILE (never writes it), needs no network and writes only under DIR.
``report`` reads DIR/minutes and writes DIR/reports/AAAAMMJJ.{json,md}.
Exit codes: 0 ok, 2 usage, 3 report refused (no data, mixed nature, duplicate minute).
"""
import argparse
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


def day_file(base, day):
    minutes = Path(base) / "minutes"
    for name in (day + ".jsonl.gz", day + ".jsonl"):
        if (minutes / name).exists():
            return minutes / name
    return None


def load_day(base, day):
    """Records of a day, one at a time (GPT-I1-03): the file is never held in memory."""
    path = day_file(base, day)
    if path is None:
        return
    for line in arc.iter_lines(path):
        try:
            yield json.loads(line)
        except ValueError:
            raise ValueError("CORRUPT_LINE") from None


def write_report(base, day, cap_bytes=arc.CAP_BYTES):
    if day_file(base, day) is None:
        print(f"REFUS : aucune minute enregistrée pour {day}", file=sys.stderr)
        return 3
    try:
        doc = rep.build(day, load_day(base, day))
    except ValueError as exc:
        print(f"REFUS : {exc}", file=sys.stderr)
        return 3
    if not doc["minutes"]["recorded"]:
        print(f"REFUS : aucune minute enregistrée pour {day}", file=sys.stderr)
        return 3
    files = {day + ".json": canonical(doc).encode(), day + ".md": rep.markdown(doc).encode()}
    if not arc.write_report_files(base, day, files, cap_bytes):
        print("REFUS : REPORT_BUDGET_EXCEEDED (rapport non écrit, budget des rapports atteint)", file=sys.stderr)
        return 3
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
    g.add_argument("--cap-mib", type=int, default=arc.CAP_BYTES // (1024 * 1024))
    a = p.parse_args(argv)
    if a.cmd == "run":
        return sampler.run(a.input, a.input_format, a.base, a.nature, seconds=a.seconds,
                           cap_bytes=a.cap_mib * 1024 * 1024)
    day = a.day or time.strftime("%Y%m%d", time.gmtime(time.time() - 86400))
    return write_report(a.base, day, a.cap_mib * 1024 * 1024)


if __name__ == "__main__":
    sys.exit(main())
