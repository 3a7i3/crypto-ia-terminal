"""Collecte continue de transactions publiques, des positions ouvertes, du financement et des liquidations.

Usage : ``python -m observability.market_tape.collect --state DOSSIER --live DOSSIER``. Un seul processus : chaque
exchange a trois lecteurs (transactions, dérivés, carnets) et une seule cadence d'appels.
L'heure en cours est réécrite en mémoire (``--live``) ; une heure close part sur disque (``--state``) et y reste
``KEEP_DAYS`` jours. Aucune clé, aucun ordre, aucune décision.

Un exchange qui ne rejoint pas la dernière transaction connue laisse un trou visible dans ``cover``. Une heure
close n'est plus modifiée cinq minutes après sa fin : une transaction qui arrive plus tard compte comme un trou.
"""

from __future__ import annotations

import argparse
import fcntl
import http.client
import json
import os
import signal
import ssl
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import deque
from decimal import Decimal
from pathlib import Path

from observability.scanner_radar.collect import SLOW_DOWN_S
from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import VENUES, Listing

from . import orders
from .cells import HOUR_MS, MINUTE_MS, Hour, nice_tick, validate
from .sources import READERS, Trade
from .traders import Traders

ASSETS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "SUI", "ADA", "TAO", "HYPE", "LINK")
KEEP_DAYS = 8
WRITE_EVERY_S = 3.0
DERIVATIVES_EVERY_S = 60.0
ORDERS_EVERY_S = 15.0
ORDERS_FRESH_MS = 60_000
TRADERS_EVERY_MS = 15_000
SAMPLE_MS = 5 * MINUTE_MS  # un relevé gardé par tranche de cinq minutes
SAMPLE_AFTER_MS = 75_000
LATE_MS = 5 * MINUTE_MS  # délai laissé aux transactions publiées après la fin de leur heure
RECENT = 300
SEEN = 6_000
FASTEST_S, SLOWEST_S = 2.0, 15.0
CONTRACTS_EVERY_S = 6 * 3_600.0
TIMEOUT_S = 10
# Sans le dernier en-tête, Gate arrondit à zéro les quantités inférieures à un contrat ; les autres l'ignorent.
HEADERS = {"User-Agent": "market-tape", "Accept": "application/json", "X-Gate-Size-Decimal": "1"}
MAX_RESPONSE = 24_000_000
FAILURES = (OSError, ValueError, ArithmeticError, http.client.HTTPException, KeyError, TypeError, AttributeError)


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Wire:
    """Une connexion gardée ouverte par lecteur, au plus un appel à la fois."""

    _context = ssl.create_default_context()

    def __init__(self):
        self._links: dict[str, http.client.HTTPSConnection] = {}

    def _link(self, host: str) -> http.client.HTTPSConnection:
        if host not in self._links:
            proxy = urllib.parse.urlsplit(os.environ.get("HTTPS_PROXY", ""))  # absent en production
            if proxy.hostname:
                link = http.client.HTTPSConnection(proxy.hostname, proxy.port, timeout=TIMEOUT_S, context=self._context)
                link.set_tunnel(host)
            else:
                link = http.client.HTTPSConnection(host, timeout=TIMEOUT_S, context=self._context)
            self._links[host] = link
        return self._links[host]

    def get(self, url: str):
        parts = urllib.parse.urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        try:
            link = self._link(parts.netloc)
            link.request("GET", path, headers=HEADERS)
            answer = link.getresponse()
            raw = answer.read(MAX_RESPONSE + 1)
        except (OSError, http.client.HTTPException):
            self.close(parts.netloc)
            raise
        if answer.status != 200 or len(raw) > MAX_RESPONSE:
            self.close(parts.netloc)
            raise Refused(answer.status)
        return json.loads(raw, parse_float=Decimal)

    def close(self, host: str) -> None:
        link = self._links.pop(host, None)
        if link:
            link.close()


class Refused(OSError):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.code = status


class Pace:
    """Cadence commune aux trois lecteurs d'un exchange."""

    def __init__(self, interval_s: float):
        self.interval_s, self._lock, self._next = interval_s, threading.Lock(), 0.0

    def wait(self) -> None:
        with self._lock:
            at = max(time.monotonic(), self._next)
            self._next = at + self.interval_s
        time.sleep(max(0.0, at - time.monotonic()))

    def slow_down(self) -> None:
        with self._lock:
            self._next = max(self._next, time.monotonic() + SLOW_DOWN_S)


class Client:
    def __init__(self, venue, pace: Pace, get=None):
        self.venue, self._pace, self._get = venue, pace, get or Wire().get

    def data(self, path: str, plain: bool = False):
        """``plain`` : réponse entière, pour une adresse dont l'enveloppe diffère du reste de l'exchange."""
        for last in (False, True):
            self._pace.wait()
            try:
                answer = self._get(self.venue.base + path)
                return answer if plain else self.venue.unwrap(answer)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                if getattr(exc, "code", None) in (418, 429):
                    self._pace.slow_down()
                if last:
                    raise


def catch_up(reader, client, item: Listing, seen) -> tuple[list[Trade], bool]:
    """Transactions nouvelles, de la plus ancienne à la plus récente, et vrai si elles rejoignent les dernières lues."""
    fresh: dict[str, Trade] = {}
    before = None
    for _ in range(reader.pages if seen else 1):
        page = reader.page(client, item, before)
        fresh.update((trade.key, trade) for trade in page if trade.key not in seen and trade.key not in fresh)
        if any(trade.key in seen for trade in page):
            return list(fresh.values())[::-1], True
        if not page or page[-1].key == before:
            break
        before = page[-1].key
    return list(fresh.values())[::-1], False


class Feed:
    """Transactions d'un contrat sur un exchange."""

    def __init__(self, venue: str, item: Listing):
        self.venue, self.item = venue, item
        self.order: deque[str] = deque()
        self.seen: set[str] = set()
        self.read_until: int | None = None
        self.due = 0.0

    def remember(self, trades: list[Trade]) -> None:
        for trade in trades:
            self.order.append(trade.key)
            self.seen.add(trade.key)
        while len(self.order) > SEEN:
            self.seen.discard(self.order.popleft())


def executions(trades: list[Trade]) -> list[list]:
    """Transactions voisines de même milliseconde et de même sens réunies : ``[heure, prix moyen, USDT, achat]``."""
    out: list[list] = []
    for trade in trades:
        if out and out[-1][0] == trade.at_ms and out[-1][3] == trade.buy:
            last = out[-1]
            total = last[2] + trade.usdt
            last[1], last[2] = (last[1] * last[2] + trade.price * trade.usdt) / total, total
        else:
            out.append([trade.at_ms, trade.price, trade.usdt, trade.buy])
    return out


class Book:
    """Toutes les heures ouvertes d'un actif, et ses dernières exécutions."""

    def __init__(self, asset: str):
        self.asset, self.symbol = asset, f"{asset}_USDT"
        self.lock = threading.Lock()
        self.hours: dict[int, Hour] = {}
        self.tick: float | None = None
        self.recent: list[list] = []
        self.derivatives: dict = {"samples": [], "liquidations": [], "liquidations_since": {}}
        self.changed = False

    def _hour(self, at_ms: int) -> Hour:
        start = at_ms // HOUR_MS * HOUR_MS
        if start not in self.hours:
            self.hours[start] = Hour(self.symbol, start, self.tick)
        return self.hours[start]

    def _counted_until(self, venue: str) -> int | None:
        ends = (hour.venues[venue]["cover"][-1:] for hour in self.hours.values() if venue in hour.venues)
        return max((span[0][1] for span in ends if span), default=None)

    def take(self, feed: Feed, trades: list[Trade], joined: bool, asked_ms: int) -> None:
        with self.lock:
            if self.tick is None:
                if not trades:
                    return
                self.tick = nice_tick(trades[-1].price)
            floor = (asked_ms - LATE_MS) // HOUR_MS * HOUR_MS
            if feed.read_until is None and (counted := self._counted_until(feed.venue)):
                # Après un redémarrage, ce qui était déjà compté ne l'est pas deux fois.
                floor = max(floor, counted + 2_000)
            kept = [trade for trade in trades if floor <= trade.at_ms <= asked_ms + 5_000]
            for trade in kept:
                self._hour(trade.at_ms).add(feed.venue, trade.at_ms, trade.price, trade.usdt, trade.buy)
            for at, price, usdt, buy in (merged := executions(kept)):
                self._hour(at).biggest(feed.venue, at, price, usdt, buy)
                self.recent.append([at, feed.venue, price, round(usdt, 2), int(buy)])
            if merged:
                self.recent.sort(key=lambda row: row[0])
                del self.recent[:-RECENT]
            if joined and feed.read_until is not None and len(kept) == len(trades):
                start = feed.read_until
            else:  # premier appel, ou transactions perdues entre deux appels
                start = kept[0].at_ms + 1 if kept else asked_ms
            # Une transaction peut paraître un peu après son heure : la dernière seconde n'est pas encore acquise.
            end = max(asked_ms - 1_000, start)
            for hour in range(start // HOUR_MS * HOUR_MS, end + 1, HOUR_MS):
                self._hour(hour).covered(feed.venue, start, end)
            feed.read_until = end
            self.changed = True


class Tape:
    def __init__(self, state: Path, live: Path, assets=ASSETS, get=None):
        self.state, self.live = state, live
        self.books = {asset: Book(asset) for asset in assets}
        self.stop = threading.Event()
        self.started_ms = now_ms()
        self.status = {name: {"contracts": {}, "trades_ms": None, "derivatives_ms": None, "orders_ms": None, "error": None} for name in VENUES}
        self.latest: dict[str, dict] = {asset: {} for asset in assets}
        self._listings: dict[str, dict[str, Listing]] = {}
        self.orders: dict[str, dict] = {asset: {"unit": None, "venues": {}, "minutes": []} for asset in assets}
        self._get = get
        self.traders = Traders(assets, self.stop)
        self._traders_ms = 0
        self.paces = {name: Pace(max(venue.interval_s, 0.12)) for name, venue in VENUES.items()}
        for part in ("heures", "derives"):
            (state / part).mkdir(exist_ok=True)
        for book in self.books.values():
            self._restore(book)
            self._restore_orders(book)
        self._restore_traders()

    # ── Lecture ──────────────────────────────────────────────────────────────
    def client(self, name: str) -> Client:
        return Client(VENUES[name], self.paces[name], self._get)

    def listings(self, name: str, client: Client) -> dict[str, Listing]:
        """Un contrat par actif ; à noms multiples, celui qui cote une unité de la crypto."""
        found: dict[str, Listing] = {}
        for item in client.venue.contracts(client)[0]:
            if item.asset in self.books and (item.asset not in found or item.per < found[item.asset].per):
                found[item.asset] = item
        if not found:
            raise SourceInvalid("aucun contrat")
        self._listings[name] = found
        self.status[name]["contracts"] = {f"{asset}_USDT": item.contract for asset, item in found.items()}
        return found

    def _failed(self, name: str, exc: Exception) -> None:
        self.status[name]["error"] = [now_ms(), f"{type(exc).__name__}: {exc}"[:160]]

    def follow_trades(self, name: str) -> None:
        client, reader, feeds, listed_at = self.client(name), READERS[name], {}, -CONTRACTS_EVERY_S
        while not self.stop.is_set():
            if time.monotonic() - listed_at >= CONTRACTS_EVERY_S:
                try:
                    for asset, item in self.listings(name, client).items():
                        if asset not in feeds or feeds[asset].item != item:
                            feeds[asset] = Feed(name, item)
                    listed_at = time.monotonic()
                except FAILURES as exc:
                    self._failed(name, exc)
                    if not feeds:
                        self.stop.wait(20)
                        continue
                    listed_at = time.monotonic() - CONTRACTS_EVERY_S + 300
            asset, feed = min(feeds.items(), key=lambda entry: entry[1].due)
            if self.stop.wait(max(0.0, feed.due - time.monotonic())):
                return
            asked = time.monotonic()
            try:
                self.poll(client, reader, self.books[asset], feed, asked)
            except FAILURES as exc:
                self._failed(name, exc)
                feed.due = asked + 5.0

    def poll(self, client: Client, reader, book: Book, feed: Feed, asked: float) -> None:
        asked_ms, since = now_ms(), feed.read_until
        trades, joined = catch_up(reader, client, feed.item, feed.seen)
        book.take(feed, trades, joined, asked_ms)
        feed.remember(trades)
        self.status[feed.venue]["trades_ms"] = asked_ms
        # Repasse avant que l'exchange n'ait pu publier plus de transactions qu'il n'en rend.
        span = (asked_ms - since) / 1000 if since else SLOWEST_S
        fill = reader.limit * span / max(1, len(trades))
        feed.due = asked + (FASTEST_S if not joined else min(SLOWEST_S, max(FASTEST_S, 0.3 * fill)))

    def follow_derivatives(self, name: str) -> None:
        client, reader = self.client(name), READERS[name]
        while not self.stop.is_set():
            began, items = time.monotonic(), self._listings.get(name)
            if items:
                try:
                    at = now_ms()
                    for asset, value in reader.snapshots(client, items).items():
                        self.latest[asset][name] = [at, *value]
                    self.status[name]["derivatives_ms"] = at
                except FAILURES as exc:
                    self._failed(name, exc)
                for asset, item in items.items() if reader.liquidations_published else ():
                    try:
                        self.add_liquidations(self.books[asset], name, reader.liquidations(client, item))
                    except FAILURES as exc:
                        self._failed(name, exc)
            self.stop.wait(max(1.0, DERIVATIVES_EVERY_S - (time.monotonic() - began)) if items else 2.0)

    def follow_orders(self, name: str) -> None:
        client, reader = self.client(name), READERS[name]
        while not self.stop.is_set():
            began = time.monotonic()
            for asset, item in list(self._listings.get(name, {}).items()):
                if self.stop.is_set():
                    return
                try:
                    self.take_orders(client, reader, name, asset, item)
                except FAILURES as exc:
                    self._failed(name, exc)
            self.stop.wait(max(1.0, ORDERS_EVERY_S - (time.monotonic() - began)) if self._listings.get(name) else 2.0)

    def take_orders(self, client: Client, reader, name: str, asset: str, item: Listing) -> None:
        book, held = self.books[asset], self.orders[asset]
        if held["unit"] is None:
            if book.tick is None:
                return  # le pas de prix vient des premières transactions
            held["unit"] = book.tick
        asked_ms = now_ms()
        found = reader.orders(client, item, held["unit"])
        read = orders.summary(orders.levels(found["bids"], item), orders.levels(found["asks"], item), held["unit"], asked_ms)
        held["venues"][name] = read
        self.status[name]["orders_ms"] = asked_ms

    def add_liquidations(self, book: Book, name: str, found: list) -> None:
        with book.lock:
            held, since = book.derivatives, now_ms() - KEEP_DAYS * 24 * HOUR_MS
            known = {tuple(row) for row in held["liquidations"]}
            rows = {(x.at_ms, name, int(x.long), x.price, round(x.usdt, 2)) for x in found if x.at_ms >= since}
            held["liquidations"].extend(list(row) for row in rows - known)
            held["liquidations"] = sorted(row for row in held["liquidations"] if row[0] >= since)
            first = min((x.at_ms for x in found), default=now_ms())
            held["liquidations_since"].setdefault(name, first)

    # ── Écriture ─────────────────────────────────────────────────────────────
    def sample(self, at_ms: int) -> None:
        """Un relevé par tranche, une minute après son début : seules les valeurs lues dans la tranche y entrent."""
        slot = at_ms // SAMPLE_MS * SAMPLE_MS
        if at_ms - slot < SAMPLE_AFTER_MS:
            return
        for asset, book in self.books.items():
            rows = book.derivatives["samples"]
            if rows and rows[-1][0] >= slot:
                continue
            fresh = {name: row[1:4] for name, row in dict(self.latest[asset]).items() if row[0] >= slot}
            if fresh:
                rows.append([slot, fresh])
                oldest = at_ms - KEEP_DAYS * 24 * HOUR_MS
                book.derivatives["samples"] = [row for row in rows if row[0] >= oldest]
                self.write_derivatives(book)

    def write_orders(self, asset: str, at_ms: int) -> None:
        held, symbol = self.orders[asset], f"{asset}_USDT"
        found = {name: row for name, row in dict(held["venues"]).items() if at_ms - row["at"] <= ORDERS_FRESH_MS}
        if held["unit"] is None or not found:
            return
        head = {"schema": orders.SCHEMA, "symbol": symbol, "unit": held["unit"]}
        self.write(self.live / f"carnet-{symbol}.json", {**head, "written_ms": at_ms, "venues": found})
        minute, minutes = at_ms // MINUTE_MS * MINUTE_MS, held["minutes"]
        if minutes and minutes[-1][0] >= minute:
            return
        middles = sorted((row["bid"] + row["ask"]) / 2 for row in found.values())
        middle = orders.floor_of(middles[len(middles) // 2], held["unit"])
        rows = {name: orders.shortened(row, middle) for name, row in found.items()}
        minutes.append([minute, rows, middles[len(middles) // 2]])
        held["minutes"] = [row for row in minutes if row[0] > minute - orders.MINUTES * MINUTE_MS]
        self.write(self.live / f"carnets-{symbol}.json", {**head, "minutes": held["minutes"]})

    def write_derivatives(self, book: Book) -> None:
        with book.lock:
            doc = {"schema": "market-tape-derivatives/1", "symbol": book.symbol, **book.derivatives}
            self.write(self.state / "derives" / f"{book.symbol}.json", doc)

    def flush(self, everything: bool = False) -> None:
        at_ms = now_ms()
        self.sample(at_ms)
        for asset, book in self.books.items():
            with book.lock:
                if not book.changed and not everything:
                    continue
                book.changed = False
                current = max(book.hours, default=0)
                docs = {start: hour.document() for start, hour in book.hours.items()}
                recent = [list(row) for row in book.recent]
            if everything:
                self.write_derivatives(book)
            for start, doc in docs.items():
                old = at_ms >= start + HOUR_MS + LATE_MS + MINUTE_MS
                if old or everything:
                    self.write(self.state / "heures" / book.symbol / f"{start}.json", doc)
                if not old:
                    self.write(self.live / f"{book.symbol}.{start}.json", doc)
                else:
                    (self.live / f"{book.symbol}.{start}.json").unlink(missing_ok=True)
                    if start < current:
                        with book.lock:
                            book.hours.pop(start, None)
            self.write(self.live / f"{book.symbol}.json", {
                "schema": "market-tape-live/1", "symbol": book.symbol, "written_ms": at_ms, "tick": book.tick,
                "recent": recent, "latest": dict(self.latest[asset]),
            })  # fmt: skip
        for asset in self.books:
            self.write_orders(asset, at_ms)
        if everything or at_ms - self._traders_ms >= TRADERS_EVERY_MS:
            self._traders_ms = at_ms
            if doc := self.traders.document(at_ms):
                self.write(self.live / "traders.json", doc)
                if everything:
                    self.write(self.state / "traders.json", doc)
        self.write(self.live / "etat.json", {
            "schema": "market-tape-state/1", "written_ms": at_ms, "started_ms": self.started_ms,
            "symbols": [book.symbol for book in self.books.values()], "venues": self.status,
            "traders": {"read_ms": self.traders.read_ms, "accounts": len(self.traders.accounts), "error": self.traders.error},
        })  # fmt: skip

    def write(self, path: Path, doc: dict) -> None:
        path.parent.mkdir(exist_ok=True)
        raw = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
        handle, name = tempfile.mkstemp(prefix=".", dir=path.parent)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(raw)
            os.chmod(name, 0o644)
            os.replace(name, path)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise

    def prune(self) -> None:
        oldest = now_ms() - KEEP_DAYS * 24 * HOUR_MS
        for path in (self.state / "heures").glob("*/*.json"):
            if path.stem.isdigit() and int(path.stem) < oldest:
                path.unlink(missing_ok=True)

    def _restore(self, book: Book) -> None:
        """Reprend l'heure en cours et le pas de prix ; ce qui ne se laisse pas lire est abandonné."""
        start = now_ms() // HOUR_MS * HOUR_MS
        folder = self.state / "heures" / book.symbol
        newest = sorted((int(p.stem) for p in folder.glob("*.json") if p.stem.isdigit()), reverse=True)[:1]
        near = (start, start - HOUR_MS)
        paths = [self.live / f"{book.symbol}.{at}.json" for at in near] + [folder / f"{at}.json" for at in near]
        for path in [*paths, *(folder / f"{at}.json" for at in newest)]:
            try:
                hour = Hour.restore(validate(json.loads(path.read_bytes())))
            except (OSError, ValueError, KeyError, TypeError):
                continue
            book.tick = book.tick or hour.tick
            if hour.hour_ms >= start - HOUR_MS and hour.tick == book.tick:
                book.hours.setdefault(hour.hour_ms, hour)
        try:
            held = json.loads((self.state / "derives" / f"{book.symbol}.json").read_bytes())
            book.derivatives = {name: held[name] for name in ("samples", "liquidations", "liquidations_since")}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _restore_orders(self, book: Book) -> None:
        try:
            held = json.loads((self.live / f"carnets-{book.symbol}.json").read_bytes())
            if held["schema"] == orders.SCHEMA and held["unit"] > 0:
                minutes = [row for row in held["minutes"] if row[0] > now_ms() - orders.MINUTES * MINUTE_MS]
                if minutes:
                    self.orders[book.asset].update(unit=held["unit"], minutes=minutes)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _restore_traders(self) -> None:
        for folder in (self.live, self.state):
            try:
                return self.traders.restore(json.loads((folder / "traders.json").read_bytes()))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue

    def follow_traders(self) -> None:
        self.traders.follow(now_ms, FAILURES)

    def run(self) -> None:
        threads = [
            threading.Thread(target=work, args=(name,), name=f"{name}-{work.__name__}", daemon=True)
            for name in VENUES
            for work in (self.follow_trades, self.follow_derivatives, self.follow_orders)
        ]
        threads.append(threading.Thread(target=self.follow_traders, name="traders", daemon=True))
        for thread in threads:
            thread.start()
        pruned = 0.0
        while not self.stop.wait(WRITE_EVERY_S):
            if not all(thread.is_alive() for thread in threads):
                raise RuntimeError("un lecteur s'est arrêté")  # systemd relance le service
            self.flush()
            if time.monotonic() - pruned > 3_600:
                self.prune()
                pruned = time.monotonic()
        for thread in threads:
            thread.join(TIMEOUT_S + 2)
        self.flush(everything=True)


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
        tape = Tape(args.state, args.live)
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, lambda *_: tape.stop.set())
        tape.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
