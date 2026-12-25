"""Relevés du contexte sur disque : ``contexte.json`` et un petit fichier par quart d'heure, gardé trente jours.

Appelé par ``collect`` après la publication du classement, avec les réponses déjà reçues pendant la passe. Une
lecture de plus n'a lieu que si la taille des contrats n'est connue par aucun relevé.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from . import compute, context
from .contract import WINDOW_MS

NAME = "contexte.json"
FOLDER = "quarts"
KEEP_MS = 30 * 86_400_000
WAIT_UNREAD_MS = 5 * 60_000  # délai laissé aux contrats en panne pour être relus avant la photo
LATEST_MS = 10 * 60_000  # plus tard, la photo ne décrirait plus la fin du quart d'heure : elle manque


class Heard:
    """Garde les dernières réponses communes à toute la passe, pour ne pas les redemander."""

    def __init__(self, client):
        self._client, self.last = client, {}

    def data(self, path: str):
        value = self._client.data(path)
        if path in ("ticker", "detail"):
            self.last[path] = value
        return value


def load(folder: Path, end_ms: int) -> dict:
    """Relevés utiles à la publication : 24 h d'entrées et le relevé qui précède la première."""
    out = {}
    for i in range(context.DAY + 1):
        end = end_ms - i * WINDOW_MS
        try:
            doc = context.validate_quarter(json.loads((folder / f"{end}.json").read_bytes()))
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
            continue
        if doc["window_end_ms"] == end:
            out[end] = doc
    return out


def _sizes(client: Heard, quarters: dict) -> dict:
    if "detail" not in client.last and quarters:
        facts = quarters[max(quarters)]["facts"]
        return {symbol: Decimal(fact[1]) for symbol, fact in facts.items() if fact[1] is not None}
    data = client.last["detail"] if "detail" in client.last else client.data("detail")
    return compute.universe(data)[0]


def publish(client: Heard, folder: Path, radar: dict, retry, write, now_ms: int) -> dict:
    if "ticker" not in client.last:
        raise compute.SourceInvalid("prix non lus")
    store, end = folder / FOLDER, radar["window"]["end_ms"]
    store.mkdir(exist_ok=True)
    quarters = load(store, end)
    read = context.readings(client.last["ticker"], now_ms)
    sizes = _sizes(client, quarters)
    unread = {r["symbol"] for r in radar["rows"] if r["reason"] in retry}
    age = now_ms - end
    if end not in quarters and age <= LATEST_MS and (not unread or age >= WAIT_UNREAD_MS):
        photo = context.validate_quarter(context.quarter(radar["rows"], unread, read, sizes, end))
        write(store / f"{end}.json", photo, context.MAX_BYTES)
        quarters[end] = photo
    ranked = {r["symbol"] for r in radar["rows"] if r["status"] == "RANKED"}
    kept = []
    for path in store.glob("*.json"):
        if path.stem.isdigit() and int(path.stem) < end - KEEP_MS:
            path.unlink(missing_ok=True)
        elif path.stem.isdigit() and int(path.stem) <= end:
            kept.append(int(path.stem))
    doc = context.publication(ranked, read, sizes, quarters, min(kept, default=None), end, now_ms)
    write(folder / NAME, context.validate(doc), context.MAX_BYTES)
    return doc["history"]
