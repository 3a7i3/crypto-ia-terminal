"""Campagnes d'observation : contrôle avant départ, rapport d'une période. Lecture seule : rien n'est installé, arrêté ni effacé.

    python -m research.qualification.labo.campagne prevol /run/cat-market-books/etat.json /var/lib/cat-market-books/carnets JOURS
    python -m research.qualification.labo.campagne rapport CARNETS HEURES SYMBOLE DÉBUT FIN

``prevol`` sort avec 1 si un point bloque le départ. ``rapport`` se calcule sur une copie, hors de la machine de production.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

from observability.market_books.collect import FREE_BYTES
from observability.market_books.minutes import table
from observability.market_books.record import HOUR_MS
from observability.market_books.venues import FEEDS

from ..f02_transactions import report
from . import rejeu

SYMBOLS = "BTC_USDT", "ETH_USDT", "SOL_USDT"
FORMAT = "market-books/2"
QUIET_MS = 30_000  # l'état est publié bien plus souvent


def octets_par_jour(root: Path, now_ms: int) -> int | None:
    """Mesuré sur les heures compressées des dernières 24 heures ; ``None`` s'il y en a moins de six par crypto."""
    total = 0.0
    for symbol in SYMBOLS:
        sizes = [p.stat().st_size for p in (root / symbol).glob("*.jsonl.gz") if now_ms - int(p.name.split(".")[0]) <= 25 * HOUR_MS]
        if len(sizes) < 6:
            return None
        total += sum(sizes) / len(sizes) * 24
    return int(total)


def prevol(state: Path, root: Path, days: int, now_ms: int, free: int | None = None) -> dict:
    """Chaque point dit ``ok``, ``bloque`` ou ``inconnu``. Un inconnu bloque aussi : il n'est jamais pris pour un oui."""
    points: dict[str, tuple[bool | None, object]] = {}
    try:
        doc = json.loads(state.read_bytes())
    except (OSError, ValueError) as exc:
        doc = {}
        points["état du collecteur"] = (False, type(exc).__name__)
    else:
        age = now_ms - doc["written_ms"]
        points["état du collecteur"] = (0 <= age <= QUIET_MS, f"{age} ms")
    points["écriture sur le disque"] = (None if "disk_full" not in doc else not doc["disk_full"] and doc.get("pack_error") is None, doc.get("pack_error"))
    points["durée gardée"] = (None if "keep_days" not in doc else doc["keep_days"] >= days + 7, doc.get("keep_days"))
    for venue in FEEDS:
        one = doc.get("venues", {}).get(venue)
        books = one["books"].values() if one else ()
        points[f"{venue} : écoute"] = (None if one is None else one["connected"] and all(book["open"] for book in books), one and one["error"])
        clock = one and one.get("clock")
        points[f"{venue} : horloge"] = (None if not clock else clock[1] <= 1_000 and clock[2] >= -1_000, clock)
    for symbol in SYMBOLS:
        files = rejeu.heures(root, symbol)
        head = next((row for _, row in rejeu.lignes(files[-1]) if isinstance(row, dict)), {}) if files else {}
        points[f"{symbol} : format"] = (None if not head else head.get("schema") == FORMAT, head.get("schema"))
        points[f"{symbol} : lisible"] = (bool(files) and os.access(files[-1], os.R_OK), len(files))
    daily = octets_par_jour(root, now_ms)
    left = shutil.disk_usage(root).free if free is None else free
    points["place"] = (None if daily is None else left - daily * days > 2 * FREE_BYTES, {"libre": left, "par_jour": daily, "jours": days})
    out = {name: {"etat": "inconnu" if good is None else "ok" if good else "bloque", "lu": seen} for name, (good, seen) in points.items()}
    return {"depart_possible": all(one["etat"] == "ok" for one in out.values()), "lu_ms": now_ms, "points": out}


def rapport(books: Path, hours: Path, symbol: str, start_ms: int, end_ms: int, ask=None) -> dict:
    """Une période : couverture, minutes sûres, écarts avec l'officiel, périodes invalides et critères d'arrêt atteints."""
    lines: dict[str, Counter] = {}
    for row in table(books, symbol, start_ms, end_ms):
        count = lines.setdefault(row["venue"], Counter())
        count["minutes"] += 1
        count["minutes sûres"] += bool(row["trades_known"])
        count["secondes de carnet"] += row["book_seconds"]
        count["secondes de carnet frais"] += row["book_fresh_seconds"]
    official = report(books, hours, symbol, start_ms, end_ms, **({"ask": ask} if ask else {}))["venues"]
    seen, stops = rejeu.controle(books, symbol), []
    for venue in FEEDS:
        count = lines.setdefault(venue, Counter())
        heard = official[venue]["ecoute"] if venue in official else None
        silent = None if heard is None else len(heard["non_annoncees"])
        count["minutes attendues"] = (end_ms - start_ms) // 60_000
        if silent:
            stops.append(f"{venue} : {silent} minutes en écart sans annonce")
        if silent is None:
            stops.append(f"{venue} : aucun rapprochement possible")
    if seen["comptes"].get("lignes coupées", 0) > 1:
        stops.append("plusieurs lignes coupées")
    return {
        "schema": "campagne/1", "symbol": symbol, "start_ms": start_ms, "end_ms": end_ms, "exchanges": {k: dict(v) for k, v in lines.items()},
        "officiel": official, "historique": seen, "a_expliquer_avant_de_continuer": stops, "qualification": "NON ACQUISE",
    }  # fmt: skip


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["prevol", state, root, days]:
            result = prevol(Path(state), Path(root), int(days), time.time_ns() // 1_000_000)
            print(json.dumps(result, ensure_ascii=False, indent=1))
            sys.exit(0 if result["depart_possible"] else 1)
        case ["rapport", books, hours, symbol, start, end]:
            print(json.dumps(rapport(Path(books), Path(hours), symbol, int(start), int(end)), ensure_ascii=False, indent=1))
        case _:
            sys.exit(__doc__)
