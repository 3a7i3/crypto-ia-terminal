"""F05 : coûts comparés à un calcul exact écrit autrement, sur le carnet complet."""

import random

import pytest

from observability.market_books.depth import Depth
from research.qualification import f05_liquidite as f05
from research.qualification.flux import Flow


def book(bids, asks, unit=1.0, at=1_000):
    depth = Depth(unit)
    depth.load(bids, asks, 1, at)
    return depth.frame(at, "OKX")


def exact(levels, mid, usdt, buy):
    """Référence : marche prix par prix sur le carnet complet."""
    left = usdt
    got = 0.0
    for price, size in sorted(levels, reverse=not buy):
        spend = min(left, price * size)
        got += spend / price
        left -= spend
    return None if left > 1e-6 else (1 if buy else -1) * (usdt / got / mid - 1) * 1e4


def test_the_bounds_hold_the_exact_cost_on_random_books():
    rng, judged = random.Random(5), 0
    for _ in range(400):
        mid, unit = rng.uniform(50, 60_000), 0
        unit = mid * rng.choice((1e-5, 1e-4, 5e-4))
        tick = unit * rng.choice((0.01, 0.1, 1))
        base = round(mid / tick)
        asks = {(base + 1 + n) * tick: rng.expovariate(1) + 0.01 for n in rng.sample(range(300), 60)}
        bids = {(base - n) * tick: rng.expovariate(1) + 0.01 for n in rng.sample(range(300), 60)}
        row = book(list(bids.items()), list(asks.items()), unit)
        center = (max(bids) + min(asks)) / 2
        for buy, side in ((True, asks), (False, bids)):
            usdt = rng.uniform(0.1, 20) * mid
            found, truth = f05.cost(row, unit, usdt, buy), exact(side.items(), center, usdt, buy)
            if found["low"] is None:
                assert found["served"] < 1
                continue
            judged += 1
            slack = 2e4 * len(row[11]) / usdt * (unit * 81 / mid) + 1e-3  # arrondi des tranches à l'USDT, et du milieu
            assert found["low"] - slack <= truth <= found["high"] + slack
    assert judged > 300


def test_a_hand_made_book_gives_the_cost_done_by_hand():
    row = book([(99.0, 10.0)], [(101.0, 10.0), (102.0, 100.0)])
    assert f05.spread(row) == pytest.approx(200)
    # 1 010 USDT à 101, puis 1 020 à 102 : 20 pièces pour 2 030 USDT, soit 101,5.
    found = f05.cost(row, 1.0, 2030, True)
    assert found["high"] == pytest.approx(150) and found["low"] <= 150


def test_an_order_larger_than_the_known_book_has_no_cost():
    row = book([(99.0, 10.0)], [(101.0, 10.0)])
    assert f05.cost(row, 1.0, 2020, True) == {"low": None, "high": None, "served": 0.5}
    assert f05.total(row, 1.0, 2020, True, 5.0, 0.0)["total_low_bps"] is None


def test_a_stale_or_crossed_book_has_no_cost():
    row = book([(99.0, 10.0)], [(101.0, 10.0)])
    old, crossed = [*row], [*row]
    old[3], crossed[4] = row[1] - 1_001, 102.0
    for bad in (old, crossed, None):
        assert f05.spread(bad) is None and f05.cost(bad, 1.0, 10, True) == {"low": None, "high": None, "served": None}


def test_the_terms_add_up_and_an_unknown_fee_is_not_free():
    row = book([(99.0, 10.0)], [(101.0, 10.0)])
    found = f05.total(row, 1.0, 100, False, 5.0, -1.0)
    assert found["half_spread_bps"] == pytest.approx(100) and found["beyond_low_bps"] == pytest.approx(0)
    assert found["total_low_bps"] == pytest.approx(104)
    assert f05.total(row, 1.0, 100, False, None, 0.0)["total_low_bps"] is None


def test_concentration():
    assert f05.concentration([5, 0, 0]) == 1 and f05.concentration([1, 1, 1, 1]) == 0.25 and f05.concentration([0, 0]) is None


def frames(amounts, first=95, step=1000):
    """Cinq tranches d'achat ; celle de 96 à 97 varie."""
    rows = []
    for n, amount in enumerate(amounts):
        at = 10_000 + n * step
        rows.append(["b", at, "OKX", at, 99.5, 10, 100.5, 10, 0, 1, first, [10, amount, 10, 10, 10], [0] * 5, at])
    return rows


def flow_of(books, fills=()):
    flow = Flow("OKX")
    flow.books, flow.fills = books, list(fills)
    for row in [["o", 0, "OKX", "transactions"], ["t", 1, "OKX", 1, 1, 1, 1], *fills, ["t", 99_000, "OKX", 1, 1, 1, 1]]:
        flow.trades.take(row)
    return flow


def test_a_wall_that_is_eaten_is_told_from_one_that_is_withdrawn():
    eaten = [["t", 11_500, "OKX", 96.5, 90.0, 0, 1]]
    assert f05.walls(flow_of(frames([100, 100, 10]), eaten), 1.0, True, 4)["eaten_p50"] == 1.0
    assert f05.walls(flow_of(frames([100, 100, 10])), 1.0, True, 4)["eaten_p50"] == 0.0
    bought = [["t", 11_500, "OKX", 96.5, 90.0, 1, 1]]  # un acheteur ne mange pas un mur d'achat
    found = f05.walls(flow_of(frames([100, 100, 10]), bought), 1.0, True, 4)
    assert found["eaten_p50"] == 0.0 and found["life_p50_s"] == 2 and found["ended"] == 1


def test_a_wall_out_of_sight_is_lost_not_withdrawn():
    rows = frames([100, 100, 10])
    rows[2][10] = 97  # la zone connue a glissé
    assert (lambda f: (f["ended"], f["lost"]))(f05.walls(flow_of(rows), 1.0, True, 4)) == (0, 1)
    cut = frames([100, 100]) + [[*frames([10])[0]]]
    cut[2][1] = cut[2][3] = 20_000  # neuf secondes sans relevé
    assert (lambda f: (f["ended"], f["lost"]))(f05.walls(flow_of(cut), 1.0, True, 4)) == (0, 1)
