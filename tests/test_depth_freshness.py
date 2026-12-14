import json
import os

import pytest

from observability.operator_api.app import get_perp_depth
from observability.operator_api.depth_freshness import annotate, qualify
from observability.perp_depth import ASSETS, VENUES

NOW = 10000
ROW = dict(status="ok", received_ms=NOW, exchange_ms=NOW, bid=1, ask=2,
           spread_bp=1, buy=None, sell=0)


@pytest.mark.parametrize("age", [1999, 2000, 2001])
@pytest.mark.parametrize("receipt_only", [True, False])
def test_inclusive(age, receipt_only):
    row = dict(ROW, received_ms=NOW-age, exchange_ms=None if receipt_only else NOW-age)
    state = "RECEIPT_ONLY" if receipt_only else "FRESH"
    assert qualify(row, NOW, NOW) == (("STALE", 0) if age > 2000 else (state, 2000-age))


@pytest.mark.parametrize("patch,state", [
    ({"exchange_ms": NOW-2001}, "STALE"), ({"exchange_ms": NOW+1}, "FUTURE"),
    ({"received_ms": NOW+1}, "FUTURE"), ({"status": "NetworkError"}, "UNAVAILABLE"),
    ({"spread_bp": 0}, "INVALID"), ({"bid": 2}, "INVALID"), ({"buy": -1}, "INVALID"),
    ({"exchange_ms": False}, "INVALID"), ({"received_ms": True}, "INVALID"),
    ({"ask": float("nan")}, "INVALID"), ({"sell": float("inf")}, "INVALID"),
])
def test_states(patch, state):
    assert qualify(dict(ROW, **patch), NOW, NOW) == (state, 0)


def test_frozen_and_preserved():
    raw = {"published_ms": NOW, "assets": {"BTC": {"gate": ROW}}}
    assert annotate(raw, NOW+2001)["assets"]["BTC"]["gate"]["freshness"] == "STALE"
    assert "freshness" not in ROW
    with pytest.raises(ValueError):
        annotate(raw, NOW-1)


def test_endpoint(tmp_path, monkeypatch):
    import time
    path = tmp_path / "books"
    monkeypatch.setenv("MEO_PERP_DEPTH_PATH", str(path))
    monkeypatch.setattr(time, "time_ns", lambda: NOW*1000000)
    rows = {a: {v: ROW if v != "binanceusdm" else {"status":"ExchangeNotAvailable"}
                for v in VENUES} for a in ASSETS}
    path.write_text(json.dumps(dict(published_ms=NOW, assets=rows)))
    response = get_perp_depth()
    assert response.headers["cache-control"] == "no-store"
    doc = json.loads(response.body)
    assert doc["assessed_ms"] == NOW
    assert sum(map(len, doc["assets"].values())) == 40
    for books in doc["assets"].values():
        assert books["gate"]["freshness"] == "FRESH"
        assert books["binanceusdm"]["status"] == "ExchangeNotAvailable"
        assert books["binanceusdm"]["freshness"] == "UNAVAILABLE"
    for bad in ("{", "[]" , " "*128001, '{"assets":{},"published_ms":10001}'):
        path.write_text(bad)
        assert get_perp_depth().status_code == 503


def test_r4_temporal_differential(monkeypatch):
    directory = os.getenv("V04_HEALTH_DIR")
    if not directory:
        pytest.skip("external R4 reader required")
    monkeypatch.syspath_prepend(directory)
    import health
    ref = json.dumps(["book/1", "gate", "BTC/USDT:USDT", "a"*32, 1, 1, None])
    assert health._row(ROW, "BTC", "gate", NOW, NOW)["status"] == "unverified"
    for age in (-1, 0, 1999, 2000, 2001):
        for source in (None, 0, False, NOW+1, NOW, NOW-1999, NOW-2000, NOW-2001):
            for patch in ({}, {"bid": 0}, {"buy": -1}, {"status": "NetworkError"}):
                row = dict(ROW, received_ms=NOW-age, exchange_ms=source, book_ref=ref, **patch)
                result = health._row(row, "BTC", "gate", NOW, NOW)
                status = result["status"]
                if status == "ok":
                    expected = "RECEIPT_ONLY" if result["time_basis"]=="receipt" else "FRESH"
                else:
                    expected = "UNAVAILABLE" if status=="NetworkError" else status.upper()
                assert qualify(row, NOW, NOW)[0] == expected
