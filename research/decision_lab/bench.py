"""Banc MDL : entrées figées → N stratégies → journal decision-journal/1, rejouable, aucun ordre.

    python -m research.decision_lab.bench run --candles C.json [--meo-states DIR] --out OUT/ [--strategies S-ADV-1,S-CTRL-0]
    python -m research.decision_lab.bench verify --journal OUT/journal.jsonl --candles C.json [--meo-states DIR]

Isolation : les journaux techniques du moteur vont dans OUT/logs (OBS_LOG_ROOT), jamais dans logs/ du dépôt.
`verify` contrôle la chaîne puis rejoue le run et exige un journal identique octet pour octet.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from research.decision_lab import RUN_SCHEMA
from research.decision_lab.canonical import encode, sha256

DEFAULT_STRATEGIES = ("S-ADV-1", "S-CTRL-0", "S-MOM-1", "S-MR-1", "S-VOL-1", "S-ADV-1M")


def run(candles, states, strategies, rejected_states=None, label="") -> list:
    from research.decision_lab import inputs, journal

    cases = inputs.build_cases(candles, states)
    manifest = {
        "schema": RUN_SCHEMA,
        "label": label,
        "nature": "RESEARCH",
        "execution_authority": False,
        "symbol": candles.symbol,
        "candles": {
            "sha256": candles.sha256,
            "source": candles.source,
            "provenance": candles.provenance,
        },
        "meo_states": {
            "verified": len(states),
            "rejected": dict(sorted((rejected_states or {}).items())),
        },
        "windows": inputs.ADVISOR_WINDOWS,
        "n_cases": len(cases),
        "strategies": [s.manifest() for s in strategies],
    }
    manifest["run_id"] = sha256(encode(manifest))[:16]
    lines = [journal.seal(manifest, journal.GENESIS)]
    seq = 0
    for case in cases:
        for strat in strategies:
            seq += 1
            body = journal.entry(
                seq, manifest["run_id"], strat, case, strat.decide(case)
            )
            lines.append(journal.seal(body, lines[-1]["entry_sha256"]))
    return lines


def summarize(lines) -> dict:
    out = {}
    for line in lines[1:]:
        c = out.setdefault(line["strategy"]["id"], Counter())
        c[line["decision"]["action"]] += 1
        c["meo_" + line["case"]["inputs"]["meo_status"]] += 1
    return {k: dict(sorted(v.items())) for k, v in out.items()}


def _load(args):
    from research.decision_lab import inputs

    candles = inputs.load_candles(args.candles)
    load = (
        inputs.load_meo_states(args.meo_states)
        if args.meo_states
        else inputs.StateLoad()
    )
    return candles, load


def _strategies(ids):
    from research.decision_lab.strategies import REGISTRY

    return [REGISTRY[i]() for i in ids]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="research.decision_lab.bench")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--candles", required=True)
    r.add_argument("--meo-states")
    r.add_argument("--out", required=True)
    r.add_argument("--strategies", default=",".join(DEFAULT_STRATEGIES))
    r.add_argument("--label", default="")
    v = sub.add_parser("verify")
    v.add_argument("--journal", required=True)
    v.add_argument("--candles", required=True)
    v.add_argument("--meo-states")
    args = p.parse_args(argv)

    out = Path(args.out) if args.cmd == "run" else Path(args.journal).parent
    out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("OBS_LOG_ROOT", str(out / "logs"))
    from research.decision_lab import journal

    candles, load = _load(args)
    if args.cmd == "run":
        lines = run(
            candles,
            load.states,
            _strategies(args.strategies.split(",")),
            load.rejected,
            args.label,
        )
        digest = journal.write(out / "journal.jsonl", lines)
        print(f"journal {out / 'journal.jsonl'} sha256={digest} lignes={len(lines)}")
        print(encode(summarize(lines)).decode())
        return 0
    lines = journal.read(args.journal)
    problems = journal.verify_chain(lines)
    head = lines[0] if lines else {}
    ids = [s["id"] for s in head.get("strategies", [])]
    again = run(
        candles, load.states, _strategies(ids), load.rejected, head.get("label", "")
    )
    if encode(again) != encode(lines):
        problems.append("rejeu différent du journal")
    print("VERIFY-OK" if not problems else "VERIFY-FAIL\n" + "\n".join(problems))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
