"""MEO-INST-01 I3 : route GET /meo/indicators et projection (aucun calcul, recopie du producteur)."""
from __future__ import annotations

import json

import pytest

from observability.operator_api import meo_indicators_reader as r
from observability.signals_indicators.multi import build_publication_v2
from observability.signals_indicators.publish import dumps
from observability.signals_indicators.synthetic_v2 import reference_input_v2


@pytest.fixture(scope="module")
def pub():
    return build_publication_v2(reference_input_v2(), code_sha="TEST")


@pytest.fixture()
def root(tmp_path, pub):
    (tmp_path / "indicators-DOGE.json").write_bytes(dumps(pub))
    return tmp_path


def test_projection_copies_consensus_and_venue_values(root, pub):
    v = r.read("DOGE", "1h", root=root)
    assert v["schema"] == "meo-indicators-view/1" and v["execution_authority"] is False
    assert v["assets"] == ["DOGE"] and v["fixture"] == "SYNTHETIC"
    force = next(c for c in v["categories"] if c["id"] == "force")
    rsi = next(x for x in force["rows"] if x["name"] == "rsi_14")
    src = pub["timeframes"]["1h"]["consensus"]["all"]["rsi_14"]
    assert rsi["consensus"]["value"] == src["value"] and rsi["consensus"]["venues_used"] == src["venues_used"]
    assert rsi["by_venue"]["okx_perp"]["value"] == pub["timeframes"]["1h"]["venues"]["okx_perp"]["values"]["rsi_14"]["closed"]["value"]
    assert rsi["by_venue"]["binanceusdm_perp"] == {"state": "NOT_AVAILABLE", "reason": "NOT_LISTED"}


def test_rejected_series_shows_its_reason(root):
    v = r.read("DOGE", "5m", root=root)
    rsi = v["categories"][0]["rows"][0]
    assert rsi["by_venue"]["bitfinex_perp"] == {"state": "NOT_AVAILABLE", "reason": "STALE_BARS"}
    carnet = next(c for c in v["categories"] if c["id"] == "carnet")
    assert carnet["rows"][0]["by_venue"]["kucoinfutures_perp"]["reason"] == "BOOK_REJECTED"


def test_group_filter_and_not_compared(root):
    v = r.read("DOGE", "1h", "spot", root=root)
    assert {x["kind"] for x in v["venues"]} == {"spot"}
    assert "derives" not in {c["id"] for c in v["categories"]}
    vol = next(c for c in r.read("DOGE", "1h", root=root)["categories"] if c["id"] == "volume")
    cvd = next(x for x in vol["rows"] if x["name"] == "cvd_session")
    assert cvd["compared"] is False and cvd["consensus"]["state"] == "NOT_AVAILABLE"


@pytest.mark.parametrize("args,code", [
    (("../x", "1h"), "INDICATORS_BAD_REQUEST"), (("DOGE", "2h"), "INDICATORS_BAD_REQUEST"),
    (("BTC", "1h"), "INDICATORS_MISSING"),
])
def test_errors(root, args, code):
    with pytest.raises(r.IndicatorsUnavailable) as exc:
        r.read(*args, root=root)
    assert exc.value.code == code


def test_invalid_file_is_an_error_not_empty(root):
    (root / "indicators-SUI.json").write_text(json.dumps({"schema": "other"}))
    with pytest.raises(r.IndicatorsUnavailable) as exc:
        r.read("SUI", "1h", root=root)
    assert exc.value.code == "INDICATORS_INVALID_SCHEMA"


def test_route_get_only(root, monkeypatch):
    from fastapi.testclient import TestClient

    from observability.operator_api import app as api_app
    monkeypatch.setenv("MEO_INDICATORS_DIR", str(root))
    client = TestClient(api_app.app)
    res = client.get("/api/operator/v1/meo/indicators?asset=doge&timeframe=4h")
    assert res.status_code == 200 and res.json()["timeframe"] == "4h"
    assert client.get("/api/operator/v1/meo/indicators?asset=BTC").json() == {"error_code": "INDICATORS_MISSING"}
    assert client.post("/api/operator/v1/meo/indicators").status_code == 405
