"""Une passe bornée de lecture publique de six exchanges, puis remplacement atomique d'un seul fichier.

Usage : ``python -m observability.scanner_radar.collect --output FICHIER [--candles DOSSIER] [--context
DOSSIER]``, une fois par minute. ``--candles`` publie aussi les bougies des actifs classés, avant le classement : la passe longue
du quart d'heure ne les retarde donc pas. ``--context`` garde un relevé par quart d'heure (positions ouvertes, prix,
rangs) et publie le contexte des classés, après le classement : sa panne ne retient jamais celui-ci.
Quand un quart d'heure vient de fermer, la passe lit les dernières bougies de chaque contrat ; sinon elle ne lit que
les prix et les contrats restés en panne. Les volumes déjà lus sont gardés à côté du classement (``volumes.json``) :
sans ce fichier, tout est relu. Bougies et contexte restent ceux de MEXC. Aucune clé, aucun ordre. Un relevé de
contexte manqué reste manquant.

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
import ssl
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from . import bars_collect, compute, context_collect, signals, volumes
from .contract import MAX_BYTES, RETRY, VENUE_NAMES, WINDOW_MS, ContractError, interrupted, validate
from .profiling import current, journal, session, span, stage
from .venues import VENUES

TIMEOUT_S = 10
MAX_RESPONSE = 16_000_000
WORKERS = 4  # par exchange
SLOW_DOWN_S = 2.0
PASS_BUDGET_S = 240
HARD_STOP_S = 300  # une réponse qui n'en finit pas ne doit pas bloquer les passes suivantes
CLOCK_TOLERANCE_MS = 60_000
VOLUMES = "volumes.json"  # à côté du classement


class PassFailed(RuntimeError):
    """Rien de publiable : le fichier précédent reste en place et son âge le dit."""


class PassRunning(RuntimeError):
    """Une autre passe tient déjà le verrou."""


class DestinationInvalid(RuntimeError):
    """Destination demandée sans verrou possible : aucune passe ne commence."""


# Un seul contexte : relire les certificats à chaque appel coûtait plus de calcul que l'appel lui-même.
_OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def http_get(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "market-radar", "Accept": "application/json"})
    with span("http.transport") as op:
        with _OPENER.open(request, timeout=TIMEOUT_S) as response:  # URL https fixe
            raw = response.read(MAX_RESPONSE + 1)
        op.add(1, len(raw))
    if len(raw) > MAX_RESPONSE:
        raise compute.SourceInvalid("taille")
    with span("json.decode") as op:
        op.add(1, len(raw))
        return json.loads(raw, parse_float=Decimal)


class Client:
    """Lecture cadencée d'un exchange, avec une seule reprise par appel, arrêtée au budget de la passe."""

    def __init__(self, venue=VENUES["MEXC"], get=http_get, clock=time.monotonic, sleep=time.sleep):
        self.venue, self.last = venue, {}
        self._get, self._clock, self._sleep = get, clock, sleep
        self._lock, self._next = threading.Lock(), 0.0
        self._deadline = clock() + PASS_BUDGET_S

    def _wait_turn(self) -> None:
        with self._lock:
            at = max(self._clock(), self._next)
            self._next = at + self.venue.interval_s
        if at >= self._deadline:
            raise TimeoutError("budget de la passe")
        self._sleep(max(0.0, at - self._clock()))

    def data(self, path: str):
        for last in (False, True):
            with span("wait.pacing", self.venue.name):
                self._wait_turn()
            try:
                with span("http.request", self.venue.name):
                    value = self.venue.unwrap(self._get(self.venue.base + path))
                if path in ("ticker", "detail"):
                    self.last[path] = value  # relu par le contexte, sans nouvel appel
                return value
            except (OSError, ValueError, ArithmeticError) as exc:
                if last:
                    raise
                if getattr(exc, "code", None) == 429:  # trop d'appels : tout l'exchange ralentit
                    with self._lock:
                        self._next = max(self._next, self._clock() + SLOW_DOWN_S)

    def heard(self):
        """Rejoue les réponses de cette passe, sans appel."""
        return SimpleNamespace(data=self.last.__getitem__)

    def rest(self, until_s: float) -> None:
        with span("wait.settle", self.venue.name):
            self._sleep(max(0.0, until_s))


def _attempt(read, *args):
    """``None`` : l'exchange n'a pas répondu, ou de façon illisible."""
    try:
        return read(*args)
    except (OSError, ValueError, ArithmeticError):
        return None


def read_venue(client: Client, old: dict, state: dict | None, start_ms: int, now_ms) -> tuple[dict, dict, set]:
    """``(contrats, état, contrats relus)`` d'un exchange pour le quart d'heure ouvert à ``start_ms``.

    La liste n'est relue qu'au nouveau quart d'heure, ou tant qu'elle a manqué ; sans elle, les contrats déjà connus
    sont lus quand même."""
    venue, start = client.venue, start_ms // 1000
    items = {name: volumes.listing_of(name, entry) for name, entry in old.items()}
    state = state or {"venue": venue.name, "listed": False, "unclassified": 0}
    if not state["listed"]:
        with span("normalise.contracts", venue.name) as op:
            found = _attempt(venue.contracts, client)
            op.add(len(found[0])) if found else op.fail()
        if found and found[0]:
            items = {item.contract: item for item in found[0]}
            state = {**state, "listed": True, "unclassified": found[1]}
    todo = [
        item
        for name, item in items.items()
        if name not in old or old[name]["start"] != start or old[name]["reason"] in RETRY
    ]
    if todo:
        client.rest((start_ms + WINDOW_MS + venue.settle_ms - now_ms()) / 1000)

    def one(item) -> dict:
        entry = old.get(item.contract)
        with span("volumes.contract", venue.name) as op:
            op.add(1)
            fresh = _attempt(volumes.refresh, venue, client, item, entry, start)
            if not fresh:
                op.fail()
            return fresh or volumes.lost(item, entry)

    with ThreadPoolExecutor(WORKERS) as pool:
        fresh = dict(zip((item.contract for item in todo), pool.map(one, todo)))
    book = {name: fresh.get(name) or old[name] for name in items}
    good = sum(entry["reason"] not in RETRY for entry in book.values())
    return book, {**state, "contracts": len(book), "read": good}, set(fresh)


def _curve(clients: dict, book: dict, entries: list, start_ms: int) -> tuple | None:
    """Prix et courbe de l'exchange au plus fort volume des sept jours ; s'il manque des minutes, du suivant."""
    for item in sorted(entries, key=lambda e: (-Decimal(e["median_7d_usdt"]), VENUE_NAMES.index(e["venue"]))):
        client, entry = clients[item["venue"]], book[item["venue"]][item["contract"]]
        if entry["bar"] is None:
            continue
        observed, start = tuple(map(Decimal, entry["bar"])), start_ms // 1000
        args = (client, item["contract"], 60, start, start + compute.WINDOW_S - 60)
        with span("normalise.curve", item["venue"]) as op:
            minutes = _attempt(client.venue.bars, *args)
            op.add(len(minutes)) if minutes is not None else op.fail()
        kind = client.venue.silent_gaps, client.venue.wide_minutes
        closes, complete = compute.minute_closes(minutes or {}, start_ms, observed, *kind)
        if complete:
            per = entry["per"]
            scaled = tuple(value / per for value in observed[:4])
            return {"venue": item["venue"], "contract": item["contract"], "per": per}, scaled, [c / per for c in closes]
    return None


def read_asset(clients: dict, book: dict, asset: str, keys: list, start_ms: int) -> dict:
    with span("assets.parts") as op:
        op.add(len(keys))
        parts = {(name, contract): volumes.part(book[name][contract]) for name, contract in keys}
    with span("assets.add_up") as op:
        op.add(1)
        total, entries, left_out, reason = compute.add_up(parts)
    if reason:
        return compute.excluded(asset, reason, left_out)
    with span("assets.curve") as op:
        curve = _curve(clients, book, entries, start_ms)
        op.add(1) if curve else op.fail()
    if curve is None:
        return compute.excluded(asset, "WINDOW_INCOMPLETE", left_out)
    return compute.ranked(asset, total, entries, left_out, *curve)


def _settled(doc: dict) -> bool:
    return all(v["listed"] for v in doc["venues"]) and not any(interrupted(r) for r in doc["rows"])


def run_pass(clients: dict, previous: dict | None, store: Path, now_ms=lambda: time.time_ns() // 1_000_000) -> tuple:
    """``(classement, derniers prix lus)``. ``store`` garde les volumes d'une passe à l'autre."""
    start_ms, end_ms = compute.last_closed_window(now_ms())
    if previous and previous["window"]["end_ms"] > end_ms:
        raise PassFailed("fichier publié plus récent que cette passe")
    same = previous is not None and previous["window"]["end_ms"] == end_ms
    if same and _settled(previous):
        rows, venues = previous["rows"], previous["venues"]
    else:
        rows, venues = _read_all(clients, previous if same else None, store, start_ms, now_ms)
    with stage("prices") as op:
        latest = _prices(clients, now_ms, optional=not same)
        op.add(len(latest))
    known = {r["symbol"]: r for r in previous["rows"]} if previous else {}
    kept = []
    for row in rows:
        before = known.get(row["symbol"])
        if row["price"] is None and before and row["lead"] and before["lead"] == row["lead"]:
            row = {**row, "price": before["price"]}
        kept.append(row)
    with stage("publication") as op:
        op.add(len(kept))
        doc = compute.publication(kept, latest, start_ms, now_ms(), venues)
    with stage("validate") as op:
        op.add(len(kept))
        return validate(doc), latest


def _read_all(clients: dict, same: dict | None, store: Path, start_ms: int, now_ms) -> tuple[list, list]:
    with stage("volumes_load") as op:
        old = volumes.load(store)
        op.add(sum(map(len, old.values())))
    states = {v["venue"]: v for v in same["venues"]} if same else {}
    with stage("venues_read") as op, ThreadPoolExecutor(len(VENUE_NAMES)) as pool:
        jobs = {
            name: pool.submit(read_venue, clients[name], old.get(name, {}), states.get(name), start_ms, now_ms)
            for name in VENUE_NAMES
        }
        done = {name: job.result() for name, job in jobs.items()}
        op.add(sum(len(found[2]) for found in done.values()))
    book = {name: found[0] for name, found in done.items()}
    if not any(entry["reason"] != "FEED_INTERRUPTED" for venue in book.values() for entry in venue.values()):
        raise PassFailed("aucun contrat lu")
    if any(found[2] for found in done.values()):
        with stage("volumes_write") as op:
            op.add(sum(map(len, book.values())))
            write(store, volumes.document(book), volumes.MAX_BYTES)
    assets: dict = {}
    for name in VENUE_NAMES:
        for contract, entry in sorted(book[name].items()):
            assets.setdefault(entry["asset"], []).append((name, contract))
    kept = {r["base"]: r for r in same["rows"]} if same else {}
    # Une ligne déjà publiée reste, sauf si un de ses contrats vient d'être relu ou si sa courbe manquait.
    stale = {
        asset
        for asset, keys in assets.items()
        if asset not in kept or kept[asset]["reason"] in RETRY or any(c in done[name][2] for name, c in keys)
    }
    with stage("assets") as op, ThreadPoolExecutor(WORKERS * 3) as pool:
        op.add(len(stale))
        jobs = {a: pool.submit(read_asset, clients, book, a, assets[a], start_ms) for a in sorted(stale)}
        rows = [jobs[a].result() if a in jobs else kept[a] for a in sorted(assets)]
    return rows, [done[name][1] for name in VENUE_NAMES]


def _prices(clients: dict, now_ms, optional: bool) -> dict:
    """``{(exchange, contrat): (prix, heure)}``. Un exchange dont l'heure s'écarte de la nôtre est ignoré."""
    with ThreadPoolExecutor(len(VENUE_NAMES)) as pool:
        found = dict(zip(VENUE_NAMES, pool.map(lambda n: _read_prices(clients[n], now_ms), VENUE_NAMES)))
    dated = {name: prices for name, prices in found.items() if prices}
    now = now_ms()
    on_time = {n for n, p in dated.items() if abs(now - max(at for _, at in p.values())) <= CLOCK_TOLERANCE_MS}
    # Gate ne date pas ses prix : son accord ne prouve rien sur l'heure locale.
    if dated.keys() - {"GATE"} and not on_time - {"GATE"}:
        raise PassFailed("heure locale et heure des exchanges trop éloignées")
    if not on_time and not optional:
        raise PassFailed("prix illisibles")  # sinon le classement reste valable, avec ses anciens prix datés
    return {(name, contract): value for name in on_time for contract, value in dated[name].items()}


def _read_prices(client: Client, now_ms) -> dict | None:
    with span("normalise.prices", client.venue.name) as op:
        found = _attempt(lambda: client.venue.prices(client, now_ms()))
        op.add(len(found)) if found is not None else op.fail()
        return found


def load(path: Path) -> dict | None:
    try:
        raw = path.read_bytes()
        return validate(json.loads(raw)) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write(path: Path, doc: dict, limit: int | None = None) -> None:
    with span("write.json") as op:
        raw = (json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()
        op.add(1, len(raw))
    if len(raw) > (limit or MAX_BYTES):
        raise ContractError("doc.size")
    with span("write.disk") as op:
        op.add(1, len(raw))
        _replace(path, raw)


def _replace(path: Path, raw: bytes) -> None:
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


def followed(doc: dict | None) -> set:
    """Actifs classés, chacun avec l'exchange dont les bougies sont suivies."""
    found = [r for r in doc["rows"] if r["status"] == "RANKED"] if doc else []
    return {bars_collect.Market(r["symbol"], r["lead"]["venue"], r["lead"]["contract"], r["lead"]["per"]) for r in found}


def main(argv=None, clients: dict | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candles", type=Path, help="dossier existant, un fichier par actif classé")
    parser.add_argument("--context", type=Path, help="dossier existant et durable, un relevé par quart d'heure")
    parser.add_argument("--profile", type=journal, help="journal de mesure .jsonl ; absent par défaut : aucune mesure")
    args = parser.parse_args(argv)
    with session(args.profile, startup=clients is None) as run:
        code = _admitted(args, clients)
        run.result(code)
        return code


def _admitted(args, clients: dict | None) -> int:
    try:
        # Le fichier précédent est lu sous le verrou : une passe ne repart jamais d'un état dépassé.
        with single_pass(args.output, args.candles, args.context):
            current().acquired()
            return _run(args, clients or {name: Client(VENUES[name]) for name in VENUE_NAMES})
    except PassRunning:
        print("RADAR_PASS_SKIPPED une passe est déjà en cours", file=sys.stderr)
        return 0
    except DestinationInvalid as exc:
        print(f"RADAR_CONFIG_INVALID {exc}", file=sys.stderr)
        return 2


def _run(args, clients: dict) -> int:
    with stage("load_previous"):
        previous = load(args.output)
    failed: list = []

    def candles(markets: set) -> int:
        if args.candles is None:
            return 0
        done = bars_collect.publish(clients, args.candles, markets, write, WORKERS, CLOCK_TOLERANCE_MS)
        failed.extend(done["failed"])
        return done["written"]

    with stage("candles_followed") as op:
        written = candles(followed(previous))
        op.add(written)
    try:
        doc, latest = run_pass(clients, previous, args.output.with_name(VOLUMES))
    except PassFailed as exc:
        print(f"RADAR_PASS_FAILED {exc}", file=sys.stderr)
        return 1
    broken_signals = False
    if args.context is not None:
        # Écrits avant le classement : l'écran qui voit un nouveau classement trouve déjà ses signaux.
        try:
            with stage("signals"):
                signals.publish(args.context, doc, args.output.with_name(VOLUMES), write)
        except (OSError, ValueError, ArithmeticError, KeyError) as exc:
            print(f"SIGNALS_PASS_FAILED {exc!r}", file=sys.stderr)
            broken_signals = True
    with stage("radar_write") as op:
        op.add(len(doc["rows"]))
        write(args.output, doc)
    current().published()
    current().facts(doc)
    read = {v["venue"]: [v["read"], v["contracts"]] for v in doc["venues"]}
    summary = {"window_end_ms": doc["window"]["end_ms"], **doc["coverage"], "venues": read}
    if args.candles is not None:
        with stage("candles_new") as op:
            fresh = candles(followed(doc) - followed(previous))
            op.add(fresh)
            written += fresh
            bars_collect.prune(args.candles, {m.symbol for m in followed(doc)}, time.time_ns() // 1_000_000)
        summary.update(candles_written=written, candles_failed=failed)
    broken = broken_signals or (failed and not written)
    if args.context is not None:
        try:
            now = time.time_ns() // 1_000_000
            with stage("context"):
                summary["context"] = context_collect.publish(clients["MEXC"], args.context, doc, latest, write, now)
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
