"""F02 : les transactions lues valent-elles celles de l'exchange, et leur sens est-il le bon ?

Usage : ``python -m research.qualification.f02_transactions ECOUTE HTTPS BTC_USDT DEBUT_MS FIN_MS`` (heures entières, dossiers
``carnets`` et ``heures`` copiés de la machine). Trois sources sont rapprochées minute par minute : écoute continue, lecture
HTTPS et bougie officielle, demandée à l'exchange sans clé. Le total officiel n'a pas de sens : celui-ci est comparé au carnet.
"""

from __future__ import annotations

import gzip
import json
import sys
from bisect import bisect_right
from collections import Counter
from pathlib import Path

from observability.market_books.quality import STALE_MS
from observability.market_tape.cells import HOUR_MS, MINUTE_MS
from observability.market_tape.collect import Client, Pace
from observability.scanner_radar.venues import VENUES

from .flux import AsOf, Flow, flows

# Critère écrit dans le plan du 2026-12-28, avant lecture des données de validation. Pas un seuil validé.
SHARE, FLOOR_USDT = 0.001, 5.0
EQUAL, ANNOUNCED, SILENT, ABSENT = "ÉGAL", "ÉCART ANNONCÉ", "ÉCART NON ANNONCÉ", "SANS OFFICIEL"


def official(venue: str, asset: str, start_ms: int, end_ms: int, client=None) -> dict[int, float]:
    """``{minute: montant échangé}`` publié par l'exchange. Une minute absente reste absente. HTX est déjà divisé par deux."""
    client = client or Client(VENUES[venue], Pace(max(VENUES[venue].interval_s, 0.2)))
    items = [item for item in client.venue.contracts(client)[0] if item.asset == asset]
    if not items:
        raise ValueError(f"contrat absent : {venue} {asset}")
    item = min(items, key=lambda found: found.per)
    out: dict[int, float] = {}
    for at in range(start_ms // 1000, end_ms // 1000, 3_600):  # une page d'une heure convient à tous
        page = client.venue.bars(client, item.contract, 60, at, at + 3_540)
        out.update({second * 1000: float(bar[5]) for second, bar in page.items()})
    return out


def verdict(read: float, known: bool, wanted: float | None) -> str:
    if wanted is None:
        return ABSENT
    if abs(read - wanted) <= max(FLOOR_USDT, SHARE * wanted):
        return EQUAL
    return SILENT if known else ANNOUNCED


def listened(flow: Flow, start_ms: int, end_ms: int) -> dict[int, tuple[float, float, bool]]:
    """``{minute: (achats, ventes, tout lu)}`` de l'écoute."""
    sums: dict[int, list[float]] = {at: [0.0, 0.0] for at in range(start_ms, end_ms, MINUTE_MS)}
    for row in flow.fills:
        sums[row[1] // MINUTE_MS * MINUTE_MS][0 if row[5] else 1] += row[4]
    return {at: (bought, sold, flow.trades.known(at, at + MINUTE_MS)) for at, (bought, sold) in sums.items()}


def fetched(doc: dict, venue: str) -> dict[int, tuple[float, float, bool]]:
    """La même chose pour une heure de la lecture HTTPS (``market-tape-hour/1``)."""
    found, out = doc["venues"].get(venue, {"cover": [], "minutes": {}}), {}
    for n in range(60):
        at, row = doc["hour_ms"] + n * MINUTE_MS, found["minutes"].get(str(n))
        levels = row[5] if row else []
        covered = any(low <= at and at + MINUTE_MS <= high for low, high in found["cover"])
        out[at] = sum(level[1] for level in levels), sum(level[2] for level in levels), covered
    return out


def reconcile(read: dict[int, tuple], wanted: dict[int, float]) -> dict:
    """Verdict de chaque minute, et ce qui compte : les écarts que rien n'annonçait."""
    rows = {at: verdict(bought + sold, known, wanted.get(at)) for at, (bought, sold, known) in sorted(read.items())}
    count, total = Counter(rows.values()), sum(wanted.get(at, 0.0) for at in read)
    return {
        "minutes": dict(count), "non_annoncees": [at for at, what in rows.items() if what == SILENT],
        "part_lue": round(sum(read[at][0] + read[at][1] for at in read if at in wanted) / total, 5) if total else None,
        "minutes_dites_completes": sum(known for _, _, known in read.values()),
    }  # fmt: skip


def cumulative(read: dict[int, tuple], wanted: dict[int, float]) -> list[tuple[int, float | None, float | None]]:
    """Delta cumulé, encadré. Ce qui manque à une minute a pu être tout acheteur ou tout vendeur ; sans total officiel, la
    suite est inconnue : ``None`` jusqu'à la fin."""
    out: list[tuple[int, float | None, float | None]] = []
    low = high = 0.0
    lost = False
    for at, (bought, sold, known) in sorted(read.items()):
        if not known:
            lost = lost or at not in wanted
            missing = max(0.0, wanted.get(at, 0.0) - bought - sold)
            low, high = low - missing, high + missing
        low, high = low + bought - sold, high + bought - sold
        out.append((at, None, None) if lost else (at, round(low, 2), round(high, 2)))
    return out


def sides(flow: Flow, age_ms: int = STALE_MS) -> dict:
    """Sens publié contre le carnet, en montant. Un achat se fait au prix de vente affiché ou plus haut.

    Le carnet n'est relevé qu'une fois par seconde. ``stable`` ne juge que les transactions prises entre deux relevés aux
    mêmes meilleurs prix : ailleurs, un désaccord peut venir du prix qui a bougé. ``avant`` les juge toutes contre le
    relevé précédent, donc plus bas. Hors de ces cas, le sens n'est pas vérifié, il n'est pas dit faux."""
    books, stable, before = AsOf(flow.around + flow.books), Counter(), Counter()
    for row in flow.fills:
        n = bisect_right(books.times, row[1] - 1)
        book = books.rows[n - 1] if n and row[1] - books.times[n - 1] <= age_ms else None
        after = books.rows[n] if n < len(books.rows) and books.times[n] - row[1] <= age_ms else None
        if book is None:
            what = "sans_carnet"
        elif row[3] >= book[6]:
            what = "accord" if row[5] else "contraire"
        elif row[3] <= book[4]:
            what = "contraire" if row[5] else "accord"
        else:
            what = "entre_les_deux"
        before[what] += row[4]
        still = book and after and (book[4], book[6]) == (after[4], after[6])
        stable[what if still else "prix_mobile"] += row[4]
    return {"stable": _share(stable), "avant": _share(before)}


def _share(sums: Counter) -> dict:
    judged, total = sums["accord"] + sums["contraire"], sum(sums.values())
    return {
        "accord": round(sums["accord"] / judged, 4) if judged else None,
        "part_jugee": round(judged / total, 4) if total else None, "montants": {what: round(usd) for what, usd in sorted(sums.items())},
    }  # fmt: skip


def units(flow: Flow) -> dict:
    """Trois unités à ne pas confondre : exécutions de l'exchange, lignes écrites, ordres agresseurs supposés."""
    orders = Counter()
    for row in flow.fills:
        orders[row[1], row[5]] += row[4]
    amounts = sorted(orders.values(), reverse=True)
    top = max(1, len(amounts) // 100)
    return {
        "executions": sum(row[6] for row in flow.fills), "lignes": len(flow.fills), "ordres": len(orders),
        "sans_numero": sum(len(row) < 10 or row[8] is None for row in flow.fills),
        "part_du_centieme": round(sum(amounts[:top]) / sum(amounts), 4) if amounts else None,
    }  # fmt: skip


def hour_file(root: Path, symbol: str, hour_ms: int) -> dict | None:
    for path in (root / symbol / f"{hour_ms}.json", root / symbol / f"{hour_ms}.json.gz"):
        if path.exists():
            return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes())
    return None


def report(books: Path, hours: Path, symbol: str, start_ms: int, end_ms: int, ask=official) -> dict:
    if start_ms % HOUR_MS or end_ms % HOUR_MS or end_ms <= start_ms:
        raise ValueError("heures entières attendues")
    _, found = flows(books, symbol, start_ms, end_ms)
    docs = [hour_file(hours, symbol, at) for at in range(start_ms, end_ms, HOUR_MS)]
    out = {}
    for venue in VENUES:
        wanted = ask(venue, symbol.removesuffix("_USDT"), start_ms, end_ms)
        line = out[venue] = {"ecoute": None, "https": None, "sens": None, "unites": None, "cvd_fin": None}
        if flow := found.get(venue):
            heard = listened(flow, start_ms, end_ms)
            line.update(ecoute=reconcile(heard, wanted), sens=sides(flow), unites=units(flow), cvd_fin=cumulative(heard, wanted)[-1][1:])
        pages = [fetched(doc, venue) for doc in docs if doc]
        if pages:
            line["https"] = reconcile({at: row for page in pages for at, row in page.items()}, wanted)
    return {"schema": "f02-transactions/1", "symbol": symbol, "start_ms": start_ms, "end_ms": end_ms, "venues": out}


if __name__ == "__main__":
    listen, http, name, first, last = sys.argv[1:6]
    print(json.dumps(report(Path(listen), Path(http), name, int(first), int(last)), ensure_ascii=False, sort_keys=True, indent=1))
