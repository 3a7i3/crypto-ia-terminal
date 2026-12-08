"""Read the MEO-LIVE-01 raw live tape (one explicitly configured file). GET-only presentation.

No exchange access, no capture, no calculation, no writer. Unset path => NOT_CONFIGURED; a read
failure is a typed error, never an empty tape. A file older than ``STALE_AFTER_S`` is refused as
``MEO_LIVE_STALE``: the tap is not running, so its last lines are not shown as live.
"""

import json
import os
import re
import stat
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "cat.meo.live-trades/0.2"
SCHEMAS = ("cat.meo.live-trades/0.1", SCHEMA)
OBSERVER_IDS = ("A01", "A02", "A03", "A04", "A05", "A06")
KEYS = {"schema", "label", "nature", "evidence_kind", "venue", "market_type", "instrument_id", "generated_at",
        "state", "state_reason", "state_since", "slice_id", "last_frame_at", "counts", "trades", "minutes"}
TRADE_KEYS = {"trade_id", "side", "price", "qty", "time", "received_at", "snapshot"}
MINUTE_KEYS = {"minute", "trades", "buy_qty", "sell_qty", "unknown_side_qty", "open", "high", "low", "close", "partial"}
MAX_BYTES = 1_000_000
MAX_TRADES = 500
MAX_MINUTES = 30
STALE_AFTER_S = 10
_ISO_MS = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", re.ASCII)
_DEC = re.compile(r"(0|[1-9][0-9]{0,15})(\.[0-9]{1,18})?", re.ASCII)


@dataclass(frozen=True)
class MeoLiveReadResult:
    ok: bool
    snapshot: dict | None = None
    error_code: str | None = None


def _strict(raw):
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError("duplicate field")
            out[k] = v
        return out

    def constant(_):
        raise ValueError("nonfinite")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def _iso(value):
    return isinstance(value, str) and bool(_ISO_MS.fullmatch(value))


def _dec(value):
    return isinstance(value, str) and bool(_DEC.fullmatch(value))


def _scalar(v):
    return v is None or isinstance(v, (str, bool, int)) and not isinstance(v, float) \
        or isinstance(v, list) and len(v) <= 30 and all(x is None or isinstance(x, str) for x in v)


def _check_observers(obs):
    """Display-only block (B02): shape check only, values stay text."""
    if not isinstance(obs, dict) or set(obs) != {"minute", *OBSERVER_IDS}:
        raise ValueError("OBSERVERS")
    if obs["minute"] is not None and not isinstance(obs["minute"], str):
        raise ValueError("OBSERVERS")
    for oid in OBSERVER_IDS:
        entry = obs[oid]
        if not isinstance(entry, dict) or "reason" not in entry or len(entry) > 24 \
                or not all(isinstance(k, str) and _scalar(v) for k, v in entry.items()):
            raise ValueError("OBSERVERS")


def check_live(doc):
    if not isinstance(doc, dict) or doc.get("schema") not in SCHEMAS or doc.get("nature") != "LIVE_RAW":
        raise ValueError("ENVELOPE")
    expected = KEYS if doc["schema"] != SCHEMA else KEYS | {"observers"}
    if set(doc) != expected:
        raise ValueError("ENVELOPE")
    if "observers" in doc:
        _check_observers(doc["observers"])
    if doc["evidence_kind"] not in ("LIVE", "SYNTHETIC") or not _iso(doc["generated_at"]):
        raise ValueError("EVIDENCE")
    if doc["state"] not in ("RECEIVING", "INTERRUPTED"):
        raise ValueError("STATE")
    if (doc["state"] == "RECEIVING") != (doc["state_reason"] is None):
        raise ValueError("STATE_REASON")
    for k in ("state_since", "last_frame_at"):
        if doc[k] is not None and not _iso(doc[k]):
            raise ValueError("TIME")
    trades, minutes = doc["trades"], doc["minutes"]
    if not isinstance(trades, list) or len(trades) > MAX_TRADES or not isinstance(minutes, list) \
            or len(minutes) > MAX_MINUTES or not isinstance(doc["counts"], dict):
        raise ValueError("LISTS")
    for t in trades:
        if not isinstance(t, dict) or set(t) != TRADE_KEYS or t["side"] not in ("buy", "sell", "UNKNOWN") \
                or not _dec(t["price"]) or not _dec(t["qty"]) or not _iso(t["received_at"]) \
                or not isinstance(t["snapshot"], bool) or not isinstance(t["trade_id"], str) \
                or not isinstance(t["time"], str):
            raise ValueError("TRADE")
    for m in minutes:
        if not isinstance(m, dict) or set(m) != MINUTE_KEYS or type(m["trades"]) is not int \
                or not all(_dec(m[k]) for k in ("buy_qty", "sell_qty", "unknown_side_qty", "open", "high", "low",
                                                 "close")) or not isinstance(m["partial"], bool):
            raise ValueError("MINUTE")


def _age_s(generated_at, now_s):
    at = datetime.strptime(generated_at, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).timestamp()
    return now_s - at


class MeoLiveReader:
    def __init__(self, path=None, *, now=time.time):
        configured = os.getenv("OPERATOR_MEO_LIVE_PATH") if path is None else path
        self.path = Path(configured) if configured else None
        self.now = now

    def read(self):
        def failure(code):
            return MeoLiveReadResult(False, error_code="MEO_LIVE_" + code)

        if self.path is None:
            return failure("NOT_CONFIGURED")
        if any(p.is_symlink() for p in (self.path, *self.path.parents)):
            return failure("INVALID_PATH")
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return failure("MISSING")
        except OSError:
            return failure("UNREADABLE")
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                os.close(fd)
                return failure("INVALID_PATH")
            with os.fdopen(fd, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return failure("TOO_LARGE")
            doc = _strict(raw.decode("utf-8"))
        except (OSError, UnicodeError):
            return failure("UNREADABLE")
        except (ValueError, RecursionError):
            return failure("MALFORMED_JSON")
        try:
            check_live(doc)
        except (ValueError, RecursionError, TypeError):
            return failure("INVALID_SCHEMA")
        if _age_s(doc["generated_at"], self.now()) > STALE_AFTER_S:
            return failure("STALE")
        return MeoLiveReadResult(True, doc)
