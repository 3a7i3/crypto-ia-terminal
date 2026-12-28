"""F07 : écarts, corrélations et précédence entre exchanges, à l'heure de chaque exchange.

Usage : ``python -m research.qualification.f07_relations CARNETS BTC_USDT DEBUT_MS FIN_MS`` (copie de l'historique).

Deux carnets lus à des instants différents fabriquent un écart et effacent un lien. Une paire non synchrone est donc refusée avec
son motif. Le comptant n'est pas collecté : ``F07-M05`` n'est pas mesurable ici.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from . import stats
from .flux import AsOf, Flow, flows, middle

APART_MS = 500  # écart d'heure admis entre deux carnets ; borne technique, pas un seuil validé
STEPS_S = (1, 5, 10, 30, 60)
LAGS = 5
BLOCK_S = 60
REFERENCE = "OKX"


def pairs(one: Flow, other: Flow, start_ms: int, end_ms: int, apart_ms: int = APART_MS) -> dict:
    """Écart de prix à chaque seconde, en points de base du second. Les refus sont comptés par motif."""
    left, right = AsOf(one.fresh()), AsOf(other.fresh())
    gaps, apart, refused = [], [], {"carnet absent ou périmé": 0, "non synchrone": 0}
    for at in range(start_ms, end_ms, 1000):
        a, b = left.at(at), right.at(at)
        if a is None or b is None:
            refused["carnet absent ou périmé"] += 1
        elif abs(a[3] - b[3]) > apart_ms:
            refused["non synchrone"] += 1
        else:
            gaps.append((middle(a) / middle(b) - 1) * 1e4)
            apart.append(abs(a[3] - b[3]))
    q = np.quantile(gaps, (0.05, 0.5, 0.95)) if gaps else (None,) * 3
    return {
        "pairs": len(gaps), "refused": refused, "gap_p5_bps": _round(q[0]), "gap_p50_bps": _round(q[1]), "gap_p95_bps": _round(q[2]),
        "apart_p50_ms": float(np.median(apart)) if apart else None,
    }  # fmt: skip


def _round(value) -> float | None:
    return None if value is None else round(float(value), 4)


def grid(flow: Flow, start_ms: int, end_ms: int, seconds: int) -> np.ndarray:
    """Variations du milieu, en points de base, sur une grille commune. Carnet absent à un bout : ``nan``."""
    books = AsOf(flow.fresh())
    found = [books.at(at) for at in range(start_ms, end_ms + 1, seconds * 1000)]
    prices = np.array([np.nan if row is None else middle(row) for row in found])
    return (prices[1:] / prices[:-1] - 1) * 1e4


def hayashi(one: Flow, other: Flow) -> float | None:
    """Corrélation de Hayashi et Yoshida (2005) : chaque variation est liée à toutes celles qui la chevauchent, sans grille.

    Elle évite de confondre des relevés décalés avec une absence de lien. Le bruit du dernier chiffre du prix la rabaisse encore."""
    (at, x), (bt, y) = _moves(one), _moves(other)
    if len(x) < 30 or len(y) < 30:
        return None
    total = np.concatenate([[0.0], np.cumsum(y)])
    first = np.searchsorted(bt[1:], at[:-1], side="right")  # première variation de y finie après le début de celle de x
    last = np.searchsorted(bt[:-1], at[1:], side="left")  # première variation de y commencée après la fin de celle de x
    size = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * (total[np.maximum(last, first)] - total[first])).sum() / size) if size else None


def _moves(flow: Flow) -> tuple[np.ndarray, np.ndarray]:
    prices: dict[int, float] = {row[3]: middle(row) for row in flow.fresh()}
    times = np.array(sorted(prices))
    values = np.log([prices[t] for t in times]) if len(times) else np.array([])
    return times, np.diff(values)


def asymmetry(columns: np.ndarray) -> float | None:
    """Lien de ``x`` avec la suite de ``y``, moins le lien de ``y`` avec la suite de ``x``. Positif : ``x`` bouge avant."""
    ahead = [stats.correlation(columns[0][:-k], columns[1][k:]) for k in range(1, LAGS + 1)]
    behind = [stats.correlation(columns[0][k:], columns[1][:-k]) for k in range(1, LAGS + 1)]
    return sum(ahead) - sum(behind) if None not in ahead and None not in behind else None


def clock_ms(one: Flow, other: Flow) -> float | None:
    """Incertitude, en ms, sur l'écart entre deux horloges d'exchange ; ``None`` sans sonde d'horloge dans l'historique."""
    bounds = [(max(row[3] for row in flow.clocks), min(row[4] for row in flow.clocks)) for flow in (one, other) if flow.clocks]
    if len(bounds) < 2 or any(low > high for low, high in bounds):
        return None  # bornes incompatibles : l'horloge a dérivé dans la période
    (a, b), (c, d) = bounds
    return float(max(abs(a - d), abs(b - c)))


def precedence(one: Flow, other: Flow, start_ms: int, end_ms: int) -> dict:
    """Un exchange bouge-t-il avant l'autre ? Annoncé seulement si l'intervalle exclut zéro et si l'horloge est assez sûre.

    La résolution est d'une seconde : une avance plus courte ne se voit pas, et cela ne prouve pas son absence."""
    x, y = grid(one, start_ms, end_ms, 1), grid(other, start_ms, end_ms, 1)
    curve = {k: stats.correlation(x[: len(x) - k] if k >= 0 else x[-k:], y[k:] if k >= 0 else y[:k]) for k in range(-LAGS, LAGS + 1)}
    known = [k for k, v in curve.items() if v is not None]
    fit = stats.blocks([x, y], lambda a, b: asymmetry((a, b)), BLOCK_S, 300)
    clock = clock_ms(one, other)
    best = max(known, key=lambda k: abs(curve[k])) if known else None
    if clock is None:
        verdict = "NON JUGEABLE : horloge inconnue"
    elif fit["low"] is None:
        verdict = "NON JUGEABLE : trop peu de données"
    elif fit["low"] <= 0 <= fit["high"]:
        verdict = "AUCUNE PRÉCÉDENCE VUE"
    elif not best or abs(best) * 1000 <= clock:
        verdict = "ASYMÉTRIE SANS AVANCE MESURABLE"
    else:
        verdict = "PREMIER AVANT" if fit["value"] > 0 else "SECOND AVANT"
    return {"best_lag_s": best, "curve": curve, "asymmetry": fit["value"], "low": fit["low"], "high": fit["high"], "clock_ms": clock, "verdict": verdict}


def report(root: Path, symbol: str, start_ms: int, end_ms: int) -> dict:
    _, found = flows(root, symbol, start_ms, end_ms)
    base, out = found[REFERENCE], {}
    for venue, flow in sorted(found.items()):
        if venue == REFERENCE:
            continue
        links = {}
        for s in STEPS_S:
            x, y = grid(flow, start_ms, end_ms, s), grid(base, start_ms, end_ms, s)
            both = np.isfinite(x) & np.isfinite(y)
            links[s] = stats.blocks([x[both], y[both]], stats.correlation, max(1, BLOCK_S // s), 500)
        out[venue] = {"gap": pairs(flow, base, start_ms, end_ms), "grid": links, "hayashi": hayashi(flow, base), "precedence": precedence(flow, base, start_ms, end_ms)}
    return {"schema": "f07-relations/1", "symbol": symbol, "start_ms": start_ms, "end_ms": end_ms, "reference": REFERENCE, "venues": out}


def assets(series: dict[str, dict[int, float]], step: int, size: int) -> dict:
    """Corrélation des variations de plusieurs actifs, sur leurs instants communs qui se suivent : ``{(a, b): intervalle}``."""
    names, out = sorted(series), {}
    for n, a in enumerate(names):
        for b in names[n + 1 :]:
            at = [t for t in sorted(series[a].keys() & series[b].keys()) if t - step in series[a] and t - step in series[b]]
            x, y = (np.array([np.log(series[k][t] / series[k][t - step]) for t in at]) for k in (a, b))
            out[f"{a}/{b}"] = stats.blocks([x, y], stats.correlation, size, 500) if at else {"value": None, "low": None, "high": None}
    return out


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])), ensure_ascii=False, indent=1))
