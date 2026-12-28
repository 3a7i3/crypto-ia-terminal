"""F05 : écart, coût pour un montant, concentration et murs, d'après les carnets d'une seconde.

Usage : ``python -m research.qualification.f05_liquidite CARNETS BTC_USDT DEBUT_MS FIN_MS`` (copie de l'historique). Aucun ordre :
le coût porte sur des quantités affichées, que personne n'est obligé de servir.

L'historique range le carnet par tranches de prix. Le coût exact n'y est donc pas : il est encadré, et la part servie est dite.
"""

from __future__ import annotations

import json
import statistics
import sys
from bisect import bisect_right
from pathlib import Path

from observability.market_books.quality import STALE_MS

from .flux import Flow, flows, middle, usable

AMOUNTS = (1_000, 10_000, 100_000, 1_000_000)  # USDT
WALLS = (3, 4, 6)  # publiés ensemble : aucun n'est validé
NEXT_MS = 2_500  # au-delà, deux relevés ne se suivent plus
SLICE = 0.5  # les montants sont arrondis à l'USDT


def spread(row: list | None) -> float | None:
    """(vente − achat) / milieu, en points de base. Carnet absent, périmé ou croisé : ``None``."""
    return (row[6] - row[4]) / middle(row) * 1e4 if usable(row) else None


def levels(row: list, unit: float, buy: bool) -> list[tuple[float, float, float]]:
    """``(prix le plus favorable, le moins favorable, USDT)`` des offres rencontrées, de la meilleure à la pire.

    ``buy`` : l'ordre achète, donc mange les ventes. Le meilleur prix est connu seul ; le reste de sa tranche ne l'est pas."""
    best, amount = (row[6], row[7]) if buy else (row[4], row[5])
    out, left = [(best, best, float(amount))], float(amount)
    slices, edge = row[12] if buy else row[11], unit * 1e-3  # le meilleur prix est arrondi : il peut toucher la limite de sa tranche
    for n in range(len(slices)) if buy else range(len(slices) - 1, -1, -1):
        low, high, held = (row[10] + n) * unit, (row[10] + n + 1) * unit, float(slices[n])
        near, far = (max(low, best), max(high, best)) if buy else (min(high, best), min(low, best))
        if held <= 0 or (high < best - edge if buy else low > best + edge):
            continue
        taken = min(held, left)  # le meilleur prix est déjà compté
        left -= taken
        if held > taken:
            out.append((near, far, held - taken))
    return out


def cost(row: list | None, unit: float, usdt: float, buy: bool) -> dict:
    """Coût moyen contre le milieu, en points de base, demi-écart compris : ``low`` à ``high``.

    ``served`` : part du montant que les tranches connues suffisent à servir. Moins que tout : aucun coût, car le reste est
    inconnu et non gratuit."""
    if not usable(row):
        return {"low": None, "high": None, "served": None}
    left, soft, hard = usdt, 0.0, 0.0  # quantités obtenues au mieux et au pire
    for near, far, held in levels(row, unit, buy):
        taken = min(left, held)
        soft, hard, left = soft + taken / near, hard + taken / far, left - taken
        if left <= 0:
            break
    if left > SLICE:
        return {"low": None, "high": None, "served": 1 - left / usdt}
    mid, sign = middle(row), 1 if buy else -1
    done = usdt - max(left, 0)
    return {"low": sign * (done / soft / mid - 1) * 1e4, "high": sign * (done / hard / mid - 1) * 1e4, "served": 1.0}


def total(row: list | None, unit: float, usdt: float, buy: bool, fee_bps: float | None, funding_bps: float | None) -> dict:
    """Chaque terme à part. Un terme inconnu rend le total inconnu : il n'est pas compté pour zéro.

    ``funding_bps`` : financement attendu pendant la détention, positif s'il est payé ; ``0`` seulement si aucun règlement n'y tombe."""
    found, half = cost(row, unit, usdt, buy), spread(row)
    known = None not in (found["low"], half, fee_bps, funding_bps)
    beyond = [None if found[k] is None else found[k] - half / 2 for k in ("low", "high")]
    return {
        "fee_bps": fee_bps, "half_spread_bps": None if half is None else half / 2, "beyond_low_bps": beyond[0], "beyond_high_bps": beyond[1],
        "funding_bps": funding_bps, "served": found["served"],
        "total_low_bps": found["low"] + fee_bps + funding_bps if known else None,
        "total_high_bps": found["high"] + fee_bps + funding_bps if known else None,
    }  # fmt: skip


def concentration(slices: list[int]) -> float | None:
    """Indice de Herfindahl : 1 si une tranche tient tout, 1/n si n tranches se partagent également. Dépend de la largeur."""
    whole = sum(slices)
    return sum((v / whole) ** 2 for v in slices) if whole else None


def walls(flow: Flow, unit: float, buy: bool, times: float) -> dict:
    """Tranches valant au moins ``times`` fois la médiane des tranches non vides de leur côté : durée, et part exécutée de la baisse.

    Une tranche sortie de la zone connue, ou un relevé manquant, n'est pas une disparition : le mur est ``lost``."""
    alive: dict[int, tuple[int, int, int, float]] = {}  # tranche → début, dernier relevé, sa source, montant
    lives, shares, lost, before = [], [], 0, None
    fills = [row for row in flow.fills if bool(row[5]) != buy]  # un achat affiché est mangé par des ventes
    times_of = [row[1] for row in fills]
    for row in flow.books:
        if not usable(row):
            continue
        slices, first = row[11] if buy else row[12], row[10]
        held = [v for v in slices if v > 0]
        level = times * statistics.median(held) if held else None
        now = {first + n: float(v) for n, v in enumerate(slices) if level and v >= level}
        if before is not None and row[1] - before > NEXT_MS:
            lost, alive = lost + len(alive), {}
        for slot, (since, _, source, amount) in list(alive.items()):
            if slot in now:
                continue
            del alive[slot]
            if not first <= slot < first + len(slices):
                lost += 1
                continue
            lives.append((row[1] - since) / 1000)
            drop = amount - slices[slot - first]
            if drop > 0 and flow.trades.known(source, row[3]):
                near, far = slot * unit, (slot + 1) * unit
                eaten = sum(f[4] for f in fills[bisect_right(times_of, source) : bisect_right(times_of, row[3])] if near <= f[3] <= far)
                shares.append(min(1.0, eaten / drop))
        for slot, amount in now.items():
            alive[slot] = (alive[slot][0] if slot in alive else row[1], row[1], row[3], amount)
        before = row[1]
    return {
        "k": times, "ended": len(lives), "lost": lost + len(alive), "life_p50_s": _middle(lives), "under_3_s": _part(lives, lambda v: v < 3),
        "judged": len(shares), "eaten_p50": _middle(shares), "eaten_half": _part(shares, lambda v: v >= 0.5),
    }  # fmt: skip


def _middle(values):
    return statistics.median(values) if values else None


def _part(values, test):
    return sum(map(test, values)) / len(values) if values else None


def report(root: Path, symbol: str, start_ms: int, end_ms: int) -> dict:
    unit, found = flows(root, symbol, start_ms, end_ms)
    out = {}
    for venue, flow in sorted(found.items()):
        rows = [row for row in flow.books if usable(row)]
        costs = {}
        for usdt in AMOUNTS:
            seen = [cost(row, unit, usdt, True) for row in rows]
            full = [c for c in seen if c["low"] is not None]
            costs[usdt] = {"low": _middle([c["low"] for c in full]), "high": _middle([c["high"] for c in full]), "served_rows": _part(seen, lambda c: c["low"] is not None)}
        out[venue] = {
            "rows": len(flow.books), "usable": len(rows), "stale_ms": STALE_MS, "spread_bps": _middle([spread(row) for row in rows]),
            "buy_cost_bps": costs, "concentration": [_middle([v for row in rows if (v := concentration(row[k])) is not None]) for k in (11, 12)],
            "walls": [{"side": side, **walls(flow, unit, side == "buy", k)} for side in ("buy", "sell") for k in WALLS],
        }  # fmt: skip
    return {"schema": "f05-liquidite/1", "symbol": symbol, "start_ms": start_ms, "end_ms": end_ms, "unit": unit, "venues": out}


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])), ensure_ascii=False, indent=1))
