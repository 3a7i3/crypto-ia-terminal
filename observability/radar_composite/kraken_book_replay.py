"""Offline replay of a sealed ``kraken_book_pilot`` capture (MEO É4 V2). Pure: no network, no clock.

1. ``verify_journal`` checks the seal: hashes of ``events.jsonl`` and ``frames.bin``, contiguous
   sequence numbers, offsets that tile the frames exactly, the SHA-256 of every payload and the
   nanosecond receipt times. Form only: a valid journal is not a true market.
2. ``sample`` rebuilds the book message by message with ``bbo_book.KrakenSource`` (CRC32 checked on
   every message, unchanged) and reads its state at given instants of the host receipt axis (UTC ns).
   The state at ``t`` uses only events received at or before ``t``; a later event never improves an
   earlier instant.

A sample is ``VALID`` only when the book is SYNCED (snapshot then every message with a matching
checksum), the connection gave a sign of life within ``liveness_ns`` before ``t`` (2 000 ms, transport
silence policy inherited from CH1 and declared as a method parameter, not normative in B02), and both
sides exist with ask strictly above bid. Otherwise it is ``UNKNOWN`` with one reason; no level, size
or price is ever filled in. The levels are returned as their native texts (price, qty), best first.
"""
from __future__ import annotations

import hashlib
import json

from . import bbo_book as bk
from . import bbo_wire as wire

LIVENESS_NS = 2_000 * 1_000_000
SYMBOL = "BTC/USDT"
DEPTH = 10
DISCONNECTS = ("ws_close", "ws_error", "closed_by_pilot", "close_error")

# Reasons of an UNKNOWN sample.
NOT_SYNCED = "BOOK_NOT_SYNCED"
SILENT = "TRANSPORT_SILENT_2S"
ONE_SIDED = "BOOK_ONE_SIDED"
CROSSED = "BOOK_CROSSED_OR_LOCKED"
LOST = {"CHECKSUM_MISMATCH": "BOOK_CHECKSUM_MISMATCH", "MESSAGE_INVALID": "BOOK_MESSAGE_INVALID",
        "DISCONNECTED": "BOOK_DISCONNECTED"}


class JournalRefusal(ValueError):
    pass


def verify_journal(manifest, log_bytes, frame_bytes):
    """Check a sealed capture and return its events (each with its ``payload`` bytes)."""
    sealed = manifest.get("sealed") if isinstance(manifest, dict) else None
    if not isinstance(sealed, dict):
        raise JournalRefusal("NOT_SEALED")
    if hashlib.sha256(log_bytes).hexdigest() != sealed.get("events_sha256"):
        raise JournalRefusal("EVENTS_SHA256_MISMATCH")
    if hashlib.sha256(frame_bytes).hexdigest() != sealed.get("frames_sha256"):
        raise JournalRefusal("FRAMES_SHA256_MISMATCH")
    events, offset = [], 0
    for i, line in enumerate(log_bytes.splitlines()):
        try:
            ev = json.loads(line)
        except ValueError:
            raise JournalRefusal("EVENT_LINE_MALFORMED") from None
        if not isinstance(ev, dict) or ev.get("seq") != i + 1:
            raise JournalRefusal("SEQUENCE_NOT_CONTIGUOUS")
        size = ev.get("bytes")
        if ev.get("offset") != offset or type(size) is not int or size < 0:
            raise JournalRefusal("OFFSETS_NOT_CONTIGUOUS")
        payload = frame_bytes[offset:offset + size]
        if len(payload) != size or hashlib.sha256(payload).hexdigest() != ev.get("sha256"):
            raise JournalRefusal("PAYLOAD_SHA256_MISMATCH")
        for k in ("recv_wall_ns", "recv_mono_ns"):
            if type(ev.get(k)) is not int or ev[k] < 0:
                raise JournalRefusal("RECEIPT_NS_REQUIRED")
        offset += size
        events.append({**ev, "payload": payload})
    if offset != len(frame_bytes):
        raise JournalRefusal("FRAMES_NOT_FULLY_REFERENCED")
    if len(events) != sealed.get("events"):
        raise JournalRefusal("EVENT_COUNT_MISMATCH")
    return events


def _apply(src, ev):
    t, kind = ev["recv_wall_ns"], ev.get("kind")
    if ev.get("venue") != "kraken":
        return
    if kind == "ws_open":
        src.on_connect(t)
    elif kind == "ws_message" and ev.get("opcode") == wire.OP_TEXT:
        src.on_text(t, ev["payload"], [])
    elif kind in ("ws_message", "ws_control"):
        src.alive(t)
    elif kind in DISCONNECTS:
        src.on_disconnect(t)


def _state(src, t, liveness_ns):
    if src.continuity != "SYNCED":
        reason = LOST.get(src.lost_reason, NOT_SYNCED) if src.continuity == "CONTINUITY_LOST" else NOT_SYNCED
        return {"t_ns": t, "state": "UNKNOWN", "reason": reason, "bids": None, "asks": None}
    if src.last_liveness_ms is None or t - src.last_liveness_ms > liveness_ns:
        return {"t_ns": t, "state": "UNKNOWN", "reason": SILENT, "bids": None, "asks": None}
    bids = [(v[1], v[2]) for _, v in src.book.sorted_bids()[:DEPTH]]
    asks = [(v[1], v[2]) for _, v in src.book.sorted_asks()[:DEPTH]]
    if not bids or not asks:
        return {"t_ns": t, "state": "UNKNOWN", "reason": ONE_SIDED, "bids": None, "asks": None}
    if bk.dec(asks[0][0]) <= bk.dec(bids[0][0]):
        return {"t_ns": t, "state": "UNKNOWN", "reason": CROSSED, "bids": None, "asks": None}
    return {"t_ns": t, "state": "VALID", "reason": None, "bids": bids, "asks": asks}


def sample(events, instants_ns, *, liveness_ns=LIVENESS_NS):
    """Book state at each instant (sorted ascending), from verified events in receipt order.

    ``KrakenSource`` keeps its times in the unit it is given: here nanoseconds of the receipt axis."""
    src = bk.KrakenSource(SYMBOL, DEPTH)
    out, i, instants = [], 0, list(instants_ns)
    if instants != sorted(instants):
        raise ValueError("INSTANTS_NOT_SORTED")
    for ev in events:
        while i < len(instants) and instants[i] < ev["recv_wall_ns"]:
            out.append(_state(src, instants[i], liveness_ns))
            i += 1
        _apply(src, ev)
    while i < len(instants):
        out.append(_state(src, instants[i], liveness_ns))
        i += 1
    counters = dict(sorted(src.counters.items()))
    return out, counters


def read_capture(members):
    """``members`` = bytes of manifest.json, events.jsonl, frames.bin -> (manifest, verified events)."""
    try:
        manifest = json.loads(members["manifest.json"])
    except (KeyError, ValueError):
        raise JournalRefusal("MANIFEST_UNREADABLE") from None
    if not isinstance(manifest, dict) or manifest.get("ws", {}).get("channel") != "book" \
            or manifest.get("ws", {}).get("symbol") != SYMBOL:
        raise JournalRefusal("NOT_A_BOOK_CAPTURE")
    return manifest, verify_journal(manifest, members.get("events.jsonl", b""), members.get("frames.bin", b""))
