"""Lecture continue des carnets et des transactions, gardée sur disque pour la recherche et les futurs agents.

Usage : ``python -m observability.market_books.collect --state DOSSIER --live DOSSIER``. Une connexion WebSocket publique par
exchange, pour BTC, ETH et SOL. Un relevé de chaque carnet par seconde et toutes les transactions vont dans ``record``.
Aucune clé, aucun ordre, aucune décision.
"""

from __future__ import annotations

import argparse
import fcntl
import http.client
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path

from observability.market_tape.collect import Client, Pace
from observability.scanner_radar.venues import VENUES, Listing

from . import record
from .depth import SLICES, Depth, Gap
from .socket_client import Closed, Socket
from .venues import FEEDS, Change

# Largeur d'une tranche : un ou plusieurs pas de prix de chacun des six exchanges.
UNITS = {"BTC": 1.0, "ETH": 0.05, "SOL": 0.01}
KEEP_DAYS = 60
FREE_BYTES = 20 * 1024**3  # sous cette place libre, rien n'est plus écrit
SILENT_S = 30.0  # connexion muette, réponses aux pings comprises
QUIET_S = 120.0  # un carnet de BTC, ETH ou SOL sans message : abonnement perdu
WAIT_S = (1.0, 2.0, 5.0, 15.0, 30.0, 60.0)
STEADY_S = 120.0
PHOTO_TRIES = 5
WAITING = 20_000  # messages gardés en attendant une photo
STATE_EVERY_S = 5.0
FAILURES = (OSError, ValueError, ArithmeticError, http.client.HTTPException, KeyError, TypeError, AttributeError, IndexError)


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Line:
    """Un contrat sur un exchange : son carnet et ce qui attend d'être écrit."""

    def __init__(self, asset: str, item: Listing):
        self.asset, self.item, self.depth = asset, item, Depth(UNITS[asset], item.per)
        self.waiting: list[Change] = []
        self.book_open = self.trades_open = False
        self.book_heard = time.monotonic()
        self.gaps = 0
        self.last_gap: list | None = None


class Reader:
    """Un exchange. Son fil lit ; ``drain`` est appelé chaque seconde par celui qui écrit."""

    def __init__(self, name: str, stop: threading.Event, assets=tuple(UNITS)):
        self.name, self.feed, self.stop, self.assets = name, FEEDS[name], stop, assets
        self.client = Client(VENUES[name], Pace(max(VENUES[name].interval_s, 0.12)))
        self.lock = threading.Lock()
        self.lines: dict[str, Line] = {}
        self.rows: dict[str, list[list]] = {asset: [] for asset in assets}
        self.connected, self.error, self.messages = False, None, 0

    # ── Fil de lecture ───────────────────────────────────────────────────────
    def run(self) -> None:
        tries = 0
        while not self.stop.is_set():
            began = time.monotonic()
            try:
                if not self.lines:
                    self.lines = self.list_contracts()
                self.session()
            except (*FAILURES, Gap) as exc:
                self.error = [now_ms(), f"{type(exc).__name__}: {exc}"[:160]]
                self.shut(str(exc)[:80] or type(exc).__name__)
            tries = 0 if time.monotonic() - began > STEADY_S else tries + 1
            self.stop.wait(WAIT_S[min(tries, len(WAIT_S) - 1)])
        self.shut("arrêt du service")

    def list_contracts(self) -> dict[str, Line]:
        found: dict[str, Listing] = {}
        for item in self.client.venue.contracts(self.client)[0]:
            if item.asset in self.assets and (item.asset not in found or item.per < found[item.asset].per):
                found[item.asset] = item
        if set(found) != set(self.assets):
            raise ValueError(f"contrat absent : {sorted(set(self.assets) - set(found))}")
        return {item.contract: Line(asset, item) for asset, item in found.items()}

    def session(self) -> None:
        link = Socket(*self.feed.address(), getattr(self.feed, "headers", None))
        try:
            for message in self.feed.subscriptions(list(self.lines)):
                link.send(json.dumps(message).encode())
            self.connected, pinged = True, time.monotonic()
            for line in self.lines.values():
                line.book_heard = pinged
            items = {contract: line.item for contract, line in self.lines.items()}
            while not self.stop.is_set():
                for doc in link.messages(1.0):
                    if answer := self.feed.reply(doc):
                        link.send(json.dumps(answer).encode())
                    elif self.feed.refused(doc):
                        raise Closed(f"abonnement refusé : {json.dumps(doc)[:100]}")
                    else:
                        self.take(self.feed.read(doc, items))
                now = time.monotonic()
                if now - link.heard > SILENT_S:
                    raise Closed("connexion muette")
                if quiet := [line.asset for line in self.lines.values() if now - line.book_heard > QUIET_S]:
                    raise Closed(f"carnet muet : {', '.join(quiet)}")
                if now - pinged >= self.feed.ping_s:
                    pinged, message = now, self.feed.ping()
                    link.send(message) if message else link.ping()
        finally:
            self.connected = False
            link.close()

    def take(self, found: list) -> None:
        self.messages += 1
        for contract, what in found:
            line = self.lines[contract]
            if not line.trades_open:  # abonné : dès ce premier message, une seconde sans transaction est une seconde calme
                line.trades_open = True
                with self.lock:
                    self.rows[line.asset].append(["o", now_ms(), self.name, "transactions"])
            if isinstance(what, Change):
                line.book_heard = time.monotonic()
                self.take_change(line, what)
            else:
                self.take_fills(line, what)

    def take_fills(self, line: Line, fills: list) -> None:
        per, rows = line.item.per, []
        for fill in fills:
            if fill.price <= 0 or fill.size <= 0:
                raise ValueError("transaction")
            price = float(f"{fill.price / per:.10g}")
            if rows and (last := rows[-1])[1] == fill.at_ms and last[3] == price and last[5] == int(fill.buy):
                last[4], last[6] = round(last[4] + fill.price * fill.size, 2), last[6] + 1
            else:
                rows.append(["t", fill.at_ms, self.name, price, round(fill.price * fill.size, 2), int(fill.buy), 1])
        with self.lock:
            self.rows[line.asset].extend(rows)

    def take_change(self, line: Line, change: Change) -> None:
        if self.feed.photo_by_https and (not line.depth.ready or line.depth.near_edge()):
            line.waiting.append(change)
            self.load_photo(line)
            return
        try:
            self.follow(line, change)
        except Gap as exc:
            self.shut_book(line, str(exc))
            if not self.feed.photo_by_https:
                raise Closed(str(exc)) from exc  # seul un nouvel abonnement rend une photo

    def load_photo(self, line: Line) -> None:
        """Photo par HTTPS, puis les messages qui la suivent. Pendant l'appel, les suivants attendent dans la connexion."""
        for _ in range(PHOTO_TRIES):
            photo = self.feed.photo(self.client, line.item)
            if photo.last >= line.waiting[0].first - 1:
                break
            self.stop.wait(0.5)
        else:
            raise Closed("photo trop ancienne")
        waiting, line.waiting = line.waiting, []
        with self.lock:
            line.depth.load(photo.bids, photo.asks, photo.last, photo.at_ms, fixed_reach=True)
            self.opened(line)
        for change in waiting:
            self.follow(line, change)

    def follow(self, line: Line, change: Change) -> None:
        depth = line.depth
        with self.lock:
            if change.first is None:
                depth.load(change.bids, change.asks, change.last, change.at_ms)
                self.opened(line)
                return
            if not depth.ready:
                raise Gap("aucune photo")
            if change.after:
                if change.first != depth.last:
                    raise Gap("message manquant")
            else:
                if change.last <= depth.last:
                    return  # déjà compté dans la photo
                if change.first > depth.last + 1:
                    raise Gap("message manquant")
            depth.apply(change.bids, change.asks, change.last, change.at_ms)

    def opened(self, line: Line) -> None:
        if not line.book_open:
            line.book_open = True
            self.rows[line.asset].append(["o", now_ms(), self.name, "carnet"])

    def shut_book(self, line: Line, reason: str) -> None:
        with self.lock:
            line.depth.clear()
            line.waiting = []
            if line.book_open:
                line.book_open, line.gaps, line.last_gap = False, line.gaps + 1, [now_ms(), reason]
                self.rows[line.asset].append(["x", line.last_gap[0], self.name, "carnet", reason])

    def shut(self, reason: str) -> None:
        for line in self.lines.values():
            self.shut_book(line, reason)
            with self.lock:
                if line.trades_open:
                    line.trades_open = False
                    self.rows[line.asset].append(["x", now_ms(), self.name, "transactions", reason])

    # ── Fil d'écriture ───────────────────────────────────────────────────────
    def drain(self, at_ms: int) -> dict[str, list[list]]:
        """Lignes à écrire, avec un relevé de chaque carnet ouvert."""
        broken = []
        with self.lock:
            out, self.rows = self.rows, {asset: [] for asset in self.assets}
            for line in self.lines.values():
                try:
                    if frame := line.depth.frame(at_ms, self.name):
                        out[line.asset].append(frame)
                except Gap as exc:
                    broken.append((line, str(exc)))
        for line, reason in broken:
            self.shut_book(line, reason)
        return out

    def state(self) -> dict:
        with self.lock:
            books = {
                line.asset: {"open": line.book_open, "source_ms": line.depth.source_ms or None, "gaps": line.gaps, "last_gap": line.last_gap}
                for line in self.lines.values()
            }  # fmt: skip
        return {"connected": self.connected, "messages": self.messages, "error": self.error, "books": books}


class Recorder:
    def __init__(self, state: Path, live: Path, names=tuple(FEEDS)):
        self.root, self.live, self.stop = state / "carnets", live, threading.Event()
        self.root.mkdir(exist_ok=True)
        self.readers = [Reader(name, self.stop) for name in names]
        self.journals = {a: record.Journal(self.root / f"{a}_USDT", {"symbol": f"{a}_USDT", "unit": u, "slices": SLICES}) for a, u in UNITS.items()}
        self.started_ms, self.written, self.full = now_ms(), 0, False
        self.pack_error: list | None = None

    def write(self, at_ms: int) -> None:
        for reader in self.readers:
            for asset, rows in reader.drain(at_ms).items():
                if rows and not self.full:
                    self.written += self.journals[asset].write(at_ms, rows)

    def check_space(self) -> None:
        full = shutil.disk_usage(self.root).free < FREE_BYTES
        if full != self.full:
            print("disque presque plein : écriture suspendue" if full else "place retrouvée : écriture reprise", file=sys.stderr, flush=True)
        self.full = full

    def tidy(self) -> None:
        """Compression et retrait des vieilles heures, hors du fil qui relève les carnets."""
        while not self.stop.wait(60):
            try:
                record.pack(self.root, now_ms())
                record.prune(self.root, now_ms() - KEEP_DAYS * 24 * record.HOUR_MS)
                self.pack_error = None
            except OSError as exc:
                self.pack_error = [now_ms(), f"{type(exc).__name__}: {exc}"[:160]]

    def publish(self, at_ms: int) -> None:
        doc = {
            "schema": "market-books-state/1", "written_ms": at_ms, "started_ms": self.started_ms, "bytes": self.written,
            "disk_full": self.full, "pack_error": self.pack_error, "keep_days": KEEP_DAYS, "venues": {r.name: r.state() for r in self.readers},
        }  # fmt: skip
        handle, name = tempfile.mkstemp(prefix=".", dir=self.live)
        with os.fdopen(handle, "w") as stream:
            json.dump(doc, stream, separators=(",", ":"))
        os.chmod(name, 0o644)
        os.replace(name, self.live / "etat.json")

    def run(self) -> None:
        threads = [threading.Thread(target=reader.run, name=reader.name, daemon=True) for reader in self.readers]
        threads.append(threading.Thread(target=self.tidy, name="rangement", daemon=True))
        self.check_space()
        for thread in threads:
            thread.start()
        published = 0.0
        while not self.stop.wait(1.0 - time.time() % 1.0):
            if not all(thread.is_alive() for thread in threads):
                raise RuntimeError("un lecteur s'est arrêté")  # systemd relance le service
            at = now_ms()
            self.write(at)
            if time.monotonic() - published >= STATE_EVERY_S:
                published = time.monotonic()
                self.check_space()
                self.publish(at)
        for thread in threads:
            thread.join(15)
        self.write(now_ms())
        for journal in self.journals.values():
            journal.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--live", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.state.is_dir() or not args.live.is_dir():
        print("dossier absent", file=sys.stderr)
        return 2
    with (args.state / ".verrou").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("une collecte tient déjà le verrou", file=sys.stderr)
            return 2
        recorder = Recorder(args.state, args.live)
        for name in (signal.SIGTERM, signal.SIGINT):
            # Depuis un autre fil : un deuxième signal pendant ``set`` bloquerait l'arrêt sur son propre verrou.
            signal.signal(name, lambda *_: threading.Thread(target=recorder.stop.set).start())
        recorder.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
