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
    REFERENCE_WINDOWS,
    REASONS,
    SAME_HOUR_OFFSETS,
    SAME_HOUR_WINDOWS,
    SCHEMA,
    USUAL_BOUND,
    VENUE_NAMES,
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


def candles(data) -> dict[int, tuple]:
    if not isinstance(data, dict) or not isinstance(data.get("time"), list):
        raise SourceInvalid("bougies")
    times, columns = data["time"], [data.get(name) for name in COLUMNS]
    if any(not isinstance(c, list) or len(c) != len(times) for c in columns):
        raise SourceInvalid("colonnes")
    out: dict[int, tuple] = {}
    for at, *values in zip(times, *columns):
        if type(at) is not int or at in out:
            raise SourceInvalid("heure")
        out[at] = checked(tuple(map(_decimal, values)))
    return out


def checked(bar: tuple) -> tuple:
    if len(bar) != len(COLUMNS):
        raise SourceInvalid("colonnes")
    o, h, low, c, vol, amount = bar
    if not 0 < low <= min(o, c) <= max(o, c) <= h or vol < 0 or amount < 0:
        raise SourceInvalid("valeurs")
    return bar


def is_usdt(candle: tuple, size) -> bool:
    _, high, low, _, vol, amount = candle
    base = vol * size
    return base * low * (1 - _TOLERANCE) <= amount <= base * high * (1 + _TOLERANCE)


def habit(amounts: list) -> tuple[Decimal, Decimal]:
    """``(volume habituel à cette heure, médiane des 7 jours)`` ; ``amounts`` va du plus ancien au quart d'heure observé.

    L'habitude à cette heure est bornée par la médiane des 7 jours : un actif qui vient de changer de régime
    (volume × 20 depuis trois jours) n'a pas d'habitude horaire et ferait un faux premier."""
    week = median(amounts[-1 - REFERENCE_WINDOWS : -1])
    same_hour = median(amounts[-1 - back] for back in SAME_HOUR_OFFSETS)
    return min(max(same_hour, week / USUAL_BOUND), week * USUAL_BOUND), week


def _measured(volume: Decimal, amounts: list) -> dict:
    usual, week = habit(amounts)
    return {
        "volume_usdt": format(volume, "f"),
        "usual_usdt": format(usual, "f"),
        "median_7d_usdt": format(week, "f"),
    }


def add_up(parts: dict) -> tuple[dict | None, list, list, str | None]:
    """Additionne les exchanges d'une même crypto : ``(total, exchanges, écartés, motif)``.

    ``parts`` : ``{(exchange, contrat): lecture}`` ; une lecture porte ``reason`` ou bien ``amounts``, ``price`` (dernière
    clôture par unité de crypto). Le même jeu d'exchanges sert au volume et à l'habitude : une panne ne crée donc
    jamais une fausse baisse. L'exchange au plus fort volume des 7 jours fait référence pour le prix ; un prix à plus
    de 20 % du sien désigne un autre actif, ou un marché décroché, et sort de l'addition.
    """
    out = [_out(key, part["reason"]) for key, part in parts.items() if part["reason"]]
    good = {key: part["amounts"] for key, part in parts.items() if not part["reason"]}
    week = {key: habit(amounts)[1] for key, amounts in good.items()}
    kept: dict = {}
    for key in sorted(good, key=lambda k: (-week[k], VENUE_NAMES.index(k[0]), k[1])):
        lead = next(iter(kept), key)
        if any(key[0] == other[0] for other in kept):
            out.append(_out(key, "DUPLICATE"))
        elif abs(parts[key]["price"] / parts[lead]["price"] - 1) > PRICE_GAP:
            out.append(_out(key, "PRICE_MISMATCH"))
        else:
            kept[key] = good[key]
    out.sort(key=lambda item: (item["venue"], item["contract"]))
    if not kept:
        return None, [], out, min((item["reason"] for item in out), key=REASONS.index)
    amounts = [sum(values) for values in zip(*kept.values())]
    total, seven = _measured(amounts[-1], amounts), habit(amounts)[1]
    if seven == 0:
        return None, [], out, "MEDIAN_ZERO"
    if seven < FLOOR_USDT:
        return None, [], out, "BELOW_FLOOR"
    entries = [_entry(key, values, amounts[-1]) for key, values in kept.items()]
    entries.sort(key=lambda item: (-Decimal(item["volume_usdt"]), item["venue"]))
    return total, entries, out, None


PRICE_GAP = Decimal("0.2")


def _out(key: tuple, reason: str) -> dict:
    return {"venue": key[0], "contract": key[1], "reason": reason}


def _entry(key: tuple, amounts: list, total: Decimal) -> dict:
    """Part d'un exchange. ``rank`` est posé à la publication ; ``0`` marque ici un volume habituel suffisant."""
    out = {"venue": key[0], "contract": key[1], **_measured(amounts[-1], amounts)}
    ranked = Decimal(out["median_7d_usdt"]) >= FLOOR_USDT
    return {
        **out,
        "rank": 0 if ranked else None,
        "multiple": float(ratio(out)) if ranked else None,
        "share_pct": float(amounts[-1] / total * 100) if total else 0.0,
    }


def same_trades(minutes: tuple, quarter: tuple, wide: bool) -> bool:
    """Les minutes redonnent-elles le quart d'heure ? Bougies ``(open, high, low, close, montant)``.

    Même clôture, même montant, mêmes extrêmes. L'ouverture n'est pas comparée : OKX et KuCoin en publient parfois deux,
    selon la durée de la bougie. Avec ``wide``, l'étendue des minutes peut seulement contenir celle du quart d'heure."""
    if wide:
        prices = minutes[2] <= quarter[2] and quarter[1] <= minutes[1] and minutes[3] == quarter[3]
    else:
        prices = minutes[1:4] == quarter[1:4]
    return prices and abs(minutes[4] - quarter[4]) <= max(minutes[4], quarter[4]) * _TOLERANCE


def minute_closes(minutes: dict, start_ms: int, observed: tuple, silent=False, wide=False) -> tuple[list, bool]:
    """Quinze clôtures (``None`` = minute absente) et la preuve qu'elles redonnent le quart d'heure.

    Avec ``silent``, l'exchange ne publie rien pour une minute sans échange : son prix reste celui d'avant."""
    rows = [minutes.get(start_ms // 1000 + 60 * i) for i in range(WINDOW_MINUTES)]
    if silent and any(rows):
        last = observed[0]
        for i, item in enumerate(rows):
            rows[i] = item or (last, last, last, last, Decimal(0), Decimal(0))
            last = rows[i][3]
    closes = [None if r is None else float(r[3]) for r in rows]
    if None in rows:
        return closes, False
    drawn = (rows[0][0], max(r[1] for r in rows), min(r[2] for r in rows), rows[-1][3], sum(r[5] for r in rows))
    return closes, same_trades(drawn, (*observed[:4], observed[5]), wide)


def excluded(asset: str, reason: str, left_out: list) -> dict:
    return {**dict.fromkeys(_NUMBERS), **_names(asset), "closes": [], "venues": [], "left_out": left_out,
            "status": "EXCLUDED", "reason": reason}  # fmt: skip


def ranked(asset: str, total: dict, entries: list, left_out: list, lead: dict, observed: tuple, closes: list) -> dict:
    """Ligne classée. Variation = clôture / ouverture − 1 ; amplitude = plus haut / plus bas − 1, sur ``lead``."""
    o, high, low, c = observed[:4]
    mexc = [item["contract"] for item in entries if item["venue"] == "MEXC"]
    return {
        **dict.fromkeys(_NUMBERS),
        **_names(asset),
        **total,
        "multiple": float(ratio(total)),
        "change_pct": float((c / o - 1) * 100),
        "open": float(o),
        "closes": list(closes),
        "observation": {"kind": "price_range", "pct": float((high / low - 1) * 100)},
        "lead": lead,
        "venues": entries,
        "left_out": left_out,
        "positions": mexc[0] if mexc else None,  # seul MEXC est relevé pour les positions ouvertes
        "status": "RANKED",
        "reason": None,
    }


_NUMBERS = ("rank", "multiple", "volume_usdt", "usual_usdt", "median_7d_usdt", "price", "change_pct", "open",
            "observation", "lead", "positions")  # fmt: skip


def _names(asset: str) -> dict:
    return {"symbol": f"{asset}_USDT", "base": asset, "quote": "USDT"}


def _priced(item: dict, latest: dict) -> dict | None:
    """Prix de l'exchange de référence, ramené à une unité de la crypto. Sans prix nouveau, l'ancien garde son heure."""
    old, lead = item["price"], item["lead"]
    if lead is None:
        return None
    new = latest.get((lead["venue"], lead["contract"]))
    if new is None or old is not None and new[1] < old["observed_ms"]:
        return old
    return {"value": format(new[0] / lead["per"], "f"), "observed_ms": new[1]}


def publication(rows: list, latest: dict, start_ms: int, generated_ms: int, venues: list) -> dict:
    """Classe les lignes, puis chaque exchange à part, et pose les prix."""
    placed = []
    for item in sorted(rows, key=sort_key):
        rank = len(placed) + 1 if item["status"] == "RANKED" else None
        placed.append({**item, "rank": rank, "price": _priced(item, latest)})
    counts = {}
    for name in VENUE_NAMES:
        own = [
            (ratio(entry), row, i)
            for row in placed
            for i, entry in enumerate(row["venues"])
            if entry["venue"] == name and entry["rank"] is not None
        ]
        own.sort(key=lambda found: (-found[0], found[1]["symbol"]))
        for rank, (_, row, i) in enumerate(own, 1):
            row["venues"] = [{**e, "rank": rank} if j == i else e for j, e in enumerate(row["venues"])]
        counts[name] = len(own)
    return {
        "schema": SCHEMA,
        "product": "PERP",
        "window": {"start_ms": start_ms, "end_ms": start_ms + WINDOW_MS, "minutes": WINDOW_MINUTES},
        "reference_windows": REFERENCE_WINDOWS,
        "same_hour_windows": SAME_HOUR_WINDOWS,
        "floor_usdt": FLOOR_USDT,
        "generated_ms": generated_ms,
        "coverage": coverage(placed, sum(item["unclassified"] for item in venues)),
        "venues": [{**item, "ranked": counts[item["venue"]]} for item in venues],
        "rows": placed,
    }
