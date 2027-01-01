"""F08 : volatilité, tendance, accélération et compression en grandeurs continues, puis un état avec « indéterminé ».

Usage : ``python -m research.qualification.f08_regimes BOUGIES.json BTC_USDT`` (``{symbole: [[seconde, clôture]]}``, cinq minutes).

Hors ligne seulement : ni le détecteur d'``intelligence`` ni ``advisor_loop`` ne lisent ce module. Chaque grandeur est rangée dans son
propre passé, sans chevaucher la fenêtre jugée. Les limites de rang (20 et 80 %) sont proposées, pas validées.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

STEP_S = 300
SPANS = (24, 36, 48, 72, 96)  # durées jugées ensemble : 2 à 8 heures
PAST = 2016  # sept jours
LEAST = 576  # deux jours de comparaisons au moins
LOW, HIGH = 0.2, 0.8
AGREE = 0.8  # quatre durées sur cinq
UNSURE = "INDÉTERMINÉ"


def regular(rows: list[list], step: int = STEP_S) -> np.ndarray:
    """Clôtures à pas constant ; une bougie absente reste ``nan`` et casse les fenêtres qui la contiennent."""
    first = rows[0][0]
    out = np.full((rows[-1][0] - first) // step + 1, np.nan)
    for at, close in rows:
        if (at - first) % step:
            raise ValueError("bougie hors du pas")
        out[(at - first) // step] = close
    return out


def _sums(values: np.ndarray, n: int) -> np.ndarray:
    """Somme des ``n`` dernières valeurs, ``nan`` si l'une manque."""
    out = np.full(len(values), np.nan)
    if len(values) >= n:
        out[n - 1 :] = np.lib.stride_tricks.sliding_window_view(values, n).sum(axis=1)
    return out


def volatility(closes: np.ndarray, n: int) -> np.ndarray:
    """√Σr² sur ``n`` variations, en points de base. Dépend du pas : deux pas ne se comparent pas."""
    moves = np.diff(np.log(closes), prepend=np.nan)
    return np.sqrt(_sums(moves * moves, n)) * 1e4


def trend(closes: np.ndarray, n: int) -> np.ndarray:
    """Déplacement net sur chemin parcouru, signé : 1 pour une ligne droite. Un prix immobile n'a pas de tendance : 0."""
    moves = np.diff(closes, prepend=np.nan)
    net, way = _sums(moves, n), _sums(np.abs(moves), n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(way > 0, net / way, np.where(way == 0, 0.0, np.nan))


def compression(closes: np.ndarray, short: int, long: int) -> np.ndarray:
    """Volatilité courte sur longue, à durée égale : 1 si rien ne change, moins si le marché se resserre."""
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = volatility(closes, short) / volatility(closes, long) * np.sqrt(long / short)
    return np.where(np.isfinite(ratio), ratio, np.nan)


def speeds(closes: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """``z0`` et ``z1`` de ``ex_mkt_03.dynamique`` : deux durées qui se suivent, contre la médiane passée de même durée."""
    moves = np.full(len(closes), np.nan)
    moves[n:] = closes[n:] / closes[:-n] - 1
    usual = _past(np.abs(moves), 2 * n, lambda v, x: np.nanmedian(v))
    with np.errstate(invalid="ignore", divide="ignore"):
        after = np.where(usual > 0, moves / usual, np.nan)
        before = np.full(len(closes), np.nan)
        before[n:] = np.where(usual[n:] > 0, moves[:-n] / usual[n:], np.nan)
    return before, after


def _past(values: np.ndarray, gap: int, of) -> np.ndarray:
    """``of(passé, valeur)`` à chaque instant ; le passé s'arrête ``gap`` pas plus tôt, avant le début de la fenêtre jugée."""
    out = np.full(len(values), np.nan)
    for i in range(gap + LEAST, len(values)):
        if np.isfinite(values[i]):
            held = values[max(0, i - gap - PAST) : i - gap + 1]
            held = held[np.isfinite(held)]
            if len(held) >= LEAST:
                out[i] = of(held, values[i])
    return out


def rank(values: np.ndarray, gap: int) -> np.ndarray:
    """Place dans son propre passé, de 0 à 1 ; ex æquo pour moitié."""
    return _past(values, gap, lambda held, x: ((held < x).sum() + (held == x).sum() / 2) / len(held))


def votes(closes: np.ndarray, kind: str) -> np.ndarray:
    """Une ligne par durée : −1, 0, 1, ou ``nan``. ``agitation`` : calme, ordinaire, agité. ``direction`` : baisse, aucune, hausse."""
    out = []
    for n in SPANS:
        if kind == "agitation":
            place = rank(volatility(closes, n), n)
            vote = np.where(place >= HIGH, 1.0, np.where(place <= LOW, -1.0, 0.0))
        else:
            way = trend(closes, n)
            place = rank(np.abs(way), n)
            vote = np.where(place >= HIGH, np.sign(way), 0.0)
        out.append(np.where(np.isfinite(place), vote, np.nan))
    return np.array(out)


NAMES = {"agitation": {-1: "CALME", 0: "ORDINAIRE", 1: "AGITÉ"}, "direction": {-1: "BAISSE", 0: "AUCUNE", 1: "HAUSSE"}}


def states(found: np.ndarray, kind: str) -> tuple[list[str | None], np.ndarray]:
    """État et part des durées en accord. Sous ``AGREE`` : indéterminé. Une durée non mesurable : ``None``, jamais « calme »."""
    names, share = [], np.full(found.shape[1], np.nan)
    for i, column in enumerate(found.T):
        if not np.isfinite(column).all():
            names.append(None)
            continue
        vote, count = Counter(column.tolist()).most_common(1)[0]
        share[i] = count / len(column)
        names.append(NAMES[kind][int(vote)] if share[i] >= AGREE else UNSURE)
    return names, share


def lasting(names: list[str | None], share: np.ndarray, later: int = max(SPANS)) -> dict:
    """L'accord des durées dit-il si l'état durera ? Part des cas où l'état est le même ``later`` pas plus tard, sans recouvrement.

    ``chance`` : la même part si l'état futur était tiré au sort selon sa fréquence. Ce n'est pas une probabilité avant contrôle."""
    kept = [(a, b, s) for a, b, s in zip(names[::later], names[later::later], share[::later]) if a and b and a != UNSURE]
    often = Counter(b for _, b, _ in kept)
    out = {}
    for level in sorted({round(float(s), 1) for *_, s in kept}):
        rows = [(a, b) for a, b, s in kept if round(float(s), 1) == level]
        out[level] = {"n": len(rows), "same": sum(a == b for a, b in rows) / len(rows), "chance": sum(often[a] / len(kept) for a, _ in rows) / len(rows)}
    return out


def shaken(closes: np.ndarray, tick: float, kind: str, seed: int = 1) -> float | None:
    """Part des états changés quand chaque clôture bouge d'au plus un pas de prix. Critère du plan : moins de 5 %."""
    noise = np.random.default_rng(seed).integers(-1, 2, len(closes)) * tick
    one, other = states(votes(closes, kind), kind)[0], states(votes(closes + noise, kind), kind)[0]
    both = [(a, b) for a, b in zip(one, other) if a and b]
    return sum(a != b for a, b in both) / len(both) if both else None


def report(rows: list[list], tick: float) -> dict:
    closes, out = regular(rows), {}
    for kind in NAMES:
        names, share = states(votes(closes, kind), kind)
        known = [n for n in names if n]
        half = len(names) // 2
        out[kind] = {
            "known": len(known), "parts": {k: v / len(known) for k, v in sorted(Counter(known).items())},
            "changes_per_day": sum(a != b for a, b in zip(known, known[1:])) / (len(known) * STEP_S / 86_400),
            "changed_by_one_tick": shaken(closes, tick, kind),
            "lasting": {"first_half": lasting(names[:half], share[:half]), "second_half": lasting(names[half:], share[half:])},
        }  # fmt: skip
    ratio = rank(compression(closes, 12, 96), 96)
    before, after = speeds(closes, 12)
    out["now"] = {
        "volatility_bps_4h": _last(volatility(closes, 48)), "trend_4h": _last(trend(closes, 48)), "compression_rank": _last(ratio),
        "z0": _last(before), "z1": _last(after),
    }  # fmt: skip
    return {"schema": "f08-regimes/1", "candles": len(closes), "missing": int(np.isnan(closes).sum()), **out}


def _last(values: np.ndarray) -> float | None:
    return float(values[-1]) if len(values) and np.isfinite(values[-1]) else None


if __name__ == "__main__":
    candles = json.loads(Path(sys.argv[1]).read_bytes())[sys.argv[2]]
    print(json.dumps(report(candles, float(sys.argv[3]) if len(sys.argv) > 3 else 0.01), ensure_ascii=False, indent=1))
