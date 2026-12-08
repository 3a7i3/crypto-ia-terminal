"""MDL-2 — rapport de comportement decision-report/1 à partir d'un journal et de ses bougies figées.

Décrit ce que chaque stratégie a fait (taux d'entrée, sens, abstentions, motifs, régimes, retournements,
accord entre stratégies, contexte MEO) et, à titre DESCRIPTIF seulement, ce qui a suivi chaque entrée :
variation du prix à +1 h / +4 h / +24 h dans le sens de l'intention, hors frais, comparée à la même mesure
sur tous les cas (taux de base). Aucun classement, aucun score, aucune calibration : observer, pas optimiser.
Au-delà de la fin des données, la variation est UNKNOWN (jamais 0).

    python -m research.decision_lab.report --journal OUT/journal.jsonl --candles C.json [--out OUT/report.json]
"""

from __future__ import annotations

import argparse
import itertools
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from research.decision_lab import inputs, journal
from research.decision_lab.canonical import encode, sha256

REPORT_SCHEMA = "decision-report/1"
HORIZONS_H = (1, 4, 24)
ENTRIES = ("ENTER_LONG", "ENTER_SHORT")


def _closes_1h(candles):
    return {
        r["ts_ms"] + inputs.TF_MS["1h"]: float(r["close"])
        for r in candles.timeframes["1h"]
    }


def _move_bp(closes, as_of, h, sign):
    a, b = closes.get(as_of), closes.get(as_of + h * inputs.TF_MS["1h"])
    if a is None or b is None or a <= 0:
        return None
    return sign * (b / a - 1) * 10_000


def _describe(values):
    known = [v for v in values if v is not None]
    out = {"n": len(values), "unknown": len(values) - len(known)}
    if known:
        out.update(
            {
                "up": sum(v > 0 for v in known),
                "down": sum(v < 0 for v in known),
                "flat": sum(v == 0 for v in known),
                "median_bp": round(statistics.median(known), 2),
                "mean_bp": round(statistics.fmean(known), 2),
            }
        )
    return out


def build(lines, candles) -> dict:
    head, rows = lines[0], lines[1:]
    if head.get("candles", {}).get("sha256") != candles.sha256:
        raise ValueError("les bougies ne sont pas celles du journal")
    closes = _closes_1h(candles)
    by_strat = defaultdict(list)
    for line in rows:
        by_strat[line["strategy"]["id"]].append(line)
    cases = sorted({line["case"]["as_of_ms"] for line in rows})
    base = {
        f"+{h}h": _describe([_move_bp(closes, t, h, 1) for t in cases])
        for h in HORIZONS_H
    }

    strategies = {}
    for sid, items in sorted(by_strat.items()):
        items.sort(key=lambda x: x["case"]["as_of_ms"])
        actions = [x["decision"]["action"] for x in items]
        n = len(items)
        count = Counter(actions)
        regimes, entries_by_regime, meo, entries_by_meo = (
            Counter(),
            Counter(),
            Counter(),
            Counter(),
        )
        for x, a in zip(items, actions, strict=True):
            reg = (x["decision"].get("details") or {}).get("regime", "NOT_REPORTED")
            st = x["case"]["inputs"]["meo_status"]
            regimes[reg] += 1
            meo[st] += 1
            if a in ENTRIES:
                entries_by_regime[reg] += 1
                entries_by_meo[st] += 1
        flips = sum(1 for a, b in itertools.pairwise(actions) if a != b)
        followed = {}
        for h in HORIZONS_H:
            vals = [
                _move_bp(
                    closes, x["case"]["as_of_ms"], h, 1 if a == "ENTER_LONG" else -1
                )
                for x, a in zip(items, actions, strict=True)
                if a in ENTRIES
            ]
            followed[f"+{h}h"] = _describe(vals)
        strategies[sid] = {
            "n_cases": n,
            "actions": dict(sorted(count.items())),
            "entry_rate": round((count["ENTER_LONG"] + count["ENTER_SHORT"]) / n, 4)
            if n
            else None,
            "abstain_rate": round(count["ABSTAIN"] / n, 4) if n else None,
            "reasons": dict(
                sorted(
                    Counter(r for x in items for r in x["decision"]["reasons"]).items()
                )
            ),
            "regimes": dict(sorted(regimes.items())),
            "entries_by_regime": dict(sorted(entries_by_regime.items())),
            "meo_status": dict(sorted(meo.items())),
            "entries_by_meo_status": dict(sorted(entries_by_meo.items())),
            "action_changes": flips,
            "action_change_rate": round(flips / (n - 1), 4) if n > 1 else None,
            "what_followed_entries": followed,
        }

    ids = sorted(by_strat)
    action_at = {
        sid: {x["case"]["as_of_ms"]: x["decision"]["action"] for x in by_strat[sid]}
        for sid in ids
    }
    agreement = {}
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            common = sorted(set(action_at[a]) & set(action_at[b]))
            same = sum(action_at[a][t] == action_at[b][t] for t in common)
            agreement[f"{a}|{b}"] = {
                "cases": len(common),
                "same_action": same,
                "rate": round(same / len(common), 4) if common else None,
            }
    body = {
        "schema": REPORT_SCHEMA,
        "nature": "RESEARCH_DESCRIPTIVE",
        "execution_authority": False,
        "run_id": head["run_id"],
        "journal_head_sha256": head["entry_sha256"],
        "journal_tail_sha256": lines[-1]["entry_sha256"],
        "candles": head["candles"],
        "first_as_of_ms": cases[0] if cases else None,
        "last_as_of_ms": cases[-1] if cases else None,
        "n_cases": len(cases),
        "fees": "NOT_INCLUDED",
        "ranking": "NONE",
        "base_rate_all_cases_long_sign": base,
        "strategies": strategies,
        "agreement": agreement,
    }
    body["report_sha256"] = sha256(encode(body))
    return body


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="research.decision_lab.report")
    p.add_argument("--journal", required=True)
    p.add_argument("--candles", required=True)
    p.add_argument("--out")
    args = p.parse_args(argv)
    lines = journal.read(args.journal)
    problems = journal.verify_chain(lines)
    if problems:
        print("JOURNAL-INVALIDE\n" + "\n".join(problems))
        return 1
    rep = build(lines, inputs.load_candles(args.candles))
    out = Path(args.out) if args.out else Path(args.journal).with_name("report.json")
    out.write_bytes(encode(rep) + b"\n")
    print(f"rapport {out} sha256={rep['report_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
