"""Ce qu'un futur agent lira de l'historique : un relevé par minute et par exchange. Observation seulement.

Usage : ``python -m observability.market_books.minutes DOSSIER BTC_USDT DEBUT_MS FIN_MS`` (une ligne JSON par minute).

Le delta décrit la minute écoulée ; il n'annonce pas la suivante. ``relative_volume`` compare la minute à la médiane des
vingt précédentes lues en entier : il renseigne sur l'agitation, pas sur le sens. ``book_seconds`` et ``trades_known`` disent
ce qui a vraiment été lu ; une minute coupée garde ses montants, mais aucun volume relatif.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict, deque
from collections.abc import Iterator
from pathlib import Path

from .record import read

MINUTE_MS = 60_000
BEFORE = 20
BOOK_ENOUGH = 55  # relevés d'une minute à partir desquels ses médianes sont données


def table(root: Path, symbol: str, start_ms: int, end_ms: int) -> Iterator[dict]:
    """Minutes entières de ``[start_ms, end_ms[``, bornes arrondies à la minute."""
    start, end = -(-start_ms // MINUTE_MS) * MINUTE_MS, end_ms // MINUTE_MS * MINUTE_MS
    books, traded = defaultdict(list), defaultdict(lambda: [0.0, 0.0, 0])
    cuts, venues = defaultdict(set), set()
    # Les vingt minutes d’avant servent de comparaison au volume relatif.
    for row in read(root, symbol, start - BEFORE * MINUTE_MS, end):
        if isinstance(row, dict):
            continue
        kind, at, venue = row[0], row[1], row[2]
        minute = at // MINUTE_MS * MINUTE_MS
        venues.add(venue)
        if kind == "b":
            books[minute, venue].append(row)
        elif kind == "t":
            cell = traded[minute, venue]
            cell[0 if row[5] else 1] += row[4]
            cell[2] += row[6]
        elif row[3] == "transactions":
            cuts[venue].add(minute)
    past: dict[str, deque] = {venue: deque(maxlen=BEFORE) for venue in venues}
    for minute in range(start - BEFORE * MINUTE_MS, end, MINUTE_MS):
        for venue in sorted(venues):
            frames = books.get((minute, venue), [])
            bought, sold, count = traded.get((minute, venue), (0.0, 0.0, 0))
            # Le carnet et les transactions partagent la connexion : sans relevé, elle n'est pas tenue pour ouverte.
            known = len(frames) >= BOOK_ENOUGH and minute not in cuts[venue]
            volume, held = bought + sold, past[venue]
            relative = volume / statistics.median(held) if known and len(held) == BEFORE and statistics.median(held) > 0 else None
            if known:
                held.append(volume)
            if minute < start:
                continue
            enough = len(frames) >= BOOK_ENOUGH
            middle = [(row[4] + row[6]) / 2 for row in frames]
            yield {
                "minute": minute, "symbol": symbol, "venue": venue, "book_seconds": len(frames), "trades_known": known,
                "bought_usdt": round(bought) if known or count else None, "sold_usdt": round(sold) if known or count else None,
                "delta_usdt": round(bought - sold) if known or count else None, "trades": count if known or count else None,
                "relative_volume": None if relative is None else round(relative, 3),
                "mid_open": middle[0] if enough else None, "mid_close": middle[-1] if enough else None,
                "range_bps": round((max(middle) - min(middle)) / middle[0] * 1e4, 3) if enough else None,
                "spread_bps": round(statistics.median((r[6] - r[4]) / r[4] * 1e4 for r in frames), 4) if enough else None,
                "pressure_usdt": sum(row[8] for row in frames) if enough else None,
                "near_bid_usdt": round(statistics.median(sum(r[11]) for r in frames)) if enough else None,
                "near_ask_usdt": round(statistics.median(sum(r[12]) for r in frames)) if enough else None,
            }  # fmt: skip


if __name__ == "__main__":
    folder, name, first, last = sys.argv[1:5]
    for line in table(Path(folder), name, int(first), int(last)):
        print(json.dumps(line, separators=(",", ":")))
