"""Collecte continue de transactions publiques, des positions ouvertes, du financement et des liquidations.

Usage : ``python -m observability.market_tape.collect --state DOSSIER --live DOSSIER [--radar FICHIER]``. Un seul
processus : chaque exchange a trois lecteurs (transactions, dérivés, carnets) et une seule cadence d'appels ;
deux connexions continues s'y ajoutent, pour Hyperliquid et les sorties de force de Bitget (``more``). Avec une clé
Coinalyze, un lecteur de plus reçoit les positions, le financement et les liquidations de Binance et Bybit (``shared``).
Dix cryptos sont toujours lues ; avec ``--radar``, les premières du Scanner Radar s'y ajoutent (``follow``).
L'heure en cours est réécrite en mémoire (``--live``) ; une heure close part sur disque (``--state``) et y reste
``KEEP_DAYS`` jours. Un relevé des carnets par minute y reste ``BOOK_DAYS`` jours. Aucun ordre, aucune décision.

Un exchange qui ne rejoint pas la dernière transaction connue laisse un trou visible dans ``cover``. Une heure
close n'est plus modifiée cinq minutes après sa fin : une transaction qui arrive plus tard compte comme un trou.
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import http.client
import json
import math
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
from observability.scanner_radar.venues import Listing

from . import follow, orders, past, shared
from .cells import HOUR_MS, MINUTE_MS, Hour, encode, nice_tick, validate
from .compact import Derivatives, encode_document
from .more import MORE, RADAR, READERS, VENUES, BitgetForced, HyperStream, agree
from .sources import Doubt, Liquidation, Trade
from .traders import CHART_SCHEMA, Traders, journal
from .wires import Socket

ASSETS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "SUI", "ADA", "TAO", "HYPE", "LINK")
KEEP_DAYS = 8
BOOK_DAYS = 60  # relevés des carnets, un par minute
SIGNAL_DAYS = 180  # historique des constats : environ 1 Mo par jour
WRITE_EVERY_S = 3.0
DERIVATIVES_EVERY_S = 60.0
CONFIRM_EVERY_S = 6.0  # tant qu'une crypto d'un exchange ajouté attend sa comparaison de prix
STREAM_EVERY_S = 2.0
ORDERS_EVERY_S = 15.0
ORDERS_FRESH_MS = 60_000
TRADERS_EVERY_MS = 15_000
SAMPLE_MS = 5 * MINUTE_MS  # un relevé gardé par tranche de cinq minutes
SAMPLE_AFTER_MS = 75_000
BACK_MS = HOUR_MS  # passé relu à l'entrée d'une crypto suivie, si l'exchange le permet
BACK_PAGES = 10
FILL_PAGES = 20  # appels au plus pour combler les numéros absents d'une lecture
BACK_FOR_MS = 3 * MINUTE_MS  # délai laissé à chaque exchange pour rendre ce passé
LATE_MS = 5 * MINUTE_MS  # délai laissé aux transactions publiées après la fin de leur heure
PAST_EVERY_S, PAST_AGAIN_S = 3_600.0, 300.0  # passé public d'OKX et de Gate, puis nouvel essai après un échec
RECENT = 300
RECENT_EACH = 60  # et au moins autant par exchange : un marché rapide n'efface pas les autres
SEEN = 6_000
FASTEST_S, SLOWEST_S = 2.0, 15.0
CONTRACTS_EVERY_S = 6 * 3_600.0
TIMEOUT_S = 10
# Sans le dernier en-tête, Gate arrondit à zéro les quantités inférieures à un contrat ; les autres l'ignorent.
HEADERS = {"User-Agent": "market-tape", "Accept": "application/json", "X-Gate-Size-Decimal": "1"}
MAX_RESPONSE = 24_000_000
FAILURES = (OSError, ValueError, ArithmeticError, http.client.HTTPException, KeyError, TypeError, AttributeError)

UNREADABLE = (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError)  # dont une ligne vide, un nombre qui ne tient pas

STREAMS = {"hyperliquid": HyperStream(), "bitget-sorties": BitgetForced()}


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Wire:
    """Une connexion gardée ouverte par lecteur, au plus un appel à la fois."""

    _context = ssl.create_default_context()

    def __init__(self, headers: dict[str, str] | None = None):
        self._links: dict[str, http.client.HTTPSConnection] = {}
        self._headers = {**HEADERS, **(headers or {})}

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

    def get(self, url: str, body: str | None = None):
        parts = urllib.parse.urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        try:
            link = self._link(parts.netloc)
            if body is None:
                link.request("GET", path, headers=self._headers)
            else:
                link.request("POST", path, body, {**self._headers, "Content-Type": "application/json"})
            answer = link.getresponse()
            raw = answer.read(MAX_RESPONSE + 1)
        except (OSError, http.client.HTTPException):
            self.close(parts.netloc)
            raise
        if answer.status != 200 or len(raw) > MAX_RESPONSE:
            self.close(parts.netloc)
            raise Refused(answer.status, answer.getheader("Retry-After"))
        return json.loads(raw, parse_float=Decimal)

    def close(self, host: str) -> None:
        link = self._links.pop(host, None)
        if link:
            link.close()


class Refused(OSError):
    def __init__(self, status: int, retry_after: str | None = None):
        super().__init__(f"HTTP {status}")
        self.code = status
        self.retry_s = shared.retry_after(retry_after, time.time())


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
                posts = getattr(self.venue, "posts", False)  # le chemin est alors le corps de la demande
                answer = self._get(self.venue.base, path) if posts else self._get(self.venue.base + path)
                return answer if plain else self.venue.unwrap(answer)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                if getattr(exc, "code", None) in (418, 429):
                    self._pace.slow_down()
                if last:
                    raise


def catch_up(reader, client, item: Listing, seen, back_to: int | None = None) -> tuple[list[Trade], bool]:
    """Transactions nouvelles, de la plus ancienne à la plus récente, et vrai si elles rejoignent les dernières lues.

    ``back_to`` : à la première lecture, heure jusqu'où remonter, en ``BACK_PAGES`` appels au plus."""
    fresh: dict[str, Trade] = {}
    before = None
    for _ in range(reader.pages if seen else min(reader.pages, BACK_PAGES) if back_to else 1):
        page = reader.page(client, item, before)
        fresh.update((trade.key, trade) for trade in page if trade.key not in seen and trade.key not in fresh)
        if any(trade.key in seen for trade in page):
            return whole(reader, client, item, seen, fresh, True)
        if not page or page[-1].key == before or (back_to and not seen and page[-1].at_ms < back_to):
            break
        before = page[-1].key
    return whole(reader, client, item, seen, fresh, False)


def whole(reader, client, item: Listing, seen, fresh: dict[str, Trade], joined: bool) -> tuple[list[Trade], bool]:
    """Comble les numéros absents quand l'exchange numérote ses transactions sans saut.

    En forte activité, la page récente d'OKX omet pendant quelques secondes des transactions que son historique donne
    déjà (relevé le 2026-12-27). Un numéro resté introuvable coupe la lecture : seule la suite, sans trou, est rendue."""
    if not reader.numbered or not fresh:
        return list(fresh.values())[::-1], joined
    known = {int(key) for key in seen}
    top, first = max(map(int, fresh)), max(known) if joined else min(map(int, fresh))
    absent = lambda: next((n for n in range(top, first, -1) if str(n) not in fresh and n not in known), None)  # noqa: E731
    for _ in range(FILL_PAGES):
        if (hole := absent()) is None:
            break
        page = reader.page(client, item, str(hole + 1))
        fresh.update((trade.key, trade) for trade in page if first < int(trade.key) and int(trade.key) not in known and trade.key not in fresh)
    hole = absent()
    kept = sorted((trade for key, trade in fresh.items() if hole is None or int(key) > hole), key=lambda trade: int(trade.key))
    return kept, joined and hole is None


class Feed:
    """Transactions d'un contrat sur un exchange."""

    def __init__(self, venue: str, item: Listing, book: Book):
        self.venue, self.item, self.book = venue, item, book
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


def latest_rows(rows: list[list]) -> list[list]:
    """Les ``RECENT`` dernières exécutions, plus les ``RECENT_EACH`` dernières de chaque exchange ; ``rows`` par heure."""
    kept, counts = [], {}
    for row in reversed(rows[:-RECENT]):
        counts[row[1]] = counts.get(row[1], 0) + 1
        kept.append((row, counts[row[1]]))
    recent = rows[-RECENT:]
    held = {name: sum(row[1] == name for row in recent) for name in counts}
    return [row for row, rank in reversed(kept) if held[row[1]] + rank <= RECENT_EACH] + recent


class Book:
    """Toutes les heures ouvertes d'un actif, et ses dernières exécutions."""

    def __init__(self, asset: str, back_ms: int = 0):
        self.back_ms, self.born_ms = back_ms, now_ms()  # passé accepté à la première lecture d'un exchange
        self.asset, self.symbol = asset, f"{asset}_USDT"
        self.lock = threading.Lock()
        self.hours: dict[int, Hour] = {}
        self.tick: float | None = None
        self.recent: list[list] = []
        self.derivatives = Derivatives()
        self.changed = False

    def _hour(self, at_ms: int) -> Hour:
        start = at_ms // HOUR_MS * HOUR_MS
        if start not in self.hours:
            self.hours[start] = Hour(self.symbol, start, self.tick)
        return self.hours[start]

    def filling(self, at_ms: int) -> bool:
        """Vrai tant que des exchanges peuvent encore rendre le passé : l'heure d'avant reste alors ouverte."""
        return self.back_ms > 0 and at_ms - self.born_ms < BACK_FOR_MS

    def _counted_until(self, venue: str) -> int | None:
        ends = (hour.venues[venue]["cover"][-1:] for hour in self.hours.values() if venue in hour.venues)
        return max((span[0][1] for span in ends if span), default=None)

    def take(self, feed: Feed, trades: list[Trade], joined: bool, asked_ms: int) -> None:
        with self.lock:
            if self.tick is None:
                if not trades:
                    return
                self.tick = nice_tick(trades[-1].price)
            back = self.back_ms if feed.read_until is None and self.filling(asked_ms) else 0
            floor = (asked_ms - max(LATE_MS, back)) // HOUR_MS * HOUR_MS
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
                self.recent = latest_rows(self.recent)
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
    def __init__(self, state: Path, live: Path, assets=ASSETS, get=None, radar: Path | None = None):
        self.state, self.live, self.radar = state, live, radar
        self.fixed, self.followed, self._radar_seen, self.radar_error = tuple(assets), {}, None, None
        # ``books``, ``latest`` et ``orders`` sont remplacés, jamais modifiés, quand la liste change : les lecteurs
        # des exchanges en parcourent une version entière.
        self.books = {asset: Book(asset) for asset in assets}
        self.stop = threading.Event()
        self.started_ms, self.began = now_ms(), time.monotonic()
        self.status = {name: {"contracts": {}, "trades_ms": None, "derivatives_ms": None, "orders_ms": None, "error": None} for name in VENUES}
        self.latest: dict[str, dict] = {asset: {} for asset in assets}
        self._doubts: dict[tuple, Doubt] = {}
        self._listings: dict[str, dict[str, Listing]] = {}
        self.agreed: dict[str, dict[str, bool]] = {name: {} for name in MORE}  # même crypto que sur les autres exchanges ?
        self.orders: dict[str, dict] = {asset: {"unit": None, "venues": {}, "minutes": []} for asset in assets}
        self._get, self.wire = get, Socket
        self.key = shared.key()
        self.shared: dict[str, dict] = {
            name: {"contracts": {}, "read_ms": None, "error": None, "resume_ms": 0, "resume_saved": True} for name in shared.VENUES if self.key
        }
        self.hold_path = state / "coinalyze-delai.json"
        self._shared_from_ms, self._hold_saved = 0, True  # aucun appel à Coinalyze avant cette heure
        if self.key and (until := self.held_back()) > now_ms():
            self.hold_back(until)
        self._units: dict[tuple[str, str], int] = {}  # unités publiées de Binance et Bybit ; 0 : contrat écarté
        self._rates: dict[tuple[str, str], tuple] = {}
        self._rates_at: dict[tuple[str, str], float] = {}
        self._filled: set[tuple[str, str]] = set()  # contrats dont le passé a été demandé depuis le démarrage
        self.traders = Traders(assets, self.stop)
        self._traders_ms = self._flows_ms = 0
        self.paces = {name: Pace(max(venue.interval_s, 0.12)) for name, venue in VENUES.items()}
        for part in ("heures", "derives", "carnets", "passe", "adresses", "bougies"):
            (state / part).mkdir(exist_ok=True)
        for book in self.books.values():
            self._restore(book)
            self._restore_orders(book)
        self._restore_traders()
        if radar:
            self._restore_followed()

    # ── Cryptos suivies ──────────────────────────────────────────────────────
    def _follow(self, wanted: dict[str, dict]) -> None:
        """Ajoute et retire des cryptos ; les heures lues d'une crypto retirée partent sur disque."""
        added = [asset for asset in wanted if asset not in self.books]
        gone = [asset for asset in self.followed if asset not in wanted]
        self.followed = wanted
        if not added and not gone:
            return
        books, latest, held = dict(self.books), dict(self.latest), dict(self.orders)
        for asset in added:
            books[asset], latest[asset] = Book(asset, BACK_MS), {}
            held[asset] = {"unit": None, "venues": {}, "minutes": []}
            self._restore(books[asset])
        leaving = [books.pop(asset) for asset in gone]
        for asset in gone:
            del latest[asset], held[asset]
        self.latest, self.orders, self.books = latest, held, books
        for asset in added:
            self._restore_orders(books[asset])
        for name in VENUES:
            self._name_contracts(name)
        for book in leaving:
            self._leave(book)

    def _leave(self, book: Book) -> None:
        with book.lock:
            texts = {start: hour.text() for start, hour in book.hours.items()}
            held = bool(book.derivatives["samples"] or book.derivatives["liquidations"])  # vides un instant pendant un remplacement
        for start, text in texts.items():
            self.write_text(self.state / "heures" / book.symbol / f"{start}.json", text)
        if held:
            self.write_derivatives(book)
        for path in (*self.live.glob(f"{book.symbol}.*json"), *self.live.glob(f"carnet*-{book.symbol}.json")):
            path.unlink(missing_ok=True)

    def read_radar(self) -> None:
        """Suit le dernier classement publié ; un classement illisible ne change pas la liste."""
        if self.radar is None:
            return
        try:
            stat = self.radar.stat()
            if (mark := (stat.st_mtime_ns, stat.st_size)) == self._radar_seen:
                return
            doc = json.loads(self.radar.read_bytes())
            wanted = follow.update(self.followed, doc, self.fixed, now_ms())
            self._radar_seen, self.radar_error = mark, None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.radar_error = [now_ms(), f"{type(exc).__name__}: {exc}"[:160]]
            return
        if wanted != self.followed:
            self._follow(wanted)
            self.write(self.state / "suivies.json", {"schema": follow.SCHEMA, "assets": self.followed})

    def _restore_followed(self) -> None:
        try:
            self._follow(follow.restore(json.loads((self.state / "suivies.json").read_bytes())))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    # ── Lecture ──────────────────────────────────────────────────────────────
    def client(self, name: str) -> Client:
        return Client(VENUES[name], self.paces[name], self._get)

    def listings(self, name: str, client: Client) -> dict[str, Listing]:
        """Un contrat par actif lu ; à noms multiples, celui qui cote une unité de la crypto."""
        found: dict[str, Listing] = {}
        for item in client.venue.contracts(client)[0]:
            if item.asset not in found or item.per < found[item.asset].per:
                found[item.asset] = item
        if not found:
            raise SourceInvalid("aucun contrat")
        self._listings[name] = found
        self._name_contracts(name)
        return self.items(name)

    def items(self, name: str, all_names: bool = False) -> dict[str, Listing]:
        """Contrats des cryptos lues en ce moment ; vide tant que la liste de l'exchange n'est pas connue.

        Un exchange ajouté n'y met que les cryptos dont le prix confirme le nom ; ``all_names`` les rend toutes."""
        found, checked = self._listings.get(name, {}), self.agreed.get(name)
        return {asset: found[asset] for asset in self.books if asset in found and (all_names or checked is None or checked.get(asset))}

    def confirm(self, name: str, prices: dict[str, float | None]) -> None:
        """Compare les prix d'un exchange ajouté à ceux des autres ; sans comparaison possible, l'avis d'avant reste."""
        held = dict(self.agreed[name])
        for asset, price in prices.items():
            others = [row[1] for other, row in dict(self.latest.get(asset, {})).items() if other in RADAR and row[1]]
            if (same := agree(price, others)) is not None:
                held[asset] = same
        if held != self.agreed[name]:
            self.agreed[name] = held
            self._name_contracts(name)

    def _name_contracts(self, name: str) -> None:
        self.status[name]["contracts"] = {f"{asset}_USDT": item.contract for asset, item in self.items(name).items()}

    def _failed(self, name: str, exc: Exception) -> None:
        self.status[name]["error"] = [now_ms(), f"{type(exc).__name__}: {exc}"[:160]]

    def follow_trades(self, name: str) -> None:
        client, reader, listed_at = self.client(name), READERS[name], -CONTRACTS_EVERY_S
        feeds: dict[str, Feed] = {}
        while not self.stop.is_set():
            if time.monotonic() - listed_at >= CONTRACTS_EVERY_S:
                try:
                    self.listings(name, client)
                    listed_at = time.monotonic()
                except FAILURES as exc:
                    self._failed(name, exc)
                    if name not in self._listings:
                        self.stop.wait(20)
                        continue
                    listed_at = time.monotonic() - CONTRACTS_EVERY_S + 300
            feeds = self.feeds(name, feeds)
            feed = min(feeds.values(), key=lambda entry: entry.due, default=None)
            # Une seconde au plus : une crypto qui vient d'entrer n'attend pas la suivante.
            if self.stop.wait(1.0 if feed is None else min(1.0, max(0.0, feed.due - time.monotonic()))):
                return
            asked = time.monotonic()
            if feed is None or feed.due > asked:
                continue
            try:
                self.poll(client, reader, feed.book, feed, asked)
            except FAILURES as exc:
                self._failed(name, exc)
                feed.due = asked + 5.0

    def keep_listed(self, name: str) -> None:
        """Liste des contrats d'un exchange dont les transactions arrivent par ``follow_stream``."""
        client = self.client(name)
        while not self.stop.is_set():
            try:
                self.listings(name, client)
                self.stop.wait(CONTRACTS_EVERY_S)
            except FAILURES as exc:
                self._failed(name, exc)
                self.stop.wait(20 if name not in self._listings else 300)

    def feeds(self, name: str, known: dict[str, Feed]) -> dict[str, Feed]:
        """Un lecteur par crypto lue ; nouveau quand son contrat change ou qu'elle revient après une sortie."""
        books, out = self.books, {}
        for asset, item in self.items(name).items():
            if (book := books.get(asset)) is None:
                continue
            feed = known.get(asset)
            out[asset] = feed if feed and feed.item == item and feed.book is book else Feed(name, item, book)
        return out

    def poll(self, client: Client, reader, book: Book, feed: Feed, asked: float) -> None:
        asked_ms, since = now_ms(), feed.read_until
        trades, joined = catch_up(reader, client, feed.item, feed.seen, asked_ms - book.back_ms if book.filling(asked_ms) else None)
        book.take(feed, trades, joined, asked_ms)
        feed.remember(trades)
        if reader.liquidations_traded and feed.venue in MORE:
            self.add_liquidations(book, feed.venue, [Liquidation(t.at_ms, t.forced, t.price, t.usdt) for t in trades if t.forced is not None])
            if since is not None and not joined:
                self.miss_liquidations(book, feed.venue, since, asked_ms)
        self.status[feed.venue]["trades_ms"] = asked_ms
        # Repasse avant que l'exchange n'ait pu publier plus de transactions qu'il n'en rend.
        span = (asked_ms - since) / 1000 if since else SLOWEST_S
        fill = reader.limit * span / max(1, len(trades))
        feed.due = asked + (FASTEST_S if not joined else min(SLOWEST_S, max(FASTEST_S, 0.3 * fill)))

    def doubt(self, name: str, asset: str, at_ms: int, value):
        """Écarte une quantité douteuse et garde la trace du refus."""
        value, refused = self._doubts.setdefault((name, asset), Doubt()).check(at_ms, value)
        if refused and (book := self.books.get(asset)):
            with book.lock:
                rows = book.derivatives.setdefault("refused", [])
                rows.append([at_ms, name, "positions", *refused])
                book.derivatives["refused"] = [row for row in rows if row[0] >= at_ms - KEEP_DAYS * 24 * HOUR_MS]
        return value

    def follow_derivatives(self, name: str) -> None:
        client, reader = self.client(name), READERS[name]
        while not self.stop.is_set():
            began, items = time.monotonic(), self.items(name, all_names=True)
            if items:
                try:
                    at = now_ms()
                    latest, found = self.latest, reader.snapshots(client, items)
                    if name in MORE:
                        self.confirm(name, {asset: value.price for asset, value in found.items()})
                        kept = self.items(name)
                        found = {asset: value for asset, value in found.items() if asset in kept}
                    for asset, value in found.items():
                        if asset in latest:
                            latest[asset][name] = [at, *(self.doubt(name, asset, at, value) if reader.doubtful else value)]
                    self.status[name]["derivatives_ms"] = at
                except FAILURES as exc:
                    self._failed(name, exc)
                for asset, item in items.items() if reader.liquidations_published and not reader.liquidations_traded else ():
                    if self.stop.is_set() or (book := self.books.get(asset)) is None:
                        continue
                    try:
                        self.add_liquidations(book, name, reader.liquidations(client, item))
                    except FAILURES as exc:
                        self._failed(name, exc)
            waiting = name in MORE and any(asset not in self.agreed[name] for asset in items)
            every = CONFIRM_EVERY_S if waiting else DERIVATIVES_EVERY_S
            self.stop.wait(max(1.0, every - (time.monotonic() - began)) if items else 2.0)

    # ── Connexions continues ─────────────────────────────────────────────────
    def follow_stream(self, name: str) -> None:
        """Garde une connexion ouverte ; chaque coupure laisse un trou visible, jamais un zéro."""
        source, pause = STREAMS[name], 2.0
        while not self.stop.is_set():
            if not self.items(source.venue):
                self.stop.wait(2.0)  # contrats pas encore connus
                continue
            wire, began = None, time.monotonic()
            try:
                wire = self.wire(source.url)
                self.read_stream(source, wire)
            except FAILURES as exc:
                self._failed(source.venue, exc)
            finally:
                if wire:
                    wire.close()
            pause = 2.0 if time.monotonic() - began > 60 else min(60.0, pause * 2)
            self.stop.wait(pause)

    def read_stream(self, source, wire) -> None:
        """Les cryptos qui entrent sont ajoutées à la même connexion : les autres n'y perdent rien."""
        feeds: dict[str, tuple[Feed, int, list]] = {}  # contrat : lecteur, début d'écoute, lignes en attente
        heard = pinged = time.monotonic()
        flushed = 0.0
        while not self.stop.is_set():
            clock = time.monotonic()
            if clock - flushed >= STREAM_EVERY_S:
                flushed, asked_ms = clock, now_ms()
                for contract, (feed, opened, rows) in list(feeds.items()):
                    if self.books.get(feed.item.asset) is feed.book:
                        feeds[contract] = (feed, opened, [])
                        self.take_stream(source, feed, rows, opened, asked_ms)
                    else:
                        del feeds[contract]
                fresh = {item.contract: item for item in self.items(source.venue).values() if item.contract not in feeds}
                if fresh:
                    if not feeds or not source.whole:
                        for request in source.subscribe(list(fresh)):
                            wire.send(request)
                    for contract, item in fresh.items():
                        if (book := self.books.get(item.asset)) is not None:
                            feeds[contract] = (Feed(source.venue, item, book), now_ms(), [])
                            self.opened(source, book, now_ms())
            if clock - pinged >= source.ping_s:
                wire.send(source.ping)
                pinged = clock
            if clock - heard > 3 * source.ping_s:
                raise OSError("connexion muette")
            if (message := wire.receive()) is not None:
                heard = clock
                for contract, row in source.read(message):
                    if contract in feeds:
                        feeds[contract][2].append(row)

    def take_stream(self, source, feed: Feed, rows: list, opened: int, asked_ms: int) -> None:
        if isinstance(source, BitgetForced):
            if rows:
                self.add_liquidations(feed.book, source.venue, [source.forced(row, feed.item) for row in rows])
            feed.book.derivatives.setdefault("heard", {})[source.venue] = asked_ms
            return
        trades = {}
        for row in rows:
            trade = READERS[source.venue].trade(row, feed.item)
            if trade.at_ms >= opened and trade.key not in feed.seen:
                trades[trade.key] = trade
        found = sorted(trades.values(), key=lambda trade: trade.at_ms)
        feed.book.take(feed, found, feed.read_until is not None, asked_ms)
        feed.remember(found)
        self.status[source.venue]["trades_ms"] = asked_ms

    def opened(self, source, book: Book, at_ms: int) -> None:
        """Début d'écoute des sorties de force, et trou depuis la fin de l'écoute précédente."""
        if isinstance(source, BitgetForced):
            before = book.derivatives.get("heard", {}).get(source.venue)
            if before is not None:
                self.miss_liquidations(book, source.venue, before, at_ms)
            self.add_liquidations(book, source.venue, [])

    def miss_liquidations(self, book: Book, name: str, start: int, end: int) -> None:
        with book.lock:
            oldest = now_ms() - KEEP_DAYS * 24 * HOUR_MS
            rows = [row for row in book.derivatives.setdefault("liquidations_holes", []) if row[2] >= oldest]
            book.derivatives["liquidations_holes"] = [*rows, [name, start, end]]

    def follow_past(self) -> None:
        """Passé public de chaque crypto suivie, relu une fois par heure ; une nouvelle crypto passe au tour suivant."""
        clients = {name: self.client(name) for name in past.VENUES}
        due: dict[str, float] = {}
        while not self.stop.is_set():
            listed = {name: self.items(name) for name in past.VENUES}
            ready = all(self._listings.get(name) for name in past.VENUES) or time.monotonic() - self.began > PAST_AGAIN_S
            for asset in list(self.books) if ready else ():
                if self.stop.is_set():
                    return
                items = {name: found[asset] for name, found in listed.items() if asset in found}
                if items and time.monotonic() >= due.get(asset, 0.0):
                    due[asset] = time.monotonic() + (PAST_EVERY_S if self.take_past(asset, clients, items) else PAST_AGAIN_S)
            self.stop.wait(5.0)

    def take_past(self, asset: str, clients: dict, items: dict[str, Listing]) -> bool:
        symbol, errors = f"{asset}_USDT", []
        path = self.state / "passe" / f"{symbol}.json"
        venue = next(name for name in past.VENUES if name in items)
        try:
            held = past.validate(json.loads(path.read_bytes()), symbol)
            if held["price_venue"] != venue:
                held = {}  # deux exchanges ne se mélangent pas dans une même suite de bougies
        except (OSError, ValueError, KeyError, TypeError):
            held = {}

        def failed(name: str, exc: Exception) -> None:
            errors.append(name)
            self._failed(name, exc)

        doc = {"schema": past.SCHEMA, "symbol": symbol, "price_venue": venue, "written_ms": now_ms()}
        for name in past.SERIES:
            doc[name] = past.extend(held.get(name, []), name, clients, items, now_ms() // 1000, FAILURES, failed)
        self.write(path, doc)
        return not errors

    def follow_orders(self, name: str) -> None:
        client, reader = self.client(name), READERS[name]
        while not self.stop.is_set():
            began = time.monotonic()
            items = self.items(name)
            for asset, item in items.items():
                if self.stop.is_set():
                    return
                try:
                    self.take_orders(client, reader, name, asset, item)
                except FAILURES as exc:
                    self._failed(name, exc)
            self.stop.wait(max(1.0, ORDERS_EVERY_S - (time.monotonic() - began)) if items else 2.0)

    def take_orders(self, client: Client, reader, name: str, asset: str, item: Listing) -> None:
        book, held = self.books.get(asset), self.orders.get(asset)
        if book is None or held is None:
            return  # sortie de la liste entre-temps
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
        if not found and name in book.derivatives["liquidations_since"]:
            return
        with book.lock:
            held, since = book.derivatives, now_ms() - KEEP_DAYS * 24 * HOUR_MS
            rows = {(x.at_ms, name, int(x.long), x.price, round(x.usdt, 2)) for x in found if x.at_ms >= since}
            held["liquidations"].add(rows, since)
            first = min((x.at_ms for x in found), default=now_ms())
            held["liquidations_since"].setdefault(name, first)

    # ── Binance et Bybit, par Coinalyze ──────────────────────────────────────
    def held_back(self) -> int:
        """Heure avant laquelle Coinalyze a refusé tout appel, telle qu'enregistrée avant ce démarrage.

        Deux copies : le fichier écrit dès le refus, qui fait foi, et l'état publié, qui le remplace s'il n'a pas pu être
        écrit. La plus tardive l'emporte. Une copie illisible n'est pas une absence : le délai est inconnu, et une heure est
        attendue. Aucune copie : aucun délai."""
        found, unknown = [], False
        for path, read in ((self.hold_path, shared.held_until), (self.live / "etat.json", shared.published_until)):
            try:
                found.append(read(json.loads(path.read_bytes())))
            except FileNotFoundError:
                continue
            except (OSError, ValueError, RecursionError):  # ``SourceInvalid`` est une ``ValueError``
                # L'état publié ne compte comme inconnu que si le fichier qui fait foi n'a rien dit.
                unknown = unknown or path == self.hold_path or not found
        return max([0, *found, *([now_ms() + shared.HOLD_UNKNOWN_MS] if unknown else [])])

    def hold_back(self, until_ms: int) -> None:
        """Aucun appel à Coinalyze avant cette heure : retenu, puis enregistré aussitôt. Jamais raccourci."""
        self._shared_from_ms = max(self._shared_from_ms, until_ms)
        for row in self.shared.values():
            row["resume_ms"] = self._shared_from_ms
        self.save_hold()

    def save_hold(self) -> None:
        """Un échec n'arrête rien : le délai tient en mémoire, passe dans l'état publié, et l'écriture est retentée."""
        try:
            self.write(self.hold_path, {"schema": shared.HOLD_SCHEMA, "until_ms": self._shared_from_ms}, durable=True)
            self._hold_saved = True
        except OSError as exc:
            self._hold_saved = False
            print(f"délai de Coinalyze non enregistré : {type(exc).__name__}", file=sys.stderr, flush=True)
        for row in self.shared.values():
            row["resume_saved"] = self._hold_saved

    def wait_shared(self, cost: int) -> bool:
        """Attend la fin du délai demandé, puis le rythme de la clé ; vrai si le service s'arrête."""
        while (left := (self._shared_from_ms - now_ms()) / 1000) > 0:
            if self.stop.wait(min(left, 3_600.0 if self._hold_saved else shared.SAVE_AGAIN_S)):
                return True
            if not self._hold_saved:
                self.save_hold()
        return self.stop.wait(shared.CALL_S * cost)

    def follow_shared(self) -> None:
        """Un tour de toutes les cryptos lues, au rythme permis par la clé ; un échec laisse la valeur vieillir."""
        ask = self._get or Wire({"api_key": self.key}).get
        known, listed_at = {}, -CONTRACTS_EVERY_S

        def call(path: str, cost: int = 1, **params):
            while True:  # attendu avant l'appel : la limite tient aussi après un redémarrage
                if self.wait_shared(cost):
                    raise OSError("arrêt")
                try:
                    return ask(shared.address(path, **params))
                except Refused as exc:
                    if exc.code != 429:
                        raise
                    # Limite atteinte : la même demande est refaite après tout le délai demandé, et le tour continue.
                    self.hold_back(now_ms() + math.ceil(exc.retry_s * 1000))
                    note(exc)

        def note(exc: Exception) -> None:
            for row in self.shared.values():
                row["error"] = [now_ms(), f"{type(exc).__name__}: {exc}"[:160]]

        def failed(exc: Exception) -> bool:
            """Note l'échec et attend une minute ; vrai si le service s'arrête."""
            if not self.stop.is_set():
                note(exc)
                self.stop.wait(60.0)
            return self.stop.is_set()

        while not self.stop.wait(1.0):
            try:
                if time.monotonic() - listed_at >= CONTRACTS_EVERY_S:
                    known, listed_at = shared.listed(call("exchanges"), call("future-markets")), time.monotonic()
                    self._units = {pair: many for pair, many in self._units.items() if many}  # les refusés sont comparés à nouveau
                self._filled = {pair for pair in self._filled if pair[1] in self.books}
                self.confirm_shared(call, known)
            except FAILURES as exc:
                if failed(exc):
                    return
                continue
            items = self.shared_items(known)
            for start in range(0, len(items), shared.BATCH):
                try:
                    self.take_shared(call, items[start : start + shared.BATCH])
                except FAILURES as exc:  # un lot en échec n'empêche pas de lire les suivants
                    if failed(exc):
                        return

    def shared_items(self, known: dict) -> list[shared.Contract]:
        out = [
            shared.Contract(venue, asset, known[venue, asset][0], self._units[venue, asset])
            for asset in self.books for venue in shared.VENUES if (venue, asset) in known and self._units.get((venue, asset))
        ]  # fmt: skip
        for venue, row in self.shared.items():
            row["contracts"] = {f"{item.asset}_USDT": item.symbol for item in out if item.venue == venue}
        return out

    def confirm_shared(self, call, known: dict) -> None:
        """Compare une fois le prix de chaque contrat à celui des autres exchanges."""
        prices = {}
        for asset in self.books:
            held = [row[1] for name, row in dict(self.latest.get(asset, {})).items() if name in RADAR and row[1]]
            if held and any((venue, asset) in known and (venue, asset) not in self._units for venue in shared.VENUES):
                prices[asset] = held
        new = [(venue, asset) for asset in prices for venue in shared.VENUES if (venue, asset) in known and (venue, asset) not in self._units]
        for start in range(0, len(new), shared.BATCH):
            part = new[start : start + shared.BATCH]
            names = ",".join(known[pair][0] for pair in part)
            quantity = shared.values(call("open-interest", len(part), symbols=names))
            usd = shared.values(call("open-interest", len(part), symbols=names, convert_to_usd="true"))
            for venue, asset in part:
                symbol, per = known[venue, asset]
                self._units[venue, asset] = shared.unit(quantity.get(symbol), usd.get(symbol), per, prices[asset])

    def take_shared(self, call, items: list[shared.Contract]) -> None:
        asked = now_ms()
        due = [item for item in items if time.monotonic() - self._rates_at.get(item[:2], -shared.FUNDING_EVERY_S) >= shared.FUNDING_EVERY_S]
        if due:
            found = shared.by_symbol(call("funding-rate-history", len(due), symbols=",".join(item.symbol for item in due), interval="15min",
                                          **{"from": (asked - shared.FUNDING_MS) // 1000, "to": asked // 1000}))  # fmt: skip
            for item in due:
                self._rates[item[:2]] = shared.funding(found.get(item.symbol, []))
                self._rates_at[item[:2]] = time.monotonic()
        # Le passé d'abord : une demande porte sur la même durée pour tous ses contrats.
        for part, whole in (([i for i in items if i[:2] not in self._filled], True), ([i for i in items if i[:2] in self._filled], False)):
            if not part:
                continue
            names, asked = ",".join(item.symbol for item in part), now_ms()
            until = (asked - shared.SETTLED_MS) // MINUTE_MS * MINUTE_MS
            oi_from, forced_from = asked - (shared.FIRST_OI_MS if whole else shared.AGAIN_MS), until - (shared.FIRST_FORCED_MS if whole else shared.AGAIN_MS)
            held = shared.by_symbol(call("open-interest-history", len(part), symbols=names, interval="5min",
                                         **{"from": oi_from // 1000, "to": asked // 1000}))  # fmt: skip
            lost = shared.by_symbol(call("liquidation-history", len(part), symbols=names, interval="1min", convert_to_usd="true",
                                         **{"from": forced_from // 1000, "to": until // 1000}))  # fmt: skip
            for item in part:
                self.keep_shared(item, held.get(item.symbol, []), lost.get(item.symbol), asked, forced_from, until)
                self._filled.add(item[:2])
        for book in [self.books[asset] for asset in dict.fromkeys(item.asset for item in items) if asset in self.books]:
            self.write_derivatives(book)  # sans attendre le relevé suivant, cinq minutes plus tard

    def keep_shared(self, item: shared.Contract, held: list, lost: list | None, asked: int, forced_from: int, until: int) -> None:
        book, latest = self.books.get(item.asset), self.latest.get(item.asset)
        if book is None or latest is None:
            return
        rate, hours = self._rates.get(item[:2], (None, None))
        last, price = shared.last_close(held), shared.price_of({name: row[1:] for name, row in dict(latest).items()})
        # Dernière période reçue trop ancienne : Coinalyze ne suit plus ce contrat, sa valeur n'est pas actuelle.
        if last is not None and price is not None and asked - held[-1]["t"] * 1000 <= 2 * SAMPLE_MS:
            latest[item.venue] = [asked, price, last * item.per * price, rate, hours, None]
            self.shared[item.venue]["read_ms"] = asked
        with book.lock:
            book.derivatives["samples"].fill(item.venue, shared.openings(held), item.per, rate, asked - 2 * SAMPLE_MS)
            doc = book.derivatives
            before = doc.setdefault("liquidations_until", {}).get(item.venue)
            if lost is None and before is None:
                return  # aucune liquidation jamais reçue pour ce contrat : on ne sait pas si elles sont publiées
            oldest = max(now_ms() - KEEP_DAYS * 24 * HOUR_MS, forced_from)
            rows = [row for row in shared.forced(lost or [], item.venue, until) if row[0] >= oldest]
            doc["liquidations"].replace(item.venue, forced_from, rows)
            doc["liquidations_since"].setdefault(item.venue, forced_from)
            doc["liquidations_until"][item.venue] = until
        if before is not None and before < forced_from:
            self.miss_liquidations(book, item.venue, before, forced_from)

    # ── Écriture ─────────────────────────────────────────────────────────────
    def sample(self, at_ms: int) -> None:
        """Un relevé par tranche, une minute après son début : seules les valeurs lues dans la tranche y entrent."""
        slot = at_ms // SAMPLE_MS * SAMPLE_MS
        if at_ms - slot < SAMPLE_AFTER_MS:
            return
        for asset, book in self.books.items():
            rows = book.derivatives["samples"]
            if len(rows) and rows.at[-1] >= slot:
                continue
            latest = dict(self.latest[asset])  # une seule lecture : les deux parties d'un relevé ont la même origine
            fresh = {name: row[1:4] for name, row in latest.items() if row[0] >= slot and name in VENUES}
            if fresh:
                oldest = at_ms - KEEP_DAYS * 24 * HOUR_MS
                # ``[heure de lecture, prix de marque, indice, taux réglé, durée de la période]`` : à part, pour ne pas changer ``samples``.
                more = {name: [row[0], *row[6:9], row[4]] for name, row in latest.items() if name in fresh and len(row) >= 9}
                with book.lock:  # « fill » peut récrire un relevé au même moment
                    rows.append([slot, fresh])
                    rows.forget(oldest)
                    marks = book.derivatives.setdefault("marks", [])
                    marks.append([slot, more])
                    marks.forget(oldest)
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
        wide = {name: orders.shortened(row, middle, orders.REACH) for name, row in found.items()}  # sur disque, pour la carte
        minutes.append([minute, rows, middles[len(middles) // 2]])
        held["minutes"] = [row for row in minutes if row[0] > minute - orders.MINUTES * MINUTE_MS]
        self.write(self.live / f"carnets-{symbol}.json", {**head, "minutes": held["minutes"]})
        kept = {name: {**wide[name], "at": row["at"], "bid": row["bid"], "ask": row["ask"], "bands": row["bands"]} for name, row in found.items()}
        self.keep_orders(symbol, {**head, "minute": minute, "venues": kept})

    def keep_orders(self, symbol: str, row: dict) -> None:
        """Une ligne par minute dans le fichier de l'heure. Une minute absente n'a pas été lue ; elle n'est pas vide."""
        path = self.state / "carnets" / symbol / f"{row['minute'] // HOUR_MS * HOUR_MS}.jsonl"
        path.parent.mkdir(exist_ok=True)
        # Le retour à la ligne est devant : une ligne coupée par un arrêt brutal reste seule.
        with path.open("ab") as stream:
            stream.write(b"\n" + json.dumps(row, separators=(",", ":"), allow_nan=False).encode())

    def pack_orders(self) -> None:
        """Compresse les heures closes des carnets."""
        for path in (self.state / "carnets").glob("*/*.jsonl"):
            if not path.stem.isdigit() or int(path.stem) + HOUR_MS + LATE_MS > now_ms():
                continue
            draft = path.with_name(f".{path.name}.gz")
            draft.write_bytes(gzip.compress(path.read_bytes(), 6))
            draft.chmod(0o644)
            draft.replace(path.with_suffix(".jsonl.gz"))
            path.unlink()

    def write_moves(self) -> None:
        """Un fichier par jour, une ligne par mouvement : heure, lecture d'avant, adresse, crypto, genre, quantités, dollars."""
        days: dict[int, list] = {}
        for row in self.traders.take_moves():
            days.setdefault(row[0] // (24 * HOUR_MS) * 24 * HOUR_MS, []).append(row)
        for day, rows in days.items():
            path = self.state / "adresses" / f"mouvements-{day}.jsonl"
            with path.open("a", encoding="utf-8") as stream:
                stream.writelines(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
            path.chmod(0o644)

    def write_charts(self) -> None:
        for doc in self.traders.take_charts():
            self.write(self.state / "bougies" / f"{doc['coin'].replace(':', '_')}.json", doc)

    def write_signals(self, doc: dict, at_ms: int) -> None:
        """Historique des constats, toutes les cinq minutes. Une lecture arrêtée ne laisse pas de ligne : le trou se voit."""
        if at_ms - doc["read_ms"] > SAMPLE_MS:
            return
        path = self.state / "adresses" / f"signaux-{at_ms // (24 * HOUR_MS) * 24 * HOUR_MS}.jsonl"
        with path.open("a", encoding="utf-8") as stream:
            for asset in doc["marks"]:
                row = journal(doc, asset, self.traders.flow_document(asset, at_ms), at_ms)
                stream.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
        path.chmod(0o644)

    def write_derivatives(self, book: Book) -> None:
        with book.lock:
            doc = {"schema": "market-tape-derivatives/1", "symbol": book.symbol, **book.derivatives}
            self.write_text(self.state / "derives" / f"{book.symbol}.json", encode_document(doc))

    def flush(self, everything: bool = False) -> None:
        at_ms = now_ms()
        self.sample(at_ms)
        for asset, book in self.books.items():
            with book.lock:
                if not book.changed and not everything:
                    continue
                book.changed = False
                current = max(book.hours, default=0)
                texts = {start: hour.text() for start, hour in book.hours.items()}
                recent = [list(row) for row in book.recent]
            if everything:
                self.write_derivatives(book)
            for start, text in texts.items():
                old = at_ms >= start + HOUR_MS + LATE_MS + MINUTE_MS
                if old or everything:
                    self.write_text(self.state / "heures" / book.symbol / f"{start}.json", text)
                if not old:
                    self.write_text(self.live / f"{book.symbol}.{start}.json", text)
                else:
                    (self.live / f"{book.symbol}.{start}.json").unlink(missing_ok=True)
                    if start < current and not book.filling(at_ms - MINUTE_MS):
                        with book.lock:
                            book.hours.pop(start, None)
            self.write(self.live / f"{book.symbol}.json", {
                "schema": "market-tape-live/1", "symbol": book.symbol, "written_ms": at_ms, "tick": book.tick,
                "recent": recent, "latest": {name: row[:6] for name, row in dict(self.latest[asset]).items()},
            })  # fmt: skip
        for asset in self.books:
            self.write_orders(asset, at_ms)
        if everything or at_ms - self._traders_ms >= TRADERS_EVERY_MS:
            self._traders_ms = at_ms
            if doc := self.traders.document(at_ms):
                details = self.traders.details(at_ms)
                for folder in (self.live, self.state) if everything else (self.live,):
                    self.write(folder / "traders.json", doc)
                    self.write(folder / "portefeuilles.json", details)
            self.write_moves()
            self.write_charts()
            if everything or at_ms // SAMPLE_MS != self._flows_ms // SAMPLE_MS:
                self._flows_ms = at_ms
                for asset in self.traders.assets:
                    self.write(self.state / "adresses" / f"{asset}_USDT.json", self.traders.flow_document(asset, at_ms))
                if doc:
                    self.write_signals(doc, at_ms)
        self.write(self.live / "etat.json", {
            "schema": "market-tape-state/1", "written_ms": at_ms, "started_ms": self.started_ms,
            "symbols": [book.symbol for book in self.books.values()], "venues": self.status,
            "followed": {f"{asset}_USDT": {name: row[name] for name in ("since_ms", "seen_ms", "rank")} for asset, row in self.followed.items()},
            "radar_error": self.radar_error, "shared": self.shared,
            "traders": {"read_ms": self.traders.read_ms, "accounts": len(self.traders.accounts), "error": self.traders.error},
        })  # fmt: skip

    def write(self, path: Path, doc: dict, durable: bool = False) -> None:
        self.write_text(path, encode(doc), durable)

    def write_text(self, path: Path, raw: bytes, durable: bool = False) -> None:
        path.parent.mkdir(exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=".", dir=path.parent)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(raw)
                if durable:  # tient aussi une coupure de courant
                    stream.flush()
                    os.fsync(stream.fileno())
            os.chmod(name, 0o644)
            os.replace(name, path)
            if durable:
                folder = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(folder)
                finally:
                    os.close(folder)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise

    def prune(self) -> None:
        oldest = now_ms() - KEEP_DAYS * 24 * HOUR_MS
        for path in (self.state / "heures").glob("*/*.json"):
            if path.stem.isdigit() and int(path.stem) < oldest:
                path.unlink(missing_ok=True)
        for path in (self.state / "carnets").glob("*/*.jsonl*"):
            hour = path.name.split(".")[0]
            if hour.isdigit() and int(hour) < now_ms() - BOOK_DAYS * 24 * HOUR_MS:
                path.unlink(missing_ok=True)
        for path in (self.state / "adresses").glob("mouvements-*.jsonl"):
            day = path.stem.removeprefix("mouvements-")
            if day.isdigit() and int(day) < now_ms() - BOOK_DAYS * 24 * HOUR_MS:
                path.unlink(missing_ok=True)
        for path in (self.state / "adresses").glob("signaux-*.jsonl"):
            day = path.stem.removeprefix("signaux-")
            if day.isdigit() and int(day) < now_ms() - SIGNAL_DAYS * 24 * HOUR_MS:
                path.unlink(missing_ok=True)
        for path in (self.state / "bougies").glob("*.json"):
            if path.stat().st_mtime * 1000 < now_ms() - 10 * 24 * HOUR_MS:  # plus personne ne détient cet actif
                path.unlink(missing_ok=True)
        for path in [*(self.state / "derives").glob("*.json"), *(self.state / "passe").glob("*.json")]:
            if path.stem.removesuffix("_USDT") not in self.books and path.stat().st_mtime * 1000 < oldest:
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
            book.derivatives = Derivatives(**{name: held[name] for name in ("samples", "liquidations", "liquidations_since")})
            book.derivatives["liquidations_holes"] = held.get("liquidations_holes", [])
            book.derivatives["heard"] = held.get("heard", {})
            try:
                book.derivatives["marks"] = held.get("marks", [])
            except UNREADABLE:  # ces mesures seules sont abandonnées, le reste du fichier est gardé
                book.derivatives["marks"] = []
            book.derivatives["refused"] = held.get("refused", [])
            book.derivatives["liquidations_until"] = held.get("liquidations_until", {})
        except UNREADABLE:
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
        for path in (self.state / "bougies").glob("*.json"):
            try:
                held = json.loads(path.read_bytes())
                if held["schema"] == CHART_SCHEMA:
                    self.traders.charted[held["coin"]] = int(held["at"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        for asset in self.traders.assets:
            try:
                self.traders.restore_flows(asset, json.loads((self.state / "adresses" / f"{asset}_USDT.json").read_bytes()))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        for folder in (self.live, self.state):
            try:
                self.traders.restore(json.loads((folder / "traders.json").read_bytes()))
                return self.traders.restore_details(json.loads((folder / "portefeuilles.json").read_bytes()))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue

    def follow_traders(self) -> None:
        self.traders.follow(now_ms, FAILURES)

    def run(self) -> None:
        threads = [
            threading.Thread(target=work, args=(name,), name=f"{name}-{work.__name__}", daemon=True)
            for name, reader in READERS.items()
            for work in (self.follow_derivatives, self.follow_orders, self.keep_listed if reader.streamed else self.follow_trades)
        ]
        threads += [threading.Thread(target=self.follow_stream, args=(name,), name=name, daemon=True) for name in STREAMS]
        threads += [threading.Thread(target=work, name=work.__name__, daemon=True) for work in (self.follow_traders, self.follow_past, *((self.follow_shared,) if self.key else ()))]
        for thread in threads:
            thread.start()
        pruned = 0.0
        while not self.stop.wait(WRITE_EVERY_S):
            if not all(thread.is_alive() for thread in threads):
                raise RuntimeError("un lecteur s'est arrêté")  # systemd relance le service
            self.read_radar()
            self.flush()
            if time.monotonic() - pruned > 3_600:
                self.pack_orders()
                self.prune()
                pruned = time.monotonic()
        for thread in threads:
            thread.join(TIMEOUT_S + 2)
        self.flush(everything=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--live", type=Path, required=True)
    parser.add_argument("--radar", type=Path, help="classement publié par le Scanner Radar ; absent : cryptos fixes seulement")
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
        tape = Tape(args.state, args.live, radar=args.radar)
        for name in (signal.SIGTERM, signal.SIGINT):
            # Depuis un autre fil : un deuxième signal pendant ``set`` bloquerait l'arrêt sur son propre verrou.
            signal.signal(name, lambda *_: threading.Thread(target=tape.stop.set).start())
        tape.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
