"""Agrégats d'un actif : une heure de minutes, par exchange et par prix. Calcul pur, sans réseau ni fichier.

Une minute garde ``[open, high, low, close, exécutions, niveaux, plus grosses]`` ; un niveau garde
``[rang de prix, achats, ventes]`` en USDT. Une exécution réunit les transactions d'un même exchange, à la même
milliseconde et dans le même sens : un gros ordre est servi par plusieurs contreparties.

``cover`` dit quand chaque exchange a été lu sans trou. Hors de ces intervalles, l'absence de transaction ne vaut pas
zéro : elle est inconnue.
"""

from __future__ import annotations

import math

SCHEMA = "market-tape-hour/1"
HOUR_MS, MINUTE_MS = 3_600_000, 60_000
BIGGEST = 5  # plus grosses exécutions gardées par minute et par exchange


def nice_tick(price: float) -> float:
    """Pas rond (1, 2 ou 5 × 10^k) juste sous 0,02 % du prix."""
    raw = price * 2e-4
    power = 10.0 ** math.floor(math.log10(raw))
    step = next(k for k in (5, 2, 1) if k * power <= raw * (1 + 1e-9))
    return float(f"{step * power:.12g}")


def level(price: float, tick: float) -> int:
    return math.floor(price / tick + 1e-9)


class Hour:
    """Une heure d'un actif, écrite telle quelle dans un fichier."""

    def __init__(self, symbol: str, hour_ms: int, tick: float):
        self.symbol, self.hour_ms, self.tick = symbol, hour_ms, tick
        self.venues: dict[str, dict] = {}

    def _venue(self, venue: str) -> dict:
        return self.venues.setdefault(venue, {"cover": [], "minutes": {}})

    def add(self, venue: str, at_ms: int, price: float, usdt: float, buy: bool, count: int = 1) -> None:
        minutes = self._venue(venue)["minutes"]
        key = str((at_ms - self.hour_ms) // MINUTE_MS)
        row = minutes.get(key)
        if row is None:
            row = minutes[key] = [price, price, price, price, 0, {}, [], at_ms, at_ms]
        if at_ms < row[7]:
            row[0], row[7] = price, at_ms
        if at_ms >= row[8]:
            row[3], row[8] = price, at_ms
        row[1], row[2] = max(row[1], price), min(row[2], price)
        row[4] += count
        at = level(price, self.tick)
        cell = row[5].setdefault(at, [0.0, 0.0])
        cell[0 if buy else 1] += usdt

    def biggest(self, venue: str, at_ms: int, price: float, usdt: float, buy: bool) -> None:
        row = self._venue(venue)["minutes"][str((at_ms - self.hour_ms) // MINUTE_MS)]
        row[6].append([at_ms, price, usdt, int(buy)])
        row[6].sort(key=lambda item: -item[2])
        del row[6][BIGGEST:]

    def covered(self, venue: str, start_ms: int, end_ms: int) -> None:
        """Prolonge l'intervalle lu ; un trou en ouvre un nouveau."""
        start_ms, end_ms = max(start_ms, self.hour_ms), min(end_ms, self.hour_ms + HOUR_MS)
        if end_ms <= start_ms:
            return
        cover = self._venue(venue)["cover"]
        if cover and start_ms <= cover[-1][1]:
            cover[-1][1] = max(cover[-1][1], end_ms)
        else:
            cover.append([start_ms, end_ms])

    def document(self) -> dict:
        venues = {}
        for name, venue in self.venues.items():
            minutes = {}
            for key, row in venue["minutes"].items():
                levels = [[at, round(buy, 2), round(sell, 2)] for at, (buy, sell) in sorted(row[5].items())]
                big = [[at, price, round(usdt, 2), side] for at, price, usdt, side in row[6]]
                minutes[key] = [*row[:5], levels, big]
            venues[name] = {"cover": venue["cover"], "minutes": minutes}
        return {"schema": SCHEMA, "symbol": self.symbol, "hour_ms": self.hour_ms, "tick": self.tick, "venues": venues}

    @classmethod
    def restore(cls, doc: dict) -> Hour:
        hour = cls(doc["symbol"], doc["hour_ms"], doc["tick"])
        for name, venue in validate(doc)["venues"].items():
            minutes = {}
            for key, row in venue["minutes"].items():
                start = hour.hour_ms + int(key) * MINUTE_MS
                levels = {at: [buy, sell] for at, buy, sell in row[5]}
                minutes[key] = [*row[:5], levels, row[6], start, start + MINUTE_MS - 1]
            hour.venues[name] = {"cover": venue["cover"], "minutes": minutes}
        return hour


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise ValueError(what)


def _positive(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def validate(doc) -> dict:
    _need(isinstance(doc, dict) and doc.get("schema") == SCHEMA, "hour.schema")
    start = doc["hour_ms"]
    _need(type(start) is int and start % HOUR_MS == 0 and _positive(doc["tick"]), "hour.identity")
    for venue in doc["venues"].values():
        before = start
        for lo, hi in venue["cover"]:
            _need(before <= lo < hi <= start + HOUR_MS, "hour.cover")
            before = hi
        for key, row in venue["minutes"].items():
            _need(0 <= int(key) < 60 and len(row) == 7, "hour.minute")
            o, high, low, c, count, levels, big = row
            _need(all(map(_positive, (o, high, low, c))) and low <= min(o, c) and max(o, c) <= high, "hour.ohlc")
            _need(type(count) is int and count > 0 and bool(levels) and len(big) <= BIGGEST, "hour.count")
            _need(all(type(at) is int and min(buy, sell) >= 0 for at, buy, sell in levels), "hour.levels")
    return doc
