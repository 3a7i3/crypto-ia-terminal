"""Journal de décisions decision-journal/1 : une ligne par (cas, stratégie), chaînée par empreinte.

Ligne 0 = manifeste du run (decision-run/1). Chaque ligne porte prev_sha256 et entry_sha256
(empreinte de la ligne sans entry_sha256) : toute ligne modifiée, retirée ou déplacée casse la chaîne.
"""

from __future__ import annotations

from pathlib import Path

from research.decision_lab import JOURNAL_SCHEMA
from research.decision_lab.canonical import encode, sha256

GENESIS = "0" * 64


def seal(body: dict, prev: str) -> dict:
    line = dict(body, prev_sha256=prev)
    line["entry_sha256"] = sha256(encode(line))
    return line


def case_inputs(case) -> dict:
    meo = None
    if case.meo is not None:
        st = case.meo.doc.get("state") or {}
        meo = {
            "bucket_start_ms": case.meo.bucket_start_ms,
            "file": case.meo.file,
            "sha256": case.meo.sha256,
            "level": st.get("level"),
            "sentence": st.get("sentence"),
        }
    return {
        "candles_sha256": case.candles_sha256,
        "windows": case.windows,
        "meo_status": case.meo_status,
        "meo_state": meo,
    }


def entry(seq: int, run_id: str, strategy, case, decision, provenance=None) -> dict:
    """provenance (facultatif) : {"code_sha", "roster_sha256"} du tick qui a pris la décision, pour qu'une
    décision reste rattachée à son code et à son tableau de stratégies même quand ils changent dans l'epoch."""
    line = {
        "schema": JOURNAL_SCHEMA,
        "seq": seq,
        "run_id": run_id,
        "strategy": {"id": strategy.id, "version": strategy.version},
        "case": {
            "case_id": case.case_id,
            "symbol": case.symbol,
            "as_of_ms": case.as_of_ms,
            "inputs": case_inputs(case),
        },
        "decision": decision.as_dict(),
        "execution_authority": False,
    }
    if provenance is not None:
        line["provenance"] = dict(provenance)
    return line


def write(path, lines) -> str:
    data = b"".join(encode(line) + b"\n" for line in lines)
    Path(path).write_bytes(data)
    return sha256(data)


def read(path) -> list:
    import json

    return [
        json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()
    ]


def verify_chain(lines) -> list:
    """Retourne la liste des problèmes (vide = chaîne intacte)."""
    problems, prev = [], GENESIS
    for i, line in enumerate(lines):
        body = {k: v for k, v in line.items() if k != "entry_sha256"}
        if line.get("prev_sha256") != prev:
            problems.append(f"ligne {i}: prev_sha256 rompu")
        if sha256(encode(body)) != line.get("entry_sha256"):
            problems.append(f"ligne {i}: entry_sha256 faux")
        prev = line.get("entry_sha256")
    return problems
