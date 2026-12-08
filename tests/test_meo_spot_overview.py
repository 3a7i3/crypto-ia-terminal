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
                   "spread_bp": 200.0, "missing": []}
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
