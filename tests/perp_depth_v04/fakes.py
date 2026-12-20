"""Offline stand-in for ``ccxt.pro``: deterministic books, scripted failures, no socket.

Each venue name of observability.perp_depth.VENUES is a class built from a Script. Counters are kept
on the Script so that tests can check calls, open sessions and closes with their denominators.
"""
import asyncio
import time

import ccxt

PRICES = {"BTC": 100_000.0, "ETH": 4_000.0, "SOL": 200.0, "DOGE": 0.2, "SUI": 4.0}


def book(asset, *, levels=20, step_bp=1.0, qty=1.0, lag_ms=0, timestamp=True, nonce=None, shift=0.0):
    """A valid book whose sides cover ±(levels*step_bp) bp around the mid."""
    mid = PRICES[asset] * (1 + shift)
    tick = mid * step_bp / 10_000
    bids = [[mid - tick * (i + .5), qty] for i in range(levels)]
    asks = [[mid + tick * (i + .5), qty] for i in range(levels)]
    stamp = time.time_ns() // 1_000_000 - lag_ms if timestamp else None
    return {"bids": bids, "asks": asks, "timestamp": stamp, "nonce": nonce}


class Script:
    """Behaviour of one venue. All delays in seconds."""

    def __init__(self, *, load_failures=0, load_exc=ccxt.ExchangeNotAvailable, load_hang=False,
                 period=0.05, lag_ms=0, timestamp=True, absent=(), contract=1.0, break_after=None,
                 break_exc=ccxt.NetworkError, break_count=1, watch_hang=False, close_delay=0.0,
                 close_exc=None, book_factory=None, levels=20, pool=0, swallow_cancels=0, hang_symbols=(),
                 hang_after=0, delisted=()):
        self.load_failures, self.load_exc, self.load_hang = load_failures, load_exc, load_hang
        self.period, self.lag_ms, self.timestamp = period, lag_ms, timestamp
        self.absent, self.contract = set(absent), contract
        self.break_after, self.break_exc, self.break_count = break_after, break_exc, break_count
        self.watch_hang, self.close_delay, self.close_exc = watch_hang, close_delay, close_exc
        self.book_factory = book_factory
        self.levels = levels
        # swallow_cancels > 0: like third-party code that consumes a cancellation and returns a book.
        self.swallow_cancels = swallow_cancels
        self.swallowed = 0
        # pool > 0: precomputed books cycled per asset, so that the bench measures the collector and not
        # the fake. Each book is re-stamped with the current time minus lag_ms on delivery.
        self.pool = {a: [book(a, levels=levels, shift=i * 1e-5) for i in range(pool)] for a in PRICES} if pool else None
        self.created = self.loads = self.watches = self.closes_started = self.closes_done = 0
        self.open_sessions = 0
        self.breaks = 0
        self.unwatches = 0
        # hang_symbols: these assets stop delivering after hang_after updates (a stalled stream, no error).
        self.hang_symbols, self.hang_after = set(hang_symbols), hang_after
        self.delivered = {}
        self.delisted = set(delisted)      # missing from the catalogue (load_markets omits them)


def venue_class(name, script):
    class FakeExchange:
        id = name

        def __init__(self):
            script.created += 1
            script.open_sessions += 1
            self.markets = None
            self.books = {}
            self.updates = {}
            self.closed = False

        async def load_markets(self, reload=False):
            script.loads += 1
            if script.load_hang:
                await asyncio.Event().wait()
            if script.loads <= script.load_failures:
                raise script.load_exc(name + " unavailable")
            self.markets = {f"{a}/USDT:USDT": {"active": a not in script.absent, "linear": True, "swap": True,
                                                 "contractSize": script.contract} for a in PRICES
                            if a not in script.delisted}
            return self.markets

        def market(self, symbol):
            return self.markets[symbol]

        async def watch_order_book(self, symbol):
            script.watches += 1
            if script.watch_hang:
                await asyncio.Event().wait()
            asset = symbol.split("/")[0]
            if asset in script.hang_symbols and script.delivered.get(asset, 0) >= script.hang_after:
                await asyncio.Event().wait()
            script.delivered[asset] = script.delivered.get(asset, 0) + 1
            try:
                await asyncio.sleep(script.period)
            except asyncio.CancelledError:
                if script.swallowed >= script.swallow_cancels:
                    raise
                script.swallowed += 1
            asset = symbol.split("/")[0]
            n = self.updates[symbol] = self.updates.get(symbol, 0) + 1
            if script.break_after and n % (script.break_after + 1) == 0 and script.breaks < script.break_count:
                script.breaks += 1
                self.books.pop(symbol, None)       # ccxt drops the book on a broken stream
                raise script.break_exc(name + " stream closed")
            if script.pool:
                fresh = dict(script.pool[asset][n % len(script.pool[asset])], nonce=n,
                             timestamp=time.time_ns() // 1_000_000 - script.lag_ms if script.timestamp else None)
            elif script.book_factory:
                fresh = script.book_factory(asset, n)
            else:
                fresh = book(asset, levels=script.levels, lag_ms=script.lag_ms, timestamp=script.timestamp, nonce=n)
            current = self.books.setdefault(symbol, {})
            current.clear()
            current.update(fresh)                  # same object between updates, like ccxt
            return current

        async def un_watch_order_book(self, symbol):
            script.unwatches += 1
            self.books.pop(symbol, None)

        async def close(self):
            script.closes_started += 1
            if script.close_delay:
                await asyncio.sleep(script.close_delay)
            if script.close_exc:
                raise script.close_exc("close failed")
            if not self.closed:
                self.closed = True
                script.open_sessions -= 1
            script.closes_done += 1

    FakeExchange.__name__ = name
    return FakeExchange


class Feeds:
    """Module-like object passed as ``feeds=`` to perp_depth.collect."""

    def __init__(self, scripts):
        self.scripts = scripts
        for name, script in scripts.items():
            setattr(self, name, venue_class(name, script))
