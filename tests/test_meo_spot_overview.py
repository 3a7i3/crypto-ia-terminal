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
