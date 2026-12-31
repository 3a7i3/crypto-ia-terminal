"""Mémoire des volumes par contrat : 676 quarts d'heure clos, puis le quart d'heure observé.

Un quart d'heure clos ne change plus : seules les dernières bougies sont relues, avec un recouvrement qui doit être
identique, sinon tout est relu. Ce fichier n'est qu'une économie d'appels : absent ou illisible, il se reconstruit.
Une valeur vaut une chaîne en USDT, ``None`` si la bougie manque, ``False`` si son volume n'est pas en USDT.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from . import compute
from .contract import HISTORY_WINDOWS, VENUE_NAMES
from .profiling import span
from .venues import Listing, Venue

SCHEMA = "market-volumes/1"
MAX_BYTES = 80_000_000
SPAN = HISTORY_WINDOWS + 1
STEP = compute.WINDOW_S
OVERLAP = 3
CATCH_UP = 96  # au-delà d'un jour de retard, tout est relu


def _value(bar: tuple | None, size: Decimal):
    if bar is None:
        return None
    return format(bar[5], "f") if compute.is_usdt(bar, size) else False


def _reason(amounts: list) -> str | None:
    if amounts[-1] is None:
        return "WINDOW_INCOMPLETE"
    if None in amounts:
        return "HISTORY_SHORT"
    return "UNIT_UNKNOWN" if False in amounts else None


def refresh(venue: Venue, client, item: Listing, old: dict | None, start: int) -> dict:
    """Lecture d'un contrat jusqu'au quart d'heure ouvert à ``start`` (secondes)."""
    fresh = _follow(venue, client, item, old, start) if old else None
    return fresh or _build(venue, client, item, [], start - HISTORY_WINDOWS * STEP, start, None)


def _follow(venue: Venue, client, item: Listing, old: dict, start: int) -> dict | None:
    late = (start - old["start"]) // STEP
    same = [old["size"], old["per"], old["asset"]] == [str(item.size), item.per, item.asset]
    if not same or not 0 <= late <= CATCH_UP:
        return None
    first = old["start"] - OVERLAP * STEP
    # Un trou publié plus tard doit être repris : la relecture part du plus ancien trou récent.
    recent = [i for i in range(SPAN - CATCH_UP, SPAN) if old["amounts"][i] is None]
    if recent:
        first = min(first, old["start"] - (SPAN - 1 - recent[0]) * STEP)
    kept = old["amounts"][: SPAN - 1 - (old["start"] - first) // STEP]
    known = old["amounts"][len(kept) :]
    new = _build(venue, client, item, kept, first, start, old["price"])
    again = new["amounts"][SPAN - len(known) - late : SPAN - late if late else None]
    return new if all(a is None or a == b for a, b in zip(known, again)) else None


def _build(venue: Venue, client, item: Listing, kept: list, first: int, start: int, price: str | None) -> dict:
    with span("normalise.quarters") as op:
        bars = venue.bars(client, item.contract, STEP, first, start)
        op.add(len(bars))
    amounts = list(kept)
    for at in range(first, start + 1, STEP):
        value = _value(bars.get(at), item.size)
        if value is None and venue.silent_gaps and at * 1000 >= item.since_ms and (bars or price):
            value = "0"
        amounts.append(value)
    amounts = amounts[-SPAN:]
    observed = bars.get(start)
    if bars:
        price = format(bars[max(bars)][3], "f")
    return {
        "asset": item.asset,
        "per": item.per,
        "size": str(item.size),
        "since_ms": item.since_ms,
        "start": start,
        "price": price,
        "bar": None if observed is None else [format(v, "f") for v in observed],
        "reason": _reason(amounts),
        "amounts": amounts,
    }


def lost(item: Listing, old: dict | None) -> dict:
    """Contrat non lu : ses anciens volumes restent pour la reprise, mais il ne compte pas."""
    base = old or {"start": 0, "price": None, "bar": None, "amounts": [None] * SPAN}
    return {**base, "asset": item.asset, "per": item.per, "size": str(item.size),
            "since_ms": item.since_ms, "reason": "FEED_INTERRUPTED"}  # fmt: skip


def listing_of(contract: str, entry: dict) -> Listing:
    return Listing(contract, entry["asset"], entry["per"], Decimal(entry["size"]), entry["since_ms"])


def part(entry: dict) -> dict:
    """Lecture prête pour l'addition."""
    if entry["reason"]:
        return {"reason": entry["reason"]}
    price = Decimal(entry["price"]) / entry["per"]
    return {"reason": None, "price": price, "amounts": [Decimal(v) for v in entry["amounts"]]}


def load(path: Path) -> dict:
    """``{exchange: {contrat: lecture}}``, vide au moindre doute."""
    try:
        raw = path.read_bytes()
        doc = json.loads(raw) if len(raw) <= MAX_BYTES else None
        if doc["schema"] != SCHEMA or set(doc["venues"]) != set(VENUE_NAMES):
            return {}
        entries = [e for venue in doc["venues"].values() for e in venue.values()]
        fields = {"asset", "per", "size", "since_ms", "start", "price", "bar", "reason", "amounts"}
        ok = all(set(e) == fields and len(e["amounts"]) == SPAN and type(e["start"]) is int for e in entries)
        return doc["venues"] if ok else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def document(book: dict) -> dict:
    return {"schema": SCHEMA, "venues": {name: book.get(name, {}) for name in VENUE_NAMES}}
