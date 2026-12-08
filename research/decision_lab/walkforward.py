"""Chantier 5 — walk-forward : comportement de chaque stratégie sur des fenêtres successives, hors échantillon.

Pour chaque série de bougies (une paire), les stratégies décident sur tout l'historique (journal chaîné), puis
le gestionnaire de capital rejoue chaque fenêtre de test (par défaut 14 jours, pas de 14 jours) avec un
capital neuf. Aucune fenêtre ne voit la suivante ; aucun paramètre n'est ajusté ici (le choix de stratégie
viendra de la fabrique, chantier 6, qui ne lira que les fenêtres passées).

Sortie : walkforward-report/1, avec pour chaque (paire, stratégie) la liste des fenêtres (ROI, drawdown,
trades, réussite) et un résumé de stabilité (part des fenêtres positives, médiane, pire fenêtre).
UNKNOWN ≠ 0 : une fenêtre sans trade a un ROI de 0 mais un taux de réussite inconnu (None).

    python -m research.decision_lab.walkforward --candles A.json B.json --out DIR [--window-days 14] [--step-days 14]
"""

from __future__ import annotations

import argparse
import statistics
import sys
from dataclasses import asdict
from pathlib import Path

from research.decision_lab import inputs
from research.decision_lab.bench import DEFAULT_STRATEGIES, _strategies, run
from research.decision_lab.canonical import encode, sha256
from research.decision_lab.capital import CapitalConfig, simulate

SCHEMA = "walkforward-report/1"
DAY = 86_400_000


def research_config() -> CapitalConfig:
    """Mêmes règles que le Pilote multi-actif (exécution réaliste), appliquées paire par paire."""
    return CapitalConfig(
        risk_mode="ADAPTIVE",
        pyramiding=True,
        entry_mode="LIMIT",
        fill_through_bp=1.0,
        gap_fills=True,
        max_volume_share=0.05,
    )


def windows(first_ms: int, last_ms: int, window_days: float, step_days: float) -> list:
    out, start = [], first_ms
    while start + window_days * DAY <= last_ms + 1:
        out.append((start, int(start + window_days * DAY)))
        start = int(start + step_days * DAY)
    return out


def _stability(rows: list) -> dict:
    rois = [w["roi_pct"] for w in rows]
    if not rois:
        return {"n_windows": 0}
    return {
        "n_windows": len(rois),
        "positive_share": round(sum(r > 0 for r in rois) / len(rois), 3),
        "median_roi_pct": round(statistics.median(rois), 3),
        "worst_roi_pct": min(rois),
        "best_roi_pct": max(rois),
        "worst_drawdown_pct": max(w["max_drawdown_pct"] for w in rows),
        "trades": sum(w["closed_trades"] for w in rows),
    }


def walk(candles, strategies=None, cfg=None, window_days=14.0, step_days=14.0) -> dict:
    strats = _strategies(strategies or DEFAULT_STRATEGIES)
    cfg = cfg or research_config()
    lines = run(candles, [], strats, label="WALKFORWARD")
    rows = lines[1:]
    if not rows:
        return {"symbol": candles.symbol, "windows": [], "strategies": {}}
    first = rows[0]["case"]["as_of_ms"]
    last = rows[-1]["case"]["as_of_ms"]
    wins = windows(first, last, window_days, step_days)
    per: dict = {s.id: [] for s in strats}
    per["ALL"] = []
    for a, b in wins:
        part = [lines[0]] + [x for x in rows if a <= x["case"]["as_of_ms"] < b]
        if len(part) == 1:
            continue
        rep = simulate(part, candles, cfg)["report"]["portfolios"]
        for sid, summ in rep.items():
            per.setdefault(sid, []).append(
                {
                    "start_ms": a,
                    "end_ms": b,
                    "roi_pct": summ["roi_pct"],
                    "max_drawdown_pct": summ["max_drawdown_pct"],
                    "closed_trades": summ["closed_trades"],
                    "win_rate": summ["win_rate"],
                    "fees_paid": summ["fees_paid_ppl"],
                }
            )
    return {
        "symbol": candles.symbol,
        "candles_sha256": candles.sha256,
        "first_as_of_ms": first,
        "last_as_of_ms": last,
        "strategies": {
            sid: {"stability": _stability(ws), "windows": ws}
            for sid, ws in sorted(per.items())
        },
    }


def report(paths, window_days=14.0, step_days=14.0, code_sha="UNKNOWN") -> dict:
    cfg = research_config()
    pairs, rejected = [], {}
    for path in paths:
        try:
            c = inputs.load_candles(path)
        except (inputs.InputError, OSError, ValueError) as exc:
            rejected[str(path)] = str(exc)[:200]
            continue
        pairs.append(walk(c, None, cfg, window_days, step_days))
    body = {
        "schema": SCHEMA,
        "nature": "RESEARCH_SIMULATION",
        "execution_authority": False,
        "window_days": window_days,
        "step_days": step_days,
        "config": asdict(cfg),
        "code_sha": code_sha,
        "pairs": pairs,
        "rejected_inputs": rejected,
    }
    body["report_sha256"] = sha256(encode(body))
    return body


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="research.decision_lab.walkforward")
    p.add_argument("--candles", nargs="+", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--window-days", type=float, default=14.0)
    p.add_argument("--step-days", type=float, default=14.0)
    p.add_argument("--code-sha", default="UNKNOWN")
    args = p.parse_args(argv)
    body = report(args.candles, args.window_days, args.step_days, args.code_sha)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "walkforward-report.json").write_bytes(encode(body) + b"\n")
    for pr in body["pairs"]:
        for sid, v in pr["strategies"].items():
            s = v["stability"]
            if s.get("n_windows"):
                print(
                    f"{pr['symbol']:<14} {sid:<9} fenêtres={s['n_windows']} positives={s['positive_share']:.0%} "
                    f"médiane={s['median_roi_pct']:+.2f}% pire={s['worst_roi_pct']:+.2f}% trades={s['trades']}"
                )
    print(
        f"WALKFORWARD-OK {out / 'walkforward-report.json'} sha256={body['report_sha256']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
