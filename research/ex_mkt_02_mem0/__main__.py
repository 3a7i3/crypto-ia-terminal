"""CLI: python3 -I -m research.ex_mkt_02_mem0 <command>. Every refusal prints one JSON line and exits 4."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from research.ex_mkt_02_mem0 import bundle, recompute, restore, vault as vlt, witness


def _print(obj):
    print(json.dumps(obj, sort_keys=True, ensure_ascii=False))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="research.ex_mkt_02_mem0")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init")
    s.add_argument("--vault", required=True)
    s.add_argument("--nature", required=True, choices=vlt.NATURES)
    s = sub.add_parser("ingest")
    s.add_argument("--vault", required=True)
    s.add_argument("--bundle", required=True)
    s.add_argument("--correct", action="append", default=[], metavar="KEY=REASON")
    s = sub.add_parser("verify")
    s.add_argument("--vault", required=True)
    s = sub.add_parser("recompute")
    s.add_argument("--vault", required=True)
    s.add_argument("--as-of-ms", type=int, default=None)
    s.add_argument("--out", required=True)
    s = sub.add_parser("csv-bundle")
    s.add_argument("--csv", required=True)
    s.add_argument("--nature", required=True, choices=vlt.NATURES)
    s.add_argument("--expect-sha256", required=True)
    s.add_argument("--note", default="")
    s.add_argument("--out", required=True)
    s = sub.add_parser("commitment")
    s.add_argument("--day", required=True)
    s.add_argument("--nature", required=True, choices=vlt.NATURES)
    s.add_argument("--out", required=True)
    s = sub.add_parser("witness")
    s.add_argument("--vault", required=True)
    s.add_argument("--slice", required=True)
    s.add_argument("--as-of-ms", type=int, default=None)
    s = sub.add_parser("drill")
    s.add_argument("--vault", required=True)
    s.add_argument("--reference", required=True)
    s.add_argument("--work", required=True)
    s.add_argument("--code", default=str(restore.ROOT))
    a = ap.parse_args(argv)
    try:
        if a.cmd == "init":
            v = vlt.init(a.vault, a.nature)
            _print({"init": str(v.root), "nature": v.nature})
        elif a.cmd == "ingest":
            corr = dict(c.split("=", 1) for c in a.correct)
            _print(vlt.Vault(a.vault).ingest(a.bundle, corrections=corr))
        elif a.cmd == "verify":
            _print(vlt.Vault(a.vault).verify())
        elif a.cmd == "recompute":
            out = recompute.recompute(vlt.Vault(a.vault), a.as_of_ms)
            _print(recompute.write_outputs(out, a.out))
        elif a.cmd == "csv-bundle":
            data = Path(a.csv).read_bytes()
            if vlt.sha256(data) != a.expect_sha256:
                raise vlt.Refusal(vlt.BUNDLE_CORRUPT, "CSV_SHA256_NOT_THE_EXPECTED_ONE")
            name = Path(a.csv).name
            _print({"bundle_sha256": bundle.write(
                a.out, "I1_EXTRACT_CSV", a.nature, {name: ("I1_EXTRACT_CSV", data)}, extracted_at_ms=None,
                extracted_at_basis="EXTRACTION_TIME_NOT_PROVIDED", extractor={"name": "csv-bundle", "note": a.note})})
        elif a.cmd == "commitment":
            doc = witness.commitment(a.day)
            _print({"bundle_sha256": bundle.write(
                a.out, "WITNESS_COMMITMENT", a.nature,
                {f"commitment-{a.day}.json": ("WITNESS_COMMITMENT", vlt.canonical(doc))}, extracted_at_ms=None,
                extracted_at_basis="RULE_RECOMPUTATION", extractor={"name": "commitment"}), **doc})
        elif a.cmd == "witness":
            _print(witness.replay(vlt.Vault(a.vault), a.slice, a.as_of_ms))
        elif a.cmd == "drill":
            r = restore.drill(a.vault, a.reference, a.work, code_root=a.code)
            _print(r)
            return 0 if r["status"] in ("IDENTICAL", "CODE_CHANGED_SAME_RESULT") else 5
        return 0
    except vlt.Refusal as exc:
        _print({"refusal": exc.category, "detail": exc.detail})
        return 4


if __name__ == "__main__":
    sys.exit(main())
