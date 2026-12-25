"""CLI: ``bench`` and ``remote-bench`` (synthetic, offline), ``private`` (operator's real lot, outputs outside Git),
``measure``, ``remote-measure``, ``restore`` (from a plain copy of the bucket)."""
from __future__ import annotations

import argparse
import json
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="research.mem1_conservation")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("bench", "remote-bench", "private", "measure", "remote-measure", "restore"):
        s = sub.add_parser(name)
        s.add_argument("--out", required=True, help="new directory, outside the repository")
        if name == "private":
            s.add_argument("--lot", required=True, help="directory holding the private files and SHA256SUMS")
        if name == "restore":
            s.add_argument("--export", required=True, help="directory holding a copy of the bucket")
            s.add_argument("--month", action="append", help="AAAAMM, repeatable; every month by default")
            s.add_argument("--head", action="append", default=[], help="AAAAMM:sequence:sha256 expected by the operator")
    a = ap.parse_args(argv)
    if a.cmd == "bench":
        from research.mem1_conservation import bench
        return bench.run_all(a.out)
    if a.cmd == "private":
        from research.mem1_conservation import private
        return private.run(a.lot, a.out)
    if a.cmd == "remote-bench":
        from research.mem1_conservation import remote_bench
        return remote_bench.run_all(a.out)
    if a.cmd == "restore":
        from research.mem1_conservation import restoration
        heads = {m: {"seq": int(seq), "sha256": sha} for m, seq, sha in (h.split(":") for h in a.head)}
        doc = restoration.restore(restoration.Export(a.export), a.out, heads=heads, only=a.month)
        print(json.dumps(doc, indent=1, sort_keys=True))
        return 0 if doc["ok"] else 1
    from research.mem1_conservation import measure
    return measure.run_remote(a.out) if a.cmd == "remote-measure" else measure.run(a.out)


if __name__ == "__main__":
    sys.exit(main())
