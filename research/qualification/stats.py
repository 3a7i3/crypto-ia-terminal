"""Outils statistiques des familles F03 à F08. Chacun répond à un défaut précis des séries de marché :

- ``blocks`` : des secondes voisines se ressemblent, donc un intervalle qui les suppose indépendantes est trop étroit ;
- ``shifted`` : deux séries lisses paraissent liées par hasard ; décaler l'une garde sa mémoire et casse le lien ;
- ``holm`` : vingt essais à 5 % donnent un faux positif en moyenne ;
- ``effective`` : ce que valent n points dépendants, en points indépendants.

Trop peu de données rend ``None``, jamais un intervalle rassurant.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np

ENOUGH_BLOCKS = 10  # en dessous, un intervalle par blocs n'a pas de sens


def series(values: Sequence[float | None]) -> np.ndarray:
    """``None`` devient une absence, jamais zéro."""
    return np.array([math.nan if v is None else v for v in values], dtype=float)


def autocorrelation(values: Sequence[float | None], lag: int) -> float | None:
    """Corrélation de la série avec elle-même ``lag`` pas plus tard, sur les paires où les deux sont connues."""
    x = series(values)
    return correlation(x[:-lag], x[lag:]) if 0 < lag < len(x) else None


def correlation(x, y) -> float | None:
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    both = np.isfinite(x) & np.isfinite(y)
    x, y = x[both], y[both]
    if len(x) < 3 or np.ptp(x) == 0 or np.ptp(y) == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def slope(x, y) -> float | None:
    """Pente des moindres carrés de ``y`` sur ``x``, avec ordonnée libre."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if len(x) < 3 or np.ptp(x) == 0:
        return None
    x = x - x.mean()
    return float((x * (y - y.mean())).sum() / (x * x).sum())


def effective(values: Sequence[float | None]) -> float | None:
    """Taille effective : ``n / (1 + 2 Σ ρ)``, somme arrêtée à la première autocorrélation négative ou nulle."""
    x = series(values)
    n = int(np.isfinite(x).sum())
    if n < 10:
        return None
    total = 0.0
    for lag in range(1, len(x) // 4):
        rho = autocorrelation(x, lag)
        if rho is None or rho <= 0:
            break
        total += rho
    return n / (1 + 2 * total)


def blocks(columns: Sequence, stat: Callable, size: int, draws: int = 1000, seed: int = 1, level: float = 0.95) -> dict:
    """Intervalle par blocs circulaires de ``size`` points : les colonnes sont tirées ensemble, dans leur ordre."""
    arrays = [np.asarray(column, dtype=float) for column in columns]
    n = len(arrays[0])
    out = {"value": stat(*arrays), "low": None, "high": None, "n": n, "blocks": n // size if size else 0}
    if size < 1 or n // size < ENOUGH_BLOCKS or out["value"] is None:
        return out
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(draws, -(-n // size)))
    found = []
    for row in starts:
        at = ((row[:, None] + np.arange(size)) % n).ravel()[:n]
        value = stat(*(array[at] for array in arrays))
        if value is not None:
            found.append(value)
    if len(found) >= 0.95 * draws:
        tail = (1 - level) / 2
        out["low"], out["high"] = (float(v) for v in np.quantile(found, (tail, 1 - tail)))
    return out


def shifted(x, y, stat: Callable, least: int, draws: int = 999, seed: int = 1) -> float | None:
    """Probabilité d'un résultat au moins aussi grand, en valeur absolue, si ``x`` et ``y`` étaient sans lien.

    ``y`` tourne d'au moins ``least`` points : sa mémoire propre est gardée."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    seen, room = stat(x, y), len(x) - 2 * least
    if seen is None or room < 20:
        return None
    offsets = np.random.default_rng(seed).permutation(room)[:draws] + least
    values = [stat(x, np.roll(y, int(k))) for k in offsets]
    return (1 + sum(v is not None and abs(v) >= abs(seen) for v in values)) / (1 + len(values))


def holm(values: dict[str, float | None]) -> dict[str, float | None]:
    """Probabilités corrigées du nombre d'essais. Un essai impossible reste ``None``, sans alléger la correction des autres."""
    known = sorted((p, name) for name, p in values.items() if p is not None)
    out: dict[str, float | None] = dict.fromkeys(values)
    worst = 0.0
    for rank, (p, name) in enumerate(known):
        worst = max(worst, min(1.0, p * (len(values) - rank)))
        out[name] = worst
    return out


def spread_of(errors: Sequence[float]) -> dict:
    """Répartition d'écarts : médiane, P95, P99, maximum, en valeur absolue."""
    if not len(errors):
        return {"n": 0, "p50": None, "p95": None, "p99": None, "max": None}
    x = np.abs(np.asarray(errors, dtype=float))
    return {"n": len(x), **{f"p{q}": float(np.quantile(x, q / 100)) for q in (50, 95, 99)}, "max": float(x.max())}
