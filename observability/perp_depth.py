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
import random
import signal
import sys
import tempfile
import time
import uuid
from collections import deque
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
# I2 recovery. Delays never fall below the uncapped value: jitter only lengthens them, so the cap is a floor
# in the plateau and the sliding window is the effective bound on attempts (GPT-I2-01).
BACKOFF_BASE = 5.0
BACKOFF_CAP = 300.0
BACKOFF_JITTER = 0.2            # delay = min(cap, base * 2**k) * (1 + U[0, jitter])
STABLE_RESET = 600.0           # k back to 0 after 10 min without a failure
ATTEMPTS_PER_HOUR = 12         # client creations + load_markets per venue, sliding hour, burst included
ATTEMPT_WINDOW = 3600.0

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


class Backoff:
    """Exponential delay with bounded, lengthening jitter. The random source is injected (tests: seeded)."""

    def __init__(self, rng, base=None, cap=None):
        self.rng, self.base, self.cap, self.k = rng, base, cap, 0

    def next(self):
        base = BACKOFF_BASE if self.base is None else self.base
        cap = BACKOFF_CAP if self.cap is None else self.cap
        delay = min(cap, base * 2 ** min(self.k, 30)) * (1 + self.rng.random() * BACKOFF_JITTER)
        self.k += 1
        return delay

    def reset(self):
        self.k = 0


class AttemptWindow:
    """Effective bound: at most ATTEMPTS_PER_HOUR attempts in any sliding ATTEMPT_WINDOW (GPT-I2-01)."""

    def __init__(self, mono):
        self.mono, self.times, self.waits = mono, deque(), 0

    def delay(self):
        now = self.mono()
        while self.times and now - self.times[0] >= ATTEMPT_WINDOW:
            self.times.popleft()
        return 0.0 if len(self.times) < ATTEMPTS_PER_HOUR else self.times[0] + ATTEMPT_WINDOW - now

    async def admit(self):
        while (wait := self.delay()) > 0:
            self.waits += 1
            await asyncio.sleep(wait)
        self.times.append(self.mono())


async def _connect(factory, assets, board, venue, vr):
    """Bounded startup burst (t, t+1 s, t+4 s), then retries with backoff. Never gives up (I2): a venue
    that comes back is resumed without waiting for the 6 h rotation. Rows keep attempt 1..3 / exhausted
    (burst semantics, unchanged for the reader); the ongoing recovery is in recovery.json."""
    burst = len(CONNECT_DELAYS) + 1
    n = 0
    while True:
        vr.state = "WAITING_ATTEMPT_WINDOW"
        await vr.window.admit()
        n += 1
        client = None
        try:
            board.stats[venue]["connects"] += 1
            vr.connect_attempts += 1
            vr.state = "CONNECTING"
            client = factory()
            await _bounded(client.load_markets(), CONNECT_TIMEOUT)
            return client
        except (Exception, asyncio.CancelledError) as exc:
            if not isinstance(exc, asyncio.CancelledError):
                vr.connect_failures += 1
                for asset in assets:
                    board.fail(asset, venue, exc, "connect", attempt=min(n, burst),
                               exhausted=n >= burst)
            if client is not None:
                await _shutdown(client)
            if isinstance(exc, asyncio.CancelledError):
                raise
            delay = CONNECT_DELAYS[n - 1] if n < burst else vr.backoff.next()
            vr.state = "BACKOFF"
            vr.next_attempt_mono = vr.mono() + delay
            await asyncio.sleep(delay)


CATALOG_PERIOD = 1800.0        # one shared load_markets(reload=True) per venue while a pair is absent
SUPERVISE_PERIOD = 1.0
FAILING_CYCLES = 2             # every live pair failed twice in a row, no valid book: recreate the client
STALL_CYCLES = 3               # venues without un_watch: one pair timed out 3 times in a row
RECREATE_WINDOW = 600.0        # ... at most one such recreation per sliding 10 min
NO_UNWATCH = frozenset({"kucoinfutures", "bitfinex"})     # ccxt.pro 4.5.97 has no un_watch_order_book
RECOVERY_SCHEMA = "meo-recovery/1"


class PairRecovery:
    def __init__(self, rng, start_ms):
        self.backoff = Backoff(rng, base=RETRY_DELAY)
        self.attempts = self.recoveries = self.fails = self.timeouts = 0
        self.errors = {}
        self.absent = False
        self.down_since_ms, self.wait_fresh_since_ms = start_ms, start_ms
        self.failed_once = False
        self.first_valid_ms = self.first_fresh_ms = None
        self.unavailable_ms = 0
        self.live_since_mono = None

    def failed(self, why, now_ms):
        self.fails += 1
        self.attempts += 1
        self.timeouts = self.timeouts + 1 if why == "TimeoutError" else 0
        self.errors[why] = self.errors.get(why, 0) + 1
        self.failed_once = True
        self.live_since_mono = None
        if self.down_since_ms is None:
            self.down_since_ms = now_ms
        if self.wait_fresh_since_ms is None:
            self.wait_fresh_since_ms = now_ms

    def valid(self, now_ms, fresh, mono):
        if self.down_since_ms is not None:
            if self.failed_once:
                self.recoveries += 1
            self.first_valid_ms = now_ms - self.down_since_ms   # first valid book != first fresh observation
            self.unavailable_ms += self.first_valid_ms
            self.down_since_ms = None
        if fresh and self.wait_fresh_since_ms is not None:
            self.first_fresh_ms = now_ms - self.wait_fresh_since_ms
            self.wait_fresh_since_ms = None
        self.fails = self.timeouts = 0
        if self.live_since_mono is None:
            self.live_since_mono = mono
        elif mono - self.live_since_mono >= STABLE_RESET:
            self.backoff.reset()

    def document(self):
        return {"attempts": self.attempts, "recoveries": self.recoveries, "errors": dict(self.errors),
                "consecutive_failures": self.fails, "absent": self.absent, "retry_k": self.backoff.k,
                "time_to_first_valid_ms": self.first_valid_ms, "time_to_first_fresh_ms": self.first_fresh_ms,
                "unavailable_ms": self.unavailable_ms, "down": self.down_since_ms is not None}


class VenueRecovery:
    def __init__(self, venue, assets, clock, mono, rng):
        self.venue, self.clock, self.mono = venue, clock, mono
        self.backoff = Backoff(rng)
        self.window = AttemptWindow(mono)
        self.recreations = deque()
        self.epoch = 0
        self.state = "STARTING"
        self.next_attempt_mono = None
        self.epoch_started_mono = None
        self.connect_attempts = self.connect_failures = self.client_recreations = 0
        self.catalog_reloads = self.catalog_errors = self.late_rejected = self.recreations_deferred = 0
        self.last_recreation_reason = None
        self.tasks = 0
        self.connections = None
        start = clock()
        self.pairs = {a: PairRecovery(rng, start) for a in assets}

    def recreate_reason(self):
        live = [p for p in self.pairs.values() if not p.absent]
        if live and all(p.fails >= FAILING_CYCLES for p in live):
            return "ALL_PAIRS_FAILING"
        if self.venue in NO_UNWATCH and any(p.timeouts >= STALL_CYCLES for p in live):
            now = self.mono()
            while self.recreations and now - self.recreations[0] >= RECREATE_WINDOW:
                self.recreations.popleft()
            if self.recreations:
                self.recreations_deferred += 1
                return None
            self.recreations.append(now)
            return "PAIR_STALLED"
        return None

    def document(self):
        now = self.mono()
        wait = None if self.next_attempt_mono is None or self.state != "BACKOFF" else \
            max(0, round((self.next_attempt_mono - now) * 1000))
        return {"state": self.state, "epoch": self.epoch, "connect_attempts": self.connect_attempts,
                "connect_failures": self.connect_failures, "attempts_last_hour": len(self.window.times),
                "attempts_bound_per_hour": ATTEMPTS_PER_HOUR, "window_waits": self.window.waits,
                "backoff_k": self.backoff.k, "next_attempt_in_ms": wait,
                "client_recreations": self.client_recreations, "last_recreation_reason": self.last_recreation_reason,
                "recreations_deferred": self.recreations_deferred, "catalog_reloads": self.catalog_reloads,
                "catalog_errors": self.catalog_errors, "late_rejected": self.late_rejected,
                "tasks": self.tasks, "connections": self.connections,
                "pairs": {a: p.document() for a, p in self.pairs.items()}}


class Recovery:
    """Counters of meo-recovery/1, published in a separate recovery.json. Single asyncio thread."""

    def __init__(self, assets, venues, clock=now_ms, mono=time.monotonic, rng=None):
        rng = rng or random.Random()
        self.clock = clock
        self.venues = {v: VenueRecovery(v, assets, clock, mono, rng) for v in venues}

    def document(self, published):
        return {"schema": RECOVERY_SCHEMA, "published_ms": published,
                "venues": {v: r.document() for v, r in self.venues.items()}}


def _listed(ex, sym):
    """The market if the catalogue lists it as an active linear swap, else None. Never raises: a symbol missing
    from the catalogue (GPT-I2-03) is an absence, not a supervisor failure."""
    try:
        m = ex.market(sym)
        return m if m["active"] and m["linear"] and m["swap"] else None
    except Exception:
        return None


async def _unwatch(ex, sym):
    """Targeted resubscription: drop this pair's stream only. Errors are ignored (bounded)."""
    try:
        await _bounded(ex.un_watch_order_book(sym), CLOSE_TIMEOUT)
    except asyncio.CancelledError:
        raise
    except Exception:
        pass


async def _venue(feeds, venue, assets, board, clock, recovery=None, levels=None):
    """Supervisor of one venue. Owns the client and its epoch; never gives up until stopped."""
    factory = getattr(feeds, venue)
    if venue == "bitfinex":
        factory = _bitfinex_adapter(factory)
    vr = (recovery or Recovery(assets, (venue,), clock)).venues[venue]
    stats = board.stats[venue]
    # One identity per pair for the whole process: a new observer or client never reissues a book_ref.
    identities = {a: BookIdentity(venue, a + "/USDT:USDT") for a in assets}

    def observer(ex, epoch, asset):
        sym = asset + "/USDT:USDT"
        identity, pair = identities[asset], vr.pairs[asset]

        async def observe():
            previous = None
            while True:
                try:
                    m = _listed(ex, sym)
                    if m is None:
                        pair.absent = True
                        board.absent(asset, venue)
                        if levels is not None:
                            levels.fail(asset, venue, "absent")
                        return
                    pair.absent = False
                    book = await _bounded(ex.watch_order_book(sym), WATCH_TIMEOUT)
                    if vr.epoch != epoch:                 # late delivery of a replaced client
                        vr.late_rejected += 1
                        return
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
                    if levels is not None:      # same synchronous block: same validated version (I3)
                        levels.offer(asset, venue, book, m["contractSize"], identity.current, values, sym)
                    pair.valid(values["received_ms"], board.rows[asset][venue]["fresh_at_receipt"], vr.mono())
                except Exception as err:
                    if vr.epoch != epoch:
                        return
                    if not isinstance(err, InvalidBook):
                        stats["errors"] += 1
                    previous = None
                    identity.invalidate()
                    board.fail(asset, venue, err, "watch")
                    if levels is not None:
                        levels.fail(asset, venue, reason(err))
                    pair.failed(reason(err), clock())
                    delay = pair.backoff.next()
                    if reason(err) == "TimeoutError" and venue not in NO_UNWATCH:
                        await _unwatch(ex, sym)
                    await asyncio.sleep(delay)
        return asyncio.create_task(observe())

    while True:
        ex = await _connect(factory, assets, board, venue, vr)
        epoch = vr.epoch
        vr.state, vr.epoch_started_mono = "READY", vr.mono()
        vr.next_attempt_mono = None
        observers = {a: observer(ex, epoch, a) for a in assets}
        last_catalog = vr.mono()
        why = None
        try:
            while why is None:
                await asyncio.sleep(SUPERVISE_PERIOD)
                vr.tasks = sum(not t.done() for t in observers.values())
                clients = getattr(ex, "clients", None)
                vr.connections = len(clients) if isinstance(clients, dict) else None
                why = vr.recreate_reason()
                if why is None and vr.mono() - vr.epoch_started_mono >= STABLE_RESET:
                    vr.backoff.reset()
                absent = [a for a in assets if vr.pairs[a].absent and observers[a].done()]
                if why is None and absent and vr.mono() - last_catalog >= CATALOG_PERIOD:
                    last_catalog = vr.mono()
                    vr.catalog_reloads += 1
                    try:
                        await _bounded(ex.load_markets(True), CONNECT_TIMEOUT)
                    except Exception:
                        vr.catalog_errors += 1
                        continue
                    for a in absent:
                        if _listed(ex, a + "/USDT:USDT") is not None and observers[a].done():
                            vr.pairs[a].absent = False
                            observers[a] = observer(ex, epoch, a)
        finally:
            # GPT-I2-02: invalidate the epoch BEFORE waiting for cancellation or close, so that nothing the
            # old client delivers meanwhile is published.
            vr.epoch += 1
            for identity in identities.values():
                identity.invalidate()
            if levels is not None:              # no depth of the old epoch stays eligible
                for a in assets:
                    levels.fail(a, venue, "EPOCH_INVALIDATED")
            vr.state = "RECREATING" if why else "STOPPING"
            try:
                await _stop(list(observers.values()))
            finally:
                await _shutdown(ex)
            vr.tasks = 0
        vr.client_recreations += 1
        vr.last_recreation_reason = why
        for a in assets:
            vr.pairs[a].fails = vr.pairs[a].timeouts = 0
        delay = vr.backoff.next()
        vr.state, vr.next_attempt_mono = "BACKOFF", vr.mono() + delay
        await asyncio.sleep(delay)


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
    for pattern in ("." + path.name + ".*.tmp", ".recovery.json.*.tmp", ".levels.json.*.tmp"):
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


def _write_recovery(path, document):
    """recovery.json beside the books: atomic replace, no lock (diagnostics, not the B-03 contract)."""
    target = path.with_name("recovery.json")
    f = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".recovery.json.", suffix=".tmp", delete=False,
                                    mode="w")
    try:
        with f:
            json.dump(document, f, allow_nan=False, separators=(",", ":"))
        os.replace(f.name, target)
    except BaseException:
        Path(f.name).unlink(missing_ok=True)
        raise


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
                  foreign_wait=FOREIGN_WRITER_WAIT, period=PUBLISH_PERIOD, rng=None, mono=time.monotonic,
                  with_levels=True):
    import fcntl
    writer = acquire_writer(path)
    try:
        await refuse_foreign_writer(path, foreign_wait)
        if feeds is None:
            import ccxt.pro as feeds
        board = Board(assets, venues, clock)
        recovery = Recovery(assets, venues, clock, mono, rng)
        levels = None
        if with_levels:
            from observability.meo_levels import Levels
            from observability.meo_observatory.policy import active_venues
            levels = Levels(assets, venues, [v for v in active_venues() if v in venues], clock)
        tasks = [asyncio.create_task(_venue(feeds, v, assets, board, clock, recovery, levels)) for v in venues]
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
                _write_recovery(path, recovery.document(clock()))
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
