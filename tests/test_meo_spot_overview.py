from observability.meo_spot_overview import compare, quote


def test_cross_venue_uses_bid_against_ask_and_keeps_single_venue():
    markets = ({"BTC/USD": quote("99", "100"), "BTC/USDT": None},
               {"BTC/USD": quote("101", "102")})
    both, single = compare(markets, True, {})
    assert both["gap_bp"] == 100
    assert both["direction"] == "Kraken → MEXC"
    assert both["streak"] == 1
    assert "gap_bp" not in single
    again, _ = compare(markets, True, {"BTC/USD": both})
    assert again["streak"] == 2
    late, _ = compare(markets, False, {"BTC/USD": both})
    assert "gap_bp" not in late


def test_invalid_books():
    for bid, ask in [("NaN", "3"), ("2", "1"), ("0", "1"), (None, None), ("1", "Infinity")]:
        assert quote(bid, ask) is None


def test_pair_observers_preserve_market_units_and_unknowns():
    from observability.meo_spot_overview import market_maps

    docs = [{"result": {"XXBTZUSD": {"status": "online", "wsname": "XBT/USD"}}},
            {"symbols": [{"status": "1", "isSpotTradingAllowed": True, "symbol": "BTCUSDT",
                          "baseAsset": "BTC", "quoteAsset": "USDT"}]}]
    ticks = [{"result": {"XXBTZUSD": {"b": ["99"], "a": ["101"], "c": ["100"],
                                      "v": ["1", "5"], "l": ["99", "90"], "h": ["101", "108"]}}}, []]
    markets, observations = market_maps(docs, ticks)
    assert len(compare(markets, True, {})) == 2
    btc = observations["BTC/USD"]["Kraken"]
    assert btc == {"last": "100", "volume_base_24h": "5", "range_pct_24h": 20.0,
                   "spread_bp": 200.0, "missing": [], "bbo_qty": [None, None], "volume_quote_24h": None,
                   "volume_quote_method": None, "source_time_ms": None}
    mexc = observations["BTC/USDT"]["MEXC"]
    assert mexc["volume_base_24h"] is None
    assert "BBO_UNAVAILABLE" in mexc["missing"]


def test_zero_activity_distinct_from_missing_activity():
    from observability.meo_spot_overview import observe

    assert observe(None, None, "0", None, None)["volume_base_24h"] == "0"
    assert observe(None, None, None, None, None)["volume_base_24h"] is None


def test_review_detects_missing_venue_and_wrong_total():
    from agent_bench.observation.expert_spot_overview import review

    doc = {"schema": "meo-spot-overview/1", "received_ms": 1000, "aligned": False,
           "rows": [{"pair": "A/USD", "books": {"Kraken": ["1", "2"]}}],
           "coverage": {"Kraken": {"listed": 1, "valid_bbo": 1}}, "comparable": 1,
           "source_errors": {"MEXC": "HTTP_503"}}
    result = review(doc, 102000)
    assert result["field_gaps"] == {"OBSERVATION_ABSENT": 1}
    assert result["comparable"] == 0
    assert result["verdict"] == "REVIEW_REQUIRED"
    assert "COVERAGE_MISMATCH" in result["findings"]
    assert "SNAPSHOT_EXPIRED_OR_FUTURE" in result["findings"]
    assert "SOURCE_UNAVAILABLE" in result["findings"]


def test_history_keeps_24h_comparable_gaps_only():
    from observability.meo_spot_overview import HISTORY_WINDOW_MS, append_history

    day = HISTORY_WINDOW_MS
    old = {"schema": "meo-spot-history/1", "points": {
        "A/USDT": [[1, 5.0, "K>M"], [day + 500, 4.0, "M>K"]], "GONE/USDT": [[2, 1.0, "K>M"]]}}
    doc = {"received_ms": day + 1000, "rows": [
        {"pair": "A/USDT", "gap_bp": -3.5, "direction": "Kraken → MEXC"},
        {"pair": "SOLO/USD", "books": {"Kraken": ["1", "2"]}}]}
    history = append_history(old, doc)
    assert history["points"] == {"A/USDT": [[day + 500, 4.0, "M>K"], [day + 1000, -3.5, "K>M"]]}
    assert history["updated_ms"] == day + 1000
    assert append_history({"schema": "other", "points": {"A/USDT": [[day + 900, 1, "K>M"]]}}, doc)["points"] == {
        "A/USDT": [[day + 1000, -3.5, "K>M"]]}


def test_history_route_is_get_only_and_validates_pair():
    from fastapi.testclient import TestClient

    from observability.operator_api import app as api_app

    client = TestClient(api_app.app)
    assert client.get("/api/operator/v1/meo/spot-history?pair=../etc").json() == {"error_code": "PAIR_INVALID"}
    missing = client.get("/api/operator/v1/meo/spot-history?pair=BTC/USDT")
    assert missing.status_code in (200, 503)
    assert client.post("/api/operator/v1/meo/spot-history?pair=BTC/USDT").status_code == 405


def _row(pair, k, m, kq=("2", "3"), mq=("5", "7")):
    from observability.meo_spot_overview import compare, enrich_comparison, quote

    row = compare(({pair: quote(*k)}, {pair: quote(*m)}), True, {})[0]
    row["observations"] = {"Kraken": {"bbo_qty": list(kq)}, "MEXC": {"bbo_qty": list(mq)}}
    enrich_comparison(row)
    return row


def test_bbo_quantities_and_quote_volume_are_read_as_sent():
    from observability.meo_spot_overview import market_maps

    docs = [{"result": {"K1": {"status": "online", "wsname": "KAS/USDT"}}},
            {"symbols": [{"status": "1", "isSpotTradingAllowed": True, "symbol": "KASUSDT",
                          "baseAsset": "KAS", "quoteAsset": "USDT"}]}]
    ticks = [{"result": {"K1": {"b": ["1.0", "12", "12.5"], "a": ["1.1", "4", "4.25"], "c": ["1.05"],
                                "v": ["1", "10"], "p": ["1", "2"], "l": ["1", "1"], "h": ["1", "2"]}}},
             [{"symbol": "KASUSDT", "bidPrice": "1.2", "askPrice": "1.3", "bidQty": "30", "askQty": "0",
               "quoteVolume": "123.4", "closeTime": 1796714303000}]]
    _, obs = market_maps(docs, ticks)
    assert obs["KAS/USDT"]["Kraken"]["bbo_qty"] == ["12.5", "4.25"]
    assert obs["KAS/USDT"]["Kraken"]["volume_quote_24h"] == "20"
    assert obs["KAS/USDT"]["Kraken"]["volume_quote_method"] == "BASE_VOLUME_X_VWAP_24H"
    assert obs["KAS/USDT"]["MEXC"]["bbo_qty"] == ["30", None]       # 0 shown at the ask = not a usable quantity
    assert obs["KAS/USDT"]["MEXC"]["source_time_ms"] == 1796714303000


def test_direction_quantity_uses_both_legs():
    row = _row("A/USDT", ("99", "100"), ("101", "102"))      # buy Kraken ask, sell MEXC bid
    assert row["direction"] == "Kraken → MEXC"
    assert row["top_qty_base"] == "3" and row["top_notional_quote"] == "300.00000000"
    assert row["mid_diff_bp"] == round((101.5 / 99.5 - 1) * 10000, 4)
    assert _row("A/USDT", ("99", "100"), ("101", "102"), kq=(None, None))["top_qty_base"] is None


def test_market_state_by_quote_never_merged():
    from observability.meo_spot_overview import market_state

    rows = [_row("A/USDT", ("99", "100"), ("101", "102")), _row("B/USDT", ("101", "102"), ("99", "100")),
            _row("C/USD", ("10", "11"), ("10", "11")), {"pair": "D/USDT", "books": {"Kraken": None}}]
    rows[0]["streak"] = 6
    state = market_state(rows)
    assert state["overall"]["comparable"] == 3
    assert state["overall"]["mexc_above"] == 1
    assert state["overall"]["persistent_gaps"] == 1
    assert list(state["by_quote"]) == ["USDT", "USD"]
    assert state["by_quote"]["USD"]["mexc_above"] == 0
    assert "Sur 3 paires comparables" in state["sentence"]
    assert market_state([])["sentence"].startswith("Aucune paire comparable")


def test_sealed_state_is_write_once_ledgered_and_purged(tmp_path):
    import hashlib
    import json

    from observability.meo_spot_overview import market_state, seal_state

    rows = [_row("A/USDT", ("99", "100"), ("101", "102"))]
    doc = {"received_ms": 1_796_714_303_922, "catalogue": "20261208T070700Z", "aligned": True, "source_errors": {},
           "coverage": {}, "receipt_skew_ms": 16, "rows": rows, "state": market_state(rows)}
    old = tmp_path / "20261130"
    old.mkdir()
    (old / "x.json").write_text("{}")
    entry = seal_state(tmp_path, doc)
    assert entry["file"] == "20261208/meo-market-state-20261208T0715Z.json"
    data = (tmp_path / entry["file"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == entry["sha256"]
    body = json.loads(data)
    assert body["nature"] == "HISTORICAL" and body["execution_authority"] is False
    assert body["rows"][0]["pair"] == "A/USDT"
    assert seal_state(tmp_path, {**doc, "received_ms": doc["received_ms"] + 60_000}) is None   # same bucket
    assert not old.exists()                                                                   # > 7 days
    assert len((tmp_path / "ledger.jsonl").read_text().splitlines()) == 1
    index = json.loads((tmp_path / "index.json").read_text())
    assert index["schema"] == "meo-market-states-index/1" and index["entries"] == [entry]


def test_market_states_route_get_only():
    from fastapi.testclient import TestClient

    from observability.operator_api import app as api_app

    client = TestClient(api_app.app)
    assert client.get("/api/operator/v1/meo/market-states").status_code in (200, 503)
    assert client.post("/api/operator/v1/meo/market-states").status_code == 405


# --- F2 SPOT-FLOW-RANK-1 (GO 2026-12-12 00:34Z) ----------------------------------------------------------------

def _flow_doc(i, volume, *, kq=("2", "3"), method="BASE_VOLUME_X_VWAP_24H", base_ms=1_796_714_100_000):
    from observability.meo_spot_overview import market_state

    row = _row("A/USDT", ("99", "100"), ("101", "102"), kq=kq)
    row["observations"]["Kraken"].update(volume_quote_24h=volume, volume_quote_method=method)
    row["observations"]["MEXC"].update(volume_quote_24h=None, volume_quote_method=None)
    return {"received_ms": base_ms + i * 300_000, "catalogue": "c", "aligned": True, "source_errors": {},
            "coverage": {}, "receipt_skew_ms": 1, "rows": [row], "state": market_state([row])}


def _sealed(root, entry):
    import json

    return json.loads((root / entry["file"]).read_bytes())


def test_flow_change_needs_the_previous_bucket_and_never_fills(tmp_path):
    from observability.meo_spot_overview import seal_state

    first = _sealed(tmp_path, seal_state(tmp_path, _flow_doc(0, "1000")))
    k = first["rows"][0]["flow"]["Kraken"]
    assert k["top_notional_quote"] == str(99 * 2 + 100 * 3) and k["volume_change_5m"] is None
    assert k["volume_change_reason"] == "NO_PREVIOUS_BUCKET"
    assert k["top_notional_rank_24h"] == {"rank_pct": None, "population": 0, "reason": "HISTORY_TOO_SHORT"}
    assert first["rows"][0]["flow"]["MEXC"]["volume_change_reason"] == "VOLUME_UNKNOWN"
    assert first["flow_summary"]["pair_venues_ranked"] == 0 and "pas encore de rang" in first["flow_summary"]["sentence"]
    second = _sealed(tmp_path, seal_state(tmp_path, _flow_doc(1, "1012.5")))
    assert second["rows"][0]["flow"]["Kraken"]["volume_change_5m"] == "12.5"
    gap = _sealed(tmp_path, seal_state(tmp_path, _flow_doc(3, "1100")))           # bucket 2 missing
    assert gap["rows"][0]["flow"]["Kraken"]["volume_change_reason"] == "NO_PREVIOUS_BUCKET"
    changed = _sealed(tmp_path, seal_state(tmp_path, _flow_doc(4, "1100", method="OTHER")))
    assert changed["rows"][0]["flow"]["Kraken"]["volume_change_reason"] == "VOLUME_METHOD_CHANGED"


def test_flow_ranks_after_enough_sealed_buckets_and_ignores_a_tampered_one(tmp_path):
    from observability.meo_spot_overview import FLOW_MIN_HISTORY, seal_state

    entries = [seal_state(tmp_path, _flow_doc(i, str(1000 + i * i))) for i in range(FLOW_MIN_HISTORY + 2)]
    last = _sealed(tmp_path, entries[-1])
    k = last["rows"][0]["flow"]["Kraken"]
    # changes are 1, 3, 5, …: strictly increasing, so the newest change is above all earlier ones
    assert k["volume_change_rank_24h"]["rank_pct"] == 100.0
    assert k["volume_change_rank_24h"]["population"] == FLOW_MIN_HISTORY
    assert k["top_notional_rank_24h"] == {"rank_pct": 50.0, "population": FLOW_MIN_HISTORY + 1, "reason": None}
    s = last["flow_summary"]
    assert s["highest_volume_change_rank"] == [{"pair": "A/USDT", "venue": "Kraken", "volume_change_rank_24h": 100.0}]
    assert s["aggressor_flow"] == "UNAVAILABLE_FROM_TICKERS" and "pas le volume échangé en 5 min" in s["sentence"]
    (tmp_path / entries[5]["file"]).write_text("{}")                                  # sha no longer matches
    nxt = _sealed(tmp_path, seal_state(tmp_path, _flow_doc(FLOW_MIN_HISTORY + 2, "99999")))
    assert nxt["rows"][0]["flow"]["Kraken"]["top_notional_rank_24h"]["population"] == FLOW_MIN_HISTORY + 1


def test_sealed_state_with_flow_is_still_read_by_the_decision_lab(tmp_path):
    from observability.meo_spot_overview import seal_state
    from research.decision_lab.inputs import load_meo_states

    seal_state(tmp_path, _flow_doc(0, "1000"))
    seal_state(tmp_path, _flow_doc(1, "1001"))
    load = load_meo_states(tmp_path)
    assert len(load.states) == 2 and not load.rejected
