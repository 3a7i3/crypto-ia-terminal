"""Follow the slice being captured and keep the last trades and minutes on disk (MEO-LIVE-01 L1).

Input  (read only, never modified): ``<base>/captures/<YYYYMMDD>/<slice_id>/`` written by the trade
pilot: ``events.jsonl`` (one line per event, flushed per frame), ``frames.bin`` (raw frames at the
event offsets) and ``manifest.json`` (``RUNNING`` while capturing, ``COMPLETED``/``STOPPED`` once sealed).
Output (the only file written): ``<base>/live/trades.json``, replaced atomically, never archived (the
sealed slices already keep every byte for the retention period).

Display only: prices and quantities keep their exact Kraken text; the minute totals are exact decimal
sums of that text. A silence, a sealed slice between two slices or a missing capture is a state with
its time ("INTERRUPTED since ..."), never an empty tape.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import stat
import time
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from pathlib import Path

SCHEMA = "cat.meo.live-trades/0.1"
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
