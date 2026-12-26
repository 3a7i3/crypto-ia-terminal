"""EX-MKT-14 : volume en plus, propagation, cycle de vie et état du marché, tirés des volumes déjà gardés.

Fonction pure, sans réseau : elle décrit le classement publié et n'alimente aucune décision.
"""

from __future__ import annotations

from decimal import Decimal
from statistics import median

from observability.scanner_radar.contract import REFERENCE_WINDOWS, SAME_HOUR_OFFSETS, USUAL_BOUND, WINDOW_MS

SCHEMA = "market-signals/1"
UNUSUAL = 2  # repère d'affichage : au moins deux fois le volume habituel ; ni seuil de décision, ni signal
VENUE_USUAL_USDT = 1_000  # sous ce volume habituel par quart d'heure, le multiple d'un exchange ne veut rien dire
DAY = 96
RISING, FADING = Decimal("1.25"), Decimal("0.5")


def multiple_at(amounts: list, back: int) -> Decimal | None:
    """Multiple du quart d'heure situé ``back`` rangs avant le dernier.

    Les volumes gardés couvrent sept jours avant le dernier quart d'heure : plus on recule, plus la référence est
    courte, sans descendre sous six jours sur les dernières 24 h.
    """
    at = len(amounts) - 1 - back
    same = [amounts[at - off] for off in SAME_HOUR_OFFSETS if at >= off]
    week = amounts[max(0, at - REFERENCE_WINDOWS) : at]
    if amounts[at] is None or not same or None in same or None in week:
        return None
    seven = median(week)
    usual = min(max(median(same), seven / USUAL_BOUND), seven * USUAL_BOUND)
    return amounts[at] / usual if usual else None


def runs(history: list) -> list:
    """Suites de quarts d'heure inhabituels ``(premier, dernier)``, de la plus ancienne à la plus récente."""
    found: list = []
    for i, value in enumerate(history):
        if value is None or value < UNUSUAL:
            continue
        if found and found[-1][1] == i - 1:
            found[-1][1] = i
        else:
            found.append([i, i])
    return found


def phase(values: list) -> str:
    """``values`` : multiples de l'épisode en cours, du premier au dernier quart d'heure."""
    if len(values) == 1:
        return "NEW"
    if values[-1] >= values[-2] * RISING:
        return "RISING"
    return "FADING" if values[-1] <= max(values) * FADING else "STEADY"


def _episode(history: list, end_ms: int) -> dict | None:
    found = runs(history)
    if not found or found[-1][1] != len(history) - 1:
        return None
    first = found[-1][0]
    values = history[first:]
    top = max(range(len(values)), key=lambda i: values[i])
    return {
        "since_ms": end_ms - len(values) * WINDOW_MS,
        # Rien ne prouve le début si le quart d'heure d'avant est inconnu ou hors des 24 h.
        "since_known": first > 0 and history[first - 1] is not None,
        "quarters": len(values),
        "phase": phase(values),
        "peak": round(float(values[top]), 2),
        "peak_ms": end_ms - (len(values) - 1 - top) * WINDOW_MS,
    }


def _venue(part: dict, amounts: list, end_ms: int) -> dict:
    volume, usual = Decimal(part["volume_usdt"]), Decimal(part["usual_usdt"])
    out = {"venue": part["venue"], "state": "TOO_SMALL", "multiple": None, "since_ms": None}
    if usual < VENUE_USUAL_USDT:
        return out
    out |= {"state": "QUIET", "multiple": round(float(volume / usual), 2)}
    if volume >= usual * UNUSUAL:
        count = 1
        while count < DAY and (multiple_at(amounts, count) or 0) >= UNUSUAL:
            count += 1
        out |= {"state": "ACTIVE", "since_ms": end_ms - count * WINDOW_MS}
    return out


def spread(venues: list) -> str:
    """Étendue de l'activité entre les exchanges au volume habituel suffisant."""
    judged = [v for v in venues if v["state"] != "TOO_SMALL"]
    active = [v for v in judged if v["state"] == "ACTIVE"]
    if len(judged) < 2:
        return "UNKNOWN"
    if not active:
        return "NONE"
    return "ONE" if len(active) == 1 else "ALL" if len(active) == len(judged) else "SEVERAL"


def publication(radar: dict, book: dict) -> dict:
    """``book`` : ``{exchange: {contrat: lecture}}``, tel que gardé dans volumes.json."""
    end_ms = radar["window"]["end_ms"]
    ranked = [row for row in radar["rows"] if row["status"] == "RANKED"]
    assets = {}
    for row in ranked:
        held = {}
        for part in row["venues"]:
            entry = book[part["venue"]][part["contract"]]
            if entry["start"] * 1000 != radar["window"]["start_ms"]:
                raise ValueError("volumes d'un autre quart d'heure")
            held[part["venue"]] = [None if v in (None, False) else Decimal(v) for v in entry["amounts"]]
        total = [None if None in values else sum(values) for values in zip(*held.values())]
        history = [multiple_at(total, back) for back in range(DAY - 1, -1, -1)]
        venues = [_venue(part, held[part["venue"]], end_ms) for part in row["venues"]]
        assets[row["symbol"]] = {
            "excess_usdt": format(Decimal(row["volume_usdt"]) - Decimal(row["usual_usdt"]), "f"),
            "spread": spread(venues),
            "venues": venues,
            "episode": _episode(history, end_ms),
            "episodes_24h": len(runs(history)),
            "history": [None if v is None else round(float(v), 2) for v in history],
        }
    by_excess = sorted(assets, key=lambda s: (-Decimal(assets[s]["excess_usdt"]), s))
    current = [r["symbol"] for r in ranked if assets[r["symbol"]]["episode"]]
    recent = sorted(current, key=lambda s: -assets[s]["episode"]["since_ms"])  # à égalité : ordre du classement
    for name, order in (("rank_excess", by_excess), ("rank_recent", recent)):
        for item in assets.values():
            item[name] = None
        for i, symbol in enumerate(order, 1):
            assets[symbol][name] = i
    changes = [row["change_pct"] for row in ranked]
    volume, usual = (sum(Decimal(r[name]) for r in ranked) for name in ("volume_usdt", "usual_usdt"))
    return {
        "schema": SCHEMA,
        "window_end_ms": end_ms,
        "unusual": UNUSUAL,
        "venue_usual_usdt": VENUE_USUAL_USDT,
        "market": {
            "ranked": len(ranked),
            "unusual": len(current),
            "new": sum(assets[s]["episode"]["phase"] == "NEW" for s in current),
            "up": sum(c is not None and c > 0 for c in changes),
            "down": sum(c is not None and c < 0 for c in changes),
            "flat": sum(c == 0 for c in changes),
            "unknown": sum(c is None for c in changes),
            "volume_usdt": format(volume, "f"),
            "usual_usdt": format(usual, "f"),
            "multiple": round(float(volume / usual), 2) if usual else None,
        },
        "assets": assets,
    }
