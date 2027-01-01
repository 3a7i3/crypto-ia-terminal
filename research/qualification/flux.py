"""Lecture commune des familles F02 à F08 : carnets et transactions d'un historique ``cat-market-books``, par exchange.

Rien n'est corrigé ici. ``trades.known`` dit si toutes les transactions d'un intervalle ont été lues, et ``fresh`` écarte
les carnets périmés ; une mesure refuse ce qu'elle ne sait pas, elle ne le remplace pas par zéro.
"""

from __future__ import annotations

from bisect import bisect_right
from pathlib import Path

from observability.market_books.quality import STALE_MS, Trades, stale
from observability.market_books.record import LATE_MS, read


class Flow:
    """Un exchange. ``books`` : lignes ``b`` par heure de relevé ; ``fills`` : lignes ``t`` par heure de l'exchange."""

    def __init__(self, venue: str):
        self.venue, self.trades = venue, Trades()
        self.books: list[list] = []
        self.around: list[list] = []  # carnets relevés juste avant ou juste après la période, mais valables à ses bords
        self.fills: list[list] = []
        self.clocks: list[list] = []
        self.missed: list[list] = []

    def fresh(self, limit_ms: int = STALE_MS) -> list[list]:
        """Carnets frais, bords compris : une valeur ne dépend pas de la période demandée autour d'elle."""
        return [row for row in self.around + self.books if not stale(row, limit_ms)]


def flows(root: Path, symbol: str, start_ms: int, end_ms: int) -> tuple[float, dict[str, Flow]]:
    """Largeur d'une tranche et flux de ``[start_ms, end_ms[``. La suite n'est lue que pour savoir ce qui manque."""
    found: dict[str, Flow] = {}
    unit = 0.0
    for row in read(root, symbol, start_ms - STALE_MS, end_ms + LATE_MS):
        if isinstance(row, dict):
            if unit and row["unit"] != unit:
                raise ValueError("largeur de tranche changée")
            unit = row["unit"]
            continue
        flow = found.get(row[2]) or found.setdefault(row[2], Flow(row[2]))
        if row[0] in "otx":
            flow.trades.take(row)
        if not start_ms <= row[1] < end_ms:
            if row[0] == "b" and (row[1] < start_ms or row[3] < end_ms):
                flow.around.append(row)
            continue
        where = {"b": flow.books, "t": flow.fills, "c": flow.clocks, "m": flow.missed}.get(row[0])
        if where is not None:
            where.append(row)
    for flow in found.values():
        flow.books.sort(key=lambda row: row[1])
        flow.fills.sort(key=lambda row: row[1])
    return unit, found


class AsOf:
    """Dernier carnet dont l'heure de l'exchange ne dépasse pas l'instant demandé, s'il n'est pas trop vieux."""

    def __init__(self, books: list[list]):
        self.rows = sorted(books, key=lambda row: row[3])
        self.times = [row[3] for row in self.rows]

    def at(self, ms: int, age_ms: int = STALE_MS) -> list | None:
        n = bisect_right(self.times, ms) - 1
        return self.rows[n] if n >= 0 and ms - self.times[n] <= age_ms else None


def middle(row: list) -> float:
    return (row[4] + row[6]) / 2


def usable(row: list | None) -> bool:
    """Carnet présent, frais et non croisé."""
    return row is not None and not stale(row) and 0 < row[4] < row[6]
