"""Calcul pur du Scanner Radar : ni réseau, ni horloge, ni fichier.

Une bougie est un tuple ``(open, high, low, close, vol, amount)`` de ``Decimal`` rangé par heure
d'ouverture en secondes. ``amount`` est le volume échangé en USDT ; il n'est admis que s'il tient
entre ``vol × contractSize × low`` et ``vol × contractSize × high``.
"""

from __future__ import annotations

from decimal import Decimal
from statistics import median

from .contract import (
    FLOOR_USDT,
    HISTORY_WINDOWS,
    REFERENCE_WINDOWS,
    SAME_HOUR_OFFSETS,
    SAME_HOUR_WINDOWS,
    SCHEMA,
    USUAL_BOUND,
    WINDOW_MINUTES,
    WINDOW_MS,
    coverage,
    ratio,
    sort_key,
)

WINDOW_S = WINDOW_MS // 1000
SETTLE_MS = 15_000  # délai laissé à MEXC pour publier la bougie qui vient de fermer
COLUMNS = ("open", "high", "low", "close", "vol", "amount")
TRADFI_LABEL = "mc-trade-zone-tradfi"
_TOLERANCE = Decimal("0.000001")  # arrondis d'affichage de la source, mesurés à 0 sur 66 150 bougies


class SourceInvalid(ValueError):
    """Réponse reçue mais inutilisable ; aucune valeur n'en est tirée."""


def last_closed_window(now_ms: int) -> tuple[int, int]:
    end = (now_ms - SETTLE_MS) // WINDOW_MS * WINDOW_MS
    return end - WINDOW_MS, end


def _decimal(value) -> Decimal:
    if type(value) is int:
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise SourceInvalid("nombre")
    return value


def universe(contracts) -> tuple[dict, int]:
    """Perpétuels crypto en USDT ouverts à l'échange : ``{symbole: contractSize}``.

    Un contrat sans champ d'étiquettes ne peut pas être distingué du TradFi : il est compté à part.
    """
    if not isinstance(contracts, list):
        raise SourceInvalid("contrats")
    kept, unclassified = {}, 0
    for item in contracts:
        if not isinstance(item, dict) or not isinstance(item.get("symbol"), str):
            raise SourceInvalid("contrat")
        if (item.get("quoteCoin"), item.get("settleCoin")) != ("USDT", "USDT"):
            continue
        if item.get("state") != 0 or item.get("isHidden") is True:
            continue
        labels = item.get("conceptPlate")
        if not isinstance(labels, list):
            unclassified += 1
        elif TRADFI_LABEL not in labels:
            kept[item["symbol"]] = item.get("contractSize")
    return kept, unclassified


def candles(data) -> dict[int, tuple]:
    if not isinstance(data, dict) or not isinstance(data.get("time"), list):
        raise SourceInvalid("bougies")
    times, columns = data["time"], [data.get(name) for name in COLUMNS]
    if any(not isinstance(c, list) or len(c) != len(times) for c in columns):
        raise SourceInvalid("colonnes")
    out: dict[int, tuple] = {}
    for at, *values in zip(times, *columns):
        o, h, low, c, vol, amount = map(_decimal, values)
        if type(at) is not int or at in out:
            raise SourceInvalid("heure")
        if not 0 < low <= min(o, c) <= max(o, c) <= h or vol < 0 or amount < 0:
            raise SourceInvalid("valeurs")
        out[at] = (o, h, low, c, vol, amount)
    return out


def _is_usdt(candle: tuple, size) -> bool:
    _, high, low, _, vol, amount = candle
    base = vol * size
    return base * low * (1 - _TOLERANCE) <= amount <= base * high * (1 + _TOLERANCE)


def assess(quarters: dict, start_ms: int, contract_size) -> tuple[tuple | None, str | None]:
    """``((volume habituel à cette heure, médiane des 7 jours), None)`` ou ``(None, motif)``.

    Le premier donne le multiple, la seconde l'entrée au classement. Une fenêtre absente n'est jamais
    un volume nul. L'habitude à cette heure est bornée par la médiane des 7 jours : un actif qui vient de changer
    de régime (volume × 20 depuis trois jours) n'a pas d'habitude horaire et ferait un faux premier."""
    start = start_ms // 1000
    observed = quarters.get(start)
    if observed is None:
        return None, "WINDOW_INCOMPLETE"
    past = [quarters.get(start - WINDOW_S * i) for i in range(1, HISTORY_WINDOWS + 1)]
    if None in past:
        return None, "HISTORY_SHORT"
    if type(contract_size) is int:
        contract_size = Decimal(contract_size)
    if not isinstance(contract_size, Decimal) or not contract_size > 0:
        return None, "UNIT_UNKNOWN"
    if not all(_is_usdt(c, contract_size) for c in (observed, *past)):
        return None, "UNIT_UNKNOWN"
    week = median(c[5] for c in past[:REFERENCE_WINDOWS])
    if week == 0:
        return None, "MEDIAN_ZERO"
    if week < FLOOR_USDT:
        return None, "BELOW_FLOOR"
    same_hour = median(past[i - 1][5] for i in SAME_HOUR_OFFSETS)
    usual = min(max(same_hour, week / USUAL_BOUND), week * USUAL_BOUND)
    return (usual, week), None


def minute_closes(minutes: dict, start_ms: int, observed: tuple) -> tuple[list, bool]:
    """Quinze clôtures (``None`` = minute absente) et la preuve qu'elles redonnent le quart d'heure :
    même volume, même ouverture, même plus haut, même plus bas, même clôture."""
    rows = [minutes.get(start_ms // 1000 + 60 * i) for i in range(WINDOW_MINUTES)]
    closes = [None if r is None else float(r[3]) for r in rows]
    if None in rows:
        return closes, False
    drawn = (rows[0][0], max(r[1] for r in rows), min(r[2] for r in rows), rows[-1][3])
    if drawn != observed[:4]:
        return closes, False
    gap = abs(sum(r[5] for r in rows) - observed[5])
    return closes, gap <= observed[5] * _TOLERANCE


def row(symbol: str, reason: str | None = None, *, usual=None, observed=None, closes=()) -> dict:
    """Ligne publiée ; ``usual`` vient de ``assess``.

    Variation = clôture / ouverture − 1 ; amplitude = plus haut / plus bas − 1.
    """
    base, quote = symbol.split("_")
    change = spread = None
    if observed is not None:
        o, high, low, c = observed[:4]
        change = float((c / o - 1) * 100)
        spread = {"kind": "price_range", "pct": float((high / low - 1) * 100)}
    ranked = reason is None
    out = {
        "symbol": symbol,
        "base": base,
        "quote": quote,
        "rank": None,
        "multiple": None,
        "volume_usdt": format(observed[5], "f") if ranked else None,
        "usual_usdt": format(usual[0], "f") if ranked else None,
        "median_7d_usdt": format(usual[1], "f") if ranked else None,
        "price": None,
        "change_pct": change,
        "open": float(observed[0]) if ranked else None,
        "closes": list(closes),
        "observation": spread,
        "status": "EXCLUDED" if reason else "RANKED",
        "reason": reason,
    }
    return {**out, "multiple": float(ratio(out))} if ranked else out


def prices(tickers, now_ms: int) -> dict:
    """Dernier prix de chaque contrat avec l'heure donnée par MEXC ; un prix sans heure est écarté."""
    if not isinstance(tickers, list):
        raise SourceInvalid("prix")
    out = {}
    for item in tickers:
        if not isinstance(item, dict):
            raise SourceInvalid("prix")
        value, at = item.get("lastPrice"), item.get("timestamp")
        if type(value) is int:
            value = Decimal(value)
        if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
            continue
        if type(at) is int and 0 < at <= now_ms + 5_000:
            out[item.get("symbol")] = {"value": format(value, "f"), "observed_ms": at}
    return out


def publication(rows: list, latest: dict, start_ms: int, generated_ms: int, unclassified: int) -> dict:
    """Classe les lignes et pose les prix. Sans prix nouveau, l'ancien reste avec son heure."""
    placed = []
    for item in sorted(rows, key=sort_key):
        old, new = item["price"], latest.get(item["symbol"])
        keep_new = new is not None and (old is None or new["observed_ms"] >= old["observed_ms"])
        rank = len(placed) + 1 if item["status"] == "RANKED" else None
        placed.append({**item, "rank": rank, "price": new if keep_new else old})
    return {
        "schema": SCHEMA,
        "venue": "MEXC",
        "product": "PERP",
        "window": {"start_ms": start_ms, "end_ms": start_ms + WINDOW_MS, "minutes": WINDOW_MINUTES},
        "reference_windows": REFERENCE_WINDOWS,
        "same_hour_windows": SAME_HOUR_WINDOWS,
        "floor_usdt": FLOOR_USDT,
        "generated_ms": generated_ms,
        "coverage": coverage(placed, unclassified),
        "rows": placed,
    }
