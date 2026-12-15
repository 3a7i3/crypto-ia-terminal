"""A real locked test publication -> FastAPI -> shared browser contract fixture."""
import fcntl
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from observability.operator_api.app import app
from observability.perp_depth import VENUES

PATH = "/api/operator/v1/meo/perp-depth"
NOW = 1797260300000
FIXTURE = Path("frontend/src/test/fixtures/depth-v3.json")


def c43():
    rows = {}
    for venue, mid in zip(("okx", "bitget", "gate", "htx", "mexc"),
                          (100000, 100010, 109000, 109010, 109020)):
        rows[venue] = dict(
            status="ok", bid=mid-.5, ask=mid+.5, spread_bp=10000/mid, buy=5, sell=6,
            received_ms=NOW-100, exchange_ms=NOW-150 if mid < 109000 else None,
            book_ref=json.dumps(["book/1", venue, "BTC/USDT:USDT", "1"*32, 1, 1, None]),
        )
    return {"published_ms": NOW-50, "assets": {"BTC": rows}}


def request(path, raw, now=NOW, locked=True):
    with path.open("wb") as f:
        f.write(raw)
        f.flush()
        if locked:
            fcntl.flock(f, fcntl.LOCK_EX)
        with patch.dict("os.environ", MEO_PERP_DEPTH_PATH=str(path)), patch("time.time_ns", return_value=now*10**6):
            return TestClient(app).get(PATH+"?contract=3")


def test_c43_shared_with_both_views(tmp_path):
    res = request(tmp_path/"books", json.dumps(c43()).encode())
    assert res.status_code == 200
    assert res.json() == json.loads(FIXTURE.read_text())
    coverage = res.json()["coverage"]
    assert (coverage["ok"], coverage["receipt_only"], coverage["universe"]) == (2, 3, 40)
    for venue in VENUES:
        row = res.json()["assets"]["BTC"][venue]
        if venue not in ("okx", "bitget"):
            assert row["status"] != "ok" and "bid" not in row


def test_legacy_and_stale_source(tmp_path):
    doc = c43()
    doc["assets"]["BTC"]["okx"].update(received_ms=NOW-500, exchange_ms=NOW-4500)
    path = tmp_path/"books"
    row = request(path, json.dumps(doc).encode()).json()["assets"]["BTC"]["okx"]
    assert row["freshness"] == "STALE" and row["status"] != "ok" and "ask" not in row
    with patch.dict("os.environ", MEO_PERP_DEPTH_PATH=str(path)):
        res = TestClient(app).get(PATH)
        assert res.status_code == 503 and res.json()["cause"] == "UPGRADE_REQUIRED"
