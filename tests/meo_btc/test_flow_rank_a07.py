"""A07 FLOW-RANK-1 (plan F1, GO 2026-12-12 00:34Z): rank of each kept window among earlier recorded windows."""

import json

import pytest

from observability.meo_btc import observers as ob
from observability.meo_btc import report as rp
from observability.meo_btc import slice as sl

W = 300 * 10**9
H0 = 1_796_000_000_000_000_000


def _row(k, volume="1", trades="10", delta="0.5", imb="0.1", spread="0.2"):
    start = H0 + k * W
    return {"start_ns": str(start), "end_ns": str(start + W), "volume_base": volume, "trade_count": trades,
            "mean_trade_size": None if volume is None else str(ob._rounded(ob.Fraction(volume) / int(trades))),
            "delta": delta, "close_depth_imbalance": imb, "spread_bps_median": spread}


def test_history_too_short_is_unknown_never_a_rank():
    history = [_row(k) for k in range(ob.RANK_MIN_HISTORY - 1)]
    out = ob.flow_rank([_row(100, volume="9")], history)
    (w,) = out["windows"]
    assert w["known"] is None and w["reason"] == "HISTORY_TOO_SHORT"
    r = w["ranks"]["volume_base"]
    assert r["value"] == "9" and r["24h"] == {"rank_pct": None, "population": 35, "reason": "HISTORY_TOO_SHORT"}


def test_rank_counts_below_plus_half_equal_and_rounds_once():
    # 40 windows: volumes 1..40, then the current window equals 10 → (9 + 0.5) / 40 = 23.75 % → 23.8 (half even)
    history = [_row(k, volume=str(k + 1)) for k in range(40)]
    (w,) = ob.flow_rank([_row(50, volume="10")], history)["windows"]
    r = w["ranks"]["volume_base"]
    assert r["24h"] == {"rank_pct": "23.8", "population": 40, "reason": None}
    assert r["7d"] == r["24h"]
    assert w["known"] is True and w["reason"] is None
    # constant values everywhere: every window equal → 50 %
    assert w["ranks"]["trade_count"]["24h"]["rank_pct"] == "50"


def test_only_earlier_windows_within_the_horizon_are_compared():
    old = [_row(k - 400, volume="100") for k in range(40)]          # > 24 h before, < 7 d
    recent = [_row(k, volume="1") for k in range(40)]
    future = [_row(k + 1000, volume="0") for k in range(40)]        # after the window: never compared
    (w,) = ob.flow_rank([_row(200, volume="50")], old + recent + future)["windows"]
    r = w["ranks"]["volume_base"]
    assert r["24h"] == {"rank_pct": "100", "population": 40, "reason": None}
    assert r["7d"] == {"rank_pct": "50", "population": 80, "reason": None}


def test_unknown_values_stay_unknown_and_are_never_ranked():
    history = [_row(k) for k in range(40)] + [_row(40, delta=None, imb=None)]
    (w,) = ob.flow_rank([_row(60, delta=None, imb=None, spread=None)], history)["windows"]
    for metric in ("delta", "close_depth_imbalance", "spread_bps_median"):
        assert w["ranks"][metric]["value"] is None and w["ranks"][metric]["24h"]["reason"] == "VALUE_UNKNOWN"
    assert w["ranks"]["delta"]["24h"]["population"] is None
    assert w["known"] is True  # volume, trades and size still ranked


def test_flow_rows_keep_only_the_a02_population_and_exact_delta():
    reading = {"windows": [
        {"start_ns": "1", "end_ns": "2", "status": "COVERED", "exclusion_reason": None, "trade_count": 4,
         "volume_base": "0.3", "delta": "0.1", "delta_status": "EXACT"},
        {"start_ns": "2", "end_ns": "3", "status": "COVERED", "exclusion_reason": None, "trade_count": 3,
         "volume_base": "0.3", "delta": None, "delta_status": "PARTIAL_UNKNOWN_SIDE"},
        {"start_ns": "0", "end_ns": "1", "status": "COVERED", "exclusion_reason": "PRE_SUBSCRIPTION"},
    ]}
    rows = ob.flow_rows(reading, {"windows": [{"start_ns": "1", "close_depth_imbalance": "-0.2",
                                               "spread_bps_median": "0.13"}]})
    assert [r["start_ns"] for r in rows] == ["1", "2"]
    assert rows[0] | {} == {"start_ns": "1", "end_ns": "2", "volume_base": "0.3", "trade_count": "4",
                            "mean_trade_size": "0.075", "delta": "0.1", "close_depth_imbalance": "-0.2",
                            "spread_bps_median": "0.13"}
    assert rows[1]["delta"] is None and rows[1]["mean_trade_size"] == "0.1" and rows[1]["spread_bps_median"] is None


T0 = 1_796_550_000_000_000_000


def _clock(*values):
    it = iter(values)
    return lambda: next(it)


@pytest.fixture
def base(tmp_path):
    b = tmp_path / "meo"
    b.mkdir(mode=0o755)
    return b


def test_slices_record_their_windows_write_once_and_the_next_slice_reads_them(base):
    first = sl.run_slice(base, synthetic=True, now_ns=_clock(T0, T0 + 1))
    day = first["slice_id"][:8]
    path = base / "flow-history" / day / f"{first['slice_id']}.json"
    doc = json.loads(path.read_bytes())
    assert doc["schema"] == "meo-flow-windows/1" and doc["nature"] == "FICTIVE"
    assert first["flow_history"]["sha256"] == sl._sha(path.read_bytes())
    assert first["flow_history"]["rows_read"] == 0 and oct(path.stat().st_mode & 0o777) == "0o600"
    second = sl.run_slice(base, synthetic=True, now_ns=_clock(T0 + 900 * 10**9, T0 + 901 * 10**9))
    assert second["flow_history"]["rows_read"] == len(doc["rows"])
    feed = json.loads((base / "publications" / "feed.json").read_text())
    a07 = next(json.loads(o) for o in feed["originals"]
               if json.loads(o)["report_id"] == f"MEO-BTC-{second['slice_id']}-A07")
    assert a07["producer"]["method"] == "FLOW-RANK-1 v1" and a07["producer"]["family"] == "FLOW_CONTEXT"
    assert "HISTORY_TOO_SHORT" in a07["content"]["body"]  # two slices are far below three hours
    assert any("Aucun seuil, aucun signal" in x for x in a07["limitations"])
    assert set(a07["facts"]) == {"observer", "method", "windows", "windows_with_values", "unknown_reasons", "latest"}
    latest = a07["facts"]["latest"]
    assert latest["reason"] == "HISTORY_TOO_SHORT" and set(latest["ranks"]) == set(ob.RANK_METRICS)
    assert all(r["24h"]["rank_pct"] is None and "value" not in r for r in latest["ranks"].values())


def test_a_bad_history_file_is_refused_not_read_and_old_days_are_purged(base):
    sl.check_base(base)
    day = (base / "flow-history" / "20261206")
    day.mkdir(mode=0o700)
    (day / "x.json").write_text('{"schema": "other"}')
    (day / "y.json").write_text("not json")
    rows, refused = sl.load_flow_history(base, synthetic=True, now_ns=T0)
    assert rows == [] and refused == 2
    old = base / "flow-history" / "20200101"
    old.mkdir()
    (old / "z.json").write_text("{}")
    assert "flow-history/20200101" in sl.purge(base, now_ns=T0) and not old.exists() and day.exists()


def test_failure_slice_writes_no_history_and_a07_needs_a_reading():
    pubs = rp.build(slice_id="S", published_ns=T0, synthetic=False, capture={"status": "STOPPED"},
                    reading=None, memory=None, failure="CAPTURE_STOPPED", history=[_row(0)])
    assert [p["report_id"][-3:] for p in pubs] == ["A06"]
