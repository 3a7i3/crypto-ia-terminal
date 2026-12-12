"""MEO-OBS-01 O2: observers A01 (STRUCT-OHLC-1), A04 (ACT-GRID-1M-1), A06 (QUAL-SLICE-1)."""

import json

from observability.meo_btc import observers as ob
from observability.meo_btc import report as rp
from observability.operator_api.meo_publications_reader import check_feed

M = 60_000_000_000
W0 = 1_795_834_200_000_000_000


def bar(i, start, n, o=None, h=None, lo=None, c=None, status=None):
    return {"index": i, "start_ns": str(start), "status": status or ("OBSERVED" if n else "OBSERVED_ZERO"),
            "trade_count": n, "open": o, "high": h, "low": lo, "close": c}


def window(start, bars, status="COVERED", count=None, volume="1.5"):
    return {"start_ns": str(start), "end_ns": str(start + 5 * M), "status": status, "bars": bars,
            "totals": None if status != "COVERED" else {"trade_count": count, "volume_base": volume},
            "side_coverage": None if status != "COVERED" else {"known_count": count, "total_count": count}}


def read(start, reason=None, status="COVERED"):
    flow = {"trade_count": 6, "volume_base": "1.5", "buy_volume": "1", "sell_volume": "0.5", "unknown_volume": "0",
            "price_first": "100.0", "price_last": "100.75", "price_change": "0.75", "delta": "0.5",
            "delta_status": "EXACT", "alignment": "ALIGNED", "alignment_reason": None}
    return {"start_ns": str(start), "end_ns": str(start + 5 * M), "status": status, "exclusion_reason": reason,
            **(flow if status == "COVERED" else {"alignment": "UNKNOWN", "alignment_reason": "WINDOW_NOT_COVERED"})}


def fixture():
    pre = window(W0 - 5 * M, [bar(i, W0 - 5 * M + i * M, 1, "1.0", "1.0", "1.0", "1.0") for i in range(5)], count=5)
    w1 = window(W0, [bar(0, W0, 2, "100.0", "101.5", "99.9", "101.0"), bar(1, W0 + M, 0),
                     bar(2, W0 + 2 * M, 3, "101.0", "102.25", "100.5", "100.75"), bar(3, W0 + 3 * M, 0),
                     bar(4, W0 + 4 * M, 1, "100.75", "100.75", "100.75", "100.75")], count=6)
    w2 = window(W0 + 5 * M, [bar(i, W0 + (5 + i) * M, None, status="NOT_COVERED") for i in range(5)],
                status="NOT_COVERED")
    w3 = window(W0 + 10 * M, [bar(i, W0 + (10 + i) * M, 1, "99.0", "99.0", "98.0", "98.5") for i in range(5)],
                count=5)
    report = {"windows": [pre, w1, w2, w3],
              "trade_coverage": {"state": "COVERED_SPANS", "runs": 1, "id_gaps_count": 0, "missing_ids_total": 0,
                                 "time_inversions": 0, "ambiguous_spans_ns": []},
              "transport_continuity": {"spans_ns": [["1", "2"]], "ended_by": None},
              "ledger": {"accepted": 16, "duplicates": 0, "conflicts_count": 0, "counted_in_bars": 16}}
    reading = {"schema": "meo-03-reading/0.1", "rule": {"id": "DESALIGN-1", "version": "1"},
               "windows": [read(W0 - 5 * M, "PRE_SUBSCRIPTION"), read(W0),
                           read(W0 + 5 * M, "NOT_COVERED", "NOT_COVERED"), read(W0 + 10 * M)],
               "quality": {"state": "DEGRADED", "reason_codes": ["PROBATION"]}, "time_basis": "UNATTESTED",
               "admission": {"instrument_admission": "PROBATION"}, "first_desalignment": None, "limits": ["L"]}
    return report, reading


def test_a01_exact_ohlc_without_detector_and_never_across_a_hole():
    report, reading = fixture()
    rows = ob.structure(report, reading)["windows"]
    assert [r["start_ns"] for r in rows] == [str(W0), str(W0 + 5 * M), str(W0 + 10 * M)]  # snapshot window left out
    first, hole, third = rows
    assert (first["open"], first["high"], first["low"], first["close"]) == ("100.0", "102.25", "99.9", "100.75")
    assert first["range"] == "2.35" and first["change"] == "0.75" and first["change_from_previous_close"] is None
    assert hole["open"] is None and hole["reason"] == "WINDOW_NOT_COVERED"  # UNKNOWN is never 0
    assert third["change_from_previous_close"] is None and third["reason"] == "NO_PREVIOUS_COVERED_WINDOW"
    assert set(rows[0]) == {"start_ns", "end_ns", "status", "open", "high", "low", "close", "range", "change",
                            "change_from_previous_close", "reason"}  # no signal, score or pattern field


def test_a04_counts_on_the_fixed_minute_grid():
    report, reading = fixture()
    first, hole, third = ob.activity(report, reading)["windows"]
    assert first["trades_per_minute"] == [2, 0, 3, 0, 1] and first["minutes_without_trade"] == 2
    assert first["busiest_minute_trades"] == 3 and first["mean_trades_per_minute"] == "1.2"
    assert hole["trade_count"] is None and hole["reason"] == "WINDOW_NOT_COVERED"
    assert third["mean_trades_per_minute"] == "1"


def test_a06_states_what_was_captured_and_what_is_missing():
    report, reading = fixture()
    q = ob.quality(report, reading, {"status": "COMPLETED", "frames": 9}, None)
    assert q["window_statuses"] == {"COVERED": 3, "NOT_COVERED": 1}
    assert q["window_exclusions"] == {"KEPT": 2, "NOT_COVERED": 1, "PRE_SUBSCRIPTION": 1}
    assert q["trade_coverage"]["ambiguous_spans"] == 0 and q["state"] == "DEGRADED"
    absent = ob.quality(None, None, {"status": "STOPPED"}, "MEMORY_X")
    assert absent["state"] == "NOT_AVAILABLE" and absent["reason_codes"] == ["MEMORY_X"]


def test_reporter_publishes_one_report_per_observer_with_its_own_producer():
    report, reading = fixture()
    pubs = rp.build(slice_id="S", published_ns=W0, synthetic=False, capture={"status": "COMPLETED", "frames": 9},
                    reading=reading, memory={"reading_sha256": "r"}, failure=None, report=report)
    by = {p["report_id"][-3:]: p for p in pubs}
    assert sorted(by) == ["A01", "A02", "A03", "A04", "A05", "A06", "A07"]
    assert {p["producer"]["family"] for p in pubs} == {"STRUCTURE", "FLOW", "LIQUIDITY", "ACTIVITY", "VOLATILITY",
                                                       "QUALITY", "FLOW_CONTEXT"}
    assert all(p["producer"]["kind"] == "OBSERVER" for p in pubs)
    assert "plus haut 102.25" in by["A01"]["content"]["body"] and "aucune valeur (WINDOW_NOT_COVERED)" in \
        by["A01"]["content"]["body"]
    assert "trades par minute 2 / 0 / 3 / 0 / 1" in by["A04"]["content"]["body"]
    assert any("sans détecteur" in x for x in by["A01"]["limitations"])
    # Determinism: the same inputs give byte-identical publications.
    again = rp.build(slice_id="S", published_ns=W0, synthetic=False, capture={"status": "COMPLETED", "frames": 9},
                     reading=reading, memory={"reading_sha256": "r"}, failure=None, report=report)
    assert [rp.canonical(p) for p in pubs] == [rp.canonical(p) for p in again]


def test_reader_keeps_serving_the_first_real_0_1_report_next_to_0_2():
    legacy = {"schema_version": "cat.meo.expert-publication/0.1", "report_id": "MEO-BTC-X", "nature": "REAL",
              "producer": {"kind": "EXPERT_AGENT", "id": "meo-btc-rapporteur-deterministe/1"}}
    report, reading = fixture()
    pubs = rp.build(slice_id="S", published_ns=W0, synthetic=False, capture={"status": "COMPLETED"},
                    reading=reading, memory=None, failure=None, report=report)
    check_feed({"schema": "cat.meo.publication-feed/0.1", "generated_at": "x", "evidence_kind": "HISTORICAL",
                "retention_days": 7, "originals": [json.dumps(legacy)] + [rp.canonical(p).decode() for p in pubs]})
