"""Chantier 6 — fabrique de stratégies, v1 : un tableau de stratégies par actif, issu du walk-forward.

Pour chaque (paire, stratégie), la fabrique lit la stabilité hors échantillon (walkforward-report/1) et décide :
  ACTIVE  — assez de fenêtres et de trades, et le comportement tient : part de fenêtres positives ≥ seuil
            ET médiane > 0 ET pire drawdown ≤ plafond ;
  BENCHED — assez de preuves, et elles sont mauvaises : la stratégie n'ouvre plus rien sur cet actif ;
  UNKNOWN — pas assez de fenêtres ou de trades : UNKNOWN ≠ mauvais, la stratégie reste autorisée
            (le Pilote continue d'apprendre) mais le statut reste visible.
Le tableau (strategy-roster/1) est daté et signé par son empreinte ; le Pilote l'applique comme un
filtre d'entrée (refus STRATEGY_BENCHED), jamais comme un ordre.

    python -m research.decision_lab.factory --walkforward walkforward-report.json --out roster.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from research.decision_lab.canonical import encode, sha256

SCHEMA = "strategy-roster/1"
RULES = {
    "min_windows": 3,
    "min_trades": 3,
    "min_positive_share": 0.5,
    "max_worst_drawdown_pct": 5.0,
}


def judge(stability: dict, rules=RULES) -> tuple[str, str]:
    n, trades = stability.get("n_windows", 0), stability.get("trades", 0)
    if n < rules["min_windows"] or trades < rules["min_trades"]:
        return "UNKNOWN", f"{n} fenêtre(s), {trades} trade(s) : preuves insuffisantes"
    bad = []
    if stability["positive_share"] < rules["min_positive_share"]:
        bad.append(f"fenêtres positives {stability['positive_share']:.0%}")
    if stability["median_roi_pct"] <= 0:
        bad.append(f"médiane {stability['median_roi_pct']:+.2f} %")
    if stability["worst_drawdown_pct"] > rules["max_worst_drawdown_pct"]:
        bad.append(f"pire drawdown {stability['worst_drawdown_pct']:.2f} %")
    if bad:
        return "BENCHED", " ; ".join(bad)
    return "ACTIVE", (
        f"{stability['positive_share']:.0%} de fenêtres positives, médiane {stability['median_roi_pct']:+.2f} %"
    )


def build_roster(wf: dict, rules=RULES) -> dict:
    if wf.get("schema") != "walkforward-report/1":
        raise ValueError(f"schéma inattendu : {wf.get('schema')!r}")
    pairs = {}
    for pr in wf["pairs"]:
        pairs[pr["symbol"]] = {}
        for sid, v in sorted(pr["strategies"].items()):
            if sid == "ALL":
                continue
            status, why = judge(v["stability"], rules)
            pairs[pr["symbol"]][sid] = {
                "status": status,
                "reason": why,
                "stability": v["stability"],
            }
    body = {
        "schema": SCHEMA,
        "nature": "RESEARCH",
        "execution_authority": False,
        "source_walkforward_sha256": wf.get("report_sha256"),
        "rules": dict(rules),
        "pairs": pairs,
    }
    body["roster_sha256"] = sha256(encode(body))
    return body


def load_roster(path) -> dict:
    doc = json.loads(Path(path).read_bytes())
    if doc.get("schema") != SCHEMA:
        raise ValueError(f"schéma inattendu : {doc.get('schema')!r}")
    body = {k: v for k, v in doc.items() if k != "roster_sha256"}
    if sha256(encode(body)) != doc.get("roster_sha256"):
        raise ValueError("empreinte du tableau de stratégies invalide")
    return doc


def benched(roster: dict | None) -> set:
    """{(symbole, stratégie)} interdits d'entrée."""
    if not roster:
        return set()
    return {
        (sym, sid)
        for sym, strats in roster["pairs"].items()
        for sid, v in strats.items()
        if v["status"] == "BENCHED"
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="research.decision_lab.factory")
    p.add_argument("--walkforward", required=True)
    p.add_argument("--out", required=True)
    args = p.parse_args(argv)
    roster = build_roster(json.loads(Path(args.walkforward).read_bytes()))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(encode(roster) + b"\n")
    tmp.replace(out)
    counts: dict = {}
    for strats in roster["pairs"].values():
        for v in strats.values():
            counts[v["status"]] = counts.get(v["status"], 0) + 1
    print(
        f"ROSTER-OK {out} sha256={roster['roster_sha256']} {json.dumps(counts, sort_keys=True)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
