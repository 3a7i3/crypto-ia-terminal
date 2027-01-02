"""Valeurs par minute finie, prises à chaque famille : la matière du rejeu et des comparaisons. Aucun calcul propre ici."""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

from observability.market_books.minutes import MINUTE_MS, table

from ..f03_microstructure import windows
from ..f04_desequilibres import band, by_second
from ..f05_liquidite import cost, spread
from ..f07_relations import pairs
from ..flux import flows, middle, usable


def _f01(root, symbol, start, end) -> dict:
    fields = "trades_known", "late_ms", "max_age_ms"
    return {(row["venue"], row["minute"], field): row[field] for row in table(root, symbol, start, end) for field in fields if field in row}


def _f02(root, symbol, start, end) -> dict:
    fields = "bought_usdt", "sold_usdt", "delta_usdt", "trades"
    return {(row["venue"], row["minute"], field): row[field] if row["trades_known"] else None for row in table(root, symbol, start, end) for field in fields}


def _f03(root, symbol, start, end) -> dict:
    out = {}
    for venue, flow in flows(root, symbol, start, end)[1].items():
        for n, window in enumerate(windows(flow, start, end, 60)):
            out |= {(venue, n, field): None if window is None else getattr(window, field) for field in ("delta", "move_bps")}
    return out


def _seconds(of) -> Callable:
    def run(root, symbol, start, end) -> dict:
        unit, found = flows(root, symbol, start, end)
        return {(venue, n): value for venue, flow in found.items() for n, value in enumerate(by_second(flow, start, end, lambda row: of(row, unit)))}

    return run


def _f07(root, symbol, start, end) -> dict:
    out, found = {}, flows(root, symbol, start, end)[1]
    for one, other in pairwise(sorted(found)):
        for at in range(start, end, MINUTE_MS):
            out[one, other, at] = pairs(found[one], found[other], at, at + MINUTE_MS)["gap_p50_bps"]
    return out


def _f08(root, symbol, start, end) -> dict:
    """Dernier prix de chaque minute : l'entrée de toutes les mesures de régime."""
    out = {}
    for venue, flow in flows(root, symbol, start, end)[1].items():
        found = by_second(flow, start, end, middle)
        out |= {(venue, n): found[n * 60 + 59] for n in range((end - start) // MINUTE_MS)}
    return out


FAMILLES: dict[str, Callable] = {
    "F01": _f01, "F02": _f02, "F03": _f03,
    "F04": _seconds(lambda row, unit: band(row, unit, 5.0)),
    "F05": _seconds(lambda row, unit: cost(row, unit, 100_000.0, True)["high"] if usable(row) else spread(row)),
    "F07": _f07, "F08": _f08,
}  # fmt: skip


def finies(family: str, symbol: str, start_ms: int, end_ms: int, wait_ms: int) -> Callable[[Path, int | None], dict]:
    """La famille, limitée aux minutes finies depuis au moins ``wait_ms`` à l'instant du rejeu."""

    def run(root: Path, at_ms: int | None) -> dict:
        end = end_ms if at_ms is None else min(end_ms, start_ms + max(0, at_ms - wait_ms - start_ms) // MINUTE_MS * MINUTE_MS)
        return FAMILLES[family](root, symbol, start_ms, end) if end > start_ms else {}

    return run
