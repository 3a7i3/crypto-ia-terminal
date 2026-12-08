"""MEO-LIVE-01 L1+L2: display-only tap over the slice being captured, and its GET route (synthetic venue)."""

import ast
import hashlib
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observability.meo_live import tap as lt
from observability.operator_api import app as api_app
from observability.operator_api.meo_live_reader import check_live
from observability.radar_composite import bbo_book
from observability.radar_composite import kraken_trade_pilot as ktp

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def sealed(tmp_path_factory):
    """One sealed synthetic slice from the real pilot code (fake Kraken, fake clock)."""
    out = tmp_path_factory.mktemp("cap") / "out"
    ktp.dry_run(out, capture_ms=30_000)
    return out


def growing(base, sealed, sid, lines, *, status="RUNNING"):
    """A slice as the collector writes it: the first ``lines`` events, all frames, manifest ``status``."""
    d = base / "captures" / sid[:8] / sid
    d.mkdir(parents=True, exist_ok=True)
    events = (sealed / "events.jsonl").read_bytes().splitlines(keepends=True)
    (d / "events.jsonl").write_bytes(b"".join(events[:lines]))
    shutil.copyfile(sealed / "frames.bin", d / "frames.bin")
    manifest = json.loads((sealed / "manifest.json").read_text())
    manifest["status"] = status
    (d / "manifest.json").write_text(json.dumps(manifest))
    return d, events


def recv_ns(events, n):
    """Receipt time of the last Kraken text frame among the first ``n`` events."""
    return max(ev["recv_wall_ns"] for ev in map(json.loads, events[:n])
               if ev["kind"] == "ws_message" and ev.get("opcode") == 1)


def test_follows_the_slice_line_by_line_and_never_consumes_a_partial_line(tmp_path, sealed):
    d, events = growing(tmp_path, sealed, "20261206T200000Z", 12)
    now = recv_ns(events, 12) + 1_000_000_000
    tap = lt.Tap(tmp_path, now_ns=lambda: now)
    tap.tick()
    first = json.loads((tmp_path / "live" / "trades.json").read_text())
    assert first["state"] == "RECEIVING" and first["state_reason"] is None
    assert first["label"] == "LIVE · brut, non analysé" and first["nature"] == "LIVE_RAW"
    assert first["evidence_kind"] == "SYNTHETIC"
    seen = len(first["trades"])
    # A line still being written (no newline) is left for the next tick.
    with open(d / "events.jsonl", "ab") as fh:
        fh.write(events[12][:-5])
    tap.tick()
    assert tap.counts["refused_frames"] == 0 and len(tap.trades) == seen
    with open(d / "events.jsonl", "ab") as fh:
        fh.write(events[12][-5:] + b"".join(events[13:]))
    tap.tick()
    doc = json.loads((tmp_path / "live" / "trades.json").read_text())
    assert len(doc["trades"]) > seen and doc["counts"]["refused_frames"] == 0
    ids = [int(t["trade_id"]) for t in doc["trades"]]
    assert ids == sorted(ids, reverse=True) and len(ids) <= lt.MAX_TRADES
    check_live(doc)


def test_minutes_are_exact_decimal_sums_of_the_kraken_text(tmp_path, sealed):
    _d, events = growing(tmp_path, sealed, "20261206T200000Z", 10_000)
    tap = lt.Tap(tmp_path, now_ns=lambda: recv_ns(events, 10_000))
    tap.tick()
    doc = json.loads((tmp_path / "live" / "trades.json").read_text())
    from decimal import Decimal
    for m in doc["minutes"]:
        mine = [t for t in tap.trades.values() if t["time"].startswith(m["minute"][:16])]
        assert m["trades"] == len(mine)
        assert Decimal(m["buy_qty"]) == sum((Decimal(t["qty"]) for t in mine if t["side"] == "buy"), Decimal(0))
        assert m["high"] == max((t["price"] for t in mine), key=Decimal)
        assert m["close"] == max(mine, key=lambda t: int(t["trade_id"]))["price"]
    # Prices are the exact text received, never a float rendering.
    assert all("e" not in t["price"].lower() for t in doc["trades"])
    # Minutes before the first live update come from the subscription snapshot: marked partial.
    assert doc["minutes"][0]["partial"] is True


def test_states_are_explicit_never_an_empty_tape(tmp_path, sealed):
    tap = lt.Tap(tmp_path, now_ns=lambda: 0)
    (tmp_path / "captures").mkdir()
    tap.tick()
    assert tap.document(0)["state_reason"] == "NO_CAPTURE"
    _d, events = growing(tmp_path, sealed, "20261206T200000Z", 10_000)
    last = recv_ns(events, 10_000)
    tap.step()
    assert tap.state(last + 2_000_000_000)[0] == "RECEIVING"
    assert tap.state(last + 11_000_000_000) == ("INTERRUPTED", "SILENT", last)
    growing(tmp_path, sealed, "20261206T200000Z", 10_000, status="COMPLETED")
    tap.step()
    assert tap.state(last + 1)[:2] == ("INTERRUPTED", "SLICE_SEALED")


def test_next_slice_snapshot_is_deduplicated(tmp_path, sealed):
    _d, events = growing(tmp_path, sealed, "20261206T200000Z", 10_000, status="COMPLETED")
    tap = lt.Tap(tmp_path, now_ns=lambda: recv_ns(events, 10_000))
    tap.tick()
    total = tap.counts["trades_seen"]
    growing(tmp_path, sealed, "20261206T201500Z", 10_000)  # same trades again (the new slice's snapshot)
    tap.tick()
    assert tap.slice.name == "20261206T201500Z"
    assert tap.counts["trades_seen"] == total and tap.counts["duplicates"] == total


def test_a_frame_whose_bytes_do_not_match_its_hash_is_refused(tmp_path, sealed):
    d, events = growing(tmp_path, sealed, "20261206T200000Z", 10_000)
    raw = bytearray((d / "frames.bin").read_bytes())
    frame = next(ev for ev in map(json.loads, events) if ev["kind"] == "ws_message" and ev["bytes"] > 50)
    raw[frame["offset"] + 20] ^= 1
    (d / "frames.bin").write_bytes(bytes(raw))
    tap = lt.Tap(tmp_path, now_ns=lambda: recv_ns(events, 10_000))
    tap.tick()
    assert tap.counts["refused_frames"] >= 1


def test_the_tap_never_modifies_the_capture(tmp_path, sealed):
    d, events = growing(tmp_path, sealed, "20261206T200000Z", 10_000)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()}
    lt.Tap(tmp_path, now_ns=lambda: recv_ns(events, 10_000)).tick()
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()} == before


def test_route_serves_the_tape_and_types_every_failure(tmp_path, sealed, monkeypatch):
    monkeypatch.delenv("OPERATOR_MEO_LIVE_PATH", raising=False)
    _d, events = growing(tmp_path, sealed, "20261206T200000Z", 10_000)
    now = recv_ns(events, 10_000)
    lt.Tap(tmp_path, now_ns=lambda: now).tick()
    path = tmp_path / "live" / "trades.json"
    client = TestClient(api_app.app)
    try:
        api_app.configure_meo_live_reader(None)
        assert client.get("/api/operator/v1/meo/live").json() == {"error_code": "MEO_LIVE_NOT_CONFIGURED"}
        api_app.configure_meo_live_reader(str(path), now=lambda: now / 1e9 + 3)
        r = client.get("/api/operator/v1/meo/live")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert r.json()["state"] == "RECEIVING" and r.json()["trades"]
        api_app.configure_meo_live_reader(str(path), now=lambda: now / 1e9 + 11)
        r = client.get("/api/operator/v1/meo/live")
        assert r.status_code == 503 and r.json() == {"error_code": "MEO_LIVE_STALE"}
        doc = json.loads(path.read_text())
        doc["trades"][0]["price"] = 1.5
        path.write_text(json.dumps(doc))
        api_app.configure_meo_live_reader(str(path), now=lambda: now / 1e9)
        assert client.get("/api/operator/v1/meo/live").json() == {"error_code": "MEO_LIVE_INVALID_SCHEMA"}
        api_app.configure_meo_live_reader(str(tmp_path / "absent.json"))
        assert client.get("/api/operator/v1/meo/live").json() == {"error_code": "MEO_LIVE_MISSING"}
        assert client.post("/api/operator/v1/meo/live").status_code == 405
    finally:
        api_app.configure_meo_live_reader(None)


def test_live_is_never_an_input_of_a_report():
    """B02 v0.2 refuses LIVE input for the expert: the live package stays standard-library only, and
    no module that reports, reads or remembers may import it."""
    allowed = {"__future__", "argparse", "datetime", "decimal", "hashlib", "json", "os", "pathlib", "re", "signal",
               "stat", "sys", "time", "fractions", "itertools", "zlib"}
    for p in (ROOT / "observability/meo_live").glob("*.py"):
        for n in ast.walk(ast.parse(p.read_text())):
            if isinstance(n, ast.Import):
                assert {a.name for a in n.names} <= allowed, p
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                assert n.module in allowed, (p, n.module)
    for pkg in ("meo_btc", "meo_memory", "market_flow", "radar_composite"):
        for p in (ROOT / "observability" / pkg).rglob("*.py"):
            assert "meo_live" not in p.read_text(), p
    assert "meo_live" not in (ROOT / "observability/meo_trades_replay.py").read_text()


# --- MEO-LIVE observers (schema 0.2): direct A01–A06, display only ---------------------------------------------



def _frame(typ, bids, asks, checksum):
    return json.dumps({"channel": "book", "type": typ, "data": [{
        "symbol": "BTC/USDT", "checksum": checksum,
        "bids": [{"price": p, "qty": q} for p, q in bids], "asks": [{"price": p, "qty": q} for p, q in asks]}]}).encode()


def test_live_book_checksum_matches_the_reference_and_values_are_exact():
    bids = [("100.0", "2.0"), ("99.5", "1.0")]
    asks = [("100.5", "1.0"), ("101.0", "3.0")]
    ref = bbo_book.kraken_checksum(sorted(asks, key=lambda x: float(x[0])), sorted(bids, key=lambda x: -float(x[0])))
    assert lt.book_checksum(asks, bids) == ref
    book = lt.LiveBook()
    book.event("ws_message", _frame("snapshot", bids, asks, ref), 1_000)
    v = book.values(1_000)
    assert v["reason"] is None and v["bid"] == "100.0" and v["ask"] == "100.5"
    assert v["mid"] == "100.25" and v["depth_imbalance"] == "-0.142857142857"
    assert v["bid_depth"] == "3" and v["ask_depth"] == "4"
    assert book.values(1_000 + 3 * 10**9)["reason"] == "TRANSPORT_SILENT_2S"


def test_live_book_is_lost_on_a_bad_checksum_and_ignores_updates_until_resynced():
    bids, asks = [("100.0", "2.0")], [("100.5", "1.0")]
    book = lt.LiveBook()
    book.event("ws_message", _frame("snapshot", bids, asks, lt.book_checksum(asks, bids)), 1)
    book.event("ws_message", _frame("update", [("100.0", "1.0")], [], 12345), 2)
    assert book.values(2)["reason"] == "BOOK_CHECKSUM_MISMATCH" and book.counts["checksum_mismatch"] == 1
    book.event("ws_message", _frame("update", [("100.0", "1.0")], [], lt.book_checksum(asks, [("100.0", "1.0")])), 3)
    assert book.values(3)["reason"] == "BOOK_CHECKSUM_MISMATCH"
    book.event("ws_close", b"", 4)
    assert book.values(4)["reason"] == "BOOK_DISCONNECTED"


def test_document_carries_the_six_observers_and_says_why_a_value_is_missing(tmp_path, sealed):
    growing(tmp_path, sealed, "20261128T024534Z", 10_000)
    tap = lt.Tap(tmp_path)
    tap.step()
    doc = tap.document(tap.now_ns() if hasattr(tap, "now_ns") else 0)
    check_live(doc)
    obs = doc["observers"]
    assert set(obs) == {"minute", "A01", "A02", "A03", "A04", "A05", "A06"}
    assert obs["A03"]["reason"] == "NO_BOOK_CAPTURE" and obs["A03"]["mid"] is None
    assert obs["A06"]["book_state"] == "INTERRUPTED"
    for oid in ("A01", "A02", "A03", "A04", "A05", "A06"):
        assert "reason" in obs[oid]
    if obs["A01"]["reason"] is None:
        assert obs["A02"]["delta"] is not None


def test_reader_accepts_schema_01_without_observers_and_refuses_02_without_them(tmp_path, sealed):
    growing(tmp_path, sealed, "20261128T024534Z", 10_000)
    tap = lt.Tap(tmp_path)
    tap.step()
    doc = tap.document(0)
    old = {k: v for k, v in doc.items() if k != "observers"}
    check_live({**old, "schema": "cat.meo.live-trades/0.1"})
    with pytest.raises(ValueError):
        check_live(old)
    with pytest.raises(ValueError):
        check_live({**doc, "observers": {**doc["observers"], "A07": {"reason": None}}})
    with pytest.raises(ValueError):
        check_live({**doc, "observers": {**doc["observers"], "A05": {"realized_variance": 0.5, "reason": None}}})
