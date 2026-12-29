"""Contrat ``market-candles/2`` et calcul pur des bougies de Microstructure (EX-MKT-04, PR D).

Une bougie est un tuple ``(open, high, low, close, amount)`` de ``Decimal`` rangé par heure d'ouverture en
secondes ; ``amount`` est en USDT. Les minutes et les quarts d'heure viennent de l'exchange
de référence de l'actif au classement. Les bougies de 5 minutes
sont la somme de 5 minutes, celles d'une heure la somme de 4 quarts d'heure. Une bougie à laquelle il manque une
partie n'est pas publiée : le trou reste visible.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from operator import itemgetter

from .compute import SETTLE_MS, SourceInvalid, same_trades
from .contract import CONTRACT, SYMBOL, VENUE_NAMES, ContractError

SCHEMA = "market-candles/2"
STEP_S = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}
KEEP = {"1m": 1500, "5m": 300, "15m": 960, "1h": 240}
DAY_S = 86_400
NEWEST_MAX_MS = 180_000  # âge maximal de l'ouverture de la dernière minute au moment de la lecture
MAX_BYTES = 1_000_000
_DECIMAL = r"\d{1,20}(?:\.\d{1,24})?"
_VALUES = re.compile(",".join([_DECIMAL] * 5))  # les cinq textes d'une ligne, d'un seul contrôle
_HIGH, _LOW, _AMOUNT = itemgetter(1), itemgetter(2), itemgetter(4)
_DOC = {"schema", "venue", "contract", "product", "symbol", "read_ms", "change_24h_pct", "series"}


def closed(open_s: int, step: int, read_ms: int) -> bool:
    """Close seulement après la fin de la bougie et le délai laissé à l'exchange pour la figer."""
    return (open_s + step) * 1000 + SETTLE_MS <= read_ms


def aggregate(parts: dict, part_s: int, step: int, read_ms: int) -> dict:
    """Regroupe des bougies contiguës. Seule la partie en cours peut manquer, jamais une partie passée."""
    groups: dict[int, list] = {}
    for at in sorted(parts):
        groups.setdefault(at // step * step, []).append(at)
    out = {}
    for start, found in groups.items():
        wanted = range(start, start + step, part_s)
        if len(found) != len(wanted) or found != list(wanted):
            # Parties dont la période est déjà finie à l'heure de lecture : toutes obligatoires.
            ended = [at for at in wanted if (at + part_s) * 1000 <= read_ms]
            if not set(ended) <= set(found):
                continue
        rows = [parts[at] for at in found]
        high, low = max(map(_HIGH, rows)), min(map(_LOW, rows))
        out[start] = (rows[0][0], high, low, rows[-1][3], sum(map(_AMOUNT, rows)))
    return out


def covered_from(read_ms: int) -> int:
    """Plus ancienne minute demandée. Elle ne dépend pas des minutes reçues : une absence reste un trou."""
    return read_ms // 60_000 * 60 - (KEEP["1m"] - 1) * 60


def document(symbol: str, venue: str, contract: str, minutes: dict, quarters: dict, read_ms: int, wide: bool) -> dict:
    """Publication d'un contrat. ``quarters`` : quarts d'heure clos déjà connus, contrôlés par les minutes.

    Un quart d'heure entièrement couvert par les minutes n'est publié que si ses 15 minutes sont là, à la
    première lecture comme aux suivantes (MICRO-01). Plus ancien, il garde sa valeur native.
    """
    derived = aggregate(minutes, 60, 900, read_ms)
    for at in derived.keys() & quarters.keys():
        if not same_trades(derived[at], quarters[at], wide):
            raise SourceInvalid("minutes et quart d'heure en désaccord")
    first = covered_from(read_ms)
    quarters = {**{at: bar for at, bar in quarters.items() if at < first}, **derived}
    hours = aggregate(quarters, 900, 3600, read_ms)
    running = read_ms // 900_000 * 900
    if running not in quarters and max(minutes) >= running:
        hours.pop(running // 3600 * 3600, None)  # quart d'heure en cours troué : l'heure en cours l'est aussi
    series = {
        "1m": minutes,
        "5m": aggregate(minutes, 60, 300, read_ms),
        "15m": quarters,
        "1h": hours,
    }
    last = max(minutes)
    before = minutes.get(last - DAY_S)
    return validate(
        {
            "schema": SCHEMA,
            "venue": venue,
            "contract": contract,
            "product": "PERP",
            "symbol": symbol,
            "read_ms": read_ms,
            # Dernier prix ÷ ouverture de la même minute la veille − 1.
            "change_24h_pct": None if before is None else float((minutes[last][3] / before[0] - 1) * 100),
            "series": {name: _rows(series[name], STEP_S[name], KEEP[name], read_ms) for name in STEP_S},
        }
    )


def _rows(bars: dict, step: int, keep: int, read_ms: int) -> list:
    # Limite en heure et non en nombre : un trou ne fait pas remonter une bougie plus ancienne.
    first = read_ms // 1000 // step * step - (keep - 1) * step
    ended = read_ms - SETTLE_MS - step * 1000  # même règle que ``closed``
    return [
        [at * 1000, *[format(v, "f") for v in bars[at]], at * 1000 <= ended]
        for at in sorted(bars)
        if at >= first
    ]


def held(doc: dict, name: str) -> dict:
    """Bougies closes d'une publication précédente ; une bougie en cours n'est jamais reprise."""
    return {row[0] // 1000: tuple(map(Decimal, row[1:6])) for row in doc["series"][name] if row[6]}


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise ContractError(what)


def _series(rows, name: str, read_ms: int) -> None:
    step = STEP_S[name] * 1000
    _need(isinstance(rows, list) and len(rows) <= KEEP[name], f"{name}.rows")
    before, ended = 0, read_ms - SETTLE_MS - step  # ouverture de la dernière bougie close
    for row in rows:
        if not (isinstance(row, list) and len(row) == 7):
            raise ContractError(f"{name}.row")
        at, *values, done = row
        if not (type(at) is int and at % step == 0 and before < at <= read_ms):
            raise ContractError(f"{name}.open_ms")
        try:
            readable = _VALUES.fullmatch(",".join(values)) is not None
        except TypeError:  # un nombre à la place d'un texte
            readable = False
        if not readable:
            raise ContractError(f"{name}.values")
        o, high, low, c = map(Decimal, values[:4])
        if not (0 < low and low <= o and low <= c and o <= high and c <= high):
            raise ContractError(f"{name}.ohlc")
        if done is not (at <= ended):
            raise ContractError(f"{name}.closed")
        before = at


def validate(doc) -> dict:
    _need(isinstance(doc, dict) and set(doc) == _DOC, "doc.fields")
    _need((doc["schema"], doc["product"]) == (SCHEMA, "PERP") and doc["venue"] in VENUE_NAMES, "doc.identity")
    _need(isinstance(doc["contract"], str) and CONTRACT.fullmatch(doc["contract"]) is not None, "doc.contract")
    _need(isinstance(doc["symbol"], str) and SYMBOL.fullmatch(doc["symbol"]) is not None, "doc.symbol")
    read_ms, change, series = doc["read_ms"], doc["change_24h_pct"], doc["series"]
    _need(type(read_ms) is int and read_ms > 0, "doc.read_ms")
    _need(change is None or type(change) is float and math.isfinite(change), "doc.change_24h_pct")
    _need(isinstance(series, dict) and set(series) == set(STEP_S), "doc.series")
    for name in STEP_S:
        _series(series[name], name, read_ms)
    minutes = series["1m"]
    _need(bool(minutes) and read_ms - minutes[-1][0] <= NEWEST_MAX_MS, "doc.newest")
    return doc
