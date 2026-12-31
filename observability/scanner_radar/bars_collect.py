"""Lecture des bougies des actifs classés, chacun sur son exchange de référence : un fichier par actif.

Appelé par ``collect`` avec les mêmes clients, donc sous les mêmes limites de débit. La première lecture, une reprise
après un long arrêt ou un changement d'exchange de référence relit tout. Ensuite seules les dernières minutes sont lues, ou
toutes depuis la plus ancienne minute manquante : une minute rendue plus tard est donc reprise. Le
recouvrement avec le fichier précédent doit être identique, sinon tout est relu.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from . import bars, compute
from .contract import SYMBOL
from .profiling import span

OVERLAP_S = 5 * 60
DROP_AFTER_MS = 2 * 3_600_000  # un actif sorti du classement garde ses bougies deux heures, avec leur âge


class Market(NamedTuple):
    symbol: str
    venue: str
    contract: str
    per: int


def _minutes(client, market: Market, start: int, read_ms: int) -> dict:
    # Une bougie ouverte après l'heure notée avant l'appel sera lue à la passe suivante.
    with span("normalise.minutes") as op:
        found = client.venue.minutes(client, market.contract, market.per, 60, start, read_ms // 1000)
        op.add(len(found))
    if not found or read_ms - max(found) * 1000 > bars.NEWEST_MAX_MS:
        raise compute.SourceInvalid("bougies en retard")
    return found


def _start(known: dict, oldest: int) -> int:
    last = max(known)
    missing = next((at for at in range(oldest, last, 60) if at not in known), last)
    return max(oldest, min(missing, last) - OVERLAP_S)


def _native_needed(previous: dict, oldest: int) -> bool:
    """Un quart d'heure troué vient de quitter la couverture des minutes : sa valeur native redevient la règle."""
    before = bars.covered_from(previous["read_ms"])
    quarters = bars.held(previous, "15m")
    return any(at not in quarters for at in range(-(-before // 900) * 900, oldest, 900))


def _known(previous: dict | None, source: tuple, read_ms: int) -> dict:
    """Minutes closes déjà connues du même exchange ; vide si le fichier ne se laisse pas lire."""
    try:
        if previous and (previous["venue"], previous["contract"]) == source[1:] and previous["read_ms"] <= read_ms:
            bars.held(previous, "15m")
            return bars.held(previous, "1m")
    except (KeyError, IndexError, TypeError, ArithmeticError):
        pass
    return {}


def read_market(client, market: Market, previous: dict | None, now_ms) -> dict:
    read_ms = now_ms()
    read_s, oldest = read_ms // 1000, bars.covered_from(read_ms)
    wide = client.venue.wide_minutes
    source = (market.symbol, market.venue, market.contract)
    with span("candles.rebuild") as op:
        known = _known(previous, source, read_ms)
        op.add(len(known))
    if known:
        with span("candles.rebuild"):
            native = _native_needed(previous, oldest)
        if not native:
            fresh = _minutes(client, market, _start(known, oldest), read_ms)
            common = known.keys() & fresh.keys()
            if common and all(known[at] == fresh[at] for at in common):
                with span("candles.rebuild") as op:
                    quarters = bars.held(previous, "15m")
                    op.add(len(quarters))
                return bars.document(*source, {**known, **fresh}, quarters, read_ms, wide)
    minutes = _minutes(client, market, oldest, read_ms)
    first = read_s // 900 * 900 - bars.KEEP["15m"] * 900
    with span("normalise.quarters") as op:
        quarters = client.venue.minutes(client, market.contract, market.per, 900, first, read_s)
        op.add(len(quarters))
    quarters = {at: bar for at, bar in quarters.items() if bars.closed(at, 900, read_ms)}
    return bars.document(*source, minutes, quarters, read_ms, wide)


def load(path: Path) -> dict | None:
    """Dernier fichier écrit par cette commande. Il n'est pas validé ici, pour ne pas payer deux fois ce contrôle à
    chaque minute : ce qui en est repris est comparé à la source, et la nouvelle publication est validée en entier."""
    with span("candles.load") as op:
        try:
            raw = path.read_bytes()
            op.add(1, len(raw))
            doc = json.loads(raw) if len(raw) <= bars.MAX_BYTES else None
            return doc if doc["schema"] == bars.SCHEMA and doc["symbol"] == path.stem else None
        except (OSError, ValueError, KeyError, TypeError):
            op.fail()
            return None


def _on_time(clients: dict, now_ms, tolerance_ms: int) -> bool:
    """Une seule heure d'exchange suffit à vérifier la nôtre."""
    for name in ("MEXC", "OKX"):
        try:
            return abs(clients[name].venue.clock(clients[name]) - now_ms()) <= tolerance_ms
        except (OSError, ValueError, ArithmeticError):
            continue
    return False


def publish(clients: dict, folder: Path, markets, write, workers: int, tolerance_ms: int, now_ms=None) -> dict:
    """Une panne ne touche que son actif : son fichier reste en place et son âge le dit."""
    now_ms = now_ms or (lambda: time.time_ns() // 1_000_000)
    markets = sorted(markets)
    if not markets:
        return {"written": 0, "failed": []}
    if not _on_time(clients, now_ms, tolerance_ms):
        return {"written": 0, "failed": [market.symbol for market in markets]}

    def one(market: Market) -> bool:
        path = folder / f"{market.symbol}.json"
        try:
            with span("candles.asset", market.venue) as op:
                op.add(1)
                write(path, read_market(clients[market.venue], market, load(path), now_ms), bars.MAX_BYTES)
            return True
        except (OSError, ValueError, ArithmeticError):
            return False

    # Un groupe par exchange : un exchange lent ne retient pas les autres.
    pools = {name: ThreadPoolExecutor(workers) for name in {market.venue for market in markets}}
    try:
        jobs = [(market.symbol, pools[market.venue].submit(one, market)) for market in markets]
        failed = [symbol for symbol, job in jobs if not job.result()]
    finally:
        for pool in pools.values():
            pool.shutdown()
    return {"written": len(markets) - len(failed), "failed": failed}


def prune(folder: Path, symbols, now_ms: int) -> None:
    for path in folder.glob("*_USDT.json"):
        old = now_ms - path.stat().st_mtime * 1000 > DROP_AFTER_MS
        if old and SYMBOL.fullmatch(path.stem) and path.stem not in symbols:
            path.unlink(missing_ok=True)
