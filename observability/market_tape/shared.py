"""Binance et Bybit par Coinalyze, qui republie leurs positions ouvertes, financements et liquidations.

Ces deux exchanges refusent le pays du serveur : rien n'est lu chez eux. Coinalyze demande une clé gratuite, remise au
service par systemd (``CREDENTIALS_DIRECTORY``) et envoyée en en-tête, jamais dans une adresse, un fichier publié ou un
message d'erreur. Sans clé, rien n'est lu et rien n'est affirmé.

Limite : 40 appels par minute, chaque contrat d'une demande comptant pour un appel. Un relevé a donc quelques minutes de
retard. Ni transactions, ni carnets : ces deux exchanges n'entrent que dans les positions, le coût et les liquidations.
"""

from __future__ import annotations

import os
import re
import urllib.parse
from email.utils import parsedate_to_datetime
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import NamedTuple

from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import listing

from .more import agree
from .sources import _int, _num, _rows

VENUES = {"BINANCE": "Binance", "BYBIT": "Bybit"}  # nom ici, nom chez Coinalyze
BASE = "https://api.coinalyze.net/v1/"
# 40 appels permis par minute glissante. Une demande compte d'un coup : sur une minute, le rythme plus une demande entière
# doit rester sous la limite (34 + 5). Avec 36 et 10, des demandes inégales la dépassaient.
CALL_S = 60 / 34
BATCH = 5  # contrats par demande, vingt au plus
MINUTE_MS, HOUR_MS = 60_000, 3_600_000
SLOT_MS = 5 * MINUTE_MS
FIRST_OI_MS = 5 * 24 * HOUR_MS  # Coinalyze garde 1 500 périodes : cinq jours à cinq minutes, un jour à une minute
FIRST_FORCED_MS = 24 * HOUR_MS
AGAIN_MS = 30 * MINUTE_MS  # part relue à chaque passage : une période récente peut encore changer
SETTLED_MS = 2 * MINUTE_MS  # âge à partir duquel une minute de liquidations est tenue pour complète
FUNDING_MS = 5 * 24 * HOUR_MS
FUNDING_EVERY_S = 1_800.0
DUE_MIN, STEPS_MIN = 6, 4  # échéances distinctes, et écarts d'exactement une période : bornes techniques, non validées
RETRY_S = 60.0  # sans délai lisible dans un refus : le quota est compté par minute
HOLD_SCHEMA = "market-tape-coinalyze-delai/1"
HOLD_UNKNOWN_MS = HOUR_MS  # délai enregistré illisible : sa durée est inconnue, Coinalyze attend une heure par précaution
SAVE_AGAIN_S = 60.0  # délai pas encore enregistré : nouvel essai pendant l'attente
_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}")


def key() -> str | None:
    """Clé remise par systemd ; ``None`` : absente, ou valeur de repli du service."""
    folder = os.environ.get("CREDENTIALS_DIRECTORY")
    if not folder:
        return None
    try:
        found = (Path(folder) / "coinalyze").read_text().strip()
    except (OSError, ValueError):
        return None
    return found if _KEY.fullmatch(found) else None


class Contract(NamedTuple):
    venue: str
    asset: str
    symbol: str
    per: int  # nombre d'unités de la crypto dans une unité publiée


def address(path: str, **params) -> str:
    return f"{BASE}{path}?{urllib.parse.urlencode(params, safe=',')}" if params else BASE + path


def listed(exchanges, markets) -> dict[tuple[str, str], tuple[str, int]]:
    """``{(exchange, crypto): (contrat, unités du nom)}`` : contrats perpétuels en USDT de Binance et de Bybit."""
    codes = {row.get("code"): name for row in _rows(exchanges) for name, label in VENUES.items() if row.get("name") == label}
    if len(codes) != len(VENUES):
        raise SourceInvalid("exchanges")
    out: dict[tuple[str, str], tuple[str, int]] = {}
    for row in _rows(markets):
        venue = codes.get(row.get("exchange"))
        if venue is None or row.get("is_perpetual") is not True or row.get("quote_asset") != "USDT":
            continue
        item = listing(row.get("symbol"), row.get("base_asset"), 1)
        if item and ((venue, item.asset) not in out or item.per < out[venue, item.asset][1]):
            out[venue, item.asset] = (item.contract, item.per)
    if not out:
        raise SourceInvalid("aucun contrat")
    return out


def unit(quantity, usd, per: int, others: list[float]) -> int:
    """Unités de la crypto dans une unité publiée, déduites du prix des autres exchanges.

    ``0`` : rien à comparer, ou un prix qui ne correspond à rien de connu ; ce contrat n'est alors pas lu."""
    amount, value = _num(quantity), _num(usd)
    if not amount or not value or not others:
        return 0
    return next((many for many in dict.fromkeys((1, per)) if agree(value / amount / many, others)), 0)


def by_symbol(answer) -> dict[str, list]:
    """``{contrat: périodes}`` d'une réponse d'historique."""
    return {row["symbol"]: _rows(row["history"]) for row in _rows(answer)}


def values(answer) -> dict[str, object]:
    return {row["symbol"]: row.get("value") for row in _rows(answer)}


def retry_after(value: str | None, now_s: float) -> float:
    """Secondes demandées par ``Retry-After`` (durée ou date), sans plafond ; illisible ou absent : une minute."""
    text = (value or "").strip()
    if text.isascii() and text.isdigit():
        return float(text)
    try:
        return max(0.0, parsedate_to_datetime(text).timestamp() - now_s)
    except (ValueError, OverflowError):
        return RETRY_S


def held_until(doc) -> int:
    """Heure de reprise enregistrée ; ``SourceInvalid`` si le document n'est pas exactement celui attendu."""
    until = doc.get("until_ms") if isinstance(doc, dict) and doc.get("schema") == HOLD_SCHEMA else None
    if type(until) is not int or until < 0:
        raise SourceInvalid("délai")
    return until


def published_until(doc) -> int:
    """Même heure, dans l'état publié ; ``0`` : écrit par une version ou un service qui n'en avait pas."""
    if not isinstance(doc, dict) or not isinstance(rows := doc.get("shared", {}), dict):
        raise SourceInvalid("état")
    found = [row.get("resume_ms", 0) if isinstance(row, dict) else None for row in rows.values()]
    if any(type(until) is not int or until < 0 for until in found):
        raise SourceInvalid("état")
    return max(found, default=0)


def openings(history: list) -> dict[int, float]:
    """Positions au début de chaque période de cinq minutes, dans l'unité publiée."""
    out = {}
    for row in history:
        at, value = _int(row.get("t")), _num(row.get("o"))
        if at is not None and value is not None and value > 0:
            out[at * 1000] = value
    return out


def last_close(history: list) -> float | None:
    return _num(history[-1].get("c")) if history else None


def forced(history: list, venue: str, until_ms: int) -> list[list]:
    """Longs et shorts sortis de force, minute par minute, en dollars. Aucun prix : ce sont des totaux."""
    out = []
    for row in history:
        at = _int(row.get("t"))
        if at is None or at * 1000 >= until_ms:
            continue
        for name, long in (("l", 1), ("s", 0)):
            if usd := _num(row.get(name)):
                out.append([at * 1000, venue, long, None, round(usd, 2)])
    return out


def funding(history: list) -> tuple[float | None, int | None]:
    """Dernier taux reçu, en %, et durée d'une période en heures ; ``None`` : pas prouvée, donc inconnue.

    Coinalyze ne publie pas cette durée. Elle se lit dans l'historique : un taux réglé ne change qu'au règlement."""
    rows = [(at * 1000, value) for row in history if (at := _int(row.get("t"))) is not None and (value := _num(row.get("c"))) is not None]
    if not rows:
        return None, None
    changed = [at for (_, before), (at, value) in pairwise(rows) if value != before]
    return rows[-1][1], next((h for h in (8, 4, 2, 1) if _paid_every(h * HOUR_MS, changed, rows[-1][0])), None)


def _paid_every(period: int, changed: list[int], now: int) -> bool:
    """Ces changements prouvent-ils un règlement à chaque ``period`` ?

    Le taux de Binance arrive en retard chez Coinalyze, parfois de plus d'un quart d'heure : chaque changement est rattaché
    à l'échéance passée depuis moins de ``late``. Plusieurs changements après une même échéance n'en prouvent qu'une."""
    late = min(HOUR_MS, period // 2)
    if any(at % period >= late for at in changed):
        return False  # un taux qui bouge entre deux règlements n'a pas de période
    due = sorted({at // period for at in changed})
    steps = [after - before for before, after in pairwise(due)]
    if len(due) < DUE_MIN or steps.count(1) < STEPS_MIN:
        return False
    # Échéance sans changement : taux identique, ou période devenue plus longue. Rien ne les distingue, sauf à huit heures,
    # la plus longue admise. En dessous, la dernière échéance attendue et la précédente doivent donc avoir été vues.
    return period == 8 * HOUR_MS or (steps[-1] == 1 and now < (due[-1] + 1) * period + late)


def price_of(row: dict) -> float | None:
    """Prix médian des exchanges lus directement, dans un relevé ``{exchange: [prix, …]}``."""
    held = [value[0] for name, value in row.items() if name not in VENUES and value[0]]
    return median(held) if held else None


def fill(samples: list, venue: str, opened: dict[int, float], per: int, rate: float | None, rate_from_ms: int) -> bool:
    """Complète les relevés gardés avec les positions d'un exchange ; le taux n'entre que dans les relevés récents."""
    changed = False
    for at, row in samples:
        price = price_of(row) if at in opened else None
        if price is None:
            continue
        old = row.get(venue)
        new = [price, opened[at] * per * price, old[2] if old else rate if at >= rate_from_ms else None]
        if new != old:
            row[venue], changed = new, True
    return changed
