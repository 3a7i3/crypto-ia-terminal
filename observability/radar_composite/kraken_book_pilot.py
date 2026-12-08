"""MEO É4 V2 bounded public capture: Kraken Spot WS v2 ``book`` channel, depth 10, BTC/USDT only.

Public data only: no key, token, account, private channel, order, service or
app wiring. One WebSocket connection, no reconnection, the same fixed REST
allow-list as the trades capture (identity and clocks only; no ``Trades`` page).
Every frame is kept raw with its UTC and monotonic receipt times in nanoseconds
and its SHA-256; the book is rebuilt only by the offline replay
(``kraken_book_replay``), message by message, with the native CRC32 checked.

During the capture a shadow ``bbo_book.KrakenSource`` follows the checksums for
one purpose only: after a mismatch or an invalid message the pilot sends
``unsubscribe`` then ``subscribe`` (a new snapshot), at most ``MAX_RESYNCS``
times. It never repairs, fills or discards a frame: the replay decides.

Reused without modification: ``kraken_trade_pilot`` (ns evidence, REST
preflight, WebSocket loop, watchdog), ``bbo_pilot``, ``bbo_wire`` and
``bbo_book``. The trades capture is unchanged, so its qualified digest stays.

Usage (from a checkout of the exact commit):
    python3 -m observability.radar_composite.kraken_book_pilot dry-run --out DIR
    python3 -m observability.radar_composite.kraken_book_pilot code-sha256
    python3 -m observability.radar_composite.kraken_book_pilot run --out DIR \\
        --code-sha256 HEX --confirm-public-collection MEO-BOOK
``run`` opens public network connections. In MEO-BTC it is started by the slice
(``observability.meo_btc.slice``) beside the trades capture, under the operator
GO of plan É4 V2 (2026-12-07).

Exit codes: 0 completed, 2 stopped by a stop condition, 3 preflight refused,
4 usage / evidence error.
"""
from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import os
import platform
import random
import signal
import sys
from pathlib import Path

from . import bbo_book as bk
from . import bbo_pilot as bp
from . import bbo_wire as wire
from . import kraken_trade_pilot as ktp
from . import pilot as l3
from .instruments import instrument_dict, spot_instrument

PILOT = "CAT-MEO-BTC/KRAKEN-BOOK"
PILOT_VERSION = 1
WS_URL = ktp.WS_URL
WS_SYMBOL = ktp.WS_SYMBOL
DEPTH = 10
SUBSCRIBE = {"method": "subscribe", "params": {"channel": "book", "symbol": [WS_SYMBOL], "depth": DEPTH,
                                               "snapshot": True}, "req_id": 1}
UNSUBSCRIBE = {"method": "unsubscribe", "params": {"channel": "book", "symbol": [WS_SYMBOL], "depth": DEPTH},
               "req_id": 2}
MAX_RESYNCS = 3
CAPTURE_MS = ktp.CAPTURE_MS
MAX_SECONDS = ktp.MAX_SECONDS
CAPS = {"max_frames": 400_000, "max_frame_bytes": wire.MAX_MESSAGE_BYTES,
        "max_storage_bytes": 160 * 1024 * 1024}
CONFIRM_TOKEN = "MEO-BOOK"
HYPOTHESES = {
    "B1": "a matching CRC32 proves the local top 10 equals Kraken's top 10 after that message only",
    "B2": "v2 has no sequence number: a lost then compensated message cannot be detected",
    "B3": "price and qty are plain decimal literals without exponent (the checksum is on their text)",
    "B4": "the subscription and every book item echo the symbol BTC/USDT",
}
CODE_FILES = ("kraken_book_pilot.py",) + ktp.CODE_FILES


def code_identity():
    """SHA-256 of every capture source file and one digest over them (checked by ``run``)."""
    root = Path(__file__).resolve().parent
    files = {n: hashlib.sha256((root / n).read_bytes()).hexdigest() for n in CODE_FILES}
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return {"git_head": l3.code_identity()["git_head"], "files_sha256": files, "digest": digest}


class BookPilot(ktp.TradePilot):
    """``TradePilot`` with the ``book`` subscription, bounded resyncs and no REST cross-check."""

    def __init__(self, out, session, clock, *, evidence_kind="OBSERVATION", caps=None,
                 capture_ms=CAPTURE_MS, max_seconds=MAX_SECONDS, watchdog_s=None):
        super().__init__(out, session, clock, evidence_kind=evidence_kind, caps={**CAPS, **(caps or {})},
                         capture_ms=capture_ms, max_seconds=max_seconds, watchdog_s=watchdog_s)
        self.shadow = bk.KrakenSource(WS_SYMBOL, DEPTH)
        self.resyncs = 0
        self.term_requested = False

    def _send(self, doc, purpose):
        text = json.dumps(doc, sort_keys=True)
        timeout = self._bounded(bp.SEND_TIMEOUT_S)
        try:
            self.session.send_text("kraken", text, timeout_s=timeout)
        except (wire.WireError, OSError) as exc:
            code = exc.code if isinstance(exc, wire.WireError) else type(exc).__name__.upper()
            self._record("kraken", "send_failed", text.encode(), purpose=purpose, detail=code)
            raise bp.PilotStop("WS_SEND_FAILED_KRAKEN", detail=code) from exc
        self._record("kraken", "sent", text.encode(), purpose=purpose)

    def _open(self):
        timeout = self._bounded(bp.CONNECT_TIMEOUT_S)
        try:
            self.session.open("kraken", timeout_s=timeout)
        except (wire.WireError, OSError) as exc:
            code = exc.code if isinstance(exc, wire.WireError) else type(exc).__name__.upper()
            self._record("kraken", "ws_error", b"", detail=code, purpose="initial")
            raise bp.PilotStop("WS_REFUSED_KRAKEN", detail=code) from exc
        self._record("kraken", "ws_open", b"", purpose="initial")
        self._send(SUBSCRIBE, "subscribe")

    def _resync(self):
        self.resyncs += 1
        if self.resyncs > MAX_RESYNCS:
            raise bp.PilotStop("BOOK_RESYNC_BUDGET_EXHAUSTED", resyncs=self.resyncs - 1)
        self._send(UNSUBSCRIBE, "resync_unsubscribe")
        self._send(SUBSCRIBE, "resync_subscribe")

    def _provider(self, entry, payload):
        try:
            doc = json.loads(payload)
        except ValueError:
            doc = None
        if isinstance(doc, dict):
            method = doc.get("method")
            if method == "subscribe":
                res = doc.get("result") if isinstance(doc.get("result"), dict) else {}
                if doc.get("success") is not True or res.get("channel") != "book" or res.get("symbol") != WS_SYMBOL:
                    raise l3.Stop("KRAKEN_SUBSCRIBE_REFUSED")
                if self.ack_wall_ms is None:
                    self.ack_wall_ms = entry["recv_wall_ms"]
            elif method is None and doc.get("error"):
                raise l3.Stop("KRAKEN_PROVIDER_ERROR")
        actions = []
        self.shadow.on_text(entry["recv_wall_ms"], payload, actions)
        if any(a == ("kraken", "NEED_RESUBSCRIBE") for a in actions):
            self._resync()

    def _collect(self):
        self.opened_ms = self.clock.wall_ms()
        end = self.opened_ms + self.capture_ms
        self._open()
        while self.clock.wall_ms() < end:
            if self.term_requested:
                raise bp.PilotStop("SIGTERM_STOP")
            self._check_duration()
            self._receive(end)
            self.evidence.sync()
        self.session.close("kraken", timeout_s=bp.CLOSE_TIMEOUT_S)
        self._record("kraken", "closed_by_pilot", b"")

    def run(self):
        manifest = self._manifest("WAITING")
        self.evidence.manifest(manifest)

        def body():
            manifest["preflight"] = self.preflight()
            ws_stop = None
            try:
                self._collect()
            except l3.Stop as stop:
                if not stop.code.startswith(("WS_", "BOOK_RESYNC")):
                    raise
                ws_stop = stop  # the instants before the cut stay usable
            manifest["resyncs"] = self.resyncs
            e, body_, _ = self.get("time", ktp.STATIC_URLS["time"], purpose="clock_end")
            manifest["clock_end"] = {"kraken_offset_ms": self._offset(e, body_, "kraken")}
            if ws_stop is not None:
                raise ws_stop
            return 0
        code = self._execute(manifest, body)
        return code

    def _manifest(self, status):
        return {
            "pilot": PILOT, "pilot_version": PILOT_VERSION, "evidence_kind": self.kind, "status": status,
            "market_type": "SPOT", "instrument": instrument_dict(spot_instrument("BTC", "USDT")),
            "ws": {"url": WS_URL, "channel": "book", "symbol": WS_SYMBOL, "depth": DEPTH, "snapshot": True,
                   "subscribe": json.dumps(SUBSCRIBE, sort_keys=True),
                   "unsubscribe": json.dumps(UNSUBSCRIBE, sort_keys=True),
                   "reconnects_allowed": 0, "resyncs_allowed": MAX_RESYNCS},
            "rest": {"static": ktp.STATIC_URLS},
            "capture_ms": self.capture_ms,
            "clock_anchor": {"wall_ms": self.evidence.anchor_wall, "mono_ms": self.evidence.anchor_mono},
            "clock_tolerance_ms": ktp.CLOCK_TOLERANCE_MS,
            "time_bases": {"native": "timestamp RFC3339, NATIVE_UNQUALIFIED",
                           "receipt": "recv_wall_ns host UTC + recv_mono_ns monotonic"},
            "budget": {"max_seconds": self.max_seconds, "watchdog_s": self.watchdog_s,
                       "rest": {"time": 2, "assetPairs": 1, "assets": 1}, **self.caps,
                       "storage": {"scope": "frames.bin + events.jsonl + manifest.json",
                                   "reserve_bytes": bp.STORAGE_RESERVE_BYTES,
                                   "manifest_max_bytes": bp.MANIFEST_MAX_BYTES}},
            "stop_rules": {"http": list(ktp.STOP_HTTP), "consecutive_rest_failures": l3.MAX_CONSECUTIVE_FAILURES,
                           "ws_closed": True, "subscribe_refused": True, "provider_error": True,
                           "resync_budget": MAX_RESYNCS, "sigterm": True},
            "hypotheses": HYPOTHESES,
            "code": code_identity(), "host": platform.node(), "python": platform.python_version(),
            "created_wall_ms": self.clock.wall_ms(),
        }


# ---------------------------------------------------------------- synthetic venue (no network)

class FakeKrakenBook:
    """Deterministic Kraken WS v2 ``book`` depth 10 and REST answers behind the session interface.

    Faults (offsets in ms after the first subscription): ``("bad_crc", t)`` sends one update with a
    wrong checksum, ``("silence", t0, t1)`` delivers nothing (the book still moves), ``("close", t)``
    closes the connection, ``("refuse",)`` refuses the subscription.
    """

    def __init__(self, clock, *, seed=7, every_ms=500, faults=(), latency_ms=30, mid_tenths=620_000):
        self.clock, self.latency, self.every = clock, latency_ms, every_ms
        self.rng = random.Random(seed)
        self.faults = list(faults)
        self.queue, self.order = [], 0
        self.open_ = self.sub = False
        self.sub_at = None
        self.next_tick = self.next_hb = None
        self.mid = mid_tenths          # price in tenths of USDT: texts keep one decimal
        self.book = bk._Book()
        self.trades = []               # the trades REST answer of the shared allow-list stays empty

    def _fault(self, name, rel):
        for f in self.faults:
            if f[0] != name:
                continue
            if len(f) == 2 and f[1] <= rel < f[1] + self.every:
                return True
            if len(f) == 3 and f[1] <= rel < f[2]:
                return True
        return False

    @staticmethod
    def _p(tenths):
        return f"{tenths // 10}.{tenths % 10}"

    def _q(self):
        return f"0.{self.rng.randint(1, 99_999_999):08d}"

    def _levels(self, side):
        rows = self.book.sorted_bids() if side == "bid" else self.book.sorted_asks()
        return [(v[1], v[2]) for _, v in rows]

    def _checksum(self):
        return bk.kraken_checksum(self._levels("ask"), self._levels("bid"))

    def _fill(self):
        for i in range(DEPTH):
            self.book.set_level("bid", self._p(self.mid - 5 - 10 * i), self._q())
            self.book.set_level("ask", self._p(self.mid + 5 + 10 * i), self._q())

    @staticmethod
    def _json_levels(rows):
        return "[" + ",".join('{"price":%s,"qty":%s}' % (p, q) for p, q in rows) + "]"

    def _frame(self, typ, bids, asks, checksum):
        return ('{"channel":"book","type":"%s","data":[{"symbol":"%s","bids":%s,"asks":%s,"checksum":%d,'
                '"timestamp":"2026-12-07T00:00:00.000000Z"}]}'
                % (typ, WS_SYMBOL, self._json_levels(bids), self._json_levels(asks), checksum)).encode()

    def _push(self, at, kind, opcode, payload):
        self.order += 1
        heapq.heappush(self.queue, (at, self.order, "kraken", kind, opcode, payload))

    def open(self, venue, timeout_s=None):
        self.clock.now += 50
        self.open_ = True

    def close(self, venue, timeout_s=None):
        self.open_ = self.sub = False
        self.next_tick = self.next_hb = None
        self.queue = []

    def send_text(self, venue, text, timeout_s=None):
        doc = json.loads(text)
        at = self.clock.now + self.latency
        method = doc.get("method")
        if method == "unsubscribe":
            self._push(at, "ws_message", wire.OP_TEXT,
                       b'{"method":"unsubscribe","result":{"channel":"book","depth":10,"symbol":"BTC/USDT"},'
                       b'"success":true,"req_id":2}')
            return
        if method != "subscribe":
            return
        if any(f[0] == "refuse" for f in self.faults):
            self._push(at, "ws_message", wire.OP_TEXT,
                       b'{"error":"Currency pair not supported","method":"subscribe","success":false}')
            return
        self.sub = True
        if self.sub_at is None:
            self.sub_at = at
            self._fill()
        self._push(at, "ws_message", wire.OP_TEXT,
                   b'{"method":"subscribe","result":{"channel":"book","depth":10,"snapshot":true,'
                   b'"symbol":"BTC/USDT"},"success":true,"req_id":1}')
        self._push(at + 1, "ws_message", wire.OP_TEXT,
                   self._frame("snapshot", self._levels("bid"), self._levels("ask"), self._checksum()))
        self.next_tick, self.next_hb = at + self.every, at + 1_000

    def _emit_tick(self, at):
        rel = at - self.sub_at
        if self._fault("close", rel):
            self._push(at, "ws_close", wire.OP_CLOSE, wire.close_payload(1001))
            self.next_tick = self.next_hb = None
            return
        bids, asks = [], []
        step = self.rng.randint(-2, 2) * 10
        if step:                                    # the whole book moves: removals then new levels
            old = {s: dict((p, q) for p, q in self._levels(s)) for s in ("bid", "ask")}
            self.mid += step
            self.book.clear()
            self._fill()
            for side, out in (("bid", bids), ("ask", asks)):
                new = dict(self._levels(side))
                out.extend((p, "0") for p in old[side] if p not in new)
                out.extend(new.items())
        else:                                       # one level changes size
            side = self.rng.choice(("bid", "ask"))
            price = self.rng.choice([p for p, _ in self._levels(side)])
            qty = self._q()
            self.book.set_level(side, price, qty)
            (bids if side == "bid" else asks).append((price, qty))
        checksum = self._checksum()
        if self._fault("bad_crc", rel):
            checksum = (checksum + 1) & 0xFFFFFFFF
        if not self._fault("silence", rel):
            self._push(at, "ws_message", wire.OP_TEXT, self._frame("update", bids, asks, checksum))
        self.next_tick = at + self.every

    def poll(self, until_wall_ms):
        while self.sub:
            cands = [t for t in (self.next_tick, self.next_hb) if t is not None]
            nxt = min(cands) if cands else None
            if nxt is None or nxt > until_wall_ms or (self.queue and self.queue[0][0] <= nxt):
                break
            if nxt == self.next_tick:
                self._emit_tick(nxt)
            else:
                if not self._fault("silence", nxt - self.sub_at):
                    self._push(nxt, "ws_message", wire.OP_TEXT, b'{"channel":"heartbeat"}')
                self.next_hb = nxt + 1_000
        if self.queue and self.queue[0][0] <= until_wall_ms:
            at, _, venue, kind, opcode, payload = heapq.heappop(self.queue)
            self.clock.now = max(self.clock.now, at)
            if not self.open_ and kind != "ws_close":
                return []
            return [(venue, kind, opcode, payload)]
        self.clock.now = max(self.clock.now, until_wall_ms)
        return []

    def rest(self, url):
        return ktp.FakeKraken.rest(self, url)


# ---------------------------------------------------------------- CLI

def dry_run(out, *, faults=(), capture_ms=CAPTURE_MS, caps=None, seed=7, start_ms=ktp.DRY_RUN_START_MS):
    clock = ktp.FakeNsClock(start_ms)
    session = FakeKrakenBook(clock, faults=faults, seed=seed)
    pilot = BookPilot(out, session, clock, evidence_kind="SYNTHETIC", caps=caps, capture_ms=capture_ms,
                      watchdog_s=None)
    pilot.watchdog_s = None  # a synthetic clock must never arm a real timer
    return pilot, pilot.run()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kraken_book_pilot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dry-run")
    d.add_argument("--out", required=True)
    sub.add_parser("code-sha256")
    r = sub.add_parser("run")
    r.add_argument("--out", required=True)
    r.add_argument("--code-sha256", required=True)
    r.add_argument("--confirm-public-collection", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "code-sha256":
            print(code_identity()["digest"])
            return 0
        if a.cmd == "dry-run":
            pilot, code = dry_run(a.out)
        else:
            if a.confirm_public_collection != CONFIRM_TOKEN:
                raise l3.Refused(f"public run requires --confirm-public-collection {CONFIRM_TOKEN}")
            if a.code_sha256 != code_identity()["digest"]:
                raise l3.Refused("--code-sha256 does not match this checkout")
            clock = ktp.NsClock()
            pilot = BookPilot(a.out, ktp.KrakenTradeSession(clock), clock)

            def on_term(_sig, _frame):
                pilot.term_requested = True  # checked between two receive rounds: never cuts a record
            signal.signal(signal.SIGTERM, on_term)
            code = pilot.run()
        print(json.dumps({"exit_code": code, "stop_code": pilot.stop_code, "frames": pilot.frames,
                          "resyncs": pilot.resyncs, "out": os.fspath(a.out)}, indent=2, sort_keys=True))
        return code
    except l3.Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
