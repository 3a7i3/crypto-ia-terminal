"""Bibliothèque de pannes : chaque cas a une entrée minimale, un résultat attendu écrit avant l'essai, et ses suites.

Tout est construit en mémoire ou dans un dossier temporaire. ``limite`` : la panne ne se voit pas dans l'historique seul ; l'attendu le
dit, et nomme ce qui la verrait. ``test`` : la panne touche le collecteur, et son essai est un test du dépôt, lancé tel quel.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from observability.market_books import record
from observability.market_books.depth import Depth
from observability.market_books.minutes import MINUTE_MS, table
from observability.market_books.record import HOUR_MS
from observability.market_books.venues import FEEDS
from observability.market_tape.sources import READERS, Doubt, Snapshot
from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import Listing

from ..f02_transactions import official, verdict
from ..f05_liquidite import cost
from ..f07_relations import clock_ms, pairs
from ..flux import flows, usable
from .graphe import suites
from .rejeu import canonique, controle, jusqua

H = 1_798_304_400_000
MINUTES = 5
VENUE = "OKX"
TESTS = "tests/test_market_books.py::"
TAPE = "tests/test_market_tape.py::"


@dataclass(frozen=True)
class Cas:
    id: str
    panne: str
    attendu: dict
    essai: Callable[[Path], dict] | None = None
    test: str | None = None
    racine: str | None = None  # mesure touchée en premier
    limite: str | None = None
    couvert: bool = True


# ── Historique sain ──────────────────────────────────────────────────────────
def carnet(second: float, venue: str = VENUE, price: float = 100.0, late: int = 5) -> list:
    at = H + int(second * 1000)
    return ["b", at, venue, at - late, price - 0.5, 500, price + 0.5, 500, 10, 3, 90, [1000] * 10 + [0] * 10, [0] * 10 + [1000] * 10, at - late]


def transaction(second: float, venue: str = VENUE, usdt: float = 10.0, buy: int = 1, heard: float | None = None, number: str | None = None) -> list:
    at = H + int(second * 1000)
    return ["t", at, venue, 100.0, usdt, buy, 1, at + 20 if heard is None else H + int(heard * 1000), number or f"{venue}{at}", None]


def sain(venue: str = VENUE, start: int = 0, end: int = MINUTES * 60 + 2) -> list[list]:
    """Un carnet par seconde ; deux transactions par seconde, un achat de 10 USDT et une vente de 5."""
    rows = [["c", H + start * 1000, venue, -20, 20], ["o", H + start * 1000 - 900, venue, "transactions"], transaction(start - 0.5, venue), ["o", H + start * 1000 - 800, venue, "carnet"]]
    for s in range(start, end):
        rows += [carnet(s, venue), transaction(s + 0.2, venue), transaction(s + 0.7, venue, 5.0, 0)]
    return rows


def ecrit(folder: Path, rows: list[list]) -> Path:
    """Écrit les lignes dans l'ordre donné, à l'heure où la machine les a apprises."""
    journal, now = record.Journal(folder / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0, "slices": 40}), H
    for row in rows:
        now = max(now, row[7] if row[0] == "t" else row[1])
        journal.write(now, [row])
    journal.close()
    return folder


def ensemble(*parts: list[list]) -> list[list]:
    """Plusieurs exchanges, dans l'ordre où la machine les a lus."""
    return sorted((row for part in parts for row in part), key=lambda row: row[7] if row[0] == "t" else row[1])


def lit(folder: Path, venue: str = VENUE) -> list[dict]:
    return [row for row in table(folder, "BTC_USDT", H, H + MINUTES * MINUTE_MS) if row["venue"] == venue]


def resume(folder: Path) -> dict:
    rows = lit(folder)
    return {
        "transactions sûres": [row["trades_known"] for row in rows], "volume": [None if row["bought_usdt"] is None else row["bought_usdt"] + row["sold_usdt"] for row in rows],
        "écart donné": [row["spread_bps"] is not None for row in rows],
    }  # fmt: skip


SAIN = {"transactions sûres": [True] * 5, "volume": [900] * 5, "écart donné": [True] * 5}


def _avec(**change) -> dict:
    return {**SAIN, **change}


def _oublie(rows: list[list], first: float, last: float, kinds="bt") -> list[list]:
    return [row for row in rows if not (row[0] in kinds and H + first * 1000 <= row[1] < H + last * 1000)]


def coupe(seconds: float, first: float = 70.0, said: bool = True):
    """Écoute coupée pendant ``seconds``. ``said`` : la fermeture a pu être écrite."""

    def run(folder: Path) -> dict:
        rows = _oublie(sain(), first, first + seconds)
        n = next(i for i, row in enumerate(rows) if row[0] == "b" and row[1] >= H + (first + seconds) * 1000)
        shut = [["x", H + int(first * 1000) + 1, VENUE, what, "fermée"] for what in ("carnet", "transactions")] if said else []
        back = [["o", H + int((first + seconds) * 1000) - 1, VENUE, what] for what in ("carnet", "transactions")]
        return resume(ecrit(folder, rows[:n] + shut + back + rows[n:]))

    return run


def _retard(folder: Path) -> dict:
    return resume(ecrit(folder, [carnet((row[1] - H) / 1000, late=40_000) if row[0] == "b" and 60_000 <= row[1] - H < 120_000 else row for row in sain()]))


def _republie(folder: Path) -> dict:
    """Le même carnet, relu chaque seconde pendant une minute : l'heure de l'exchange ne bouge plus."""
    rows = [[*row[:3], H + 59_995, *row[4:]] if row[0] == "b" and 60_000 <= row[1] - H < 120_000 else row for row in sain()]
    return resume(ecrit(folder, rows))


def _desordre(folder: Path) -> dict:
    rows = sain()
    return resume(ecrit(folder, rows[:4] + [row for n in range(4, len(rows), 12) for row in reversed(rows[n : n + 12])]))


def _horloge(folder: Path) -> dict:
    found = flows(ecrit(folder, ensemble(sain(), [[*row[:3], 380, 420] if row[0] == "c" else row for row in sain("GATE")])), "BTC_USDT", H, H + MINUTE_MS)[1]
    return {"incertitude_ms": clock_ms(found["OKX"], found["GATE"])}


def _futur(folder: Path) -> dict:
    """Une transaction datée dix minutes trop tard, puis une coupure : la date future ne doit pas cacher le trou."""
    rows = _oublie(sain(), 130, 135)
    n = next(i for i, row in enumerate(rows) if row[1] >= H + 135_000)
    more = [transaction(600, heard=30, number="futur")]
    m = next(i for i, row in enumerate(rows) if row[0] == "b" and row[1] >= H + 30_000)
    shut = [["x", H + 130_001, VENUE, "transactions", "fermée"], ["o", H + 134_999, VENUE, "transactions"]]
    return resume(ecrit(folder, rows[:m] + more + rows[m:n] + shut + rows[n:]))


def _carnet_futur(folder: Path) -> dict:
    return resume(ecrit(folder, [[*row[:3], H + 900_000, *row[4:]] if row[0] == "b" and row[1] >= H + 60_000 else row for row in sain()]))


def _publie_tard(folder: Path) -> dict:
    """Les transactions de la minute 1 arrivent trente secondes plus tard : inconnues d'abord, comptées ensuite dans leur minute."""
    late = [row for row in sain() if row[0] == "t" and 60_000 <= row[1] - H < 120_000]
    rows = [row for row in sain() if row not in late]
    n = next(i for i, row in enumerate(rows) if row[0] == "b" and row[1] >= H + 150_000)
    held = [[*row[:7], H + 149_999, *row[8:]] for row in late]
    whole = ecrit(folder / "tout", rows[:n] + held + rows[n:])
    jusqua(whole, folder / "alors", "BTC_USDT", H + 121_000)
    # À cet instant, une transaction de la minute 2 est déjà lue : rien n'annonce le retard, et c'est la limite de la règle.
    return {"alors": resume(folder / "alors")["transactions sûres"][:2], "volume alors": resume(folder / "alors")["volume"][:2], "volume ensuite": resume(whole)["volume"][:2]}


def _rotation(folder: Path) -> dict:
    """La minute qui finit l'heure, dont une transaction n'est écrite que dans le fichier suivant."""
    base = HOUR_MS // 1000 - 60
    rows = [["o", H + base * 1000 - 100, VENUE, "transactions"], transaction(base - 0.05)]
    for s in range(base, base + 62):
        rows += [carnet(s), transaction(s + 0.2)]
    rows.append(transaction(base + 59.9, heard=base + 63))
    ecrit(folder, rows)
    before = list(table(folder, "BTC_USDT", H + base * 1000, H + base * 1000 + MINUTE_MS))
    packed = record.pack(folder, H + 3 * HOUR_MS)
    after = list(table(folder, "BTC_USDT", H + base * 1000, H + base * 1000 + MINUTE_MS))
    return {"fichiers": packed, "volume": before[0]["bought_usdt"], "sûre": before[0]["trades_known"], "même après compression": before == after}


def _perte_muette(folder: Path) -> dict:
    """59,2 % des transactions d'une minute jetées sans aucune trace."""
    rows, gone = [], 0
    for row in sain():
        if row[0] == "t" and 60_000 <= row[1] - H < 120_000 and gone < 71:
            gone += 1
            continue
        rows.append(row)
    found = lit(ecrit(folder, rows))[1]
    read = found["bought_usdt"] + found["sold_usdt"]
    return {"dite complète": found["trades_known"], "contre l'officiel": verdict(read, found["trades_known"], 900.0)}


def _silence(folder: Path) -> dict:
    found = lit(ecrit(folder, _oublie(sain(), 60, 120, "t")))[1]
    return {"sûre": found["trades_known"], "transactions": found["trades"], "delta": found["delta_usdt"]}


def _silence_collecteur(folder: Path) -> dict:
    rows = _oublie(sain(), 60, 120, "t")
    n = next(i for i, row in enumerate(rows) if row[0] == "b" and row[1] >= H + 60_000)
    m = next(i for i, row in enumerate(rows) if row[0] == "b" and row[1] >= H + 120_000)
    rows = rows[:n] + [["x", H + 60_001, VENUE, "transactions", "fermée"]] + rows[n:m] + [["o", H + 119_999, VENUE, "transactions"]] + rows[m:]
    found = lit(ecrit(folder, rows))[1]
    return {"sûre": found["trades_known"], "transactions": found["trades"], "delta": found["delta_usdt"]}


def _doublon(folder: Path) -> dict:
    rows = sain()
    extra = next(row for row in rows if row[0] == "t" and row[1] >= H + 60_000)
    return {"doublons vus": controle(ecrit(folder, [*rows, extra]), "BTC_USDT")["comptes"].get("transactions en double", 0)}


def _refuse(**change) -> Callable[[Path], dict]:
    def run(_: Path) -> dict:
        row = {"tradeId": "9", "ts": str(H), "px": "100", "sz": "1", "side": "buy"} | change
        row = {k: v for k, v in row.items() if v is not None}
        client = type("Client", (), {"data": lambda self, path, plain=False: [row]})()
        try:
            READERS["OKX"].page(client, Listing("BTC-USDT-SWAP", "BTC", 1, _one()), None)
        except SourceInvalid:
            return {"page": "refusée"}
        return {"page": "acceptée"}

    return run


def _one():
    from decimal import Decimal

    return Decimal(1)


def _sans_photo(_: Path) -> dict:
    return {"relevé": Depth(1.0).frame(H, VENUE)}


def _negatif(_: Path) -> dict:
    depth = Depth(1.0)
    depth.load([(99.0, 1.0), (98.0, 1.0)], [(101.0, 1.0)], 1, H)
    depth.apply([(98.0, -5.0)], [], 2, H)
    return {"prix encore là": 98.0 in depth.bids, "montant négatif": any(size < 0 for size in depth.bids.values())}


def _prix(value: str, size: str = "1") -> Callable[[Path], dict]:
    def run(_: Path) -> dict:
        doc = {"arg": {"channel": "books", "instId": "X"}, "action": "update", "data": [{"asks": [[value, size]], "bids": [], "ts": str(H), "seqId": 2, "prevSeqId": 1}]}
        try:
            FEEDS["OKX"].read(doc, {"X": Listing("X", "BTC", 1, _one())})
        except (SourceInvalid, ValueError):
            return {"message": "refusé"}
        return {"message": "accepté"}

    return run


def _peu_profond(_: Path) -> dict:
    found = cost(carnet(0), 1.0, 1e6, True)
    return {"coût": found["low"], "servi": round(found["served"], 6)}


def _multiplicateur(folder: Path) -> dict:
    """Taille de contrat dix fois trop grande : la lecture se croit complète, seul un autre chiffre la dément."""
    rows = [[*row[:4], row[4] * 10, *row[5:]] if row[0] == "t" else row for row in sain()]
    found = lit(ecrit(folder, rows))[1]
    return {"dite complète": found["trades_known"], "contre l'officiel": verdict(found["bought_usdt"] + found["sold_usdt"], found["trades_known"], 900.0)}


def _fige_mais_redate(folder: Path) -> dict:
    """L'exchange renvoie un vieux carnet avec une heure neuve, pendant que l'autre marché monte de 1 %."""
    rows = ensemble(sain(), [carnet(s, "GATE", 100 + s / 300) for s in range(302)])
    found = flows(ecrit(folder, rows), "BTC_USDT", H, H + MINUTES * MINUTE_MS)[1]
    return {"relevés frais": sum(map(usable, found["OKX"].books)), "écart avec l'autre exchange": round(pairs(found["OKX"], found["GATE"], H, H + 300_000)["gap_p5_bps"]) < -50}


def _absent(folder: Path) -> dict:
    return {"minutes inventées": len(lit(ecrit(folder, sain()), "GATE"))}


def _contrat(_: Path) -> dict:
    venue = type("Venue", (), {"contracts": lambda self, client: ([], [])})()
    client = type("Client", (), {"venue": venue})()
    try:
        official("OKX", "BTC", H, H + HOUR_MS, client)
    except ValueError as exc:
        return {"réponse": str(exc).split(" :")[0]}
    return {"réponse": "zéro"}


def _unites(folder: Path) -> dict:
    ecrit(folder, sain())
    other = record.Journal(folder / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 5.0, "slices": 40})
    other.write(H + 303_000, [carnet(303)])
    try:
        flows(folder, "BTC_USDT", H, H + 600_000)
    except ValueError as exc:
        return {"réponse": str(exc)}
    return {"réponse": "mélangé"}


def _desaccord(folder: Path) -> dict:
    rows = ensemble(sain(), [carnet(s, "GATE", 105.0) for s in range(302)])
    found = flows(ecrit(folder, rows), "BTC_USDT", H, H + 300_000)[1]
    gap = pairs(found["OKX"], found["GATE"], H, H + 300_000)
    return {"écart_pb": round(gap["gap_p50_bps"]), "prix corrigé": found["OKX"].books[0][4] != 99.5}


def _tronque(folder: Path) -> dict:
    path = ecrit(folder, sain()) / "BTC_USDT" / f"{H}.jsonl"
    raw = path.read_bytes()
    path.write_bytes(raw[: int(len(raw) * 0.5) + 7])
    found = resume(folder)
    return {"transactions sûres": found["transactions sûres"], "lignes coupées": controle(folder, "BTC_USDT")["comptes"].get("lignes coupées", 0)}


def _ecriture_coupee(folder: Path) -> dict:
    """Arrêt au milieu d'une ligne, puis reprise : la ligne abîmée reste seule, la suite se lit."""
    rows = sain()
    n = next(i for i, row in enumerate(rows) if row[0] == "b" and row[1] >= H + 90_000)
    path = ecrit(folder, rows[:n]) / "BTC_USDT" / f"{H}.jsonl"
    path.write_bytes(path.read_bytes()[:-9])
    ecrit(folder, [["o", H + 90_000, VENUE, "transactions"], ["o", H + 90_000, VENUE, "carnet"], *rows[n:]])
    return {"transactions sûres": resume(folder)["transactions sûres"]}


def _relecture(folder: Path) -> dict:
    ecrit(folder, sain())
    return {"résultats différents": len({canonique(lit(folder)) for _ in range(3)}) - 1}


def _htx(held: list[float]) -> Callable[[Path], dict]:
    def run(_: Path) -> dict:
        guard = Doubt()
        out = [guard.check(H + n * MINUTE_MS, Snapshot(100.0, value * 100, None, None, None))[0].oi_usdt for n, value in enumerate(held)]
        return {"positions": [None if v is None else v / 100 for v in out]}

    return run


def _fraicheur(_: Path) -> dict:
    """Un message vide d'effet mais daté de maintenant ne doit rendre frais que ce qui l'est ; une date ancienne ne recule pas."""
    depth = Depth(1.0)
    depth.load([(99.0, 1.0)], [(101.0, 1.0)], 1, H)
    old = [depth.frame(H + n * 1000, VENUE)[3] for n in range(3)]
    depth.apply([(99.0, 1.0)], [], 2, H - 5_000)
    return {"heure du carnet": sorted({at - H for at in [*old, depth.frame(H + 3_000, VENUE)[3]]})}


MINUTE_1 = _avec(**{"transactions sûres": [True, False, True, True, True]})
CAS = [
    # A. Temps
    Cas("A01", "Carnet en retard de 40 s pendant une minute", _avec(**{"écart donné": [True, False, True, True, True]}), _retard, racine="F01-M02"),
    Cas("A02", "Lignes reçues en désordre dans un paquet", SAIN, _desordre),
    Cas("A03", "Horloge d'un exchange en avance de 400 ms", {"incertitude_ms": 440.0}, _horloge, racine="F01-M03"),
    Cas("A04", "Transaction datée dans le futur, puis coupure", _avec(**{"transactions sûres": [True, True, False, True, True], "volume": [900, 900, 825, 900, 900]}), _futur, racine="F01-M04"),
    Cas("A05", "Carnets datés dans le futur", _avec(**{"écart donné": [True] + [False] * 4}), _carnet_futur, racine="F01-M02"),
    Cas("A06", "Transactions publiées 30 s trop tard", {"alors": [True, True], "volume alors": [900, 0], "volume ensuite": [900, 900]}, _publie_tard, racine="F01-M07",
        limite="Une transaction de la minute suivante fait croire que la minute est finie, et la machine dit zéro au lieu d'inconnu (l'attendu écrit d'abord disait inconnu). Attendre la marge de lecture (60 s) avant de s'en servir."),
    Cas("A07", "Ancien carnet publié de nouveau pendant une minute", _avec(**{"écart donné": [True, False, True, True, True]}), _republie, racine="F01-M02"),
    *(Cas(f"A08-{s}", f"Interruption de {s} s", {"transactions sûres": known, "volume": volume, "écart donné": seen}, coupe(s), racine="F01-M04") for s, known, volume, seen in (
        (1, [True, False, True, True, True], [900, 885, 900, 900, 900], [True] * 5),
        (5, [True, False, True, True, True], [900, 825, 900, 900, 900], [True] * 5),
        (30, [True, False, True, True, True], [900, 450, 900, 900, 900], [True, False, True, True, True]),
        (120, [True, False, False, False, True], [900, 150, None, 750, 900], [True, False, False, False, True]),
    )),
    Cas("A09", "Changement d'heure et de fichier", {"fichiers": 2, "volume": 610, "sûre": True, "même après compression": True}, _rotation),
    # B. Transactions
    Cas("B01", "Transaction écrite deux fois", {"doublons vus": 1}, _doublon, racine="F01-M06"),
    Cas("B02", "Transaction reçue deux fois par le collecteur", {"test": "réussi"}, test=TESTS + "test_a_repeat_is_dropped_and_said_but_a_reused_number_is_kept"),
    Cas("B03", "Identifiant manquant", {"page": "refusée"}, _refuse(tradeId=None), racine="F01-M06"),
    Cas("B04", "Pagination incomplète", {"test": "réussi"}, test=TAPE + "test_catch_up_pages_back_to_the_last_known_trade"),
    Cas("B05", "Sens inconnu", {"page": "refusée"}, _refuse(side="both"), racine="F02-M02"),
    Cas("B06", "Perte partielle sans aucune trace", {"dite complète": True, "contre l'officiel": "ÉCART NON ANNONCÉ"}, _perte_muette, racine="F01-M05",
        limite="L'historique ne peut pas la voir. Seul le rapprochement avec la bougie officielle la montre."),
    Cas("B07", "Silence réel du marché", {"sûre": True, "transactions": 0, "delta": 0}, _silence),
    Cas("B08", "Silence du collecteur", {"sûre": False, "transactions": None, "delta": None}, _silence_collecteur, racine="F01-M04"),
    Cas("B09", "Reprise avec 33 s de retard, minute déclarée complète", {"test": "réussi"}, test=TESTS + "test_a_cut_with_33_seconds_waiting_spoils_the_minute_it_really_lost"),
    Cas("B10", "Vieille transaction renvoyée à la reprise", {"test": "réussi"}, test=TESTS + "test_an_old_trade_sent_again_after_a_cut_does_not_close_the_gap"),
    # C. Carnets
    Cas("C01", "Numéro de message manquant", {"test": "réussi"}, test=TESTS + "test_a_missing_number_closes_the_book_and_asks_for_a_new_link"),
    Cas("C02", "Aucune photo reçue", {"relevé": None}, _sans_photo, racine="F01-M01"),
    Cas("C03", "Photo trop ancienne pour les messages reçus", {"test": "réussi"}, test=TESTS + "test_photo_joins_the_messages_already_received"),
    Cas("C04", "Carnet croisé", {"test": "réussi"}, test=TESTS + "test_a_crossed_book_is_silent_then_a_gap"),
    Cas("C05-carnet", "Quantité négative appliquée au carnet", {"prix encore là": False, "montant négatif": False}, _negatif),
    Cas("C05-message", "Quantité négative dans un message", {"message": "refusé"}, _prix("100", "-1")),
    *(Cas(f"C06-{name}", f"Prix {name}", {"message": "refusé"}, _prix(value)) for name, value in (("illisible", "abc"), ("négatif", "-5"), ("nul", "0"), ("non fini", "nan"))),
    Cas("C07", "Profondeur insuffisante pour le montant", {"coût": None, "servi": 0.01}, _peu_profond, racine="F05-M03"),
    Cas("C08", "Somme de contrôle fausse", {}, couvert=False, racine="F01-M02", limite="Aucune somme de contrôle n'est vérifiée par le collecteur. Les numéros de message sont le seul contrôle."),
    Cas("C09", "Taille de contrat dix fois trop grande", {"dite complète": True, "contre l'officiel": "ÉCART NON ANNONCÉ"}, _multiplicateur, racine="F02-M02",
        limite="Invisible dans l'historique. Le rapprochement officiel la montre."),
    Cas("C10", "Photo remplacée sur un carnet ouvert", {"test": "réussi"}, test=TESTS + "test_a_photo_reloaded_on_an_open_book_counts_like_a_message"),
    Cas("C11", "Vieux carnet renvoyé avec une heure neuve", {"relevés frais": 300, "écart avec l'autre exchange": True}, _fige_mais_redate, racine="F01-M02",
        limite="Le carnet paraît frais. Seule la comparaison avec un autre exchange alerte, et elle ne dit pas lequel a tort."),
    # D. Exchanges
    Cas("D01", "Exchange indisponible", {"minutes inventées": 0}, _absent, racine="F01-M01"),
    Cas("D02", "Réponse partielle", {"test": "réussi"}, test=TAPE + "test_an_optional_reading_that_fails_keeps_the_positions"),
    Cas("D03", "Limite de débit de l'exchange", {"test": "réussi"}, test=TAPE + "test_client_waits_after_a_rate_refusal"),
    Cas("D04", "Contrat retiré ou renommé", {"réponse": "contrat absent"}, _contrat, racine="F01-M01"),
    Cas("D05", "Comptant et perpétuel mélangés", {}, couvert=False, racine="F07-M05", limite="Le comptant n'est pas collecté : le cas ne peut pas se produire dans cet historique, et rien ne le vérifie."),
    Cas("D06", "Unités incompatibles dans une même heure", {"réponse": "largeur de tranche changée"}, _unites),
    Cas("D07", "Exchanges en désaccord de 5 %", {"écart_pb": -476, "prix corrigé": False}, _desaccord, racine="F07-M01"),
    # E. Infrastructure
    Cas("E01", "Arrêt brutal, sans fermeture écrite", MINUTE_1 | {"volume": [900, 825, 900, 900, 900]}, coupe(5, said=False), racine="F01-M04"),
    Cas("E02", "Fichier tronqué au milieu", {"transactions sûres": [True, True, False, False, False], "lignes coupées": 1}, _tronque, racine="F01-M04"),
    Cas("E03", "Écriture interrompue au milieu d'une ligne", {"transactions sûres": [True, False, True, True, True]}, _ecriture_coupee, racine="F01-M04"),
    Cas("E04", "Compression et rotation des journaux", {"test": "réussi"}, test=TESTS + "test_history_round_trip_through_packing_and_a_brutal_stop"),
    Cas("E05", "Machine en retard : secondes sautées", {"test": "réussi"}, test=TESTS + "test_skipped_seconds_are_counted"),
    Cas("E06", "Disque plein", {"test": "réussi"}, test=TESTS + "test_what_a_full_disk_lost_becomes_a_gap"),
    Cas("E07", "Trois relectures après une panne", {"résultats différents": 0}, _relecture),
    # F. Défauts déjà vus dans CAT
    Cas("F01", "Carnet vieux de 40 s dit frais (28/12)", {"test": "réussi"}, test=TESTS + "test_a_late_book_is_written_with_its_age_and_is_not_fresh"),
    Cas("F02", "59,2 % d'une minute perdus, minute dite complète (28/12)", {"test": "réussi"}, test=TESTS + "test_a_cut_with_33_seconds_waiting_spoils_the_minute_it_really_lost"),
    Cas("F03", "OKX absent 125 s", {"transactions sûres": [True, False, False, False, True], "volume": [900, 150, None, 675, 900], "écart donné": [True, False, False, False, True]}, coupe(125), racine="F01-M04"),
    Cas("F04", "Barre jamais lue affichée à zéro", {"test": "réussi"}, test=TAPE + "test_a_bar_never_read_is_unknown_not_zero"),
    Cas("F05", "Positions HTX fausses de 20 %", {"positions": [1000, None, None, 1001]}, _htx([1000, 800, 801, 1001]), racine="F06-M01"),
    Cas("F06", "Positions HTX : démarrage sur la valeur fausse", {"positions": [800, None, None]}, _htx([800, 1000, 1000]), racine="F06-M01",
        limite="Au démarrage, rien ne dit laquelle est vraie : les bonnes valeurs sont refusées pendant dix minutes."),
    Cas("F07", "Fraîcheur renouvelée sans message", {"heure du carnet": [0]}, _fraicheur, racine="F01-M02"),
    Cas("F08", "Fausse continuité après un redémarrage", MINUTE_1 | {"volume": [900, 885, 900, 900, 900]}, coupe(1, said=False), racine="F01-M04"),
]  # fmt: skip


def lance(cas: Cas, repo: Path | None = None) -> dict:
    """Exécute un cas et compare. ``statut`` : CONFORME, NON CONFORME, ou NON COUVERT ; une limite connue reste dite à côté."""
    obtained: dict = {}
    if cas.essai:
        with tempfile.TemporaryDirectory() as folder:
            obtained = cas.essai(Path(folder))
    elif cas.test:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", cas.test], cwd=repo or Path.cwd(), capture_output=True, text=True)
        obtained = {"test": "réussi" if done.returncode == 0 else "échoué"}
    state = "NON COUVERT" if not cas.couvert else "CONFORME" if obtained == cas.attendu else "NON CONFORME"
    return {
        "id": cas.id, "panne": cas.panne, "attendu": cas.attendu, "obtenu": obtained, "statut": state, "limite": cas.limite,
        "racine": cas.racine, "suites": suites(cas.racine) if cas.racine else [], "preuve": cas.test or "research/qualification/labo/pannes.py",
    }  # fmt: skip
