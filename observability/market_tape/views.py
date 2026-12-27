"""Vues du Marché calculées à partir des heures publiées par ``collect`` : ni réseau, ni horloge, ni écriture.

Règles communes :

* une bougie suit un seul exchange, la référence ; seuls les montants s'additionnent ;
* ``gaps`` nomme les exchanges qui n'ont pas été lus sans trou pendant la bougie : ses montants sont alors des minimums ;
* un niveau est un rang entier : le prix bas du niveau vaut ``rang × step`` ;
* vente = agresseur vendeur, achat = agresseur acheteur, montants en USDT.

Les lectures (zones empilées, absorption…) décrivent le passé. Aucune n'a d'autorité de décision.
"""

from __future__ import annotations

import math
from statistics import median

from .cells import HOUR_MS, MINUTE_MS, nice_tick

DAY_MS = 24 * HOUR_MS
VENUES = ("MEXC", "OKX", "BITGET", "GATE", "KUCOIN", "HTX", "HYPERLIQUID", "COINBASE", "KRAKEN")
INTERVALS = {"1m": (1, 60), "5m": (5, 48), "15m": (15, 32), "1h": (60, 24), "4h": (240, 18)}  # minutes, bougies
RATIOS = (1.5, 2.0, 3.0, 4.0)
LEVERAGE = {10: 0.3, 25: 0.35, 50: 0.2, 100: 0.15}
MAINTENANCE = 0.004
SESSIONS = (("Asie", 0, 8), ("Londres", 8, 13), ("New York", 13, 21))
MULTIPLES = tuple(k * 10**e for e in range(6) for k in (1, 2, 5))
SLACK_MS = 1_500  # la dernière seconde lue n'est pas encore acquise au moment de la publication


class Minute:
    """Une minute d'un exchange, telle que le fichier la garde."""

    __slots__ = ("at", "big", "c", "cells", "count", "h", "l", "o", "venue")

    def __init__(self, at, venue, row):
        self.at, self.venue = at, venue
        self.o, self.h, self.l, self.c, self.count, self.cells, self.big = row


def minutes(docs: list[dict], sources, start: int, end: int) -> list[Minute]:
    out = []
    for doc in docs:
        for venue in sources:
            for key, row in doc["venues"].get(venue, {"minutes": {}})["minutes"].items():
                at = doc["hour_ms"] + int(key) * MINUTE_MS
                if start <= at < end:
                    out.append(Minute(at, venue, row))
    out.sort(key=lambda minute: minute.at)
    return out


def covers(docs: list[dict], venue: str) -> list[list[int]]:
    """Intervalles lus sans trou, recollés d'une heure à l'autre."""
    out: list[list[int]] = []
    for doc in sorted(docs, key=lambda doc: doc["hour_ms"]):
        for lo, hi in doc["venues"].get(venue, {"cover": []})["cover"]:
            if out and lo <= out[-1][1]:
                out[-1][1] = max(out[-1][1], hi)
            else:
                out.append([lo, hi])
    return out


def is_covered(spans, start: int, end: int) -> bool:
    return any(lo <= start and end <= hi for lo, hi in spans)


def missing(spans: dict[str, list], start: int, end: int) -> list[str]:
    return [venue for venue, found in spans.items() if not is_covered(found, start, end)]


def _add(levels: dict, cells, group: int) -> tuple[float, float]:
    buys = sells = 0.0
    for at, buy, sell in cells:
        held = levels.setdefault(at // group, [0.0, 0.0])
        held[0] += sell
        held[1] += buy
        buys += buy
        sells += sell
    return buys, sells


def grouping(spread: float, tick: float, rows: int) -> int:
    """Plus petit regroupement rond qui tient ``spread`` en ``rows`` niveaux."""
    need = spread / tick / rows
    return next((m for m in MULTIPLES if m >= need), MULTIPLES[-1])


def bars(found: list[Minute], spans: dict, reference: str, start: int, step: int, count: int, group: int) -> list[dict]:
    """Bougies closes ; une bougie sans aucune transaction garde des prix nuls (``None``), jamais inventés."""
    buckets: list[list[Minute]] = [[] for _ in range(count)]
    for minute in found:
        at = (minute.at - start) // step
        if 0 <= at < count:
            buckets[at].append(minute)
    out = []
    for i, bucket in enumerate(buckets):
        at, levels = start + i * step, {}
        buy = sell = delta = high_delta = low_delta = 0.0
        previous, count_all, big = None, 0, None
        for minute in bucket:
            if previous is not None and minute.at != previous:
                high_delta, low_delta = max(high_delta, delta), min(low_delta, delta)
            previous = minute.at
            b, s = _add(levels, minute.cells, group)
            buy, sell, delta = buy + b, sell + s, delta + b - s
            count_all += minute.count
            for item in minute.big[:1]:
                if big is None or item[2] > big[2]:
                    big = [*item, minute.venue]
        own = [minute for minute in bucket if minute.venue == reference]
        rows = sorted(levels.items())
        out.append({
            "at": at,
            "o": own[0].o if own else None, "h": max((m.h for m in own), default=None),
            "l": min((m.l for m in own), default=None), "c": own[-1].c if own else None,
            "buy": buy, "sell": sell, "delta": delta, "count": count_all,
            "max": max(high_delta, delta, 0.0), "min": min(low_delta, delta, 0.0),
            "levels": [[y, s, b] for y, (s, b) in rows],
            "poc": max(rows, key=lambda row: sum(row[1]))[0] if rows else None,
            "big": big, "gaps": missing(spans, at, at + step),
        })  # fmt: skip
    return out


def with_cumulative(found: list[Minute], series: list[dict], step: int) -> int | None:
    """Ajoute ``cvd``, somme des deltas depuis minuit UTC. Rend le début réel si minuit n'a pas été lu."""
    sums: dict[int, float] = {}
    for minute in found:
        day = minute.at // DAY_MS
        sums[day] = sums.get(day, 0.0)
    order = iter(found)
    minute = next(order, None)
    running, day = 0.0, None
    for bar in series:
        while minute is not None and minute.at < bar["at"] + step:
            if minute.at // DAY_MS != day:
                day, running = minute.at // DAY_MS, 0.0
            running += sum(buy - sell for _, buy, sell in minute.cells)
            minute = next(order, None)
        bar["cvd"] = running if day == bar["at"] // DAY_MS else 0.0
    return found[0].at if found else None


def with_vwap(found: list[Minute], series: list[dict], step: int, tick: float) -> None:
    """Prix moyen pondéré depuis minuit UTC et son écart type, pris au milieu de chaque niveau fin."""
    order = iter(found)
    minute = next(order, None)
    volume = first = second = 0.0
    day = None
    for bar in series:
        while minute is not None and minute.at < bar["at"] + step:
            if minute.at // DAY_MS != day:
                day, volume, first, second = minute.at // DAY_MS, 0.0, 0.0, 0.0
            for at, buy, sell in minute.cells:
                price, amount = (at + 0.5) * tick, buy + sell
                volume, first, second = volume + amount, first + price * amount, second + price * price * amount
            minute = next(order, None)
        if volume and day == bar["at"] // DAY_MS:
            mean = first / volume
            bar["vwap"], bar["sigma"] = mean, math.sqrt(max(0.0, second / volume - mean * mean))
        else:
            bar["vwap"] = bar["sigma"] = None


def value_area(rows: list[list]) -> dict | None:
    """``rows`` : ``[rang, montant]``. Zone de 70 % étendue depuis le prix le plus échangé, du côté le plus fort."""
    if not rows:
        return None
    held = dict(rows)
    low, high = min(held), max(held)
    volumes = [held.get(y, 0.0) for y in range(low, high + 1)]
    top = max(range(len(volumes)), key=volumes.__getitem__)
    i = j = top
    total, goal = volumes[top], sum(volumes) * 0.7
    while total < goal * (1 - 1e-12) and (i > 0 or j < len(volumes) - 1):
        above = volumes[j + 1] if j + 1 < len(volumes) else -1.0
        below = volumes[i - 1] if i else -1.0
        if above >= below:
            j += 1
            total += above
        else:
            i -= 1
            total += below
    return {"poc": low + top, "vah": low + j, "val": low + i}


def profile_rows(found: list[Minute], group: int) -> list[list]:
    levels: dict = {}
    for minute in found:
        _add(levels, minute.cells, group)
    return [[y, sell, buy] for y, (sell, buy) in sorted(levels.items())]


def imbalance(levels: dict, y: int, ratio: float) -> tuple[bool, bool]:
    """Vente, achat. Diagonale : achats à ce prix contre ventes au prix inférieur, et l'inverse. Rien en face : non."""
    sell, buy = levels[y]
    above, below = levels.get(y + 1), levels.get(y - 1)
    return bool(above and above[1] > 0 and sell >= ratio * above[1]), bool(below and below[0] > 0 and buy >= ratio * below[0])


def readings(series: list[dict], step_price: float, ratio: float) -> dict:
    zones, unfinished, naked, absorption, divergence = [], [], [], [], []
    tables = [{y: (sell, buy) for y, sell, buy in bar["levels"]} for bar in series]
    for i, (bar, levels) in enumerate(zip(series, tables)):
        bar["imbalance"] = []
        if not levels:
            continue
        ys = sorted(levels)
        flags = {y: imbalance(levels, y, ratio) for y in ys}
        bar["imbalance"] = [[y, int(sell), int(buy)] for y, (sell, buy) in flags.items() if sell or buy]
        for side in (0, 1):
            start = last = None
            for y in [*ys, None]:
                if y is not None and flags[y][side] and (start is None or y == last + 1):
                    start, last = y if start is None else start, y
                    continue
                if start is not None and last - start >= 2:
                    zones.append({"bar": i, "side": "buy" if side else "sell", "low": start, "high": last})
                start = last = y if y is not None and flags[y][side] else None
        later = [table for table in tables[i + 1 :] if table]
        top, bottom = ys[-1], ys[0]
        for y, up in ((top, True), (bottom, False)):
            passed = any(max(table) > y if up else min(table) < y for table in later)
            if min(levels[y]) > 0 and not passed:
                unfinished.append({"bar": i, "level": y, "side": "high" if up else "low"})
        if later and not any(bar["poc"] in table for table in later):
            naked.append({"bar": i, "level": bar["poc"]})
        volume = bar["buy"] + bar["sell"]
        average = volume / len(ys)
        if bar["c"] is not None:
            close = math.floor(bar["c"] / step_price + 1e-9)
            for y, up in dict.fromkeys(((bottom, 1), (bottom + 1, 1), (top, -1), (top - 1, -1))):
                if y not in levels:
                    continue
                sell, buy = levels[y]
                hit = sell if up > 0 else buy
                if sell + buy >= 1.3 * average and hit >= 0.55 * (sell + buy) and up * (close - y) >= 1:
                    absorption.append({"bar": i, "level": y, "side": "buyers" if up > 0 else "sellers"})
            move = bar["c"] - bar["o"]
            if move * bar["delta"] < 0 and abs(bar["delta"]) >= 0.1 * volume:
                divergence.append({"bar": i, "delta": "positive" if bar["delta"] > 0 else "negative"})
    for zone in zones:  # une zone s'arrête quand le prix la traverse
        crossed = (
            i for i, table in enumerate(tables)
            if i > zone["bar"] and table and (min(table) < zone["low"] if zone["side"] == "buy" else max(table) > zone["high"])
        )  # fmt: skip
        zone["until"] = next(crossed, None)
    return {"zones": zones, "unfinished": unfinished, "naked_poc": naked, "absorption": absorption, "divergence": divergence}


def flow(found: list[Minute], spans: dict, reference: str, end: int) -> list[dict]:
    """Flux sur des minutes closes. ``rate`` compare le volume par minute à celui de la dernière heure."""
    out = []
    for length in (1, 5, 15, 60):
        start = end - length * MINUTE_MS
        inside = [minute for minute in found if start <= minute.at < end]
        buy = sum(cell[1] for minute in inside for cell in minute.cells)
        sell = sum(cell[2] for minute in inside for cell in minute.cells)
        own = [minute for minute in inside if minute.venue == reference]
        out.append({
            "minutes": length, "buy": buy, "sell": sell, "count": sum(minute.count for minute in inside),
            "price_pct": (own[-1].c / own[0].o - 1) * 100 if own else None, "gaps": missing(spans, start, end),
        })  # fmt: skip
    hour = out[-1]
    total = hour["buy"] + hour["sell"]
    for item in out:
        whole = not item["gaps"] and not hour["gaps"] and total > 0 and item["minutes"] < 60
        item["rate"] = (item["buy"] + item["sell"]) / item["minutes"] / (total / 60) if whole else None
    return out


def strong_zones(found: list[Minute], tick: float, count: int = 2) -> dict:
    """Prix les plus échangés d'une heure, jamais deux prix voisins."""
    if not found:
        return {"step": tick, "rows": []}
    spread = max(minute.h for minute in found) - min(minute.l for minute in found)
    group = grouping(spread, tick, 14)
    rows = profile_rows(found, group)
    total, out = sum(sell + buy for _, sell, buy in rows), []
    for y, sell, buy in sorted(rows, key=lambda row: -(row[1] + row[2])):
        if len(out) == count:
            break
        if all(abs(y - other["level"]) > 1 for other in out):
            out.append({"level": y, "sell": sell, "buy": buy, "share_pct": 100 * (sell + buy) / total})
    return {"step": tick * group, "rows": out}


def nice_step(size: float) -> float:
    """Pas rond (1, 2 ou 5 × 10^k) juste sous une hauteur."""
    return nice_tick(size / 2e-4)


def lever_zones(series: list[dict], step: float, kept: int = 2) -> list[list]:
    """Prix où des positions seraient sorties de force : ``[côté, levier, bas, haut, depuis, force]``.

    Estimation, pas une mesure : chaque bougie est supposée ouvrir des positions à son prix moyen, à parts fixes de
    levier. Un niveau disparaît quand le prix le touche. ``force`` compare une zone à la plus forte (1) ; aucun montant
    n'est rendu, car le volume échangé n'est pas le montant des positions.
    """
    held: dict[tuple[str, int], dict[int, list]] = {(side, lever): {} for side in ("long", "short") for lever in LEVERAGE}
    for bar in series:
        if bar["o"] is None:
            continue
        price = (bar["h"] + bar["l"] + bar["c"]) / 3
        for (side, lever), levels in held.items():
            long = side == "long"
            for y in [y for y in levels if (bar["l"] <= (y + 1) * step if long else bar["h"] >= y * step)]:
                del levels[y]
            away = 1 / lever - MAINTENANCE
            y = math.floor(price * (1 - away if long else 1 + away) / step)
            if bar["l"] <= (y + 1) * step if long else bar["h"] >= y * step:
                continue  # déjà atteint pendant la bougie
            row = levels.setdefault(y, [0.0, bar["at"]])
            row[0] += (bar["buy"] if long else bar["sell"]) * LEVERAGE[lever]
    out = []
    for (side, lever), levels in held.items():
        chosen: list[int] = []
        for y in sorted(levels, key=lambda y: -levels[y][0]):
            if levels[y][0] > 0 and len(chosen) < kept and all(abs(y - other) > 1 for other in chosen):
                chosen.append(y)
        out += [[side, lever, y * step, (y + 1) * step, levels[y][1], levels[y][0]] for y in chosen]
    most = max((row[5] for row in out), default=0.0)
    return [[*row[:5], round(row[5] / most, 3)] for row in out]


def per_day(rate_pct, hours) -> float | None:
    return None if rate_pct is None or not hours else rate_pct * 24 / hours


def middle(values) -> float | None:
    held = [value for value in values if value is not None]
    return median(held) if held else None
