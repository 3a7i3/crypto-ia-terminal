"""I3 — meo_levels.bands against the Decimal oracle, perp_depth.measure and meo_market_lab; edge cases."""
import math
import random
from decimal import Decimal

import pytest

from observability import meo_levels as ml
from observability import perp_depth as pd
from observability.meo_market_lab import depth as lab_depth
from tests.meo_levels.oracle import oracle

TOL = 1e-9          # relative, in the value's own unit (base or USDT): |x - o| <= TOL * max(1, |o|)


def close(x, o):
    return abs(Decimal(repr(x)) - o) <= Decimal(TOL) * max(Decimal(1), abs(o))


def synth(rng, mid, levels, step_bp, scale, asym=1.0, gap_bp=0.0):
    tick = mid * step_bp / 10000
    g = mid * gap_bp / 10000
    bids = [[round(mid - g - tick * (i + .5), 10), round(rng.uniform(.1, 5) * scale, 8)] for i in range(levels)]
    asks = [[round(mid + g + tick * (i + .5), 10), round(rng.uniform(.1, 5) * scale * asym, 8)] for i in range(levels)]
    return {"bids": bids, "asks": asks, "timestamp": 1}


HAND = {"bids": [[99990.0, 10], [99960.0, 20], [99900.0, 5], [99700.0, 40]],
        "asks": [[100010.0, 8], [100040.0, 30], [100200.0, 12]], "timestamp": 1}


def test_hand_example_of_the_plan():
    r = ml.bands(HAND, 0.01)
    assert r["mid"] == 100000.0
    b5, b25, b100 = r["bid_side"][:3]
    a5, a25 = r["ask_side"][:2]
    assert math.isclose(b5["qty"], 0.30) and b5["notional"] == 29991.0 and b5["levels"] == 2
    assert math.isclose(b25["qty"], 0.35) and b25["notional"] == 34986.0
    assert b100 == {"bp": 100, "qty": None, "notional": None, "levels": None, "coverage": "NOT_COVERED"}
    assert math.isclose(a5["qty"], 0.38) and math.isclose(a5["notional"], 38012.8)
    assert a25["coverage"] == "NOT_COVERED" and a25["notional"] is None
    value, state = ml.pressure(b5["notional"], a5["notional"])
    assert state == "OK" and round(value, 4) == -0.1180
    assert ml.pressure(b25["notional"], a25["notional"]) == (None, "NOT_COVERED")


def test_random_books_match_the_oracle_measure_and_lab():
    rng = random.Random(20261220)
    for _ in range(1500):
        mid = rng.choice((97000.0, 3700.0, 190.0, 0.31, 3.9))
        book = synth(rng, mid, rng.choice((20, 100, 400)), rng.choice((0.3, 1, 5, 20)), rng.choice((0.01, 1, 1000)),
                     asym=rng.choice((1, .2, 5)), gap_bp=rng.choice((0, 0, 3, 8)))
        size = rng.choice((1.0, 0.01, 0.001, 10.0))
        got, ref = ml.bands(book, size), oracle(book, size)
        for side in ("bid_side", "ask_side"):
            for row, o in zip(got[side], ref[side]):
                assert (row["qty"] is None) == (o is None)
                if o is not None:
                    assert close(row["qty"], o[0]) and close(row["notional"], o[1])
            covered = [r["notional"] for r in got[side] if r["notional"] is not None]
            assert covered == sorted(covered)                                  # monotony of covered bands
        m = pd.measure(book, size)
        for mine, theirs in ((got["bid_side"][0]["qty"], m["buy"]), (got["ask_side"][0]["qty"], m["sell"])):
            assert (mine is None) == (theirs is None)
            assert mine is None or abs(mine - theirs) <= TOL * max(1, abs(theirs))
        lab = lab_depth(book, size, 0)["bands"]
        for i, b in enumerate(ml.BANDS):
            for k, side in ((0, "bid_side"), (1, "ask_side")):
                mine, theirs = got[side][i]["qty"], lab[str(b)][k]
                assert (mine is None) == (theirs is None)
                assert mine is None or abs(mine - theirs[0]) <= TOL * max(1, theirs[0])
        for bs, as_ in zip(got["bid_side"], got["ask_side"]):
            v, _ = ml.pressure(bs["notional"], as_["notional"])
            assert v is None or -1 <= v <= 1


def test_level_exactly_on_the_bound_is_included_and_covers():
    book = {"bids": [[99.95, 2.0], [99.0, 1.0]], "asks": [[100.05, 3.0], [101.0, 1.0]]}
    r = ml.bands(book, 1.0)
    assert r["bid_side"][0]["qty"] == 2.0 and r["ask_side"][0]["qty"] == 3.0
    last_on_bound = {"bids": [[99.99, 1.0], [99.95, 1.0]], "asks": [[100.01, 1.0], [100.05, 1.0]]}
    r = ml.bands(last_on_bound, 1.0)
    assert r["bid_side"][0]["coverage"] == r["ask_side"][0]["coverage"] == "COVERED"
    assert r["bid_side"][1]["coverage"] == "NOT_COVERED"


def test_spread_wider_than_the_band_is_a_covered_zero():
    book = {"bids": [[99.0, 1.0], [98.0, 1.0]], "asks": [[101.0, 1.0], [102.0, 1.0]]}
    r = ml.bands(book, 1.0)
    assert [x["qty"] for x in r["bid_side"][:3]] == [0.0, 0.0, 1.0]
    assert r["bid_side"][0]["coverage"] == "COVERED"
    assert ml.pressure(r["bid_side"][0]["notional"], r["ask_side"][0]["notional"]) == (None, "EMPTY_BOTH_SIDES")


def test_truncated_side_is_null_never_zero():
    book = {"bids": [[99.99, 1.0], [99.9, 1.0]], "asks": [[100.01, 1.0], [100.5, 1.0], [103.0, 1.0]]}
    r = ml.bands(book, 1.0)
    assert r["bid_side"][0]["coverage"] == "COVERED"
    assert all(x["qty"] is None and x["coverage"] == "NOT_COVERED" for x in r["bid_side"][1:])
    assert r["ask_side"][2]["coverage"] == "COVERED"


def test_asymmetric_book_gives_signed_pressure():
    r = ml.bands(synth(random.Random(1), 100.0, 50, 1, 1, asym=10), 1.0)
    v, state = ml.pressure(r["bid_side"][1]["notional"], r["ask_side"][1]["notional"])
    assert state == "OK" and -1 < v < -0.5


def test_contract_size_is_applied_once():
    book = {"bids": [[100.0, 3.0], [90.0, 1.0]], "asks": [[100.1, 2.0], [120.0, 1.0]]}
    r = ml.bands(book, 0.5)
    assert r["bid_side"][0]["qty"] == 1.5 and r["bid_side"][0]["notional"] == 150.0


@pytest.mark.parametrize("book,size", [
    ({"bids": [[100.0, 1.0]], "asks": [[100.0, 1.0]]}, 1.0),
    ({"bids": [[100.0, 1.0]], "asks": [[101.0, -1.0]]}, 1.0),
    ({"bids": [], "asks": [[101.0, 1.0]]}, 1.0),
    ({"bids": [[100.0, 1.0]], "asks": [[101.0, 1.0]]}, 0.0),
    ({"bids": [[100.0, 1.0]], "asks": [[101.0, 1.0]]}, float("nan")),
    ({"bids": [[99.0, 1.0], [100.0, 1.0]], "asks": [[101.0, 1.0]]}, 1.0),
])
def test_invalid_books_are_rejected(book, size):
    with pytest.raises(pd.InvalidBook):
        ml.bands(book, size)
