"""F04 : déséquilibres du Footprint et du carnet, comparés au hasard, et leur durée.

Usage : ``python -m research.qualification.f04_desequilibres CARNETS BTC_USDT DEBUT_MS FIN_MS`` (copie de l'historique).

Un rapport de 3 entre achats et ventes voisins se produit aussi par hasard, d'autant plus que la case est petite. Le hasard de
référence garde chaque exécution, son prix et son montant, et redistribue seulement les sens dans la bougie, par ordre supposé (même
milliseconde, même sens) : les morceaux d'un ordre ne sont pas des hasards séparés.
"""

from __future__ import annotations

import json
import sys
from bisect import bisect_left
from pathlib import Path

import numpy as np

from observability.market_tape.orders import floor_of

from . import stats
from .flux import Flow, flows, middle, usable

BAR_MS = 5 * 60_000
STEPS = (1, 2, 5)  # largeur d'une case, en tranches de l'historique
RATIOS = (2.0, 3.0, 4.0)  # publiés ensemble : aucun n'est validé
BANDS_BPS = (1, 2, 5, 10)
LAGS_S = (1, 2, 5, 10, 30, 60)
DRAWS = 199
ALARM = 0.05


def footprint(prices, usdt, buys, width: float):
    """Achats et ventes par case de prix, de la plus basse à la plus haute, cases vides comprises."""
    slots = np.array([floor_of(p, width) for p in prices])
    slots -= slots.min()
    size = int(slots.max()) + 1
    return np.bincount(slots, usdt * buys, size), np.bincount(slots, usdt * ~buys, size)


def diagonal(bought, sold) -> np.ndarray:
    """Excès signé entre les achats d'un prix et les ventes du prix juste dessous : −1 (ventes seules) à 1 (achats seuls).

    Le rapport A / V vaut ``(1 + x) / (1 − x)``. Une paire sans aucun échange n'est pas un équilibre : ``nan``."""
    a, v = bought[1:], sold[:-1]
    whole = a + v
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(whole > 0, (a - v) / whole, np.nan)


def bar(prices, usdt, buys, width: float, least: float, rng, orders=None) -> dict:
    """Une bougie. ``rank`` : probabilité, sous le hasard, d'un excès au moins aussi grand dans la même case.

    Les ex æquo sont départagés au tirage : sans cela, les petites cases fausseraient le taux d'alerte. ``orders`` : ordre supposé de chaque exécution."""
    prices, usdt, buys = np.asarray(prices, float), np.asarray(usdt, float), np.asarray(buys, bool)
    seen = footprint(prices, usdt, buys, width)
    least = max(least, 1e-9)  # une case vide n'est pas une observation
    held = seen[0][1:] + seen[1][:-1] >= least
    real = np.abs(diagonal(*seen))
    slots = np.array([floor_of(p, width) for p in prices])
    slots -= slots.min()
    size = int(slots.max()) + 1
    more, same, among = np.zeros(size - 1), np.zeros(size - 1), np.zeros(size - 1)
    _, one, group = np.unique(np.arange(len(buys)) if orders is None else orders, return_index=True, return_inverse=True)
    sides = buys[one]
    chance = np.zeros(len(RATIOS))
    tried = 0
    limits = [(r - 1) / (r + 1) for r in RATIOS]
    for _ in range(DRAWS):
        mixed = rng.permutation(sides)[group]
        a, v = np.bincount(slots, usdt * mixed, size), np.bincount(slots, usdt * ~mixed, size)
        drawn, kept = np.abs(diagonal(a, v)), a[1:] + v[:-1] >= least
        # Une case n'est observée que si elle est assez remplie : elle n'est comparée qu'aux tirages où elle l'est aussi.
        among += kept
        more += kept & (drawn > real + 1e-12)
        same += kept & (np.abs(drawn - real) <= 1e-12)
        tried += int(kept.sum())
        chance += [(drawn[kept] >= x - 1e-12).sum() for x in limits]
    ranks = (more + rng.random(size - 1) * (same + 1)) / (among + 1)
    return {
        "cells": int(held.sum()), "ranks": ranks[held], "over": [int((real[held] >= x - 1e-12).sum()) for x in limits],
        "chance_cells": tried, "chance_over": chance,
    }  # fmt: skip


def footprints(flow: Flow, unit: float, start_ms: int, end_ms: int, least: float, seed: int = 1) -> dict:
    """Pour chaque largeur : part des cases au-delà de chaque rapport, la même part sous le hasard, et part des cases rares (5 %)."""
    times, out = [row[1] for row in flow.fills], {}
    for step in STEPS:
        rng, cells, over, tried, by_chance, ranks, refused = np.random.default_rng(seed), 0, np.zeros(len(RATIOS)), 0, np.zeros(len(RATIOS)), [], 0
        for start in range(start_ms, end_ms - BAR_MS + 1, BAR_MS):
            fills = flow.fills[bisect_left(times, start) : bisect_left(times, start + BAR_MS)]
            if not flow.trades.known(start, start + BAR_MS):
                refused += 1
                continue
            if len({floor_of(f[3], unit * step) for f in fills}) < 2:
                continue
            found = bar([f[3] for f in fills], [f[4] for f in fills], [bool(f[5]) for f in fills], unit * step, least, rng, [2 * f[1] + f[5] for f in fills])
            cells, tried = cells + found["cells"], tried + found["chance_cells"]
            over, by_chance = over + found["over"], by_chance + found["chance_over"]
            ranks.append(found["ranks"])
        rare = np.concatenate(ranks) if ranks else np.array([])
        out[step] = {
            "cells": cells, "refused_bars": refused, "rare": float((rare <= ALARM).mean()) if cells else None,
            "ratios": {str(r): [over[k] / cells if cells else None, by_chance[k] / tried if tried else None] for k, r in enumerate(RATIOS)},
        }  # fmt: skip
    return out


def top(row: list | None) -> float | None:
    """(achat − vente) / (achat + vente) au meilleur prix, en USDT."""
    if not usable(row) or row[5] + row[7] <= 0:
        return None
    return (row[5] - row[7]) / (row[5] + row[7])


def band(row: list | None, unit: float, bps: float) -> float | None:
    """Même part, à moins de ``bps`` du milieu. Une tranche à cheval ou une bande non couverte : ``None``, pas un côté vide.

    La bande est arrondie vers l'intérieur à des tranches entières ; en dessous de deux tranches par côté, elle n'est pas donnée."""
    if not usable(row):
        return None
    mid, first = middle(row), row[10]
    low, high = -floor_of(-mid * (1 - bps / 1e4), unit), floor_of(mid * (1 + bps / 1e4), unit)
    center = floor_of(mid, unit)
    if low < first or high > first + len(row[11]) or center - low < 2 or high - center - 1 < 2:
        return None
    bought, sold = sum(row[11][low - first : center + 1 - first]), sum(row[12][center - first : high - first])
    return (bought - sold) / (bought + sold) if bought + sold else None


def by_second(flow: Flow, start_ms: int, end_ms: int, of) -> list[float | None]:
    """Une valeur par seconde de relevé ; une seconde sans carnet frais reste ``None``."""
    out: list[float | None] = [None] * ((end_ms - start_ms) // 1000)
    for row in flow.books:
        at = (row[1] - start_ms) // 1000
        if 0 <= at < len(out):
            out[at] = of(row)
    return out


def persistence(values: list[float | None]) -> dict:
    """Courbe d'autocorrélation, sans seuil. ``unchanged`` : part des secondes où rien n'a bougé, qui gonflent la courbe."""
    pairs = [(a, b) for a, b in zip(values, values[1:]) if None not in (a, b)]
    return {
        "known": sum(v is not None for v in values) / len(values) if values else None,
        "unchanged": sum(a == b for a, b in pairs) / len(pairs) if pairs else None,
        "autocorrelation": {lag: stats.autocorrelation(values, lag) for lag in LAGS_S}, "effective": stats.effective(values),
    }  # fmt: skip


def lifetimes(values: list[float | None]) -> dict:
    """Secondes entre l'apparition d'un sens et son premier passage par zéro ou à l'opposé.

    ``cut`` : durées dont le début ou la fin n'a pas été vu ; elles sont comptées, jamais mélangées aux autres."""
    lives, cut, since, sign, whole = [], 0, 0, 0, False
    for n, value in enumerate(values):
        now = None if value is None else (value > 0) - (value < 0)
        if now == sign and now is not None:
            continue
        if sign:
            if now is None or not whole:
                cut += 1
            else:
                lives.append(n - since)
        whole = now is not None and n > 0 and values[n - 1] is not None
        since, sign = n, now or 0
    cut += bool(sign)
    return {"ended": len(lives), "cut": cut, "p50_s": float(np.median(lives)) if lives else None, "p90_s": float(np.quantile(lives, 0.9)) if lives else None}


def report(root: Path, symbol: str, start_ms: int, end_ms: int, least: float = 1_000.0) -> dict:
    unit, found = flows(root, symbol, start_ms, end_ms)
    out = {}
    for venue, flow in sorted(found.items()):
        best = by_second(flow, start_ms, end_ms, top)
        out[venue] = {
            "footprint": footprints(flow, unit, start_ms, end_ms, least), "top": persistence(best), "top_life": lifetimes(best),
            "bands": {bps: persistence(by_second(flow, start_ms, end_ms, lambda row, b=bps: band(row, unit, b))) for bps in BANDS_BPS},
        }  # fmt: skip
    return {"schema": "f04-desequilibres/1", "symbol": symbol, "start_ms": start_ms, "end_ms": end_ms, "unit": unit, "least_usdt": least, "venues": out}


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])), ensure_ascii=False, indent=1))
