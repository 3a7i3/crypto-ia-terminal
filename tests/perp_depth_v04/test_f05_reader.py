"""F05 — strict reader: HTTP contract and per-pair status checked separately."""
import fcntl
import json
import os

import pytest
from fastapi.testclient import TestClient

from observability.operator_api import app as api_app
from observability.operator_api.depth_health import MAX_BYTES, Unavailable, assess, assess_row
from observability.perp_depth import ASSETS, VENUES, BookIdentity

NOW = 1_797_000_000_000
REF = BookIdentity("okx", "BTC/USDT:USDT").publish(7)


def ok_row(**extra):
    row = {"status": "ok", "bid": 99.0, "ask": 101.0, "spread_bp": 200.0, "buy": 1.0, "sell": None,
           "exchange_ms": NOW - 100, "received_ms": NOW - 50, "book_ref": REF, "since_ms": NOW - 9_000,
           "fresh_at_receipt": True}
    row.update(extra)
    return row


def status(row, now=NOW, published=NOW):
    return assess_row(row, "BTC", "okx", published, now)


@pytest.mark.parametrize("age,expected", [(1999, "ok"), (2000, "ok"), (2001, "stale")])
def test_receipt_age_boundary(age, expected):
    assert status(ok_row(exchange_ms=None, received_ms=NOW - age))["status"] == expected


@pytest.mark.parametrize("age,expected", [(1999, "ok"), (2000, "ok"), (2001, "stale")])
def test_source_age_boundary(age, expected):
    assert status(ok_row(exchange_ms=NOW - age, received_ms=NOW - 10))["status"] == expected


def test_stale_row_has_no_price_and_says_since_when():
    out = status(ok_row(exchange_ms=NOW - 5_000, received_ms=NOW - 3_000))       # silent feed
    assert out == {"status": "stale", "since_ms": NOW - 5_000 + 2001}
    lagged = ok_row(exchange_ms=NOW - 5_000, received_ms=NOW - 10, fresh_at_receipt=False, since_ms=NOW - 60_000)
    assert status(lagged) == {"status": "stale", "since_ms": NOW - 60_000}          # start of the lagged run


def test_source_absent_is_marked_receipt_only_and_ok_rows_are_whitelisted():
    out = status(ok_row(exchange_ms=None, injected="x", bands={"5": [1, 2]}))
    assert out["status"] == "ok" and out["time_basis"] == "receipt" and out["exchange_ms"] is None
    assert out["age_ms"] == 50 and out["since_ms"] == NOW - 9_000
    assert set(out) == {"status", "bid", "ask", "spread_bp", "buy", "sell", "exchange_ms", "received_ms",
                        "book_ref", "time_basis", "age_ms", "since_ms"}


@pytest.mark.parametrize("row,expected", [
    (ok_row(received_ms=NOW + 1), "future"),                       # received after publication
    (ok_row(exchange_ms=NOW - 10, received_ms=NOW - 20), "future"),  # source after receipt
    (ok_row(received_ms=None), "invalid"),
    (ok_row(received_ms=1.5), "invalid"),
    (ok_row(exchange_ms=0), "invalid"),
    (ok_row(exchange_ms=float("nan")), "invalid"),
    (ok_row(bid=101.0, ask=99.0), "invalid"),
    (ok_row(bid=-1.0), "invalid"),
    (ok_row(spread_bp=0), "invalid"),
    (ok_row(buy="1"), "invalid"),
    ({k: v for k, v in ok_row().items() if k != "sell"}, "invalid"),
    (ok_row(book_ref=None), "unverified"),
    (ok_row(book_ref=BookIdentity("mexc", "BTC/USDT:USDT").publish(1)), "unverified"),   # wrong venue
    (ok_row(book_ref=BookIdentity("okx", "ETH/USDT:USDT").publish(1)), "unverified"),    # wrong instrument
    (ok_row(book_ref='["book/1","okx","BTC/USDT:USDT","XYZ",1,1,null]'), "unverified"),  # bad session
    (ok_row(book_ref='["book/0","okx","BTC/USDT:USDT","' + "a" * 32 + '",1,1,null]'), "unverified"),
    (ok_row(book_ref="{not json"), "unverified"),
    (ok_row(book_ref="[1,2]"), "unverified"),
    (ok_row(book_ref="x" * 513), "unverified"),
    ("ok", "missing"),
    (None, "missing"),
])
def test_rejected_rows(row, expected):
    out = status(row)
    assert out["status"] == expected
    assert not {"bid", "ask", "spread_bp", "buy", "sell"} & set(out)


def test_non_ok_rows_carry_only_safe_reason_phase_and_times():
    row = {"status": "ExchangeNotAvailable", "phase": "connect", "attempt": 3, "exhausted": True,
           "since_ms": NOW - 60_000, "error_ms": NOW - 1, "bid": 1.0, "ask": 2.0}
    assert status(row) == {"status": "ExchangeNotAvailable", "phase": "connect", "attempt": 3,
                           "exhausted": True, "since_ms": NOW - 60_000}
    assert status({"status": "Traceback: secret"})["status"] == "invalid"
    assert status({"status": "pending", "since_ms": NOW + 5}) == {"status": "pending"}


# ── file level ───────────────────────────────────────────────────────────────

def document(rows=None, published=NOW):
    assets = {a: {v: {"status": "pending", "since_ms": published - 10} for v in VENUES} for a in ASSETS}
    for (a, v), row in (rows or {}).items():
        assets[a][v] = row
    return {"published_ms": published, "assets": assets}


@pytest.fixture
def publish(tmp_path):
    held = []

    def write(doc, *, lock=True, raw=None):
        path = tmp_path / "books.json"
        data = raw if raw is not None else json.dumps(doc).encode()
        tmp = tmp_path / ".tmp"
        tmp.write_bytes(data)
        f = open(tmp, "rb")  # noqa: SIM115 - the lock is held across the test
        if lock:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.replace(tmp, path)
        held.append(f)
        return path
    yield write
    for f in held:
        f.close()


def cause(path, now=NOW):
    with pytest.raises(Unavailable) as err:
        assess(path, clock=lambda: now)
    return err.value.cause


def test_file_level_unavailability(publish, tmp_path):
    assert cause(tmp_path / "absent.json") == "MISSING"
    assert cause(publish(document(), lock=False)) == "UNLOCKED"
    assert cause(publish(None, raw=b"{")) == "INVALID"
    assert cause(publish(None, raw=json.dumps({"published_ms": NOW}).encode())) == "INVALID"
    assert cause(publish(None, raw=b'{"assets": {}}')) == "INVALID"
    assert cause(publish(document(published=NOW + 1))) == "FUTURE"
    assert cause(publish(document(published=NOW - 2001))) == "STALE"
    assert cause(publish(None, raw=json.dumps({"published_ms": NOW, "assets": []}).encode())) == "INVALID"
    big = json.dumps(document()).encode()
    assert cause(publish(None, raw=big + b" " * (MAX_BYTES + 1 - len(big)))) == "OVERSIZE"
    assert cause(publish(None, raw=b"[" * 100_000)) == "INVALID"


def test_valid_publication_with_missing_feeds_is_served_with_coverage_over_40(publish):
    rows = {("BTC", "okx"): ok_row(), ("ETH", "okx"): ok_row(book_ref=BookIdentity("okx", "ETH/USDT:USDT").publish(1),
                                                          exchange_ms=None),
            ("SOL", "okx"): "garbage"}
    for a in ASSETS:
        rows[(a, "binanceusdm")] = {"status": "ExchangeNotAvailable", "phase": "connect", "attempt": 3,
                                    "exhausted": True, "since_ms": NOW - 1}
    doc = assess(publish(document(rows, published=NOW - 20)), clock=lambda: NOW)
    assert doc["schema"] == "perp-depth/3" and doc["age_ms"] == 20
    cov = doc["coverage"]
    assert (cov["universe"], cov["ok"], cov["receipt_only"], cov["partial_band"], cov["verdict"]) == (40, 1, 1, 1, "PARTIAL")
    assert cov["by_venue"]["binanceusdm"] == {"ok": 0, "of": 5}
    assert cov["states"] == {"ExchangeNotAvailable": 5, "missing": 1, "ok": 1, "receipt_only": 1, "pending": 32}
    assert "binanceusdm" in cov["venues_without_ok"] and "okx" not in cov["venues_without_ok"]
    assert sum(cov["states"].values()) == 40
    assert set(doc["assets"]) == set(ASSETS) and all(set(doc["assets"][a]) == set(VENUES) for a in ASSETS)


# ── HTTP contract ────────────────────────────────────────────────────────────

def test_http_contract(publish, tmp_path, monkeypatch):
    client = TestClient(api_app.app)
    monkeypatch.setenv("MEO_PERP_DEPTH_PATH", str(tmp_path / "absent.json"))
    res = client.get("/api/operator/v1/meo/perp-depth?contract=3")
    assert res.status_code == 503 and res.json() == {"error_code": "DEPTH_UNAVAILABLE", "cause": "MISSING"}
    assert res.headers["cache-control"] == "no-store"
    path = publish(document({("BTC", "okx"): ok_row()}, published=10**15))   # far future vs. real clock
    monkeypatch.setenv("MEO_PERP_DEPTH_PATH", str(path))
    assert client.get("/api/operator/v1/meo/perp-depth?contract=3").json()["cause"] == "FUTURE"
    import time
    t = time.time_ns() // 1_000_000
    path = publish(document({("BTC", "okx"): ok_row(exchange_ms=t - 100, received_ms=t - 50, since_ms=t - 60)},
                            published=t))
    res = client.get("/api/operator/v1/meo/perp-depth?contract=3")
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    body = res.json()
    assert body["assets"]["BTC"]["okx"]["status"] == "ok" and body["coverage"]["ok"] == 1
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/api/operator/v1/meo/perp-depth?contract=3").status_code == 405


def test_chain_health_keeps_its_seven_links_with_depth_configured(publish, tmp_path, monkeypatch):
    import time
    t = time.time_ns() // 1_000_000
    monkeypatch.setenv("MEO_PERP_DEPTH_PATH", str(publish(document(published=t))))
    doc = TestClient(api_app.app).get("/api/operator/v1/chain-health").json()
    assert [x["key"] for x in doc["links"]] == ["meo_btc", "meo_live", "meo_overview", "meo_states",
                                                "pilote_tick", "pilote_state", "disks"]
