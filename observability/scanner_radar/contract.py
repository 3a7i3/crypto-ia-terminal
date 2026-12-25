"""Contrat ``market-radar/4`` : validé par le producteur avant écriture et par l'API avant service."""

from __future__ import annotations

import math
import re
from fractions import Fraction

SCHEMA = "market-radar/4"
VENUE_NAMES = ("MEXC", "OKX", "BITGET", "GATE", "KUCOIN", "HTX")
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
MAX_BYTES = 4_000_000
# Ordre d'affichage des actifs hors classement : les pannes d'abord, le simple manque de volume en dernier.
REASONS = (
    "FEED_INTERRUPTED",
    "WINDOW_INCOMPLETE",
    "HISTORY_SHORT",
    "UNIT_UNKNOWN",
    "MEDIAN_ZERO",
    "BELOW_FLOOR",
)
# Contrat d'un exchange laissé hors de l'addition.
LEFT_OUT = (*REASONS[:4], "PRICE_MISMATCH", "DUPLICATE")
RETRY = ("FEED_INTERRUPTED", "WINDOW_INCOMPLETE")
SYMBOL = re.compile(r"[A-Z0-9]{1,24}_USDT")
CONTRACT = re.compile(r"[A-Z0-9_-]{1,40}")
_DECIMAL = re.compile(r"\d{1,20}(\.\d{1,24})?")
_DOC = {
    "schema", "product", "window", "reference_windows", "same_hour_windows", "floor_usdt",
    "generated_ms", "coverage", "venues", "rows",
}  # fmt: skip
_ROW = {
    "symbol", "base", "quote", "rank", "multiple", "volume_usdt", "usual_usdt", "median_7d_usdt",
    "price", "change_pct", "open", "closes", "observation", "status", "reason",
    "lead", "venues", "left_out", "positions",
}  # fmt: skip
_ENTRY = {
    "venue", "contract", "rank", "multiple", "volume_usdt", "usual_usdt", "median_7d_usdt", "share_pct",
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
    """Multiple exact : volume du quart d'heure ÷ volume habituel à cette heure, sans passer par un nombre flottant."""
    return Fraction(row["volume_usdt"]) / Fraction(row["usual_usdt"])


def _volumes(item: dict, ranked: bool) -> None:
    for name in ("volume_usdt", "usual_usdt", "median_7d_usdt"):
        _need(isinstance(item[name], str) and _DECIMAL.fullmatch(item[name]) is not None, f"volumes.{name}")
    usual, week = Fraction(item["usual_usdt"]), Fraction(item["median_7d_usdt"])
    _need(week / USUAL_BOUND <= usual <= week * USUAL_BOUND, "volumes.usual_usdt")
    _need((week >= FLOOR_USDT) is ranked and (type(item["rank"]) is int) is ranked, "volumes.median_7d_usdt")
    expected = float(ratio(item)) if ranked else None
    _need(item["multiple"] == expected and type(item["multiple"]) is type(expected), "volumes.multiple")


def _parts(row: dict) -> None:
    """Exchanges additionnés : aucun en double, du plus gros volume au plus petit, et leur somme est le total."""
    entries, out = row["venues"], row["left_out"]
    _need(isinstance(entries, list) and isinstance(out, list), "row.venues")
    for item in entries:
        _need(isinstance(item, dict) and set(item) == _ENTRY and item["venue"] in VENUE_NAMES, "entry.fields")
        _need(isinstance(item["contract"], str) and CONTRACT.fullmatch(item["contract"]) is not None, "entry.contract")
        _volumes(item, item["rank"] is not None)
        _need(_number(item["share_pct"]) and 0 <= item["share_pct"] <= 100, "entry.share")
    _need(len({item["venue"] for item in entries}) == len(entries), "entry.duplicate")
    order = [(-Fraction(item["volume_usdt"]), item["venue"]) for item in entries]
    _need(order == sorted(order), "entry.order")
    for item in out:
        _need(isinstance(item, dict) and set(item) == {"venue", "contract", "reason"}, "left_out.fields")
        _need(item["venue"] in VENUE_NAMES and item["reason"] in LEFT_OUT, "left_out.reason")
        _need(isinstance(item["contract"], str) and CONTRACT.fullmatch(item["contract"]) is not None, "left_out.contract")


def _ranked(row: dict) -> None:
    _need(row["reason"] is None, "ranked.reason")
    _volumes(row, True)
    _need(sum(Fraction(v["volume_usdt"]) for v in row["venues"]) == Fraction(row["volume_usdt"]), "ranked.sum")
    lead = row["lead"]
    _need(isinstance(lead, dict) and set(lead) == {"venue", "contract", "per"}, "ranked.lead")
    _need((lead["venue"], lead["contract"]) in {(v["venue"], v["contract"]) for v in row["venues"]}, "ranked.lead")
    _need(type(lead["per"]) is int and lead["per"] > 0, "ranked.lead")
    mexc = {v["contract"] for v in row["venues"] if v["venue"] == "MEXC"}
    _need({row["positions"]} == (mexc or {None}), "ranked.positions")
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
    _parts(row)
    if row["status"] == "RANKED":
        _ranked(row)
    else:
        _need(row["status"] == "EXCLUDED" and row["reason"] in REASONS, "excluded.reason")
        unranked = ("rank", "multiple", "volume_usdt", "usual_usdt", "median_7d_usdt", "open", "lead", "positions")
        _need(all(row[name] is None for name in unranked) and row["venues"] == [], "excluded.rank")


def sort_key(row: dict) -> tuple:
    """Multiple exact décroissant, puis symbole ; les motifs d'exclusion suivent ``REASONS``."""
    if row["status"] == "RANKED":
        return (0, -ratio(row), row["symbol"])
    return (1, REASONS.index(row["reason"]), row["symbol"])


def interrupted(row: dict) -> bool:
    """Une lecture manque pour cet actif : il est peut-être plus actif que ce qui est publié."""
    return row["reason"] in RETRY or any(item["reason"] in RETRY for item in row["left_out"])


def coverage(rows: list, unclassified: int) -> dict:
    return {
        "contracts": len(rows),
        "read": sum(not interrupted(r) for r in rows),
        "ranked": sum(r["status"] == "RANKED" for r in rows),
        "unclassified": unclassified,
    }


def _venue_ranks(rows: list, name: str) -> int:
    """Classement propre à un exchange : rangs suivis, dans l'ordre exact de ses multiples."""
    found = [(v["rank"], -ratio(v), r["symbol"]) for r in rows for v in r["venues"] if v["venue"] == name and v["rank"]]
    found.sort()
    _need([f[0] for f in found] == list(range(1, len(found) + 1)), "venue.rank")
    _need([f[1:] for f in found] == sorted(f[1:] for f in found), "venue.order")
    return len(found)


def validate(doc) -> dict:
    _need(isinstance(doc, dict) and set(doc) == _DOC, "doc.fields")
    _need((doc["schema"], doc["product"]) == (SCHEMA, "PERP"), "doc.identity")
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
    venues = doc["venues"]
    _need(isinstance(venues, list) and [v["venue"] for v in venues] == list(VENUE_NAMES), "doc.venues")
    for item in venues:
        _need(set(item) == {"venue", "listed", "contracts", "read", "ranked", "unclassified"}, "venue.fields")
        counts = [item[name] for name in ("contracts", "read", "ranked", "unclassified")]
        _need(type(item["listed"]) is bool and all(type(n) is int for n in counts), "venue.fields")
        _need(counts[0] >= counts[1] >= counts[2] >= 0 <= counts[3], "venue.counts")
        _need(counts[2] == _venue_ranks(rows, item["venue"]), "venue.ranked")
    _need(doc["coverage"] == coverage(rows, sum(item["unclassified"] for item in venues)), "doc.coverage")
    return doc
