"""Expériences F08-E02 et F08-E03 : l'état du marché, quand les cinq durées sont d'accord, dure-t-il plus que le hasard ?

Usage : ``python -m research.qualification.labo.persistance bougies.json``, où le fichier contient ``{crypto: [[seconde, clôture], …]}``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from ..f08_regimes import NAMES, SPANS, UNSURE, regular, states, votes
from ..stats import holm

DRAWS = 1999


def same(names: list[str | None], share: np.ndarray, later: int, shift: int = 0) -> tuple[int, int]:
    """Cas où l'état est le même ``later`` pas plus tard. ``shift`` déplace l'état futur en cercle : c'est le hasard de référence."""
    known = [n for n, name in enumerate(names) if name]
    first, size = known[0], known[-1] + 1 - known[0]
    kept = hits = 0
    for n in range(first, first + size - later, later):
        now, then = names[n], names[first + (n + later - first + shift) % size]
        if now and then and now != UNSURE and share[n] == 1.0:
            kept, hits = kept + 1, hits + (now == then)
    return hits, kept


def lasts(closes: np.ndarray, kind: str, seed: int = 1, draws: int = DRAWS) -> dict:
    """Part observée, part après décalage circulaire d'au moins deux jours, et probabilité unilatérale."""
    names, share = states(votes(closes, kind), kind)
    later, rng, size = max(SPANS), np.random.default_rng(seed), len(names)
    hits, kept = same(names, share, later)
    by_chance = [same(names, share, later, int(s)) for s in rng.integers(2 * 288, size - 3 * 288, draws)]
    rates = np.array([h / k for h, k in by_chance if k])
    rate = hits / kept
    return {"n": kept, "part": round(rate, 4), "hasard": round(float(rates.mean()), 4), "p": (1 + int((rates >= rate - 1e-12).sum())) / (1 + len(rates))}


def report(doc: dict[str, list[list]]) -> dict:
    out = {kind: {name: lasts(regular(rows), kind) for name, rows in doc.items()} for kind in NAMES}
    for found in out.values():
        for name, p in holm({name: one["p"] for name, one in found.items()}).items():
            found[name]["p_holm"] = round(p, 4)
    return out


if __name__ == "__main__":
    print(json.dumps(report(json.loads(Path(sys.argv[1]).read_bytes())), ensure_ascii=False, indent=1))
