"""SYS-TRIALS-02 L3-0 : fraîcheur des données et cause des anomalies. GET seul.

Recopie les petits fichiers d'état que les collecteurs écrivent déjà, sans interroger aucun exchange. Chaque anomalie
reçoit une cause, selon le tableau validé par Mathieu le 2 janvier 2027 :

  EXCHANGE — réponse explicite de l'exchange (maintenance, panne, refus d'accès), notre programme actif et les autres
             exchanges lus au même moment ;
  LOCAL    — fait constaté chez nous : service arrêté, fichier d'état absent ou plus écrit, disque plein ;
  OFF      — arrêt écrit d'avance. Aucune source n'en donne encore la preuve : ADM n'est pas installé, et le
             redémarrage prévu des carnets en direct (20 s toutes les 6 h) n'est pas daté par son producteur ;
  UNKNOWN  — tout le reste. Un délai, une connexion fermée ou une réponse illisible n'accusent personne.

Le texte « fermée par l'exchange » n'est JAMAIS une preuve : le collecteur de carnets l'écrit aussi quand la connexion
se coupe sans explication. Les textes bruts ne sont pas rendus, seulement un fait choisi dans une liste fermée.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from observability.market_pulse.index import BASKET
from observability.operator_api.bounded_file import read_regular_file

SCHEMA = "cat.operator.data-freshness/1"
TAPE_ENV, BOOKS_ENV = "OPERATOR_MARKET_TAPE_LIVE_DIR", "OPERATOR_MARKET_BOOKS_LIVE_DIR"
PULSE_ENV = "OPERATOR_MARKET_CANDLES_DIR"
PULSE_LATE_MS = 240_000  # même délai que market_pulse_reader.LATE_AFTER_MS, contrôlé par un test
HEAD_BYTES = 1024  # l'en-tête d'un fichier de bougies suffit : ses séries ne sont pas lues
RADAR_ENV, DEPTH_ENV = "OPERATOR_SCANNER_RADAR_PATH", "MEO_PERP_DEPTH_PATH"
MAX_BYTES = 500_000
STOPPED_MS = 3 * 60_000  # état écrit chaque seconde ou chaque minute : au-delà, le programme n'écrit plus
FUTURE_MS = 60_000
LATE_MS = {"trades": 60_000, "books": 120_000, "derivatives": 300_000}  # seuils du plan directeur
SHARED_LATE_MS = 10 * 60_000  # Binance et Bybit par Coinalyze : un tour complet dure quelques minutes
DEPTH_LAST_MS = 60_000  # un carnet en retard d'une seconde revient seul : pas encore une anomalie
TOGETHER_MS = 60_000
WITNESSES = 3  # exchanges lus au même moment pour écarter une cause locale
NAMES = {"MEXC": "MEXC", "OKX": "OKX", "BITGET": "Bitget", "GATE": "Gate", "KUCOIN": "KuCoin", "HTX": "HTX",
         "HYPERLIQUID": "Hyperliquid", "COINBASE": "Coinbase", "KRAKEN": "Kraken", "BINANCE": "Binance",
         "BYBIT": "Bybit", "BITFINEX": "Bitfinex"}
DEPTH_NAMES = {"okx": "OKX", "bitget": "BITGET", "gate": "GATE", "kucoinfutures": "KUCOIN", "htx": "HTX",
               "bitfinex": "BITFINEX", "mexc": "MEXC", "binanceusdm": "BINANCE"}
# Refus d'accès constatés à la main depuis ce serveur (voir market_tape/more.py). Datés : ce ne sont pas des mesures.
REFUSALS = (("BINANCE", 451), ("BYBIT", 403))
REFUSALS_CHECKED = "2026-12-27"


def _number(x) -> int | None:
    return x if type(x) is int and 0 < x < 2**53 else None


def _load(env: str, schema: str, now: int) -> tuple[dict | None, dict]:
    """Document et état de son fichier : READ, STOPPED, MISSING, UNREADABLE ou NOT_CONFIGURED."""
    folder = os.environ.get(env, "").strip()
    if not folder:
        return None, {"state": "NOT_CONFIGURED", "written_ms": None}
    result = read_regular_file(Path(folder) / "etat.json", MAX_BYTES)
    if result.error is not None:
        return None, {"state": "MISSING" if result.error == "MISSING" else "UNREADABLE", "written_ms": None}
    try:
        doc = json.loads(result.raw)
        written = _number(doc["written_ms"])
        if doc["schema"] != schema or written is None or written > now + FUTURE_MS or type(doc["venues"]) is not dict \
                or not all(type(row) is dict for row in doc["venues"].values()):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        return None, {"state": "UNREADABLE", "written_ms": None}
    return doc, {"state": "STOPPED" if now - written > STOPPED_MS else "READ", "written_ms": written}


def _stamp_of(env: str) -> int | None:
    """Heure d'écriture d'un fichier publié d'un bloc. Le contenu n'est pas lu."""
    path = os.environ.get(env, "").strip()
    try:
        return int(Path(path).stat().st_mtime * 1000) if path else None
    except OSError:
        return None


def _pulse(now: int) -> dict | None:
    """Huit sources fixes de Market Pulse, mêmes refus que son calcul. Seul l'en-tête de chaque fichier est lu."""
    folder = os.environ.get(PULSE_ENV, "").strip()
    if not folder:
        return None
    sources = []
    for item in BASKET.instruments:
        read, fault = None, None
        try:
            with (Path(folder) / f"{item.symbol}.json").open("rb") as stream:
                head = stream.read(HEAD_BYTES).decode("utf-8", "replace")
            doc = json.loads(head[:head.index('"series"')].rstrip().rstrip(",") + "}")
            read = _number(doc["read_ms"])
            if (doc["symbol"], doc["venue"], doc["contract"]) != (item.symbol, item.venue, item.contract):
                fault = "SOURCE_CHANGED"
            elif read is None or read > now + FUTURE_MS:
                read, fault = None, "FILE_INVALID"
            elif now - read > PULSE_LATE_MS:
                fault = "LATE"
        except OSError:
            fault = "FILE_MISSING"
        except (ValueError, KeyError, TypeError, RecursionError):
            read, fault = None, "FILE_INVALID"
        sources.append({"asset": item.asset, "venue": NAMES.get(item.venue, item.venue), "read_ms": read, "fault": fault})
    return {"late_ms": PULSE_LATE_MS, "sources": sources}


def read_fact(text: str) -> tuple[str, int | None]:
    """Fait observé, dans une liste fermée, et code HTTP s'il y en a un."""
    if found := re.match(r"(?:Refused|HTTPError): HTTP (?:Error )?(\d{3})\b", text):
        return "HTTP", int(found[1])
    for start, fact in (("SourceInvalid: refus", "REFUSED"), ("Closed: abonnement refusé", "REFUSED"),
                        ("Closed: refus", "REFUSED"), ("SourceInvalid: carnet", "BOOK"), ("Gap", "BOOK"),
                        ("Closed: carnet muet", "SILENT"), ("Closed: connexion muette", "SILENT"),
                        ("Closed", "CLOSED"), ("TimeoutError", "TIMEOUT"), ("timeout", "TIMEOUT"),
                        ("SourceInvalid", "UNREADABLE"), ("KeyError", "UNREADABLE"), ("JSONDecodeError", "UNREADABLE"),
                        ("ConnectionResetError", "CLOSED"), ("gaierror", "NETWORK"), ("URLError", "NETWORK")):
        if text.startswith(start):
            return fact, None
    return "OTHER", None


def explicit(fact: str, code: int | None) -> bool:
    """L'exchange a répondu lui-même qu'il refuse ou qu'il est en panne. 429 : trop de demandes, peut venir de nous."""
    return fact == "MAINTENANCE" or fact == "HTTP" and (code in (401, 403, 451) or 500 <= (code or 0) <= 599)


def _error(row: dict) -> tuple[int, str] | None:
    error = row.get("error")
    if type(error) is list and len(error) == 2 and _number(error[0]) and type(error[1]) is str:
        return error[0], error[1]
    return None


def _row(subject, scope, cause, active, fact, *, at_ms=None, code=None, assets=(), checked=None) -> dict:
    return {"subject": subject, "scope": scope, "cause": cause, "active": active, "fact": fact, "code": code,
            "at_ms": at_ms, "assets": list(assets), "checked_on": checked}


def _venue_errors(rows: dict, scope: str, late, running: bool) -> list[dict]:
    """Une erreur est rétablie quand toutes les lectures attendues de cet exchange lui sont postérieures."""
    errors = {name: _error(row) for name, row in rows.items()}
    down = {name: late(name, row, errors[name]) for name, row in rows.items()}
    out = []
    for name, active in down.items():
        error = errors[name]
        if error is None and not active:
            continue
        fact, code = read_fact(error[1]) if error else ("SILENT", None)
        others = [x for x in rows if x != name]
        if active:
            witnesses = sum(not down[x] for x in others)
        else:  # passé : aucun autre exchange ne doit avoir échoué au même moment
            witnesses = sum(errors[x] is None or abs(errors[x][0] - error[0]) > TOGETHER_MS for x in others)
            witnesses = witnesses if witnesses == len(others) else 0
        sure = explicit(fact, code) and running and witnesses >= WITNESSES
        out.append(_row(NAMES.get(name, name), scope, "EXCHANGE" if sure else "UNKNOWN", active, fact,
                        at_ms=error[0] if error else None, code=code))
    return out


def _stopped(state: dict, subject: str, scope: str) -> list[dict]:
    if state["state"] in ("STOPPED", "MISSING"):
        return [_row(subject, scope, "LOCAL", True, state["state"], at_ms=state["written_ms"])]
    if state["state"] == "UNREADABLE":
        return [_row(subject, scope, "UNKNOWN", True, "STATE_UNREADABLE")]
    return []


def _depth(doc: dict | None, now: int) -> list[dict]:
    """Carnets en direct : un exchange par ligne, avec les cryptos touchées depuis plus d'une minute."""
    if doc is None:
        return [_row(None, "depth", "UNKNOWN", True, "DEPTH_UNREADABLE")]
    found: dict[tuple, list] = {}
    for asset, rows in doc["assets"].items():
        for venue, row in rows.items():
            status, since = row.get("status"), _number(row.get("since_ms"))
            if status in ("ok", "receipt_only", "absent") or since is None or now - since < DEPTH_LAST_MS:
                continue
            found.setdefault((venue, status), []).append((asset, since))
    bad = {key[0] for key in found}
    out = []
    for (venue, status), assets in found.items():
        name = DEPTH_NAMES.get(venue, venue.upper())
        if name in dict(REFUSALS):
            continue  # déjà dit par le refus d'accès constaté
        fact = {"OnMaintenance": "MAINTENANCE", "stale": "SILENT", "InvalidBook": "BOOK", "ChecksumError": "BOOK",
                "InvalidNonce": "BOOK", "TimeoutError": "TIMEOUT", "RequestTimeout": "TIMEOUT",
                "NetworkError": "NETWORK", "ConnectionError": "NETWORK"}.get(status, "OTHER")
        sure = explicit(fact, None) and len(set(DEPTH_NAMES) - bad) >= WITNESSES
        out.append(_row(NAMES.get(name, name), "depth", "EXCHANGE" if sure else "UNKNOWN", True, fact,
                        at_ms=min(since for _, since in assets), assets=[asset for asset, _ in assets]))
    return out


def _read_depth() -> dict | None:
    from observability.operator_api.depth_health import Unavailable, assess

    try:
        return assess(Path(os.environ.get(DEPTH_ENV, "/var/lib/cat-meo-overview/perp-depth.json")))
    except Unavailable:
        return None


def read_freshness(now_ms: int | None = None, depth=_read_depth, vitals=None) -> dict:
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    tape, tape_file = _load(TAPE_ENV, "market-tape-state/1", now)
    books, books_file = _load(BOOKS_ENV, "market-books-state/1", now)
    stamps = {"trades": "trades_ms", "books": "orders_ms", "derivatives": "derivatives_ms"}
    venues, anomalies, traders = [], [], None

    anomalies += _stopped(tape_file, None, "tape")
    if tape:
        at, rows = tape["written_ms"], tape["venues"]
        # L'âge se juge à l'écriture du fichier, pas à sa lecture : sinon chaque exchange semblerait en retard avec lui.
        def late(_name, row, error):
            if not row.get("contracts"):  # rien à lire : seul un échec de la liste des contrats compte
                return error is not None
            read = [_number(row.get(key)) for key in stamps.values()]
            overdue = any(x is None or at - x > LATE_MS[kind] for kind, x in zip(stamps, read))
            return overdue or error is not None and min(read) <= error[0]
        for name, row in rows.items():
            venues.append({"venue": NAMES.get(name, name), "shared": False, "contracts": len(row.get("contracts") or {}),
                           **{key: _number(row.get(key)) for key in stamps.values()}})
        shared = tape.get("shared") if type(tape.get("shared")) is dict else {}
        for name, row in shared.items():
            venues.append({"venue": NAMES.get(name, name), "shared": True, "contracts": len(row.get("contracts") or {}),
                           "trades_ms": None, "orders_ms": None, "derivatives_ms": _number(row.get("read_ms"))})
        if tape_file["state"] == "READ":
            anomalies += _venue_errors(rows, "tape", late, True)
            for name, row in shared.items():
                error, read = _error(row), _number(row.get("read_ms"))
                active = read is None or at - read > SHARED_LATE_MS or error is not None and read <= error[0]
                if error or active:  # le fournisseur est Coinalyze : jamais la faute de l'exchange
                    fact, code = read_fact(error[1]) if error else ("SILENT", None)
                    anomalies.append(_row(NAMES.get(name, name), "shared", "UNKNOWN", active, fact,
                                          at_ms=error[0] if error else None, code=code))
        found = tape.get("traders")
        if type(found) is dict:
            traders = {"read_ms": _number(found.get("read_ms")), "accounts": found.get("accounts") if type(found.get("accounts")) is int else None}
            if error := _error(found):
                fact, code = read_fact(error[1])
                anomalies.append(_row("Hyperliquid", "traders", "UNKNOWN", (traders["read_ms"] or 0) <= error[0], fact, at_ms=error[0], code=code))

    anomalies += _stopped(books_file, None, "books")
    if books and books_file["state"] == "READ":
        if books.get("disk_full") is True:
            anomalies.append(_row(None, "books", "LOCAL", True, "DISK_FULL"))
        if error := _error({"error": books.get("pack_error")}):
            anomalies.append(_row(None, "books", "LOCAL", True, "DISK_ERROR", at_ms=error[0]))
        anomalies += _venue_errors(books["venues"], "books", lambda _n, row, _e: row.get("connected") is not True, True)

    pulse = _pulse(now)
    for fault, fact in (("SOURCE_CHANGED", "SOURCE_CHANGED"), ("LATE", "SILENT"), ("FILE_MISSING", "SILENT"), ("FILE_INVALID", "UNREADABLE")):
        if assets := [row["asset"] for row in (pulse or {"sources": []})["sources"] if row["fault"] == fault]:
            anomalies.append(_row(None, "pulse", "UNKNOWN", True, fact, assets=assets))

    live = depth()
    anomalies += _depth(live, now)
    anomalies += [_row(NAMES[name], "access", "EXCHANGE", True, "HTTP", code=code, checked=REFUSALS_CHECKED) for name, code in REFUSALS]

    # Un arrêt constaté par le système est un fait local. Deux passages de suite, pour ne pas accuser un redémarrage prévu.
    services = vitals["services"] if vitals and not vitals["stale"] else []
    for row in services:
        since = row["down_since_ms"]
        if row["continuous"] and since is not None and vitals["observed_ms"] > since:
            anomalies.append(_row(row["unit"], "service", "LOCAL", True, "SERVICE_DOWN", at_ms=since))

    anomalies.sort(key=lambda row: (not row["active"], row["scope"] == "access", -(row["at_ms"] or 0)))
    return {"schema": SCHEMA, "served_ms": now, "tape": tape_file, "books": books_file,
            "depth": "READ" if live else "UNAVAILABLE", "radar_written_ms": _stamp_of(RADAR_ENV),
            "late_ms": {**LATE_MS, "shared": SHARED_LATE_MS}, "symbols": len(tape["symbols"]) if tape and type(tape.get("symbols")) is list else None,
            "venues": venues, "traders": traders, "pulse": pulse, "anomalies": anomalies}
