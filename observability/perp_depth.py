"""Public linear USDT perpetual books. Run with the lab's ccxt.pro environment.

V04-FINAL: candidate R5.1B (tested in R5.1C) integrated with the fixes of the V04-FINAL mandate.

Publication contract (file read by GET /api/operator/v1/meo/perp-depth through depth_health):
- the file is replaced atomically about once a second; the producer keeps an exclusive flock on the
  current inode until its successor is visible, so an unlocked file means "no live producer";
- a second launch on the same target is refused by an exclusive writer lock taken before any network;
- each of the 40 pairs always has a row. Non OK rows carry only a reason from SAFE_REASONS, the phase,
  and timestamps, never prices. A band that the book does not cover is null, never zero.
Nothing here places orders, reads secrets or calls a private endpoint.
"""
import argparse
import asyncio
import json
import math
import os
import signal
import sys
import tempfile
import time
import uuid
from pathlib import Path

ASSETS = ("BTC", "ETH", "SOL", "DOGE", "SUI")
VENUES = ("okx", "bitget", "gate", "kucoinfutures", "htx", "bitfinex", "mexc", "binanceusdm")

# R4 freshness threshold, unchanged. The reader imports it: one value for producer and reader.
MAX_AGE_MS = 2000
CONNECT_DELAYS = (1, 3)        # three bounded load_markets attempts: t, t+1 s, t+4 s, then unavailable
CONNECT_TIMEOUT = 30
WATCH_TIMEOUT = 30
RETRY_DELAY = 5
CLOSE_TIMEOUT = 10
PUBLISH_PERIOD = 1.0
FOREIGN_WRITER_WAIT = 2.5      # > one legacy publication period

# Reasons the file may carry. Anything else is published as "Error" (no free text, no exception message).
SAFE_REASONS = frozenset({
    "pending", "absent", "InvalidBook", "TimeoutError", "NetworkError", "RequestTimeout",
    "ExchangeNotAvailable", "OnMaintenance", "DDoSProtection", "RateLimitExceeded", "ExchangeError",
    "BadSymbol", "BadRequest", "NotSupported", "ChecksumError", "InvalidNonce", "AuthenticationError",
    "PermissionDenied", "ConnectionError", "Error",
})


def now_ms():
    return time.time_ns() // 1_000_000


def reason(exc):
    """Map an exception to a short, safe and deterministic reason."""
    if isinstance(exc, InvalidBook):
        return "InvalidBook"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "TimeoutError"
    name = type(exc).__name__
    if name in SAFE_REASONS:
        return name
    # ccxt hierarchy: keep the closest safe ancestor (e.g. a vendor subclass of NetworkError).
    for parent in type(exc).__mro__[1:]:
        if parent.__name__ in SAFE_REASONS:
            return parent.__name__
    return "Error"


class BookIdentity:
    """One live publisher per venue and instrument, local to the collector loop."""

    def __init__(self, venue, instrument):
        self.venue = venue
        self.instrument = instrument
        self.reconnect()

    def reconnect(self):
        self.session = uuid.uuid4().hex
        self.generation = 0
        self.sequence = 0
        self.invalidate()

    def invalidate(self):
        self.generation += 1
        self.current = None

    def publish(self, version):
        # The exchange nonce may repeat or be absent. Never reuse a local revision.
        self.current = None
        self.sequence += 1
        nonce = version if type(version) in (int, str) else None
        self.current = json.dumps(
            ['book/1', self.venue, self.instrument, self.session,
             self.generation, self.sequence, nonce],
            separators=(',', ':'))
        return self.current

    @staticmethod
    def resolves(row, reference):
        """Check against a freshly read authoritative row. Freshness is a separate guard."""
        return (type(reference) is str and bool(reference) and isinstance(row, dict)
                and row.get("status") == "ok" and row.get("book_ref") == reference)

    def matches(self, reference):
        return type(reference) is str and reference == self.current


class InvalidBook(ValueError):
    """Rejected snapshot. The collector publishes only this status for the affected pair."""


def _positive(value):
    return type(value) in (int, float) and value > 0 and math.isfinite(value)


def _validate_side(levels, *, descending):
    if not isinstance(levels, (list, tuple)) or not levels:
        raise InvalidBook("empty or malformed side")
    previous = None
    finite = math.isfinite
    for level in levels:
        if not isinstance(level, (list, tuple)) or len(level) < 2:
            raise InvalidBook("malformed level")
        price, amount = level[0], level[1]
        # Avoid Python calls on ordinary float pairs. Retain strict checks on all levels.
        if type(price) is float and type(amount) is float:
            if not (price > 0 and amount > 0 and finite(price) and finite(amount)):
                raise InvalidBook("invalid price or amount")
        elif not _positive(price) or not _positive(amount):
            raise InvalidBook("invalid price or amount")
        if previous is not None and (price >= previous if descending else price <= previous):
            raise InvalidBook("duplicate or unordered prices")
        previous = price


def measure(book, size, *, clock=now_ms):
    """±5 bp depth in base units. Whole-book validation; an uncovered band is None, never 0."""
    try:
        if not isinstance(book, dict) or not _positive(size):
            raise InvalidBook("invalid snapshot or contract size")
        bids, asks = book.get("bids"), book.get("asks")
        _validate_side(bids, descending=True)
        _validate_side(asks, descending=False)
        bid, ask = bids[0][0], asks[0][0]
        if bid >= ask:
            raise InvalidBook("locked or crossed book")
        stamp = book.get("timestamp")
        if stamp is not None and not _positive(stamp):
            raise InvalidBook("invalid exchange timestamp")

        mid = (bid + ask) / 2
        low, high = mid * .9995, mid * 1.0005
        spread = (ask - bid) / mid * 10000
        if not all(map(_positive, (mid, low, high, spread))):
            raise InvalidBook("invalid spread or bounds")

        def volume(levels, bound, descending):
            # Both sides were fully validated and have strict price order.
            for level in levels:
                if (level[0] < bound if descending else level[0] > bound):
                    break
                amount = level[1] * size
                if not _positive(amount):
                    raise InvalidBook("invalid scaled amount")
                yield amount

        buy = sum(volume(bids, low, True)) if bids[-1][0] <= low else None
        sell = sum(volume(asks, high, False)) if asks[-1][0] >= high else None
        if any(v is not None and not math.isfinite(v) for v in (buy, sell)):
            raise InvalidBook("non-finite volume")
        return dict(bid=bid, ask=ask, spread_bp=spread, buy=buy, sell=sell,
                    exchange_ms=stamp, received_ms=clock())
    except OverflowError as exc:
        raise InvalidBook("numeric overflow") from exc


def _bitfinex_adapter(base):
    """Public aggregated P0 books only. Keep CCXT's checksum handler intact."""
    class SnapshotAwareBitfinex(base):
        def handle_order_book(self, client, message, subscription):
            market_id = subscription['symbol']
            symbol = self.safe_symbol(market_id)
            key = 'book:' + market_id
            payload = message[1] if len(message) > 1 else None
            try:
                if subscription.get('prec', 'P0') != 'P0' or not isinstance(payload, list) or not payload:
                    raise InvalidBook("unexpected Bitfinex format")
                snapshot = isinstance(payload[0], list)
                levels = payload if snapshot else [payload]
                if not snapshot and symbol not in self.orderbooks:
                    raise InvalidBook("delta before snapshot")
                seen = set()
                for row in levels:
                    if not isinstance(row, list) or len(row) != 3:
                        raise InvalidBook("invalid Bitfinex level")
                    price, count, amount = row
                    if (not _positive(price) or price in seen or type(count) is not int
                            or count < int(snapshot) or type(amount) not in (float, int)
                            or not _positive(abs(amount))):
                        raise InvalidBook("invalid Bitfinex fields")
                    seen.add(price)
                if snapshot:
                    self.orderbooks.pop(symbol, None)
                return super().handle_order_book(client, message, subscription)
            except (ValueError, TypeError, OverflowError, IndexError, KeyError) as exc:
                self.orderbooks.pop(symbol, None)
                client.subscriptions.pop(key, None)
                client.subscriptions.pop(str(message[0]), None)
                client.reject(InvalidBook(type(exc).__name__), key)

    return SnapshotAwareBitfinex


class Board:
    """The 40 rows plus counters. Single asyncio thread: no lock needed."""

    def __init__(self, assets=ASSETS, venues=VENUES, clock=now_ms):
        self.clock = clock
        start = clock()
        self.rows = {a: {v: {"status": "pending", "since_ms": start} for v in venues} for a in assets}
        # Denominators kept apart: arrivals = watch returns, accepted + rejected <= arrivals.
        self.stats = {v: dict.fromkeys(("connects", "arrivals", "accepted", "rejected", "errors"), 0)
                      for v in venues}

    def fail(self, asset, venue, exc, phase, **extra):
        now = self.clock()
        state = reason(exc)
        previous = self.rows[asset][venue]
        since = previous.get("since_ms") if previous.get("status") == state else now
        self.rows[asset][venue] = {"status": state, "phase": phase, "since_ms": since,
                                   "error_ms": now, **extra}

    def absent(self, asset, venue):
        previous = self.rows[asset][venue]
        since = previous.get("since_ms") if previous.get("status") == "absent" else self.clock()
        self.rows[asset][venue] = {"status": "absent", "since_ms": since}

    def ok(self, asset, venue, values, ref):
        previous = self.rows[asset][venue]
        received, stamp = values["received_ms"], values["exchange_ms"]
        fresh = stamp is None or received - stamp <= MAX_AGE_MS
        # Fresh: "OK since" = continuously updated with gaps of at most MAX_AGE_MS and a fresh source.
        # Lagged at receipt (the reader will call it stale): since = start of the lagged run.
        if fresh:
            keep = (previous.get("status") == "ok" and previous.get("fresh_at_receipt") is True
                    and received - previous.get("received_ms", 0) <= MAX_AGE_MS)
        else:
            keep = previous.get("status") == "ok" and previous.get("fresh_at_receipt") is False
        since = previous["since_ms"] if keep else received
        self.rows[asset][venue] = {"status": "ok", **values, "book_ref": ref,
                                   "since_ms": since, "fresh_at_receipt": fresh}

    def document(self, published):
        return {"published_ms": published, "assets": self.rows, "stats": self.stats}


async def _bounded(awaitable, seconds):
    """Timeout that never swallows a cancellation.

    Python 3.11's ``asyncio.wait_for`` returns the inner result when the cancellation arrives in the
    same loop iteration as the completion (CPython gh-86296), which left a stopping collector looping
    forever. ``asyncio.timeout`` runs in the caller's task and keeps the cancellation.
    """
    async with asyncio.timeout(seconds):
        return await awaitable


async def _shutdown(client):
    """Join bounded cleanup even if cancellation arrives during close. Close errors propagate."""
    closing = asyncio.create_task(asyncio.wait_for(client.close(), timeout=CLOSE_TIMEOUT))
    cancelled = False
    while not closing.done():
        try:
            await asyncio.shield(closing)
        except asyncio.CancelledError:
            cancelled = True
    closing.result()
    if cancelled:
        raise asyncio.CancelledError()


async def _connect(factory, assets, board, venue):
    """Three bounded startup attempts, each with a new client, then explicit unavailability."""
    delays = (*CONNECT_DELAYS, None)
    for attempt, delay in enumerate(delays, start=1):
        client = None
        try:
            board.stats[venue]["connects"] += 1
            client = factory()
            await _bounded(client.load_markets(), CONNECT_TIMEOUT)
            return client
        except (Exception, asyncio.CancelledError) as exc:
            if not isinstance(exc, asyncio.CancelledError):
                for asset in assets:
                    board.fail(asset, venue, exc, "connect", attempt=attempt,
                               exhausted=delay is None)
            if client is not None:
                await _shutdown(client)
            if isinstance(exc, asyncio.CancelledError):
                raise
            if delay is None:
                return None
            await asyncio.sleep(delay)


async def _venue(feeds, venue, assets, board, clock, levels=None):
    factory = getattr(feeds, venue)
    if venue == "bitfinex":
        factory = _bitfinex_adapter(factory)
    ex = await _connect(factory, assets, board, venue)
    if ex is None:
        return
    stats = board.stats[venue]

    async def observe(asset):
        sym = asset + "/USDT:USDT"
        identity = BookIdentity(venue, sym)
        previous = None
        while True:
            try:
                m = ex.market(sym)
                if not (m["active"] and m["linear"] and m["swap"]):
                    board.absent(asset, venue)
                    if levels is not None:
                        levels.fail(asset, venue, "absent")
                    return
                book = await _bounded(ex.watch_order_book(sym), WATCH_TIMEOUT)
                stats["arrivals"] += 1
                try:
                    values = measure(book, m["contractSize"], clock=clock)
                except InvalidBook:
                    stats["rejected"] += 1
                    raise
                stats["accepted"] += 1
                if previous is not None and previous is not book:
                    identity.invalidate()
                previous = book
                board.ok(asset, venue, values, identity.publish(book.get("nonce")))
                if levels is not None:          # same synchronous block: same validated version (I3)
                    levels.offer(asset, venue, book, m["contractSize"], identity.current, values, sym)
            except Exception as err:
                if not isinstance(err, InvalidBook):
                    stats["errors"] += 1
                previous = None
                identity.invalidate()
                board.fail(asset, venue, err, "watch")
                if levels is not None:
                    levels.fail(asset, venue, reason(err))
                await asyncio.sleep(RETRY_DELAY)

    observers = [asyncio.create_task(observe(a)) for a in assets]
    try:
        await asyncio.gather(*observers)
    except Exception as err:
        for a in assets:
            board.fail(a, venue, err, "watch")
    finally:
        # gather propagates the first cancelled child at once: join every observer before closing the
        # client, so that none keeps using it (or runs on, orphaned) after the stop.
        try:
            await _stop(observers)
        finally:
            await _shutdown(ex)


async def _stop(tasks, nudge=1.0):
    """Cancel the venue tasks and join them. A task that consumed a cancellation (third-party code)
    is cancelled again, so the stop cannot hang; each venue's close stays bounded by CLOSE_TIMEOUT.
    A cancellation of the caller during the join is kept and re-raised once every task has ended."""
    pending, cancelled = set(tasks), False
    while pending:
        for task in pending:
            task.cancel()
        try:
            _, pending = await asyncio.wait(pending, timeout=nudge)
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError()
    return [asyncio.CancelledError() if task.cancelled() else task.exception() for task in tasks]


def acquire_writer(path):
    """Exclusive writer lock for this target, taken before any network. Returns the held fd."""
    import fcntl
    fd = os.open(path.with_name("." + path.name + ".writer"), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise SystemExit(f"ARRÊT : un autre collecteur écrit déjà {path}") from None
    # Leftover temporaries of a killed predecessor: only ours, only now that we are the sole writer.
    for pattern in ("." + path.name + ".*.tmp", ".levels.json.*.tmp"):
        for stale in path.parent.glob(pattern):
            stale.unlink(missing_ok=True)
    return fd


async def refuse_foreign_writer(path, wait=FOREIGN_WRITER_WAIT):
    """A legacy producer (no writer lock) still replacing the target must be stopped first."""
    def mark():
        try:
            st = path.stat()
        except FileNotFoundError:
            return None
        return st.st_ino, st.st_mtime_ns
    before = mark()
    await asyncio.sleep(wait)
    if mark() != before:
        raise SystemExit(f"ARRÊT : {path} est encore remplacé par un autre processus")


def _write_levels(path, document):
    """levels.json beside the books (meo-levels/1): atomic replace. Rows carry their own book_ref."""
    f = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".levels.json.", suffix=".tmp", delete=False, mode="w")
    try:
        with f:
            json.dump(document, f, allow_nan=False, separators=(",", ":"))
        os.replace(f.name, path.with_name("levels.json"))
    except BaseException:
        Path(f.name).unlink(missing_ok=True)
        raise


async def collect(path, seconds, *, feeds=None, assets=ASSETS, venues=VENUES, clock=now_ms,
                  foreign_wait=FOREIGN_WRITER_WAIT, period=PUBLISH_PERIOD, with_levels=True):
    import fcntl
    writer = acquire_writer(path)
    try:
        await refuse_foreign_writer(path, foreign_wait)
        if feeds is None:
            import ccxt.pro as feeds
        board = Board(assets, venues, clock)
        levels = None
        if with_levels:
            from observability.meo_levels import Levels
            from observability.meo_observatory.policy import active_venues
            levels = Levels(assets, venues, [v for v in active_venues() if v in venues], clock)
        tasks = [asyncio.create_task(_venue(feeds, v, assets, board, clock, levels)) for v in venues]
        held = None
        start = time.monotonic()
        try:
            while not seconds or time.monotonic() - start < seconds:
                await asyncio.sleep(period)
                # Keep the current inode locked until its successor is visible.
                f = tempfile.NamedTemporaryFile(dir=path.parent, prefix="." + path.name + ".",
                                                suffix=".tmp", delete=False, mode="w")
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    json.dump(board.document(clock()), f, allow_nan=False, separators=(",", ":"))
                    f.flush()
                    os.replace(f.name, path)
                except BaseException:
                    f.close()
                    Path(f.name).unlink(missing_ok=True)
                    raise
                if held is not None:
                    held.close()
                held = f
                if levels is not None:
                    _write_levels(path, levels.document(clock()))
        finally:
            if held is not None:
                held.close()
            results = await _stop(tasks)
            failures = [r for r in results
                        if isinstance(r, BaseException) and not isinstance(r, asyncio.CancelledError)]
            for failure in failures:
                print(f"fermeture : {type(failure).__name__}", file=sys.stderr, flush=True)
            if failures:
                raise failures[0]
    finally:
        os.close(writer)


async def _main(path, seconds, **options):
    """SIGTERM/SIGINT cancel the collection; cleanup runs and the exit is bounded by CLOSE_TIMEOUT."""
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    # A blocked mask is inherited across fork/exec: a parent that blocked SIGTERM would otherwise make
    # `systemctl stop` wait for TimeoutStopSec then SIGKILL, skipping every cleanup.
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM, signal.SIGINT})
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, task.cancel)
    try:
        await collect(path, seconds, **options)
    except asyncio.CancelledError:
        print("arrêt demandé : ressources libérées", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=0)
    args = parser.parse_args()
    sys.exit(asyncio.run(_main(args.output, args.seconds)))
