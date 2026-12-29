"""Passé public des dérivés : bougies, positions ouvertes et sorties de force d'avant la première lecture du collecteur.

Seuls OKX et Gate publient cet historique sans clé. Chaque ligne porte une période close :
``[début, ouverture, haut, bas, clôture, positions OKX, positions Gate, longs sortis, shorts sortis, volume]``. Les positions
sont en crypto, à la fin de la période ; les sorties de force, en USDT, viennent de Gate seul ; le volume, en USDT, est celui
de l'exchange des bougies seul (2026-12-28, Mathieu : reprendre le passé des volumes). ``None`` : non lu.
Un fichier écrit avant le volume (neuf colonnes) reste lisible : sa colonne manquante est inconnue, puis relue.

Vérifié le 2026-12-27 sur BTC : la valeur horaire des deux exchanges est celle de leurs cinq dernières minutes, donc de
la fin de l'heure ; Gate compte ici les deux côtés de chaque position, contre un seul dans sa liste de contrats.
"""

from __future__ import annotations

from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import Listing, number

SCHEMA = "market-tape-past/1"
VENUES = ("OKX", "GATE")  # le premier qui cote la crypto donne les bougies
DAY_S = 86_400
# Nom de la série : durée d'une ligne, passé demandé, passé gardé, noms de la durée chez OKX et chez Gate.
SERIES = {"fine": (300, 5 * DAY_S, 8 * DAY_S, "5m", "5m"), "coarse": (3_600, 60 * DAY_S, 60 * DAY_S, "1H", "1h")}
WIDTH = 10
PRICE, POSITIONS, FORCED, VOLUME = 1, {"OKX": 5, "GATE": 6}, 7, 9
SETTLE_S = 60  # une période n'est lue qu'une minute après sa fin
AGAIN = 2  # dernières lignes relues : l'exchange les corrige parfois
OKX_PAGE, GATE_PAGE = 100, 1_000


def _list(data) -> list:
    if not isinstance(data, list):
        raise SourceInvalid("historique")
    return data


def okx_positions(client, item: Listing, period: str, start: int, end: int) -> dict[int, float]:
    """``{début en s: positions en crypto}``, page par page, de la plus récente à la plus ancienne."""
    out: dict[int, float] = {}
    path = f"rubik/stat/contracts/open-interest-history?instId={item.contract}&period={period}&limit={OKX_PAGE}"
    while end > start:
        page = _list(client.data(f"{path}&end={end}000"))
        for row in page:
            out[int(number(row[0])) // 1000] = float(number(row[1]) * item.size * item.per)
        oldest = min((int(number(row[0])) // 1000 for row in page), default=end)
        if oldest >= end:
            break
        end = oldest
    return out


def gate_stats(client, item: Listing, period: str, step: int, start: int, end: int) -> dict[int, tuple]:
    """``{début en s: (positions en crypto, longs sortis, shorts sortis)}``."""
    out: dict[int, tuple] = {}
    while start < end:
        page = _list(client.data(f"contract_stats?contract={item.contract}&interval={period}&limit={GATE_PAGE}&from={start}"))
        for row in page:
            held = float(number(row["open_interest"]) * item.size * item.per / 2)
            out[int(row["time"])] = (held, *(round(float(number(row[f"{side}_liq_usd_new"])), 2) for side in ("long", "short")))
        newest = max((int(row["time"]) for row in page), default=0)
        if newest < start:
            break
        start = newest + step
    return out


def _from(rows: dict[int, list], column: int, step: int, oldest: int) -> int:
    """Reprise propre à chaque colonne : un exchange resté muet retrouve tout ce qui lui manque."""
    last = max((at for at, row in rows.items() if row[column] is not None), default=None)
    return oldest if last is None else max(oldest, last - (AGAIN - 1) * step)


def extend(held: list[list], name: str, clients: dict, items: dict[str, Listing], now_s: int, failures, failed) -> list[list]:
    """Lignes gardées, complétées jusqu'à la dernière période close. Un exchange en panne ne retire rien."""
    step, depth, keep, okx_name, gate_name = SERIES[name]
    rows = {row[0] // 1000: list(row) for row in held}
    end = (now_s - SETTLE_S) // step * step  # exclu
    oldest = end - depth

    def put(found: dict[int, tuple], column: int) -> None:
        for at, values in found.items():
            if oldest <= at < end and at % step == 0:
                row = rows.setdefault(at, [at * 1000, *[None] * (WIDTH - 1)])
                row[column : column + len(values)] = values

    def bars(venue: str) -> dict[int, tuple]:
        # Une ligne qui a son prix mais pas son volume (fichier d'avant le volume) est relue une fois.
        start, client = min(_from(rows, PRICE, step, oldest), _from(rows, VOLUME, step, oldest)), clients[venue]
        found = client.venue.bars(client, items[venue].contract, step, start, end - step)
        per = items[venue].per
        return {at: (*(float(value / per) for value in bar[:4]), round(float(bar[5]), 2)) for at, bar in found.items()}

    def priced(venue: str) -> None:
        found = bars(venue)
        put({at: values[:4] for at, values in found.items()}, PRICE)
        put({at: values[4:] for at, values in found.items()}, VOLUME)

    def okx() -> dict[int, tuple]:
        found = okx_positions(clients["OKX"], items["OKX"], okx_name, _from(rows, POSITIONS["OKX"], step, oldest), end)
        return {at: (value,) for at, value in found.items()}

    def gate() -> dict[int, tuple]:
        return gate_stats(clients["GATE"], items["GATE"], gate_name, step, _from(rows, POSITIONS["GATE"], step, oldest), end)

    first = next(venue for venue in VENUES if venue in items)
    for venue, read, column in ((first, lambda: priced(first), None), ("OKX", okx, 5), ("GATE", gate, 6)):
        if venue not in items:
            continue
        try:
            found = read()
            if column is not None:
                put(found, column)
        except failures as exc:
            failed(venue, exc)
    return [rows[at] for at in sorted(rows) if at >= end - keep]


def validate(doc: dict, symbol: str) -> dict:
    if doc["schema"] != SCHEMA or doc["symbol"] != symbol or doc["price_venue"] not in VENUES:
        raise ValueError("passé")
    for name, (step, *_) in SERIES.items():
        rows = doc[name]
        if any(len(row) not in (WIDTH - 1, WIDTH) or type(row[0]) is not int or row[0] % (step * 1000) for row in rows):
            raise ValueError("passé")
        for row in rows:
            if len(row) == WIDTH - 1:
                row.append(None)  # écrit avant le volume : inconnu, jamais zéro
        if any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
            raise ValueError("passé")
    return doc


def grouped(rows: list[list], step_ms: int, piece_ms: int) -> list[list]:
    """Réunit les lignes en bougies de ``step_ms``. Une ligne absente rend inconnu ce qui en dépend, jamais zéro."""
    if step_ms == piece_ms:
        return rows
    parts: dict[int, list[list]] = {}
    for row in rows:
        parts.setdefault(row[0] // step_ms * step_ms, []).append(row)
    out = []
    for at, part in parts.items():
        whole = len(part) == step_ms // piece_ms
        if not whole and at == rows[-1][0] // step_ms * step_ms:
            continue  # bougie encore ouverte
        priced = [row for row in part if row[1] is not None]
        price = [priced[0][1], max(r[2] for r in priced), min(r[3] for r in priced), priced[-1][4]] if priced else [None] * 4
        ends = part[-1][5:7] if part[-1][0] == at + step_ms - piece_ms else [None, None]
        forced = [sum(r[k] for r in part) if whole and all(r[k] is not None for r in part) else None for k in (7, 8, VOLUME)]
        out.append([at, *price, *ends, *forced])
    return out
