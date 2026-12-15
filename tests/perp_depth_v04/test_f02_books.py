"""F02 — malformed books: deterministic reason, rejection before publication, or a justified null."""
import math

import pytest

from observability.perp_depth import InvalidBook, measure


def side(prices, qty=1.0):
    return [[p, qty] for p in prices]


GOOD_BIDS = side([99.99, 99.97, 99.9])
GOOD_ASKS = side([100.01, 100.03, 100.1])


def book(bids=GOOD_BIDS, asks=GOOD_ASKS, **extra):
    return {"bids": bids, "asks": asks, "timestamp": 1_000, **extra}


@pytest.mark.parametrize("case,snapshot,size,expected", [
    ("vide bids", book(bids=[]), 1, "empty or malformed side"),
    ("vide asks", book(asks=[]), 1, "empty or malformed side"),
    ("côté absent", {"bids": GOOD_BIDS}, 1, "empty or malformed side"),
    ("non dict", [GOOD_BIDS, GOOD_ASKS], 1, "invalid snapshot or contract size"),
    ("bids inversés", book(bids=side([99.9, 99.97, 99.99])), 1, "duplicate or unordered prices"),
    ("asks inversés", book(asks=side([100.1, 100.03])), 1, "duplicate or unordered prices"),
    ("doublon", book(bids=side([99.99, 99.99])), 1, "duplicate or unordered prices"),
    ("croisé", book(bids=side([100.02, 99.9]), asks=side([100.01, 100.1])), 1, "locked or crossed book"),
    ("verrouillé", book(bids=side([100.01]), asks=side([100.01, 100.1])), 1, "locked or crossed book"),
    ("NaN prix", book(bids=[[math.nan, 1.0]]), 1, "invalid price or amount"),
    ("NaN quantité", book(asks=[[100.01, math.nan]]), 1, "invalid price or amount"),
    ("infini", book(bids=[[math.inf, 1.0]]), 1, "invalid price or amount"),
    ("quantité nulle", book(bids=[[99.99, 0.0]]), 1, "invalid price or amount"),
    ("quantité négative", book(asks=[[100.01, -1.0]]), 1, "invalid price or amount"),
    ("booléen", book(bids=[[True, 1.0]]), 1, "invalid price or amount"),
    ("texte", book(bids=[["99.99", 1.0]]), 1, "invalid price or amount"),
    ("niveau tronqué", book(bids=[[99.99]]), 1, "malformed level"),
    ("taille nulle", book(), 0, "invalid snapshot or contract size"),
    ("taille négative", book(), -1, "invalid snapshot or contract size"),
    ("taille NaN", book(), math.nan, "invalid snapshot or contract size"),
    ("taille booléenne", book(), True, "invalid snapshot or contract size"),
    ("taille absente", book(), None, "invalid snapshot or contract size"),
    ("corruption hors bande", book(bids=GOOD_BIDS + [[50.0, math.nan]]), 1, "invalid price or amount"),
    ("désordre hors bande", book(asks=GOOD_ASKS + [[100.05, 1.0]]), 1, "duplicate or unordered prices"),
    ("horodatage négatif", book(timestamp=-1), 1, "invalid exchange timestamp"),
    ("horodatage texte", book(timestamp="1"), 1, "invalid exchange timestamp"),
    ("débordement somme", book(asks=side([100.01, 100.03, 100.1], 1e308)), 1.0, "non-finite volume"),
    ("débordement produit", book(bids=side([99.99, 99.97, 99.9], 1e308)), 10.0, "invalid scaled amount"),
])
def test_rejected_with_a_deterministic_reason(case, snapshot, size, expected):
    for _ in range(2):
        with pytest.raises(InvalidBook) as err:
            measure(snapshot, size, clock=lambda: 5)
        assert str(err.value) == expected, case


def test_valid_book_measures_the_band_in_base_units():
    row = measure(book(), 0.01, clock=lambda: 5)
    # mid 100, band [99.95, 100.05]: two levels on each side, size 0.01 per contract.
    assert row == {"bid": 99.99, "ask": 100.01, "spread_bp": pytest.approx(2.0), "buy": 0.02, "sell": 0.02,
                   "exchange_ms": 1_000, "received_ms": 5}


@pytest.mark.parametrize("bids,asks,buy,sell", [
    (side([99.99, 99.97]), GOOD_ASKS, None, 2.0),        # bids stop inside the band
    (GOOD_BIDS, side([100.01]), 2.0, None),              # asks stop inside the band
    (side([99.99]), side([100.01]), None, None),
])
def test_partial_band_is_null_never_zero(bids, asks, buy, sell):
    row = measure(book(bids=bids, asks=asks), 1, clock=lambda: 5)
    assert (row["buy"], row["sell"]) == (buy, sell)


def test_band_edge_is_inclusive_and_timestamp_may_be_absent():
    snap = {"bids": side([99.9995, 99.95, 99.9]), "asks": side([100.0005, 100.05, 100.1]), "timestamp": None}
    row = measure(snap, 1, clock=lambda: 5)
    assert row["exchange_ms"] is None
    assert row["buy"] == 2.0 and row["sell"] == 2.0
