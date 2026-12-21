"""CLI: ``bench`` (synthetic, offline), ``private`` (operator's real lot, outputs outside Git), ``measure``."""
from __future__ import annotations

import argparse
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="research.mem1_conservation")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("bench", "private", "measure"):
        s = sub.add_parser(name)
        s.add_argument("--out", required=True, help="new directory, outside the repository")
        if name == "private":
            s.add_argument("--lot", required=True, help="directory holding the private files and SHA256SUMS")
    a = ap.parse_args(argv)
    if a.cmd == "bench":
        from research.mem1_conservation import bench
        return bench.run_all(a.out)
    if a.cmd == "private":
        from research.mem1_conservation import private
        return private.run(a.lot, a.out)
    from research.mem1_conservation import measure
    return measure.run(a.out)


if __name__ == "__main__":
    sys.exit(main())
