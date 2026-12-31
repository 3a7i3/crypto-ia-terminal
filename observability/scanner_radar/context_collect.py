"""Relevés du contexte sur disque : ``contexte.json`` et un petit fichier par quart d'heure, gardé trente jours.

Appelé par ``collect`` après la publication du classement, avec les réponses déjà reçues pendant la passe. Une
lecture de plus n'a lieu que si la taille des contrats n'est connue par aucun relevé.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from . import compute, context
from .contract import WINDOW_MS, interrupted
from .profiling import span

NAME = "contexte.json"
FOLDER = "quarts"
KEEP_MS = 30 * 86_400_000
WAIT_UNREAD_MS = 5 * 60_000  # délai laissé aux contrats en panne pour être relus avant la photo
LATEST_MS = 10 * 60_000  # plus tard, la photo ne décrirait plus la fin du quart d'heure : elle manque


def load(folder: Path, end_ms: int) -> dict:
    """Relevés utiles à la publication : 24 h d'entrées et le relevé qui précède la première."""
    out = {}
    for i in range(context.DAY + 1):
        end = end_ms - i * WINDOW_MS
        try:
            doc = context.upgraded(json.loads((folder / f"{end}.json").read_bytes()))
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
            continue
        if doc["window_end_ms"] == end:
            out[end] = doc
    return out


def _sizes(client, quarters: dict) -> dict:
    if "detail" not in client.last and quarters:
        held = quarters[max(quarters)]["held"]
        return {contract: Decimal(fact[1]) for contract, fact in held.items() if fact[1] is not None}
    if "detail" not in client.last:
        client.data("detail")
    return {item.contract: item.size for item in client.venue.contracts(client.heard())[0]}


def publish(client, folder: Path, radar: dict, latest: dict, write, now_ms: int) -> dict:
    if "ticker" not in client.last:
        raise compute.SourceInvalid("prix non lus")
    store, end = folder / FOLDER, radar["window"]["end_ms"]
    store.mkdir(exist_ok=True)
    with span("context.load") as op:
        quarters = load(store, end)
        op.add(len(quarters))
    with span("context.readings"):
        read = context.readings(client.last["ticker"], now_ms)
        sizes = _sizes(client, quarters)
    unread = {r["symbol"] for r in radar["rows"] if interrupted(r)}
    age = now_ms - end
    if end not in quarters and age <= LATEST_MS and (not unread or age >= WAIT_UNREAD_MS):
        followed = {tuple(entry[2:4]) for q in quarters.values() for entry in (q["ranked"] or {}).values()}
        with span("context.photo"):
            photo = context.validate_quarter(context.quarter(radar["rows"], unread, read, sizes, latest, followed, end))
        write(store / f"{end}.json", photo, context.MAX_BYTES)
        quarters[end] = photo
    ranked = {r["symbol"]: r["positions"] for r in radar["rows"] if r["positions"]}
    kept = []
    for path in store.glob("*.json"):
        if path.stem.isdigit() and int(path.stem) < end - KEEP_MS:
            path.unlink(missing_ok=True)
        elif path.stem.isdigit() and int(path.stem) <= end:
            kept.append(int(path.stem))
    with span("context.compute") as op:
        op.add(len(ranked))
        doc = context.validate(context.publication(ranked, read, sizes, quarters, min(kept, default=None), end, now_ms))
    write(folder / NAME, doc, context.MAX_BYTES)
    return doc["history"]
