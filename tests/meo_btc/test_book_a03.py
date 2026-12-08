"""É4 V2/V3: Kraken book capture beside the trades slice, offline replay, A03 LIQ-BBO-10S-1 (no network)."""

import hashlib
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

from observability.meo_btc import observers as ob
from observability.meo_btc import report as rp
from observability.meo_btc import slice as sl
from observability.radar_composite import bbo_book as bk
from observability.radar_composite import kraken_book_pilot as kbp
from observability.radar_composite import kraken_book_replay as kbr
from observability.radar_composite import kraken_trade_pilot as ktp

ROOT = Path(__file__).resolve().parents[2]
T0 = 1_796_550_000_000_000_000
QUALIFIED_TRADES_DIGEST = "194fcaeaeb096c0c99c3d2a63115f4b7be9dda88f858e7309346595fba279004"
S = 1_000_000_000


def members(out):
    return {n: (Path(out) / n).read_bytes() for n in ("manifest.json", "events.jsonl", "frames.bin")}


# --- capture ----------------------------------------------------------------------------------------

def test_trades_capture_keeps_its_qualified_digest():
    # The book is a separate module: the MEO-01 code checked by deploy/operator_meo/install.sh is unchanged.
    assert ktp.code_identity()["digest"] == QUALIFIED_TRADES_DIGEST
    assert "kraken_book_pilot.py" not in ktp.CODE_FILES
    assert set(ktp.CODE_FILES) < set(kbp.CODE_FILES)


def test_synthetic_book_capture_is_sealed_and_every_checksum_matches(tmp_path):
    pilot, code = kbp.dry_run(tmp_path / "b")
    assert code == 0 and pilot.stop_code is None and pilot.resyncs == 0
    manifest, events = kbr.read_capture(members(tmp_path / "b"))
    assert manifest["ws"]["channel"] == "book" and manifest["ws"]["depth"] == 10
    assert manifest["evidence_kind"] == "SYNTHETIC" and manifest["code"]["digest"] == kbp.code_identity()["digest"]
    sent = [json.loads(e["payload"]) for e in events if e["kind"] == "sent"]
    assert sent == [kbp.SUBSCRIBE]
    _samples, counters = kbr.sample(events, [])
    assert counters["snapshots"] == 1 and counters["checksum_ok"] == counters["updates"] + 1
    assert "checksum_mismatch" not in counters


def test_bad_checksum_triggers_a_bounded_resync_and_the_replay_marks_the_break(tmp_path):
    pilot, code = kbp.dry_run(tmp_path / "b", faults=(("bad_crc", 60_000),))
    assert code == 0 and pilot.resyncs >= 1
    _m, events = kbr.read_capture(members(tmp_path / "b"))
    purposes = [e.get("purpose") for e in events if e["kind"] == "sent"]
    assert purposes[:3] == ["subscribe", "resync_unsubscribe", "resync_subscribe"]
    bad = next(e for e in events if e["kind"] == "ws_message" and b'"type":"update"' in e["payload"]
               and e["recv_wall_ns"] >= events[0]["recv_wall_ns"] + 60 * S)
    t = bad["recv_wall_ns"]
    out, counters = kbr.sample(events, [t, t + 1])
    assert counters["checksum_mismatch"] >= 1 and counters["snapshots"] >= 2
    assert {s["reason"] for s in out} <= {kbr.LOST["CHECKSUM_MISMATCH"], None}
    assert any(s["state"] == "UNKNOWN" and s["reason"] == "BOOK_CHECKSUM_MISMATCH" for s in out)


def test_resync_budget_is_bounded(tmp_path):
    faults = tuple(("bad_crc", 30_000 * k) for k in range(1, 8))
    pilot, code = kbp.dry_run(tmp_path / "b", faults=faults)
    assert code == 2 and pilot.stop_code == "BOOK_RESYNC_BUDGET_EXHAUSTED" and pilot.resyncs == kbp.MAX_RESYNCS + 1
    kbr.read_capture(members(tmp_path / "b"))  # still sealed and verifiable


def test_closed_connection_stops_and_later_instants_are_unknown(tmp_path):
    pilot, code = kbp.dry_run(tmp_path / "b", faults=(("close", 300_000),))
    assert code == 2 and pilot.stop_code == "WS_CLOSED_KRAKEN"
    _m, events = kbr.read_capture(members(tmp_path / "b"))
    start = events[0]["recv_wall_ns"]
    out, _ = kbr.sample(events, [start + 200 * S, start + 400 * S])
    assert out[0]["state"] == "VALID" and out[1] == {"t_ns": start + 400 * S, "state": "UNKNOWN",
                                                      "reason": "BOOK_DISCONNECTED", "bids": None, "asks": None}


def test_run_needs_token_and_matching_digest(tmp_path, capsys):
    assert kbp.main(["run", "--out", str(tmp_path / "x"), "--code-sha256", "0" * 64,
                     "--confirm-public-collection", kbp.CONFIRM_TOKEN]) == 4
    assert kbp.main(["run", "--out", str(tmp_path / "x"), "--code-sha256", kbp.code_identity()["digest"],
                     "--confirm-public-collection", "MEO01-TRADES"]) == 4
    assert not (tmp_path / "x").exists()


# --- replay -----------------------------------------------------------------------------------------

def _ev(seq, t, kind, payload=b"", **extra):
    return {"seq": seq, "venue": "kraken", "kind": kind, "recv_wall_ns": t, "recv_mono_ns": t,
            "payload": payload, **extra}


def _book_msg(typ, bids, asks, checksum=None):
    b, a = bk._Book(), bk._Book()
    for p, q in bids:
        b.set_level("bid", p, q)
    for p, q in asks:
        a.set_level("ask", p, q)
    return _book_frame(typ, bids, asks, checksum)


def _book_frame(typ, bids, asks, checksum):
    lv = lambda rows: "[" + ",".join('{"price":%s,"qty":%s}' % r for r in rows) + "]"  # noqa: E731
    return ('{"channel":"book","type":"%s","data":[{"symbol":"BTC/USDT","bids":%s,"asks":%s,"checksum":%d}]}'
            % (typ, lv(bids), lv(asks), checksum)).encode()


def _crc(bids, asks):
    return bk.kraken_checksum(sorted(asks, key=lambda r: Fraction(r[0])), sorted(bids, key=lambda r: -Fraction(r[0])))


def test_v04_snapshot_values_are_exact():
    bids, asks = [("99", "3")], [("101", "1")]
    events = [_ev(1, 0, "ws_open"), _ev(2, 10, "ws_message", _book_msg("snapshot", bids, asks, _crc(bids, asks)),
                                         opcode=1)]
    out, _ = kbr.sample(events, [10, 11])
    assert out[0]["state"] == "VALID" and out[0]["bids"] == [("99", "3")]
    v = ob.book_values(out[0]["bids"], out[0]["asks"])
    assert (v["mid"], v["spread_bps_exact"], v["depth_imbalance"], v["weighted_mid"]) == ("100", 200, "0.5", "100.5")


def test_v05_repeated_level_zero_removal_and_truncation_then_crc():
    snap_b = [(f"{100 - i}", "1") for i in range(10)]
    snap_a = [(f"{101 + i}", "1") for i in range(10)]
    # Update: same level twice (last wins), one removal (qty 0), one new best bid that pushes level 10 out.
    final_b = [("100.5", "2")] + [("100", "5")] + [(f"{100 - i}", "1") for i in range(2, 10)]
    final_b = sorted(final_b, key=lambda r: -Fraction(r[0]))[:10]
    upd_b = [("100", "4"), ("100", "5"), ("99", "0"), ("100.5", "2")]
    events = [_ev(1, 0, "ws_open"),
              _ev(2, 10, "ws_message", _book_frame("snapshot", snap_b, snap_a, _crc(snap_b, snap_a)), opcode=1),
              _ev(3, 20, "ws_message", _book_frame("update", upd_b, [], _crc(final_b, snap_a)), opcode=1)]
    out, counters = kbr.sample(events, [20])
    assert counters["checksum_ok"] == 2 and out[0]["state"] == "VALID"
    assert out[0]["bids"][0] == ("100.5", "2") and ("99", "1") not in out[0]["bids"] and len(out[0]["bids"]) == 10


def test_v07_silence_is_strictly_above_two_seconds():
    bids, asks = [("99", "3")], [("101", "1")]
    p = 1_000 * 1_000_000
    events = [_ev(1, 0, "ws_open"), _ev(2, p, "ws_message", _book_msg("snapshot", bids, asks, _crc(bids, asks)), opcode=1)]
    out, _ = kbr.sample(events, [p + kbr.LIVENESS_NS, p + kbr.LIVENESS_NS + 1])
    assert out[0]["state"] == "VALID" and out[1]["reason"] == "TRANSPORT_SILENT_2S"


def test_crossed_book_and_instant_before_any_event_are_unknown():
    bids, asks = [("101", "1")], [("101", "2")]
    events = [_ev(1, 5, "ws_open"), _ev(2, 10, "ws_message", _book_msg("snapshot", bids, asks, _crc(bids, asks)), opcode=1)]
    out, _ = kbr.sample(events, [1, 10])
    assert out[0]["reason"] == "BOOK_NOT_SYNCED" and out[1]["reason"] == "BOOK_CROSSED_OR_LOCKED"


def test_a_later_event_never_improves_an_earlier_instant():
    bids, asks = [("99", "3")], [("101", "1")]
    events = [_ev(1, 0, "ws_open"), _ev(2, 50, "ws_message", _book_msg("snapshot", bids, asks, _crc(bids, asks)), opcode=1)]
    out, _ = kbr.sample(events, [49, 50])
    assert out[0]["state"] == "UNKNOWN" and out[1]["state"] == "VALID"


def test_journal_tampering_is_refused(tmp_path):
    kbp.dry_run(tmp_path / "b", capture_ms=30_000)
    m = members(tmp_path / "b")
    m["frames.bin"] = m["frames.bin"][:-1] + b"X"
    with pytest.raises(kbr.JournalRefusal, match="FRAMES_SHA256_MISMATCH"):
        kbr.read_capture(m)
    m = members(tmp_path / "b")
    m["manifest.json"] = m["manifest.json"].replace(b'"channel": "book"', b'"channel": "trade"')
    with pytest.raises(kbr.JournalRefusal, match="NOT_A_BOOK_CAPTURE"):
        kbr.read_capture(m)


# --- A03 --------------------------------------------------------------------------------------------

def _window(start):
    return ({"start_ns": str(start), "end_ns": str(start + 300 * S), "status": "COVERED", "bars": []},
            {"start_ns": str(start), "exclusion_reason": None})


def _valid(t, bid="99", ask="101", qb="3", qa="1"):
    return {"t_ns": t, "state": "VALID", "reason": None, "bids": [(bid, qb)], "asks": [(ask, qa)]}


def test_a03_window_summary_median_and_close_values():
    w, r = _window(T0)
    report, reading = {"windows": [w]}, {"windows": [r]}
    inst = ob.liquidity_instants(report, reading)
    assert len(inst) == 30 and inst[0] == T0 + 10 * S and inst[-1] == T0 + 300 * S
    samples = {t: _valid(t) for t in inst}
    samples[inst[0]] = _valid(inst[0], ask="102")      # spread 300 bps at mid 100.5 → 298.507462686567…
    samples[inst[1]] = {"t_ns": inst[1], "state": "UNKNOWN", "reason": "TRANSPORT_SILENT_2S", "bids": None, "asks": None}
    row = ob.liquidity(report, reading, samples, None)["windows"][0]
    assert row["samples_valid"] == 29 and row["unknown_samples"] == {"TRANSPORT_SILENT_2S": 1}
    assert row["spread_bps_min"] == "200" and row["spread_bps_median"] == "200"
    assert row["spread_bps_max"] == "298.507462686567"
    assert (row["close_mid"], row["close_spread_bps"], row["close_depth_imbalance"], row["close_weighted_mid"]) == \
        ("100", "200", "0.5", "100.5")
    assert row["close_bid_depth"] == "3" and row["reason"] is None


def test_a03_even_median_is_exact_then_rounded_once():
    assert ob._median([Fraction(1), Fraction(2)]) == Fraction(3, 2)
    assert ob._rounded(ob._median([Fraction(1, 3), Fraction(1, 3)])) == "0.333333333333"


def test_a03_unknown_close_and_no_book_never_become_zero():
    w, r = _window(T0)
    report, reading = {"windows": [w]}, {"windows": [r]}
    inst = ob.liquidity_instants(report, reading)
    samples = {t: _valid(t) for t in inst[:-1]}
    row = ob.liquidity(report, reading, samples, None)["windows"][0]
    assert row["close_mid"] is None and row["reason"] == "CLOSE_SAMPLE_UNKNOWN:SAMPLE_ABSENT"
    none = ob.liquidity(report, reading, None, "BOOK_CAPTURE_FAILED")["windows"][0]
    assert none["samples_valid"] is None and none["spread_bps_median"] is None
    assert none["reason"] == "BOOK_CAPTURE_FAILED" and none["unknown_samples"] == {"BOOK_CAPTURE_FAILED": 30}
    allbad = ob.liquidity(report, reading, {t: {"t_ns": t, "state": "UNKNOWN", "reason": "BOOK_NOT_SYNCED",
                                                 "bids": None, "asks": None} for t in inst}, None)["windows"][0]
    assert allbad["samples_valid"] == 0 and allbad["reason"] == "NO_VALID_SAMPLE:BOOK_NOT_SYNCED"


def test_v08_book_absent_does_not_change_trade_observers():
    from tests.meo_btc.test_observers import W0, fixture
    report, reading = fixture()
    kw = dict(slice_id="S", published_ns=W0, synthetic=False, capture={"status": "COMPLETED", "frames": 9},
              reading=reading, memory={"reading_sha256": "r"}, failure=None, report=report)
    without = {p["report_id"][-3:]: p for p in rp.build(**kw)}
    disabled = {p["report_id"][-3:]: p for p in rp.build(**kw, book=None)}
    failed = {p["report_id"][-3:]: p for p in rp.build(**kw, book={"capture": {"status": "FAILED"}, "samples": None,
                                                                  "reason": "BOOK_CAPTURE_FAILED"})}
    for code in ("A01", "A02", "A04", "A05", "A06"):
        assert without[code] == disabled[code] == failed[code]
    assert failed["A03"]["facts"]["windows_with_values"] == 0
    assert set(failed["A03"]["facts"]["unknown_reasons"]) == {"BOOK_CAPTURE_FAILED"}
    assert "aucun carnet (BOOK_CAPTURE_FAILED)" in failed["A03"]["content"]["body"]
    assert set(without["A03"]["facts"]["unknown_reasons"]) == {"BOOK_NOT_CAPTURED"}


# --- slice ------------------------------------------------------------------------------------------

@pytest.fixture
def base(tmp_path):
    b = tmp_path / "meo"
    b.mkdir(mode=0o755)
    return b


def clock(*values):
    it = iter(values)
    return lambda: next(it)


def test_slice_with_book_publishes_a03_values_and_ledgers_book_digests(base):
    entry = sl.run_slice(base, synthetic=True, now_ns=clock(T0, T0 + 1))
    sid = entry["slice_id"]
    book_dir = base / "captures" / sid[:8] / f"{sid}-book"
    assert entry["book"]["status"] == "COMPLETED"
    assert entry["book"]["frames_sha256"] == hashlib.sha256((book_dir / "frames.bin").read_bytes()).hexdigest()
    assert entry["book"]["code_digest"] == kbp.code_identity()["digest"]
    pub = json.loads((base / "publications" / "items" / f"MEO-BTC-{sid}-A03.json").read_text())
    assert pub["producer"]["family"] == "LIQUIDITY" and pub["facts"]["windows_with_values"] >= 1
    assert "/30 échantillons valides" in pub["content"]["body"]
    # The trades capture directory is the qualified one, untouched by the book.
    assert sorted(p.name for p in (base / "captures" / sid[:8] / sid).iterdir()) == \
        ["events.jsonl", "frames.bin", "manifest.json"]


def test_book_can_be_turned_off_without_touching_trades(base, monkeypatch):
    monkeypatch.setenv("MEO_BOOK", "0")
    entry = sl.run_slice(base, synthetic=True, now_ns=clock(T0, T0 + 1))
    assert entry["book"] == {"status": "DISABLED"} and entry["failure"] is None
    assert not (base / "captures" / entry["slice_id"][:8] / f"{entry['slice_id']}-book").exists()
    pub = json.loads((base / "publications" / "items" / f"MEO-BTC-{entry['slice_id']}-A03.json").read_text())
    assert pub["facts"]["unknown_reasons"] and set(pub["facts"]["unknown_reasons"]) == {"BOOK_NOT_CAPTURED"}


def test_real_mode_child_process_is_waited_and_its_seal_read(tmp_path, monkeypatch):
    out = tmp_path / "day" / "S-book"
    out.parent.mkdir()
    proc = subprocess.Popen([sys.executable, "-B", "-m", "observability.radar_composite.kraken_book_pilot", "dry-run",
                             "--out", str(out)], cwd=str(ROOT), stdout=subprocess.DEVNULL)
    facts = sl._finish_book(proc, out, synthetic=False, start_ns=T0)
    assert facts["status"] == "COMPLETED" and facts["exit_code"] == 0 and facts["frames"] > 0
    kbr.read_capture(members(out))


def test_real_mode_child_that_overruns_is_terminated(tmp_path, monkeypatch):
    monkeypatch.setattr(sl, "BOOK_GRACE_S", 0.2)
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    facts = sl._finish_book(proc, tmp_path / "absent", synthetic=False, start_ns=T0)
    assert facts["status"] == "FAILED" and facts["frames"] is None
    assert proc.poll() is not None


def test_real_mode_starts_the_child_with_its_own_token_and_digest(tmp_path, monkeypatch):
    seen = {}

    class FakePopen:
        def __init__(self, args, **kw):
            seen.update(args=args, kw=kw)
    monkeypatch.setattr(sl.subprocess, "Popen", FakePopen)
    sl._start_book(tmp_path / "S-book", synthetic=False)
    args = seen["args"]
    assert args[1:6] == ["-B", "-s", "-E", "-m", "observability.radar_composite.kraken_book_pilot"]
    assert args[args.index("--code-sha256") + 1] == kbp.code_identity()["digest"]
    assert args[args.index("--confirm-public-collection") + 1] == "MEO-BOOK"
    assert seen["kw"]["cwd"] == str(ROOT)


def test_feed_size_fits_every_reader_cap():
    from observability.operator_api import meo_publications_reader as mr
    web = (ROOT / "frontend/src/lib/meoPublication.ts").read_text()
    assert sl.FEED_MAX == 480 and mr.MAX_ORIGINALS == 500 and "const MAX_REPORTS = 500;" in web
    assert sl.FEED_MAX % 6 == 0  # whole slices of six observers


def test_raw_book_is_purged_after_two_days_and_trades_after_seven(base):
    day = 86_400 * S
    for name in ("20261130", "20261205", "20261207"):
        d = base / "captures" / name
        (d / f"{name}T000000Z").mkdir(parents=True)
        (d / f"{name}T000000Z-book").mkdir()
        (d / f"{name}T000000Z-book" / "frames.bin").write_bytes(b"x")
    (base / "memory").mkdir(exist_ok=True)
    (base / "publications").mkdir(exist_ok=True)
    now = 1_796_688_000 * S  # 2026-12-08T00:00:00Z
    assert now // day * day == now
    removed = sl.purge(base, now_ns=now)
    assert removed == ["captures/20261130", "captures/20261205/20261205T000000Z-book"]
    assert (base / "captures" / "20261205" / "20261205T000000Z").is_dir()          # trades kept 7 days
    assert (base / "captures" / "20261207" / "20261207T000000Z-book").is_dir()     # book kept 2 days
    reasons = [e["reason"] for e in (json.loads(line) for line in (base / "ledger.jsonl").read_text().splitlines())]
    assert reasons == ["RETENTION_7_DAYS", "BOOK_RETENTION_2_DAYS"]


def test_published_reports_are_deleted_after_seven_days(base):
    # Decision Mathieu 2026-12-08: reports auto-delete after a set time (7 days, like the captures).
    items = base / "publications" / "items"
    items.mkdir(parents=True, exist_ok=True)
    (base / "memory").mkdir(exist_ok=True)
    (base / "captures").mkdir(exist_ok=True)
    for name in ("MEO-BTC-20261130T235959Z-A01.json", "MEO-BTC-20261201T000000Z-A05.json",
                 "MEO-BTC-20261207T102448Z-A03.json", "notes.json", ".tmp-MEO-BTC-20261101T000000Z-A01.json"):
        (items / name).write_text("{}")
    (items / "MEO-BTC-20261129T000000Z-A02.json").symlink_to(items / "notes.json")
    now = 1_796_688_000 * S  # 2026-12-08T00:00:00Z → cutoff day 20261201
    removed = sl.purge(base, now_ns=now)
    assert removed == ["publications/items/MEO-BTC-20261130T235959Z-A01.json"]
    left = sorted(p.name for p in items.iterdir())
    assert left == [".tmp-MEO-BTC-20261101T000000Z-A01.json", "MEO-BTC-20261129T000000Z-A02.json",
                    "MEO-BTC-20261201T000000Z-A05.json", "MEO-BTC-20261207T102448Z-A03.json", "notes.json"]
    last = json.loads((base / "ledger.jsonl").read_text().splitlines()[-1])
    assert last["type"] == "PURGE" and last["reason"] == "REPORT_RETENTION_7_DAYS"
    assert last["removed"] == removed
    assert sl.purge(base, now_ns=now) == []  # idempotent, no empty ledger line
