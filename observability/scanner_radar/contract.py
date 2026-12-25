"""Contrat ``market-radar/3`` : validé par le producteur avant écriture et par l'API avant service."""

from __future__ import annotations

import math
import re
from fractions import Fraction

SCHEMA = "market-radar/3"
MINUTE_MS = 60_000
WINDOW_MINUTES = 15
WINDOW_MS = WINDOW_MINUTES * MINUTE_MS
REFERENCE_WINDOWS = 672  # 7 jours de quarts d'heure : sert au plancher
# Volume habituel : pour chacun des 7 jours précédents, le même quart d'heure et les 4 de chaque côté (± 1 h).
SAME_HOUR_OFFSETS = tuple(96 * day + near for day in range(1, 8) for near in range(-4, 5))
SAME_HOUR_WINDOWS = len(SAME_HOUR_OFFSETS)
USUAL_BOUND = 2  # l'habitude à cette heure reste entre la moitié et le double de la médiane des 7 jours
HISTORY_WINDOWS = max(SAME_HOUR_OFFSETS)  # le quart d'heure le plus ancien utilisé
FLOOR_USDT = 10_000  # médiane minimale par quart d'heure, sur 7 jours, pour entrer au classement
MAX_BYTES = 2_000_000
# Ordre d'affichage des actifs hors classement : les pannes d'abord, le simple manque de volume en dernier.
REASONS = (
    "FEED_INTERRUPTED",
    "WINDOW_INCOMPLETE",
    "HISTORY_SHORT",
    "UNIT_UNKNOWN",
    "MEDIAN_ZERO",
    "BELOW_FLOOR",
)
SYMBOL = re.compile(r"[A-Z0-9]{1,24}_USDT")
_DECIMAL = re.compile(r"\d{1,20}(\.\d{1,20})?")
_DOC = {
    "schema", "venue", "product", "window", "reference_windows", "same_hour_windows", "floor_usdt",
    "generated_ms", "coverage", "rows",
}  # fmt: skip
_ROW = {
    "symbol", "base", "quote", "rank", "multiple", "volume_usdt", "usual_usdt", "median_7d_usdt",
    "price", "change_pct", "open", "closes", "observation", "status", "reason",
}  # fmt: skip


class ContractError(ValueError):
    pass


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise ContractError(what)


def _number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _instant(value) -> bool:
    return type(value) is int and value > 0


def ratio(row: dict) -> Fraction:
    """Multiple exact : volume du quart d'heure ÷ volume habituel à cette heure, sans passage par un nombre flottant."""
    return Fraction(row["volume_usdt"]) / Fraction(row["usual_usdt"])


def _ranked(row: dict) -> None:
    _need(row["reason"] is None and type(row["rank"]) is int, "ranked.rank")
    for name in ("volume_usdt", "usual_usdt", "median_7d_usdt"):
        _need(isinstance(row[name], str) and _DECIMAL.fullmatch(row[name]) is not None, f"ranked.{name}")
    usual, week = Fraction(row["usual_usdt"]), Fraction(row["median_7d_usdt"])
    _need(week >= FLOOR_USDT, "ranked.median_7d_usdt")
    _need(week / USUAL_BOUND <= usual <= week * USUAL_BOUND, "ranked.usual_usdt")
    _need(type(row["multiple"]) is float and row["multiple"] == float(ratio(row)), "ranked.multiple")
    _need(row["change_pct"] is not None and row["observation"] is not None, "ranked.facts")
    closes = row["closes"]
    _need(len(closes) == WINDOW_MINUTES and None not in closes, "ranked.closes")
    _need(_number(row["open"]) and row["open"] > 0, "ranked.open")
    # La courbe et la variation partent du même prix et finissent au même prix.
    drawn = (closes[-1] / row["open"] - 1) * 100
    _need(abs(drawn - row["change_pct"]) <= 1e-9, "ranked.change")


def _row(row, seen: set) -> None:
    _need(isinstance(row, dict) and set(row) == _ROW, "row.fields")
    symbol = row["symbol"]
    _need(isinstance(symbol, str) and SYMBOL.fullmatch(symbol) is not None, "row.symbol")
    _need(symbol not in seen, "row.duplicate")
    seen.add(symbol)
    _need([row["base"], row["quote"]] == symbol.split("_"), "row.pair")
    price = row["price"]
    if price is not None:
        _need(isinstance(price, dict) and set(price) == {"value", "observed_ms"}, "row.price")
        _need(isinstance(price["value"], str) and _DECIMAL.fullmatch(price["value"]) is not None, "price.value")
        _need(float(price["value"]) > 0 and _instant(price["observed_ms"]), "price.value")
    _need(row["change_pct"] is None or _number(row["change_pct"]), "row.change_pct")
    closes = row["closes"]
    _need(isinstance(closes, list) and len(closes) in (0, WINDOW_MINUTES), "row.closes")
    _need(all(c is None or _number(c) and c > 0 for c in closes), "row.closes")
    seen_range = row["observation"]
    if seen_range is not None:
        _need(isinstance(seen_range, dict) and set(seen_range) == {"kind", "pct"}, "row.observation")
        _need(seen_range["kind"] == "price_range", "observation.kind")
        _need(_number(seen_range["pct"]) and seen_range["pct"] >= 0, "observation.pct")
    if row["status"] == "RANKED":
        _ranked(row)
    else:
        _need(row["status"] == "EXCLUDED" and row["reason"] in REASONS, "excluded.reason")
        unranked = ("rank", "multiple", "volume_usdt", "usual_usdt", "median_7d_usdt", "open")
        _need(all(row[name] is None for name in unranked), "excluded.rank")


def sort_key(row: dict) -> tuple:
    """Multiple exact décroissant, puis symbole ; les motifs d'exclusion suivent ``REASONS``."""
    if row["status"] == "RANKED":
        return (0, -ratio(row), row["symbol"])
    return (1, REASONS.index(row["reason"]), row["symbol"])


def coverage(rows: list, unclassified: int) -> dict:
    return {
        "contracts": len(rows),
        "read": sum(r["reason"] != "FEED_INTERRUPTED" for r in rows),
        "ranked": sum(r["status"] == "RANKED" for r in rows),
        "unclassified": unclassified,
    }


def validate(doc) -> dict:
    _need(isinstance(doc, dict) and set(doc) == _DOC, "doc.fields")
    _need((doc["schema"], doc["venue"], doc["product"]) == (SCHEMA, "MEXC", "PERP"), "doc.identity")
    rule = (doc["reference_windows"], doc["same_hour_windows"], doc["floor_usdt"])
    _need(rule == (REFERENCE_WINDOWS, SAME_HOUR_WINDOWS, FLOOR_USDT), "doc.rule")
    window = doc["window"]
    _need(isinstance(window, dict) and set(window) == {"start_ms", "end_ms", "minutes"}, "window.fields")
    start, end = window["start_ms"], window["end_ms"]
    _need(_instant(start) and _instant(end) and window["minutes"] == WINDOW_MINUTES, "window.bounds")
    _need(start % WINDOW_MS == 0 and end - start == WINDOW_MS, "window.bounds")
    _need(_instant(doc["generated_ms"]) and doc["generated_ms"] >= end, "doc.generated_ms")
    rows = doc["rows"]
    _need(isinstance(rows, list) and len(rows) > 0, "doc.rows")
    seen: set = set()
    for row in rows:
        _row(row, seen)
    keys = [sort_key(r) for r in rows]
    _need(keys == sorted(keys), "rows.order")
    ranks = [r["rank"] for r in rows if r["status"] == "RANKED"]
    _need(ranks == list(range(1, len(ranks) + 1)), "rows.rank")
    cover = doc["coverage"]
    _need(isinstance(cover, dict) and type(cover.get("unclassified")) is int, "doc.coverage")
    _need(cover["unclassified"] >= 0 and cover == coverage(rows, cover["unclassified"]), "doc.coverage")
    return doc
