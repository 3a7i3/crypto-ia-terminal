"""Autodiagnostic : ce que la machine sait, ce qu'elle ignore, pourquoi, depuis quand, et ce que cela entraîne.

Aucun score global : une défaillance reste nommée, et tout ce qui en dépend la porte. Rien ici n'est lu par une décision.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from observability.market_books.minutes import BOOK_ENOUGH, MINUTE_MS
from observability.market_books.quality import STALE_MS

from ..etat import FIABLES, SANS_VALEUR, Etat, Mesure, observee
from ..f05_liquidite import cost, spread
from ..flux import Flow, flows, usable
from .graphe import GRAPHE, ordre, suites

VERSION = "labo/1"
GRAVITE = (Etat.INCONNU, Etat.ABSENTE, Etat.PERTE, Etat.CONTRADICTOIRE, Etat.PERIMEE, Etat.INCOMPLETE, Etat.NON_COUVERT)
REPRISE = {
    Etat.PERIMEE: f"dès {BOOK_ENOUGH} relevés frais dans une minute entière",
    Etat.PERTE: "à la première minute entière lue après la reprise ; la minute perdue ne revient pas",
    Etat.INCOMPLETE: "à la première minute lue en entier",
    Etat.ABSENTE: "dès la première réception",
    Etat.CONTRADICTOIRE: "après examen : aucune des deux sources n'est crue d'office",
    Etat.NON_COUVERT: "jamais sans une collecte nouvelle, qui demande une décision",
    Etat.INCONNU: "quand l'information manquante existera",
}


def propage(mesures: Iterable[Mesure]) -> dict[str, Mesure]:
    """Retire la confiance à toute mesure dont une dépendance bloquante n'est pas fiable. Un seul exchange et un seul instrument.

    Une dépendance que personne n'a jugée compte comme inconnue. La valeur est gardée quand l'état le permet, avec son défaut."""
    out = {m.mesure: m for m in mesures}
    if len({(m.exchange, m.instrument) for m in out.values()}) > 1:
        raise ValueError("un exchange et un instrument à la fois")
    for name in ordre():
        mine = out.get(name)
        if mine is None:
            continue
        bad: dict[str, Mesure | None] = {}
        for cause in GRAPHE[name]:
            found = out.get(cause)
            if found is None or found.etat not in FIABLES:
                bad[cause] = found
        if not bad or mine.etat in SANS_VALEUR:
            continue
        states = {Etat.INCONNU if found is None else found.etat for found in bad.values()}
        if mine.etat not in FIABLES:
            states.add(mine.etat)
        worst = next(state for state in GRAVITE if state in states)
        # La valeur d'une mesure dont l'entrée manque n'a pas de sens ; celle d'une entrée douteuse reste visible, marquée.
        reasons = [f"{cause} : {found.motif if found else 'jamais jugée'}" for cause, found in bad.items()]
        since = [found.depuis_ms for found in bad.values() if found and found.depuis_ms is not None]
        roots = sorted({root for cause, found in bad.items() for root in (found.causes if found and found.causes else (cause,))})
        out[name] = replace(
            mine, etat=worst, valeur=None if worst in SANS_VALEUR else mine.valeur, causes=tuple(roots),
            motif=" ; ".join([*([mine.motif] if mine.motif else []), *reasons]), depuis_ms=min(since) if since else mine.depuis_ms,
        )  # fmt: skip
    return out


def explique(mesures: dict[str, Mesure]) -> dict:
    """Le diagnostic d'un exchange et d'un instrument, à lire tel quel."""
    ignored = []
    for name, m in sorted(mesures.items()):
        if m.fiable:
            continue
        ignored.append({
            "mesure": name, "etat": str(m.etat), "pourquoi": m.motif, "depuis_ms": m.depuis_ms, "heritee_de": list(m.causes),
            "touche": [] if m.causes else suites(name), "reprise": f"quand {', '.join(m.causes)} redeviendra fiable" if m.causes else REPRISE[m.etat],
        })  # fmt: skip
    return {
        "sait": sorted(name for name, m in mesures.items() if m.fiable), "ignore": ignored,
        "jamais_jugees": sorted(set(GRAPHE) - set(mesures)),
    }  # fmt: skip


def minute(root: Path, symbol: str, start_ms: int, amount: float = 100_000.0) -> dict[str, dict[str, Mesure]]:
    """Juge une minute de l'historique, exchange par exchange : ``{exchange: {mesure: Mesure}}``, défauts propagés."""
    unit, found = flows(root, symbol, start_ms, start_ms + MINUTE_MS)
    return {venue: propage(_juge(flow, unit, symbol, start_ms, amount)) for venue, flow in sorted(found.items())}


def _juge(flow: Flow, unit: float, symbol: str, start_ms: int, amount: float) -> list[Mesure]:
    end, rows, fresh = start_ms + MINUTE_MS, flow.books, [row for row in flow.books if usable(row)]
    known = flow.trades.known(start_ms, end)
    cut = next((first for first, after in flow.trades.gaps if first < end and after > start_ms), None)
    lost_since = None if cut is None or cut == float("-inf") else int(cut)
    heard = [row[7] for row in flow.fills if len(row) > 7 and row[7] is not None]
    ready = max([row[1] for row in rows] + heard, default=None)
    out: list[Mesure] = []

    def add(name, value, state, unit_=None, **more) -> None:
        if state in SANS_VALEUR:
            value = None
        out.append(Mesure(name, flow.venue, symbol, value, state, VERSION, unit_, contrat="perpétuel", source="cat-market-books",
                          disponible_ms=ready, preuve=f"{symbol}/{start_ms // 3_600_000 * 3_600_000}", **more))  # fmt: skip

    read = len(rows) / 60
    whole = len(rows) >= BOOK_ENOUGH
    if not rows:
        add("F01-M01", None, Etat.ABSENTE, "part", motif="aucun relevé de carnet", depuis_ms=start_ms)
    else:
        add("F01-M01", min(1.0, read), Etat.VALIDE if whole else Etat.INCOMPLETE, "part", couverture=min(1.0, read), motif=None if whole else f"{len(rows)} relevés sur 60")
        ages = [row[1] - row[3] for row in rows]
        old = [row[1] for row in rows if not usable(row)]
        good = len(fresh) >= BOOK_ENOUGH
        age = statistics.median(ages)
        add("F01-M02", age, observee(age) if good else Etat.PERIMEE, "ms", age_ms=int(max(ages)), couverture=min(1.0, len(fresh) / 60),
            motif=None if good else f"{len(fresh)} relevés utilisables sur 60, au plus {STALE_MS} ms", depuis_ms=None if good else min(old, default=start_ms))  # fmt: skip
    if flow.clocks:
        low, high = max(row[3] for row in flow.clocks), min(row[4] for row in flow.clocks)
        middle_ = (low + high) / 2
        fits = low <= high
        add("F01-M03", middle_, observee(middle_) if fits else Etat.CONTRADICTOIRE, "ms", motif=None if fits else "bornes d'horloge incompatibles")
    else:
        add("F01-M03", None, Etat.ABSENTE, "ms", motif="aucune sonde d'horloge dans cette minute")
    why = "transactions perdues ou pas encore lues jusqu'à la fin de la minute"
    state = Etat.PERTE if cut is not None else Etat.INCOMPLETE
    missed = {} if known else {"motif": why, "depuis_ms": lost_since}
    add("F01-M04", 0.0 if known else 1.0, Etat.ZERO_OBSERVE if known else state, "trou", **missed)
    add("F01-M05", 1.0 if known else None, Etat.VALIDE if known else Etat.INCONNU, "part", **missed)
    named = all(len(row) > 8 and row[8] is not None for row in flow.fills)
    add("F01-M06", 0.0 if named else None, Etat.ZERO_OBSERVE if named else Etat.INCONNU, "doublons", motif=None if named else "transactions sans identifiant (ancien format)")
    add("F01-M09", 1.0 if known else None, Etat.VALIDE if known else Etat.INCONNU, None, **missed)
    bought, sold = (float(sum(row[4] for row in flow.fills if bool(row[5]) is side)) for side in (True, False))
    for name, value in (("F02-M02", bought + sold), ("F02-M03", bought - sold)):
        add(name, value, observee(value) if known else state, "USDT", **missed)
    if fresh:
        gap = statistics.median(spread(row) for row in fresh)
        add("F05-M01", gap, observee(gap), "pb")
        deep = float(statistics.median(sum(row[11]) + sum(row[12]) for row in fresh))
        add("F05-M02", deep, observee(deep), "USDT")
        costs = [cost(row, unit, amount, True) for row in fresh]
        full = [c["high"] for c in costs if c["high"] is not None]
        served = len(full) / len(costs)
        if full:
            add("F05-M03", statistics.median(full), Etat.VALIDE if served == 1 else Etat.INCOMPLETE, "pb", couverture=served, motif=None if served == 1 else f"montant servi dans {served:.0%} des relevés")
        else:
            add("F05-M03", None, Etat.INCONNU, "pb", motif="carnet connu trop court pour ce montant")
    else:
        for name in ("F05-M01", "F05-M02", "F05-M03"):
            add(name, None, Etat.ABSENTE, motif="aucun carnet utilisable", depuis_ms=start_ms)
    return out
