"""Carnets d'ordres publics, regroupés par tranche de prix : le pas du footprint, 0,01 à 0,02 % du prix.

Un exchange ne publie qu'une partie de son carnet. Chaque relevé garde donc les tranches réellement couvertes : au-delà,
la quantité est inconnue, elle ne vaut pas zéro. Une demande de prix acheteuse va dans la tranche de son prix ; une offre
posée exactement sur une limite de tranche va dans celle du dessous, comme dans les carnets déjà arrondis de Bitget.
"""

from __future__ import annotations

import math

from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import Listing, number

SCHEMA = "market-tape-orders/1"
REACH = 100  # tranches gardées de chaque côté
KEPT = 40  # tranches gardées de chaque côté dans l'historique
MINUTES = 60
BANDS_PCT = (0.05, 0.1, 0.2, 0.5, 1.0)
_EDGE = 1e-6
STEPS = (1, 2, 5, 10, 20, 50, 100)  # regroupements proposés à l'écran


def floor_of(price: float, unit: float) -> int:
    return math.floor(price / unit + _EDGE)


def ceil_of(price: float, unit: float) -> int:
    return math.ceil(price / unit - _EDGE)


def levels(rows, item: Listing) -> list[tuple[float, float]]:
    """``(prix, USDT)`` ; les quantités sont en contrats, ou en crypto quand ``size`` vaut un."""
    if not isinstance(rows, list) or not rows:
        raise SourceInvalid("carnet vide")
    out = []
    for row in rows:
        price, quantity = (row["p"], row["s"]) if isinstance(row, dict) else (row[0], row[1])
        price, quantity = number(price), number(quantity)
        if price <= 0 or quantity < 0:
            raise SourceInvalid("carnet")
        out.append((float(price / item.per), float(price * quantity * item.size)))
    return out


def summary(bids: list, asks: list, unit: float, at_ms: int) -> dict:
    """Relevé d'un exchange : meilleures offres, tranches couvertes et quantités à distance du milieu."""
    bid, ask = max(p for p, _ in bids), min(p for p, _ in asks)
    if bid >= ask:
        raise SourceInvalid("carnet croisé")
    low, high, middle = min(p for p, _ in bids), max(p for p, _ in asks), (bid + ask) / 2
    first = max(ceil_of(low, unit), floor_of(middle, unit) - REACH)
    last = min(floor_of(high, unit) - 1, floor_of(middle, unit) + REACH)
    size = max(0, last - first + 1)
    buy, sell = [0.0] * size, [0.0] * size
    for price, usdt in bids:
        at = floor_of(price, unit) - first
        if 0 <= at < size:
            buy[at] += usdt
    for price, usdt in asks:
        at = ceil_of(price, unit) - 1 - first
        if 0 <= at < size:
            sell[at] += usdt
    bands = []
    for share in BANDS_PCT:
        down, up = middle * (1 - share / 100), middle * (1 + share / 100)
        known = low <= down and high >= up
        bands.append([round(sum(u for p, u in bids if p >= down)), round(sum(u for p, u in asks if p <= up))] if known else None)
    return {
        "at": at_ms, "bid": bid, "ask": ask, "first": first,
        "buy": [round(v) for v in buy], "sell": [round(v) for v in sell], "bands": bands,
    }  # fmt: skip


def shortened(book: dict, middle: int, kept: int = KEPT) -> dict:
    """Même relevé, limité aux tranches proches du milieu : une ligne de l'historique."""
    start = max(book["first"], middle - kept)
    stop = min(book["first"] + len(book["buy"]), middle + kept + 1)
    cut = slice(start - book["first"], max(start, stop) - book["first"])
    return {"first": start, "buy": book["buy"][cut], "sell": book["sell"][cut]}


def rows(books: dict[str, dict], group: int) -> list[list]:
    """``[rang, achats, ventes, exchanges qui ne couvrent pas la tranche]`` ; rang × ``group`` × pas = bas du niveau."""
    if not books:
        return []
    low = min(book["first"] for book in books.values()) // group
    high = max(book["first"] + len(book["buy"]) for book in books.values()) // group
    out = []
    for y in range(low, high + 1):
        buy = sell = lost = 0
        for book in books.values():
            at = y * group - book["first"]
            if at < 0 or at + group > len(book["buy"]):
                lost += 1
                continue
            buy += sum(book["buy"][at : at + group])
            sell += sum(book["sell"][at : at + group])
        if lost < len(books):
            out.append([y, buy, sell, lost])
    return out


def readable(books: dict[str, dict], middle: float, unit: float, count: int) -> int:
    """Plus petit regroupement où chaque côté montre des ordres sur la majorité des ``count`` prix proches du milieu.

    Carnet trop vide pour cela : le regroupement qui montre le plus de prix occupés, le plus fin à égalité.
    """
    best, most = 1, -1
    for group in STEPS:
        found, at = {row[0]: row for row in rows(books, group)}, math.floor(middle / (unit * group) + 1e-9)
        buys = sum(found[y][1] > 0 for y in range(at - count + 1, at + 1) if y in found)
        sells = sum(found[y][2] > 0 for y in range(at + 1, at + count + 1) if y in found)
        if min(buys, sells) * 2 > count:
            return group
        if buys + sells > most:
            best, most = group, buys + sells
    return best


def depth(levels: list[list], middle: int) -> list[list]:
    """``[rang, achats, ventes, minimum]`` cumulés en s'éloignant du prix : achats vers le bas, ventes vers le haut.

    ``middle`` : rang du prix. Un ordre de l'autre côté du prix (exchange décalé) n'entre pas dans le cumul.
    """
    sells, buys, total, partial = {}, {}, 0, False
    for y, _, sell, lost in levels:
        total += sell if y >= middle else 0
        partial = partial or bool(lost and total)
        sells[y] = (total, partial)
    total, partial = 0, False
    for y, buy, _, lost in reversed(levels):
        total += buy if y <= middle else 0
        partial = partial or bool(lost and total)
        buys[y] = (total, partial)
    return [[y, buys[y][0], sells[y][0], int(buys[y][1] or sells[y][1])] for y, *_ in levels]


def _median(values: list[int]) -> float:
    values = sorted(values)
    return values[len(values) // 2] if values else 0


def walls(books: dict[str, dict], minutes: list, strength: float, unit: float) -> list[dict]:
    """Tranches d'un exchange au moins ``strength`` fois plus grosses que la tranche médiane du même côté.

    ``minutes`` : relevés consécutifs, du plus récent au plus ancien, où la tranche dépassait déjà ce seuil. Un relevé
    absent ou qui ne couvre pas ce prix arrête le compte.
    """
    out = []
    for venue, book in books.items():
        middle = (book["bid"] + book["ask"]) / 2
        for side in ("buy", "sell"):
            floor = strength * _median([value for value in book[side] if value > 0])
            for i, value in enumerate(book[side]):
                if value <= 0 or value < floor:
                    continue
                at, seen = book["first"] + i, 0
                for _, held, _ in reversed(minutes):
                    old = held.get(venue)
                    if old is None or not 0 <= at - old["first"] < len(old[side]) or old[side][at - old["first"]] < floor:
                        break
                    seen += 1
                price = at * unit if side == "buy" else (at + 1) * unit
                out.append({
                    "venue": venue, "side": side, "level": at, "price": price, "usdt": value, "minutes": seen,
                    "distance_pct": (price / middle - 1) * 100,
                })  # fmt: skip
    return sorted(out, key=lambda row: -row["usdt"])


def average(lines: list[dict], sources) -> dict | None:
    """Carnet moyen de plusieurs minutes, tous exchanges réunis, au pas du carnet : une colonne de la carte.

    Chaque exchange compte pour la moyenne des minutes où il publiait ce prix. ``count`` : exchanges qui le publiaient."""
    held: dict[str, dict[int, list]] = {}
    for line in lines:
        for name, book in line["venues"].items():
            if name not in sources:
                continue
            rows, first = held.setdefault(name, {}), book["first"]
            for i, (buy, sell) in enumerate(zip(book["buy"], book["sell"])):
                row = rows.setdefault(first + i, [0, 0, 0])
                row[0], row[1], row[2] = row[0] + buy, row[1] + sell, row[2] + 1
    ranks = [rank for rows in held.values() for rank in rows]
    if not ranks:
        return None
    low, size = min(ranks), max(ranks) - min(ranks) + 1
    out = {"first": low, "buy": [0.0] * size, "sell": [0.0] * size, "count": [0] * size, "venues": sorted(held)}
    for rows in held.values():
        for rank, (buy, sell, seen) in rows.items():
            at = rank - low
            out["buy"][at] += buy / seen
            out["sell"][at] += sell / seen
            out["count"][at] += 1
    return out


def column(book: dict, group: int) -> list:
    """``[premier rang, achats, ventes, exchanges]`` au pas de l'écran ; une tranche entamée n'est pas rendue."""
    first = -(-book["first"] // group)
    size = max(0, (book["first"] + len(book["buy"])) // group - first)
    cuts = [slice(k, k + group) for k in range(first * group - book["first"], (first + size) * group - book["first"], group)]
    return [first, [round(sum(book["buy"][cut])) for cut in cuts], [round(sum(book["sell"][cut])) for cut in cuts],
            [min(book["count"][cut]) for cut in cuts]]  # fmt: skip
