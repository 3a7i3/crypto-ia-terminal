"""Une passe bornée de lecture publique MEXC, puis remplacement atomique d'un seul fichier.

Usage : ``python -m observability.scanner_radar.collect --output FICHIER [--candles DOSSIER] [--context
DOSSIER]``, une fois par minute. ``--candles`` publie aussi les bougies des actifs classés, avant le classement : la passe longue
du quart d'heure ne les retarde donc pas. ``--context`` garde un relevé par quart d'heure (positions ouvertes, prix,
rangs) et publie le contexte des classés, après le classement : sa panne ne retient jamais celui-ci.
La passe relit tous les volumes quand un quart d'heure vient de fermer ; sinon elle ne lit que les
prix et les contrats restés en panne. Aucune clé, aucun ordre. Après un arrêt, la passe suivante
reconstruit le classement et les bougies depuis MEXC ; un relevé de contexte manqué reste manquant.

Une seule passe à la fois : la passe du quart d'heure dure plus d'une minute. Un lancement qui trouve une passe
en cours s'arrête aussitôt, sans appel réseau ni écriture, avec le code 0 ; le lancement suivant reprend.
Une destination invalide (dossier de bougies absent, verrou inutilisable) refuse la passe avec le code 2.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from . import bars_collect, compute, context_collect
from .contract import MAX_BYTES, REFERENCE_WINDOWS, SYMBOL, ContractError, validate

BASE = "https://contract.mexc.com/api/v1/contract/"
TIMEOUT_S = 10
MAX_RESPONSE = 16_000_000
MIN_INTERVAL_S = 0.11  # MEXC documente 20 appels par 2 s ; la passe reste à 9 par seconde
WORKERS = 4
PASS_BUDGET_S = 240
HARD_STOP_S = 300  # une réponse qui n'en finit pas ne doit pas bloquer les passes suivantes
CLOCK_TOLERANCE_MS = 60_000
RETRY = ("FEED_INTERRUPTED", "WINDOW_INCOMPLETE")


class PassFailed(RuntimeError):
    """Rien de publiable : le fichier précédent reste en place et son âge le dit."""


class PassRunning(RuntimeError):
    """Une autre passe tient déjà le verrou."""


class DestinationInvalid(RuntimeError):
    """Destination demandée sans verrou possible : aucune passe ne commence."""


def http_get(path: str):
    request = urllib.request.Request(BASE + path, headers={"User-Agent": "market-radar", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # nosec B310 (URL https fixe)
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise compute.SourceInvalid("taille")
    return json.loads(raw, parse_float=Decimal)


class Client:
    """Lecture cadencée avec une seule reprise par appel, arrêtée au budget de la passe."""

    def __init__(self, get=http_get, clock=time.monotonic, sleep=time.sleep):
        self._get, self._clock, self._sleep = get, clock, sleep
        self._lock, self._next = threading.Lock(), 0.0
        self._deadline = clock() + PASS_BUDGET_S

    def _wait_turn(self) -> None:
        with self._lock:
            at = max(self._clock(), self._next)
            self._next = at + MIN_INTERVAL_S
        if at >= self._deadline:
            raise TimeoutError("budget de la passe")
        self._sleep(max(0.0, at - self._clock()))

    def data(self, path: str):
        for last in (False, True):
            self._wait_turn()
            try:
                answer = self._get(path)
                if not isinstance(answer, dict) or answer.get("success") is not True:
                    raise compute.SourceInvalid("refus")
                return answer.get("data")
            except (OSError, ValueError, ArithmeticError):
                if last:
                    raise


def read_contract(client: Client, symbol: str, size, start_ms: int) -> dict:
    start = start_ms // 1000
    first = start - REFERENCE_WINDOWS * compute.WINDOW_S
    try:
        quarters = compute.candles(client.data(f"kline/{symbol}?interval=Min15&start={first}&end={start}"))
        observed = quarters.get(start)
        usual, reason = compute.assess(quarters, start_ms, size)
        if reason:
            return compute.row(symbol, reason, observed=observed)
        end = start + compute.WINDOW_S - 60
        minutes = compute.candles(client.data(f"kline/{symbol}?interval=Min1&start={start}&end={end}"))
    except (OSError, ValueError, ArithmeticError):
        return compute.row(symbol, "FEED_INTERRUPTED")
    closes, complete = compute.minute_closes(minutes, start_ms, observed)
    reason = None if complete else "WINDOW_INCOMPLETE"
    return compute.row(symbol, reason, usual=usual, observed=observed, closes=closes)


def run_pass(client: Client, previous: dict | None, now_ms=lambda: time.time_ns() // 1_000_000) -> dict:
    start_ms, end_ms = compute.last_closed_window(now_ms())
    if previous and previous["window"]["end_ms"] > end_ms:
        raise PassFailed("fichier publié plus récent que cette passe")
    same = previous is not None and previous["window"]["end_ms"] == end_ms
    kept = [r for r in previous["rows"] if r["reason"] not in RETRY] if same else []
    todo = {r["symbol"] for r in previous["rows"]} - {r["symbol"] for r in kept} if same else None
    unclassified = previous["coverage"]["unclassified"] if same else 0
    rows = kept
    if todo is None or todo:
        contracts, unclassified_now = _contracts(client)
        if todo is None:
            unclassified = unclassified_now
            todo = set(contracts)
        with ThreadPoolExecutor(WORKERS) as pool:
            jobs = [pool.submit(read_contract, client, s, contracts.get(s), start_ms) for s in sorted(todo)]
            rows = kept + [job.result() for job in jobs]
        if all(r["reason"] == "FEED_INTERRUPTED" for r in rows):
            raise PassFailed("aucun contrat lu")
    latest = _prices(client, now_ms, optional=not same)
    known = {r["symbol"]: r["price"] for r in previous["rows"]} if previous else {}
    rows = [{**r, "price": r["price"] or known.get(r["symbol"])} for r in rows]
    return validate(compute.publication(rows, latest, start_ms, now_ms(), unclassified))


def _contracts(client: Client) -> tuple[dict, int]:
    try:
        found, unclassified = compute.universe(client.data("detail"))
    except (OSError, ValueError) as exc:
        raise PassFailed("liste des contrats illisible") from exc
    contracts = {s: size for s, size in found.items() if SYMBOL.fullmatch(s)}
    if not contracts:
        raise PassFailed("aucun contrat admissible")
    return contracts, unclassified + len(found) - len(contracts)


def _prices(client: Client, now_ms, optional: bool) -> dict:
    try:
        tickers = client.data("ticker")
        now = now_ms()
        latest = compute.prices(tickers, now)
        newest = max((p["observed_ms"] for p in latest.values()), default=0)
        if abs(now - newest) > CLOCK_TOLERANCE_MS:
            raise PassFailed("heure locale et heure MEXC trop éloignées")
        return latest
    except (OSError, ValueError, ArithmeticError) as exc:
        if optional:
            return {}  # le classement reste valable ; les prix gardent leur ancienne heure
        raise PassFailed("prix illisibles") from exc


def load(path: Path) -> dict | None:
    try:
        raw = path.read_bytes()
        return validate(json.loads(raw)) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write(path: Path, doc: dict, limit: int | None = None) -> None:
    raw = (json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if len(raw) > (limit or MAX_BYTES):
        raise ContractError("doc.size")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".radar-", suffix=".json")
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _lock(path: Path) -> int:
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as exc:
        raise DestinationInvalid(f"verrou inutilisable : {path} ({exc.strerror})") from exc
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException as exc:
        os.close(fd)
        if isinstance(exc, BlockingIOError):
            raise PassRunning(path.name) from None
        if isinstance(exc, OSError):
            raise DestinationInvalid(f"verrou inutilisable : {path} ({exc.strerror})") from exc
        raise
    return fd


@contextmanager
def single_pass(output: Path, candles: Path | None, context: Path | None = None):
    """Verrou du noyau sur chaque destination, rendu même après un arrêt brutal. Le fichier de verrou reste
    en place : le supprimer laisserait deux passes verrouiller deux fichiers différents. Un dossier
    demandé est toujours verrouillé : absent ou inutilisable, il refuse la passe (INT-02)."""
    paths = [output.with_name(f".{output.name}.lock")]
    for label, folder in (("de bougies", candles), ("du contexte", context)):
        if folder is None:
            continue
        if not os.path.isdir(folder):
            raise DestinationInvalid(f"dossier {label} absent ou invalide : {folder}")
        if not os.access(folder, os.W_OK | os.X_OK):
            raise DestinationInvalid(f"dossier {label} non accessible en écriture : {folder}")
        paths.append(folder / ".lock")
    held: list = []
    try:
        for path in paths:
            held.append(_lock(path))
        yield
    finally:
        for fd in held:
            os.close(fd)


def ranked(doc: dict | None) -> set:
    return {r["symbol"] for r in doc["rows"] if r["status"] == "RANKED"} if doc else set()


def main(argv=None, client: Client | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candles", type=Path, help="dossier existant, un fichier par actif classé")
    parser.add_argument("--context", type=Path, help="dossier existant et durable, un relevé par quart d'heure")
    args = parser.parse_args(argv)
    try:
        # Le fichier précédent est lu sous le verrou : une passe ne repart jamais d'un état dépassé.
        with single_pass(args.output, args.candles, args.context):
            return _run(args, client or Client())
    except PassRunning:
        print("RADAR_PASS_SKIPPED une passe est déjà en cours", file=sys.stderr)
        return 0
    except DestinationInvalid as exc:
        print(f"RADAR_CONFIG_INVALID {exc}", file=sys.stderr)
        return 2


def _run(args, client: Client) -> int:
    client = context_collect.Heard(client)
    previous = load(args.output)
    failed: list = []

    def candles(symbols: set) -> int:
        if args.candles is None:
            return 0
        done = bars_collect.publish(client, args.candles, symbols, write, WORKERS, CLOCK_TOLERANCE_MS)
        failed.extend(done["failed"])
        return done["written"]

    written = candles(ranked(previous))
    try:
        doc = run_pass(client, previous)
    except PassFailed as exc:
        print(f"RADAR_PASS_FAILED {exc}", file=sys.stderr)
        return 1
    write(args.output, doc)
    summary = {"window_end_ms": doc["window"]["end_ms"], **doc["coverage"]}
    if args.candles is not None:
        written += candles(ranked(doc) - ranked(previous))
        bars_collect.prune(args.candles, ranked(doc), time.time_ns() // 1_000_000)
        summary.update(candles_written=written, candles_failed=failed)
    broken = failed and not written
    if args.context is not None:
        try:
            now = time.time_ns() // 1_000_000
            summary["context"] = context_collect.publish(client, args.context, doc, RETRY, write, now)
        except (OSError, ValueError, ArithmeticError) as exc:
            print(f"CONTEXT_PASS_FAILED {exc}", file=sys.stderr)
            broken = True
    print(json.dumps(summary))
    if failed and not written:
        print("CANDLES_PASS_FAILED", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(HARD_STOP_S)  # le noyau arrête le processus et rend le verrou
    raise SystemExit(main())
