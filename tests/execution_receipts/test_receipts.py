"""Reçus d'exécution PAPER : arithmétique (étape 1) et rejeu d'une capture scellée (étape 2). Hors ligne."""
import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from observability.radar_composite import kraken_book_pilot as kbp
from research.execution_receipts import __main__ as cli
from research.execution_receipts import receipts as rc
from research.execution_receipts import replay as rp

BIDS = [("99", "1"), ("98", "2"), ("97", "3")]
ASKS = [("101", "1"), ("102", "2"), ("103", "3")]
S = 1_000_000_000


# --- étape 1 : carnet fictif -------------------------------------------------------------------------

def test_buy_walks_the_asks_best_first_with_exact_average_and_fee():
    r = rc.execute({"side": "BUY", "qty": "2.5"}, BIDS, ASKS, rc.Envelope(), fee_rate="0.004")
    assert r["status"] == rc.FILLED
    assert [lv["taken"] for lv in r["levels"]] == ["1.00000000", "1.50000000"]
    assert Decimal(r["notional_quote"]) == Decimal(254)          # 1×101 + 1.5×102
    assert Decimal(r["avg_price"]) == Decimal("101.6")
    assert Decimal(r["fee_quote"]) == Decimal("1.016")
    assert r["reference"]["mid"] == "100" and r["remainder_unknown"] is None
    assert r["cost_bp"]["slippage_vs_mid"] == "160.00" and r["cost_bp"]["total_vs_mid"] == "200.00"


def test_sell_takes_the_bids():
    r = rc.execute({"side": "SELL", "qty": "1.5"}, BIDS, ASKS, rc.Envelope(), fee_rate="0")
    assert [lv["price"] for lv in r["levels"]] == ["99", "98"]
    assert Decimal(r["avg_price"]) == (Decimal(148) / Decimal("1.5")).quantize(Decimal("1e-10"))


def test_a_second_order_cannot_reuse_the_liquidity_of_the_first():
    env = rc.Envelope()
    a = rc.execute({"side": "SELL", "qty": "2"}, BIDS, ASKS, env, fee_rate="0")
    b = rc.execute({"side": "SELL", "qty": "2"}, BIDS, ASKS, env, fee_rate="0")
    assert [lv["taken"] for lv in a["levels"]] == ["1.00000000", "1.00000000"]
    # Le jumeau voit 99 vide et 98 à moitié pris : il descend jusqu'à 97 (prix moyen moins bon).
    assert [lv["already_taken_by_earlier_orders"] for lv in b["levels"]] == ["1.00000000", "1.00000000", "0"]
    assert [lv["taken"] for lv in b["levels"]] == ["0.00000000", "1.00000000", "1.00000000"]
    assert Decimal(b["avg_price"]) < Decimal(a["avg_price"])


def test_beyond_the_visible_book_the_remainder_is_unknown_never_filled():
    r = rc.execute({"side": "BUY", "qty": "10"}, BIDS, ASKS, rc.Envelope(), fee_rate="0")
    assert r["status"] == rc.PARTIAL and r["filled_qty"] == "6.00000000"
    assert r["remainder_unknown"] == {"qty": "4.00000000"}


def test_when_everything_visible_is_taken_nothing_is_invented():
    env = rc.Envelope()
    rc.execute({"side": "BUY", "qty": "6"}, BIDS, ASKS, env, fee_rate="0")
    r = rc.execute({"side": "BUY", "qty": "1"}, BIDS, ASKS, env, fee_rate="0")
    assert r["status"] == rc.NONE_LEFT and r["avg_price"] is None and r["fee_quote"] == "0"


def test_quote_sized_order():
    r = rc.execute({"side": "BUY", "quote": "300"}, BIDS, ASKS, rc.Envelope(), fee_rate="0")
    assert r["status"] == rc.FILLED
    assert [lv["taken"] for lv in r["levels"]] == ["1.00000000", "1.95098039"]
    assert Decimal(r["notional_quote"]) <= Decimal(305)


def test_envelope_frees_a_price_only_when_it_vanishes_inside_the_visible_window():
    env = rc.Envelope()
    rc.execute({"side": "BUY", "qty": "3"}, BIDS, ASKS, env, fee_rate="0")   # 101 ×1, 102 ×2
    moved = [("102", "2"), ("103", "3"), ("104", "5")]                       # 101 parti, sous la fenêtre
    r = rc.execute({"side": "BUY", "qty": "1"}, BIDS, moved, env, fee_rate="0")
    assert r["envelope_prices_freed"] == []                                   # 101 hors fenêtre : gardé
    assert r["levels"][0]["already_taken_by_earlier_orders"] == "2.00000000"
    gap = [("102", "2"), ("104", "5")]                                        # 103 disparu dans la fenêtre
    r = rc.execute({"side": "BUY", "qty": "0.1"}, BIDS, gap, env, fee_rate="0")
    assert r["envelope_prices_freed"] == ["103"]


@pytest.mark.parametrize("bad", [{"side": "BUY"}, {"side": "BUY", "qty": "1", "quote": "1"},
                                 {"side": "HOLD", "qty": "1"}, {"side": "BUY", "qty": "0"}])
def test_malformed_orders_are_refused(bad):
    with pytest.raises(ValueError):
        rc.execute(bad, BIDS, ASKS, rc.Envelope(), fee_rate="0")


# --- étape 2 : capture scellée ----------------------------------------------------------------------

def _capture(tmp_path, **kw):
    out = tmp_path / "book"
    _p, code = kbp.dry_run(out, **kw)
    assert code == 0
    return out


def _hashes(d):
    return {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in Path(d).iterdir()}


def test_replay_of_a_sealed_capture_gives_one_receipt_per_order_and_leaves_the_capture_untouched(tmp_path):
    cap = _capture(tmp_path)
    before = _hashes(cap)
    members = rp.read_members(cap)
    _m, events = rp.kbr.read_capture(members)
    orders = rp.grid(events, every_s=60, size={"qty": "0.05"}, twins=True, latency_ns=250_000_000)
    rep = rp.replay(members, orders, latency_ms=250, fee_rate="0.004")
    assert rep["verdict"] == rp.VERDICT_REPLAYED and rep["capture"]["evidence_kind"] == "SYNTHETIC"
    assert len(rep["receipts"]) == len(orders) and rep["summary"]["computed"] == len(orders)
    assert rep["summary"]["orders_that_met_liquidity_already_taken"] > 0
    for r in rep["receipts"]:
        assert r["arrival_ns"] - r["decision_ns"] == 250_000_000
    assert _hashes(cap) == before


def test_an_order_before_the_book_is_synced_is_indeterminate(tmp_path):
    cap = _capture(tmp_path)
    members = rp.read_members(cap)
    _m, events = rp.kbr.read_capture(members)
    t0 = events[0]["recv_wall_ns"]
    rep = rp.replay(members, [{"id": "early", "t_ns": t0 - S, "side": "BUY", "qty": "0.1"},
                              {"id": "ok", "t_ns": t0 + 30 * S, "side": "BUY", "qty": "0.1"}],
                    latency_ms=0, fee_rate="0")
    early = next(r for r in rep["receipts"] if r["order_id"] == "early")
    assert early["status"] == rc.INDETERMINATE and early["reason"] == "BOOK_NOT_SYNCED"
    assert early["avg_price"] is None and early["levels"] is None


def test_a_checksum_break_makes_receipts_indeterminate_not_guessed(tmp_path):
    cap = _capture(tmp_path, faults=(("bad_crc", 60_000),))
    members = rp.read_members(cap)
    _m, events = rp.kbr.read_capture(members)
    bad = next(e for e in events if e["kind"] == "ws_message" and b'"type":"update"' in e["payload"]
               and e["recv_wall_ns"] >= events[0]["recv_wall_ns"] + 60 * S)
    orders = [{"id": f"o{i}", "t_ns": bad["recv_wall_ns"] + i, "side": "SELL", "qty": "0.01"} for i in (0, 1)]
    rep = rp.replay(members, orders, latency_ms=0, fee_rate="0")
    reasons = rep["summary"]["indeterminate_reasons"]
    assert reasons and set(reasons) <= {"BOOK_CHECKSUM_MISMATCH", "BOOK_NOT_SYNCED"}


def test_a_tampered_capture_gives_an_indeterminate_slice(tmp_path):
    cap = _capture(tmp_path)
    members = rp.read_members(cap)
    members["frames.bin"] = members["frames.bin"][:-1] + b"x"
    rep = rp.replay(members, [{"id": "a", "t_ns": 0, "side": "BUY", "qty": "1"}], latency_ms=0, fee_rate="0")
    assert rep["verdict"] == rp.VERDICT_UNKNOWN and rep["reason"] == "CAPTURE_REFUSED:FRAMES_SHA256_MISMATCH"
    assert rep["receipts"] == []


def test_cli_writes_once_and_never_overwrites(tmp_path, capsys):
    cap = _capture(tmp_path)
    out = tmp_path / "r.json"
    argv = ["replay", "--capture", str(cap), "--grid-every-s", "120", "--quote", "1000", "--fee-rate", "0.004",
            "--out", str(out)]
    assert cli.main(argv) == 0
    assert "REJOUÉE" in capsys.readouterr().out
    assert json.loads(out.read_text())["schema"] == rp.SCHEMA
    with pytest.raises(FileExistsError):
        cli.main(argv)
