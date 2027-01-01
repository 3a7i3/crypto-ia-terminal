"""Compare la route ``dom`` à un calcul direct depuis l'historique, sans réutiliser ses fonctions. Lecture seule.

Usage : ``OPERATOR_MARKET_BOOKS_DIR=… OPERATOR_MARKET_BOOKS_LIVE_DIR=… python -m research.market_books.juge_dom [tours]``.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from fractions import Fraction
from pathlib import Path

from observability.market_books import record
from observability.operator_api import market_dom_reader as dom

VENUES = ("MEXC", "OKX", "BITGET", "GATE", "KUCOIN", "HTX")


def exact(value) -> Fraction:
    return Fraction(repr(value))


def rows_of(root: Path, symbol: str, now: int):
    books, fills = {}, []
    for row in record.read(root, symbol, now - 300_000 + 1, now + 1):
        if isinstance(row, dict):
            unit = exact(row["unit"])
        elif row[0] == "b":
            books[row[2]] = row
        elif row[0] == "t":
            fills.append(row)
    return unit, books, fills


def expected(row, book, step: Fraction, unit: Fraction, aligned: bool, sell: bool):
    """Montant des tranches contenues dans la ligne, et vrai si toute la ligne est couverte. Fractions exactes."""
    middle = (exact(book[4]) + exact(book[6])) / 2 if aligned else 0
    far = exact(row["rank"]) * step + middle
    near = far - step if sell else far + step
    first, amounts, total = book[10], book[12 if sell else 11], 0
    for i, amount in enumerate(amounts):
        edge = (first + i + 1) * unit if sell else (first + i) * unit
        if near < edge <= far if sell else far <= edge < near:
            total += amount
    covered = far <= (first + len(amounts)) * unit if sell else far >= first * unit
    return total, covered


def main() -> int:
    source_dir, turns = Path(os.environ[dom.ROOT_ENV]) / "carnets", int(sys.argv[1]) if len(sys.argv) > 1 else 5
    checked = wrong = 0
    spent = []
    for _ in range(turns):
        copy = tempfile.TemporaryDirectory()  # les deux calculs lisent la même copie, figée
        root = Path(copy.name) / "carnets"
        shutil.copytree(source_dir, root, ignore=shutil.ignore_patterns("*.gz", ".*"))
        os.environ[dom.ROOT_ENV] = copy.name
        dom._tails.clear()
        now = time.time_ns() // 1_000_000
        for symbol in ("BTC_USDT", "ETH_USDT", "SOL_USDT"):
            unit, books, fills = rows_of(root, symbol, now)
            for source in ("ALL", *VENUES):
                for group in ("1", "2", "5"):
                    began = time.perf_counter()
                    doc = dom.read({"symbol": symbol, "source": source, "step": group}, now)
                    spent.append(time.perf_counter() - began)
                    names = [n for n in (VENUES if source == "ALL" else [source]) if n in books and now - books[n][1] + max(0, books[n][1] - books[n][3]) <= dom.FRESH_MS]
                    for sell, side in ((True, doc["asks"]), (False, doc["bids"])):
                        for row in side:
                            found = [expected(row, books[n], unit * int(group), unit, source == "ALL", sell) for n in names]
                            amount, full = sum(a for a, _ in found), all(c for _, c in found)
                            checked += 2
                            wrong += (row["usdt"] or 0) != amount
                            wrong += row["partial"] == full
                    minute = [f for f in fills if f[1] > now - 60_000 and (source == "ALL" or f[2] == source)]
                    for name, buy in (("bought_60s", 1), ("sold_60s", 0)):
                        checked += 1
                        wrong += abs(doc["measures"][name] - sum(f[4] for f in minute if f[5] == buy)) > 1
        copy.cleanup()
        time.sleep(1)
    print(json.dumps({"comparaisons": checked, "écarts": wrong, "lecture_ms": round(1000 * sum(spent) / len(spent), 1), "pire_ms": round(1000 * max(spent), 1)}, ensure_ascii=False))
    return wrong > 0


if __name__ == "__main__":
    sys.exit(main())
