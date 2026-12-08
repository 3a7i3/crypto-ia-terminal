"""Follow the slice being captured and keep the last trades and minutes on disk (MEO-LIVE-01 L1).

Input  (read only, never modified): ``<base>/captures/<YYYYMMDD>/<slice_id>/`` written by the trade
pilot: ``events.jsonl`` (one line per event, flushed per frame), ``frames.bin`` (raw frames at the
event offsets) and ``manifest.json`` (``RUNNING`` while capturing, ``COMPLETED``/``STOPPED`` once sealed).
Output (the only file written): ``<base>/live/trades.json``, replaced atomically, never archived (the
sealed slices already keep every byte for the retention period).

Display only: prices and quantities keep their exact Kraken text; the minute totals are exact decimal
sums of that text. A silence, a sealed slice between two slices or a missing capture is a state with
its time ("INTERRUPTED since ..."), never an empty tape.

Schema 0.2 (live observers, GO Mathieu 2026-12-08 02:35Z): the tap also follows the book capture of the
same slice (``<slice_id>-book/``, Kraken WS v2 ``book`` depth 10), keeps the top 10 with the native CRC32
checked on every message, and publishes ``observers``: the direct values of A01–A06 on the current
minute (A03 on the last verified book). Same formulas as the sealed observers, exact, one rounding at
12 decimals; a value that is not proven is ``None`` with a reason. Display only (B02 v0.2): never an
input of a report or of the Expert. Standard library only, like the rest of this package.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import stat
import time
import zlib
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

SCHEMA = "cat.meo.live-trades/0.2"
LABEL = "LIVE · brut, non analysé"
MAX_TRADES = 500                 # decision D2 (GO 2026-12-06 19:59Z): 500 lines
MAX_KEEP = 2000                  # trade ids kept for de-duplication across slice snapshots
MAX_MINUTES = 30
SILENT_NS = 10 * 1_000_000_000   # no frame for 10 s while capturing => INTERRUPTED (SILENT)
HEARTBEAT_NS = 5 * 1_000_000_000  # the file is rewritten at least this often (API: STALE after 10 s)
READ_CHUNK = 4 * 1024 * 1024
MAX_FRAME = 1024 * 1024
SYMBOL = "BTC/USDT"
_DAY = re.compile(r"[0-9]{8}", re.ASCII)
_SLICE = re.compile(r"[0-9]{8}T[0-9]{6}Z", re.ASCII)
_ID = re.compile(r"(0|[1-9][0-9]{0,19})", re.ASCII)
_DEC = re.compile(r"(0|[1-9][0-9]{0,15})(\.[0-9]{1,18})?", re.ASCII)
BOOK_DEPTH = 10
BOOK_LIVENESS_NS = 2_000 * 1_000_000   # same silence policy as the sealed A03 (CH1, not normative)
RETURN_MINUTES = 5
DECIMALS = 12
_TIME = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}):[0-9]{2}(\.[0-9]{1,9})?Z", re.ASCII)


def iso_ms(ns: int) -> str:
    dt = datetime.fromtimestamp(ns // 1_000_000_000, timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{(ns // 1_000_000) % 1000:03d}Z"


def _dec_text(value: Decimal) -> str:
    text = format(value, "f")
    return "0" if text in ("-0", "") else text


def _load(payload: bytes):
    """Strict enough for a display: numbers stay text, a bad frame is ignored (counted)."""
    try:
        return json.loads(payload.decode("utf-8"), parse_float=str, parse_int=str,
                          parse_constant=lambda _c: None)
    except (ValueError, UnicodeError, RecursionError):
        return None


def latest_slice(captures: Path) -> Path | None:
    try:
        days = sorted((d for d in captures.iterdir() if _DAY.fullmatch(d.name) and not d.is_symlink() and d.is_dir()),
                      reverse=True)
    except OSError:
        return None
    for day in days:
        try:
            slices = [s for s in day.iterdir() if _SLICE.fullmatch(s.name) and not s.is_symlink() and s.is_dir()]
        except OSError:
            continue
        if slices:
            return max(slices, key=lambda s: s.name)
    return None


def _rounded(q: Fraction) -> str:
    """One rounding of an exact quotient: 12 decimals, ties to even (same rule as the sealed observers)."""
    n = round(q * 10 ** DECIMALS)
    sign, n = ("-", -n) if n < 0 else ("", n)
    whole, frac = divmod(n, 10 ** DECIMALS)
    frac_text = f"{frac:0{DECIMALS}d}".rstrip("0")
    return "0" if n == 0 else sign + str(whole) + ("." + frac_text if frac_text else "")


def _ck(text: str) -> str:
    return text.replace(".", "").lstrip("0")


def book_checksum(asks: list, bids: list) -> int:
    """Kraken WS v2 CRC32 over the top 10 levels, on the literal texts (asks low→high, bids high→low)."""
    a = "".join(_ck(p) + _ck(q) for p, q in asks[:BOOK_DEPTH])
    b = "".join(_ck(p) + _ck(q) for p, q in bids[:BOOK_DEPTH])
    return zlib.crc32((a + b).encode("ascii")) & 0xFFFFFFFF


class LiveBook:
    """Top 10 of the Kraken book, rebuilt message by message; lost at once on a bad CRC or a disconnection."""

    def __init__(self):
        self.bids: dict[Decimal, tuple[str, str]] = {}
        self.asks: dict[Decimal, tuple[str, str]] = {}
        self.synced = False
        self.lost_reason: str | None = "BOOK_NOT_SYNCED"
        self.last_ns: int | None = None
        self.counts = {"checksum_ok": 0, "checksum_mismatch": 0, "snapshots": 0}

    def sorted_side(self, side: str) -> list:
        book = self.bids if side == "bid" else self.asks
        keys = sorted(book, reverse=side == "bid")[:BOOK_DEPTH]
        return [book[k] for k in keys]

    def lose(self, reason: str) -> None:
        self.bids.clear()
        self.asks.clear()
        self.synced, self.lost_reason = False, reason

    def event(self, kind: str, payload: bytes, recv_ns: int) -> None:
        if kind == "ws_open":
            self.last_ns = recv_ns
        elif kind in ("ws_close", "ws_error", "closed_by_pilot"):
            self.lose("BOOK_DISCONNECTED")
        elif kind == "ws_message":
            self.last_ns = recv_ns
            doc = _load(payload)
            if isinstance(doc, dict) and doc.get("channel") == "book" and doc.get("type") in ("snapshot", "update"):
                for item in doc.get("data") or []:
                    self._item(doc["type"], item)

    def _item(self, kind: str, item) -> None:
        if not isinstance(item, dict) or item.get("symbol") != SYMBOL:
            return
        if kind == "update" and not self.synced:
            return
        try:
            if kind == "snapshot":
                self.bids.clear()
                self.asks.clear()
            for side, key in (("bid", "bids"), ("ask", "asks")):
                book = self.bids if side == "bid" else self.asks
                for level in item.get(key) or []:
                    price, qty = level["price"], level["qty"]
                    if not (isinstance(price, str) and isinstance(qty, str) and _DEC.fullmatch(price)
                            and _DEC.fullmatch(qty)):
                        raise ValueError("LEVEL")
                    if Decimal(qty) == 0:
                        book.pop(Decimal(price), None)
                    else:
                        book[Decimal(price)] = (price, qty)
                for k in sorted(book, reverse=side == "bid")[BOOK_DEPTH:]:
                    del book[k]
            expected = int(item["checksum"])
        except (ValueError, KeyError, TypeError, ArithmeticError):
            self.lose("BOOK_MESSAGE_INVALID")
            return
        if book_checksum(self.sorted_side("ask"), self.sorted_side("bid")) != expected:
            self.counts["checksum_mismatch"] += 1
            self.lose("BOOK_CHECKSUM_MISMATCH")
            return
        self.counts["checksum_ok"] += 1
        if kind == "snapshot":
            self.counts["snapshots"] += 1
            self.synced, self.lost_reason = True, None

    def values(self, now: int) -> dict:
        out = {k: None for k in ("bid", "ask", "mid", "spread_bps", "bid_depth", "ask_depth", "depth_imbalance",
                                 "weighted_mid")}
        if not self.synced:
            return {**out, "reason": self.lost_reason or "BOOK_NOT_SYNCED"}
        if self.last_ns is None or now - self.last_ns > BOOK_LIVENESS_NS:
            return {**out, "reason": "TRANSPORT_SILENT_2S"}
        bids, asks = self.sorted_side("bid"), self.sorted_side("ask")
        if not bids or not asks:
            return {**out, "reason": "BOOK_ONE_SIDED"}
        bid, ask = Fraction(Decimal(bids[0][0])), Fraction(Decimal(asks[0][0]))
        if ask <= bid:
            return {**out, "reason": "BOOK_CROSSED_OR_LOCKED"}
        qb1, qa1 = Fraction(Decimal(bids[0][1])), Fraction(Decimal(asks[0][1]))
        qb = sum((Fraction(Decimal(q)) for _p, q in bids), Fraction(0))
        qa = sum((Fraction(Decimal(q)) for _p, q in asks), Fraction(0))
        mid = (ask + bid) / 2
        return {"bid": bids[0][0], "ask": asks[0][0], "mid": _rounded(mid), "spread_bps": _rounded(10_000 * (ask - bid) / mid),
                "bid_depth": _rounded(qb), "ask_depth": _rounded(qa), "depth_imbalance": _rounded((qb - qa) / (qb + qa)),
                "weighted_mid": _rounded((ask * qb1 + bid * qa1) / (qb1 + qa1)), "reason": None}


class Tap:
    def __init__(self, base, *, now_ns=time.time_ns):
        self.base = Path(os.fspath(base))
        self.out = self.base / "live" / "trades.json"
        self.now_ns = now_ns
        self.slice: Path | None = None
        self.pos = 0
        self.trades: dict[int, dict] = {}
        self.minutes: dict[str, dict] = {}
        self.first_minute: str | None = None
        self.last_frame_ns: int | None = None
        self.sealed_ns: int | None = None
        self.status: str | None = None
        self.kind = "LIVE"
        self.counts = {"trades_seen": 0, "duplicates": 0, "refused_items": 0, "refused_frames": 0}
        self.changed = True
        self.written_ns: int | None = None
        self.written_state: tuple | None = None
        self.book = LiveBook()
        self.book_pos = 0
        self.book_dir: Path | None = None

    # ------------------------------------------------------------ reading the capture
    def _manifest(self) -> None:
        try:
            fd = os.open(self.slice / "manifest.json", os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as fh:
                doc = json.loads(fh.read(1024 * 1024))
        except (OSError, ValueError):
            return
        status = doc.get("status") if isinstance(doc, dict) else None
        if status != self.status:
            self.status, self.changed = status, True
            if status in ("COMPLETED", "STOPPED") and isinstance(doc.get("ended_wall_ms"), int):
                self.sealed_ns = doc["ended_wall_ms"] * 1_000_000
        if isinstance(doc, dict) and doc.get("evidence_kind") == "SYNTHETIC":
            self.kind = "SYNTHETIC"

    def step(self) -> None:
        current = latest_slice(self.base / "captures")
        if current != self.slice:
            self.slice, self.pos, self.status, self.sealed_ns, self.changed = current, 0, None, None, True
        if self.slice is None:
            return
        self._book_step()
        self._manifest()
        try:
            fd = os.open(self.slice / "events.jsonl", os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return
        with os.fdopen(fd, "rb") as log:
            log.seek(self.pos)
            chunk = log.read(READ_CHUNK)
        end = chunk.rfind(b"\n")
        if end < 0:
            return
        self.pos += end + 1
        frames = None
        try:
            for line in chunk[:end].split(b"\n"):
                try:
                    ev = json.loads(line)
                except ValueError:
                    self.counts["refused_frames"] += 1
                    continue
                if not isinstance(ev, dict) or ev.get("kind") != "ws_message" or ev.get("opcode") != 1:
                    continue
                size, offset, recv = ev.get("bytes"), ev.get("offset"), ev.get("recv_wall_ns")
                if type(size) is not int or type(offset) is not int or type(recv) is not int \
                        or not 0 <= size <= MAX_FRAME or offset < 0:
                    self.counts["refused_frames"] += 1
                    continue
                if frames is None:
                    frames = os.open(self.slice / "frames.bin", os.O_RDONLY | os.O_NOFOLLOW)
                payload = os.pread(frames, size, offset)
                if len(payload) != size or hashlib.sha256(payload).hexdigest() != ev.get("sha256"):
                    self.counts["refused_frames"] += 1
                    continue
                self.last_frame_ns, self.changed = recv, True
                self._frame(payload, recv)
        except OSError:
            self.counts["refused_frames"] += 1
        finally:
            if frames is not None:
                os.close(frames)

    def _book_step(self) -> None:
        """Follow ``<slice>-book/events.jsonl`` incrementally (absent: book not captured, A03 says so)."""
        bdir = self.slice.parent / (self.slice.name + "-book")
        if bdir != self.book_dir:
            self.book_dir, self.book_pos, self.book, self.changed = bdir, 0, LiveBook(), True
        try:
            fd = os.open(bdir / "events.jsonl", os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return
        with os.fdopen(fd, "rb") as log:
            log.seek(self.book_pos)
            chunk = log.read(READ_CHUNK)
        end = chunk.rfind(b"\n")
        if end < 0:
            return
        self.book_pos += end + 1
        frames = None
        try:
            for line in chunk[:end].split(b"\n"):
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict) or type(ev.get("recv_wall_ns")) is not int:
                    continue
                kind, payload = ev.get("kind"), b""
                if kind == "ws_message":
                    size, offset = ev.get("bytes"), ev.get("offset")
                    if ev.get("opcode") != 1 or type(size) is not int or type(offset) is not int \
                            or not 0 <= size <= MAX_FRAME or offset < 0:
                        continue
                    if frames is None:
                        frames = os.open(bdir / "frames.bin", os.O_RDONLY | os.O_NOFOLLOW)
                    payload = os.pread(frames, size, offset)
                    if len(payload) != size or hashlib.sha256(payload).hexdigest() != ev.get("sha256"):
                        continue
                self.book.event(kind, payload, ev["recv_wall_ns"])
                self.changed = True
        except OSError:
            pass
        finally:
            if frames is not None:
                os.close(frames)

    def observers(self, now: int, state: str, reason: str | None) -> dict:
        """Direct values of A01–A06 on the current minute (display only)."""
        keys = sorted(self.minutes)
        cur = self.minutes[keys[-1]] if keys else None
        minute = keys[-1] + ":00Z" if keys else None
        none_reason = "NO_TRADE_RECEIVED"
        a01 = {"open": cur["first"][1], "high": cur["high"], "low": cur["low"], "last": cur["last"][1], "reason": None} \
            if cur else {"open": None, "high": None, "low": None, "last": None, "reason": none_reason}
        with localcontext() as ctx:
            ctx.prec = 60
            a02 = {"buy_qty": _dec_text(cur["buy"]), "sell_qty": _dec_text(cur["sell"]),
                   "delta": _dec_text(cur["buy"] - cur["sell"]), "reason": None} \
                if cur else {"buy_qty": None, "sell_qty": None, "delta": None, "reason": none_reason}
        last5 = keys[-RETURN_MINUTES:]
        a04 = {"trades_minute": cur["trades"] if cur else None,
               "trades_5m": sum(self.minutes[k]["trades"] for k in last5) if keys else None,
               "minutes_5m": len(last5), "reason": None if cur else none_reason}
        rets = []
        window = keys[-(RETURN_MINUTES + 1):]
        for k0, k1 in pairwise(window):
            t0 = datetime.strptime(k0 + "+0000", "%Y-%m-%dT%H:%M%z")
            t1 = datetime.strptime(k1 + "+0000", "%Y-%m-%dT%H:%M%z")
            if (t1 - t0).total_seconds() != 60:
                continue  # never across a missing minute
            p0, p1 = Fraction(Decimal(self.minutes[k0]["last"][1])), Fraction(Decimal(self.minutes[k1]["last"][1]))
            if p0 > 0:
                rets.append((p1 - p0) / p0)
        a05 = {"returns_1m": [_rounded(r) for r in rets],
               "realized_variance": _rounded(sum((r * r for r in rets), Fraction(0))) if rets else None,
               "reason": None if rets else "NO_ADJACENT_MINUTES"}
        if self.book_dir is None or self.book.last_ns is None and not self.book.counts["checksum_ok"]:
            book_state, book_reason = "INTERRUPTED", "NO_BOOK_CAPTURE"
        else:
            v = self.book.values(now)
            book_state, book_reason = ("RECEIVING", None) if v["reason"] is None else ("INTERRUPTED", v["reason"])
        a03 = self.book.values(now) if book_reason != "NO_BOOK_CAPTURE" else \
            {**{k: None for k in ("bid", "ask", "mid", "spread_bps", "bid_depth", "ask_depth", "depth_imbalance",
                                  "weighted_mid")}, "reason": "NO_BOOK_CAPTURE"}
        a06 = {"trades_state": state, "trades_reason": reason, "book_state": book_state, "book_reason": book_reason,
               "checksum_ok": self.book.counts["checksum_ok"], "checksum_mismatch": self.book.counts["checksum_mismatch"],
               "book_snapshots": self.book.counts["snapshots"], "refused_frames": self.counts["refused_frames"],
               "reason": None}
        return {"minute": minute, "A01": a01, "A02": a02, "A03": a03, "A04": a04, "A05": a05, "A06": a06}

    def _frame(self, payload: bytes, recv_ns: int) -> None:
        doc = _load(payload)
        if not isinstance(doc, dict) or doc.get("channel") != "trade" or not isinstance(doc.get("data"), list):
            return
        snapshot = doc.get("type") == "snapshot"
        for item in doc["data"]:
            self._item(item, recv_ns, snapshot)
            if not snapshot and self.first_minute is None and isinstance(item, dict) \
                    and isinstance(item.get("timestamp"), str) and _TIME.fullmatch(item["timestamp"]):
                # Minutes up to the one of the first live trade are only partly seen (Kraken time axis).
                self.first_minute = _TIME.fullmatch(item["timestamp"]).group(1)

    def _item(self, item, recv_ns: int, snapshot: bool) -> None:
        if not isinstance(item, dict) or item.get("symbol") != SYMBOL:
            self.counts["refused_items"] += 1
            return
        tid, price, qty, when = item.get("trade_id"), item.get("price"), item.get("qty"), item.get("timestamp")
        if not all(isinstance(v, str) for v in (tid, price, qty, when)) or not _ID.fullmatch(tid) \
                or not _DEC.fullmatch(price) or not _DEC.fullmatch(qty) or not _TIME.fullmatch(when):
            self.counts["refused_items"] += 1
            return
        key = int(tid)
        if key in self.trades:
            self.counts["duplicates"] += 1
            return
        side = item.get("side") if item.get("side") in ("buy", "sell") else "UNKNOWN"
        self.trades[key] = {"trade_id": tid, "side": side, "price": price, "qty": qty, "time": when,
                            "received_at": iso_ms(recv_ns), "snapshot": snapshot}
        self.counts["trades_seen"] += 1
        if len(self.trades) > MAX_KEEP:
            for old in sorted(self.trades)[: len(self.trades) - MAX_KEEP]:
                del self.trades[old]
        self._minute(key, side, price, qty, _TIME.fullmatch(when).group(1))

    def _minute(self, key: int, side: str, price: str, qty: str, minute: str) -> None:
        m = self.minutes.get(minute)
        if m is None:
            if len(self.minutes) >= MAX_MINUTES and minute < min(self.minutes):
                return  # older than the kept window (a late snapshot trade): not displayed
            m = self.minutes[minute] = {"trades": 0, "buy": Decimal(0), "sell": Decimal(0), "unknown": Decimal(0),
                                        "first": (key, price), "last": (key, price), "high": price, "low": price}
            for old in sorted(self.minutes)[: max(len(self.minutes) - MAX_MINUTES, 0)]:
                del self.minutes[old]
        with localcontext() as ctx:
            ctx.prec = 60
            m["trades"] += 1
            m[side if side in ("buy", "sell") else "unknown"] += Decimal(qty)
            if key < m["first"][0]:
                m["first"] = (key, price)
            if key > m["last"][0]:
                m["last"] = (key, price)
            if Decimal(price) > Decimal(m["high"]):
                m["high"] = price
            if Decimal(price) < Decimal(m["low"]):
                m["low"] = price

    # ------------------------------------------------------------ the published state
    def state(self, now: int) -> tuple[str, str | None, int | None]:
        if self.slice is None:
            return "INTERRUPTED", "NO_CAPTURE", None
        if self.status in ("COMPLETED", "STOPPED"):
            return "INTERRUPTED", "SLICE_SEALED", self.last_frame_ns or self.sealed_ns
        if self.last_frame_ns is None:
            return "INTERRUPTED", "WAITING_FOR_FIRST_FRAME", None
        if now - self.last_frame_ns > SILENT_NS:
            return "INTERRUPTED", "SILENT", self.last_frame_ns
        return "RECEIVING", None, None

    def document(self, now: int) -> dict:
        state, reason, since = self.state(now)
        minutes = []
        for key in sorted(self.minutes):
            m = self.minutes[key]
            minutes.append({"minute": key + ":00Z", "trades": m["trades"], "buy_qty": _dec_text(m["buy"]),
                            "sell_qty": _dec_text(m["sell"]), "unknown_side_qty": _dec_text(m["unknown"]),
                            "open": m["first"][1], "high": m["high"], "low": m["low"], "close": m["last"][1],
                            "partial": self.first_minute is None or key <= self.first_minute})
        return {
            "schema": SCHEMA, "label": LABEL, "nature": "LIVE_RAW", "evidence_kind": self.kind,
            "venue": "Kraken", "market_type": "Spot", "instrument_id": SYMBOL,
            "generated_at": iso_ms(now), "state": state, "state_reason": reason,
            "state_since": iso_ms(since) if since else None,
            "slice_id": self.slice.name if self.slice else None,
            "last_frame_at": iso_ms(self.last_frame_ns) if self.last_frame_ns else None,
            "counts": dict(self.counts),
            "trades": [self.trades[k] for k in sorted(self.trades, reverse=True)[:MAX_TRADES]],
            "minutes": minutes,
            "observers": self.observers(now, state, reason),
        }

    def write(self, now: int | None = None) -> dict:
        now = self.now_ns() if now is None else now
        doc = self.document(now)
        live = self.out.parent
        live.mkdir(mode=0o755, exist_ok=True)
        st = os.lstat(live)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise OSError("LIVE_DIR_NOT_A_DIRECTORY")
        data = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        tmp = live / f".trades.json.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, self.out)
        self.changed, self.written_ns = False, now
        return doc

    def tick(self) -> bool:
        """Read what is new; rewrite the file if something changed, the state flipped, or every 5 s."""
        self.step()
        now = self.now_ns()
        state = self.state(now)
        if self.changed or self.written_ns is None or state != self.written_state \
                or now - self.written_ns >= HEARTBEAT_NS:
            self.write(now)
            self.written_state = state
            return True
        return False


def run(base, *, interval_s: float = 1.0, max_ticks: int | None = None) -> int:
    tap = Tap(base)
    stop = {"now": False}

    def on_term(_sig, _frame):
        stop["now"] = True
    signal.signal(signal.SIGTERM, on_term)
    ticks = 0
    while not stop["now"] and (max_ticks is None or ticks < max_ticks):
        tap.tick()
        ticks += 1
        time.sleep(interval_s)
    return 0
