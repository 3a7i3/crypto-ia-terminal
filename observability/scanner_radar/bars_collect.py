"""Lecture des bougies des actifs classés : un appel par contrat et par minute, un fichier par contrat.

Appelé par ``collect`` avec le même client, donc sous la même limite de débit. La première lecture, ou une
reprise après un long arrêt, relit tout en deux appels. Ensuite seules les dernières minutes sont lues ; leur
recouvrement avec le fichier précédent doit être identique, sinon tout est relu.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import bars, compute
from .contract import SYMBOL

OVERLAP_S = 5 * 60
DROP_AFTER_MS = 2 * 3_600_000  # un actif sorti du classement garde ses bougies deux heures, avec leur âge


def _minutes(client, symbol: str, start: int, read_ms: int) -> dict:
    read_s = read_ms // 1000
    found = _bars(client.data(f"kline/{symbol}?interval=Min1&start={start}&end={read_s}"))
    # Une bougie ouverte après l'heure notée avant l'appel sera lue à la passe suivante.
    found = {at: bar for at, bar in found.items() if at <= read_s}
    if not found or read_ms - max(found) * 1000 > bars.NEWEST_MAX_MS:
        raise compute.SourceInvalid("bougies en retard")
    return found


def _bars(data) -> dict:
    return {at: (*c[:4], c[5]) for at, c in compute.candles(data).items()}


def read_symbol(client, symbol: str, previous: dict | None, now_ms) -> dict:
    read_ms = now_ms()
    read_s = read_ms // 1000
    oldest = read_s // 60 * 60 - (bars.KEEP["1m"] - 1) * 60
    if previous is not None and previous["read_ms"] <= read_ms:
        known = {at: bar for at, bar in bars.held(previous, "1m").items() if at >= oldest}
        if known:
            fresh = _minutes(client, symbol, max(known) - OVERLAP_S, read_ms)
            common = known.keys() & fresh.keys()
            if common and all(known[at] == fresh[at] for at in common):
                return bars.document(symbol, {**known, **fresh}, bars.held(previous, "15m"), read_ms)
    minutes = _minutes(client, symbol, oldest, read_ms)
    first = read_s - bars.KEEP["15m"] * 900
    quarters = _bars(client.data(f"kline/{symbol}?interval=Min15&start={first}&end={read_s}"))
    quarters = {at: bar for at, bar in quarters.items() if bars.closed(at, 900, read_ms)}
    return bars.document(symbol, minutes, quarters, read_ms)


def load(path: Path) -> dict | None:
    try:
        raw = path.read_bytes()
        doc = bars.validate(json.loads(raw)) if len(raw) <= bars.MAX_BYTES else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return doc if doc and doc["symbol"] == path.stem else None


def publish(client, folder: Path, symbols, write, workers: int, tolerance_ms: int, now_ms=None) -> dict:
    """Une panne ne touche que son contrat : son fichier reste en place et son âge le dit."""
    now_ms = now_ms or (lambda: time.time_ns() // 1_000_000)
    symbols = sorted(symbols)
    if not symbols:
        return {"written": 0, "failed": []}
    try:
        server = client.data("ping")
        if type(server) is not int or abs(server - now_ms()) > tolerance_ms:
            raise compute.SourceInvalid("heure locale et heure MEXC trop éloignées")
    except (OSError, ValueError, ArithmeticError):
        return {"written": 0, "failed": symbols}

    def one(symbol: str) -> bool:
        path = folder / f"{symbol}.json"
        try:
            write(path, read_symbol(client, symbol, load(path), now_ms), bars.MAX_BYTES)
            return True
        except (OSError, ValueError, ArithmeticError):
            return False

    with ThreadPoolExecutor(workers) as pool:
        done = list(pool.map(one, symbols))
    return {"written": sum(done), "failed": [s for s, ok in zip(symbols, done) if not ok]}


def prune(folder: Path, ranked, now_ms: int) -> None:
    for path in folder.glob("*_USDT.json"):
        old = now_ms - path.stat().st_mtime * 1000 > DROP_AFTER_MS
        if old and SYMBOL.fullmatch(path.stem) and path.stem not in ranked:
            path.unlink(missing_ok=True)
