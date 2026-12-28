"""F04 : le hasard de référence alerte à son taux, et un vrai déséquilibre s'en distingue."""

import numpy as np
import pytest

from research.qualification import f04_desequilibres as f04
from research.qualification.flux import Flow


def fills(rng, n, buy_share):
    prices = 100 + rng.integers(0, 12, n) * 1.0
    return prices, rng.exponential(1000, n), rng.random(n) < buy_share(prices)


@pytest.mark.parametrize("count", [60, 600])
def test_chance_alone_alerts_at_five_percent(count):
    rng, ranks = np.random.default_rng(1), []
    for _ in range(250):
        ranks.append(f04.bar(*fills(rng, count, lambda p: 0.5), 1.0, 0.0, rng)["ranks"])
    assert np.mean(np.concatenate(ranks) <= 0.05) == pytest.approx(0.05, abs=0.01)


def test_a_one_sided_minute_is_not_an_imbalance_by_itself():
    """Une bougie toute acheteuse a des rapports énormes partout ; le hasard, qui garde sa part d'achats, en a autant."""
    rng = np.random.default_rng(2)
    found = [f04.bar(*fills(rng, 300, lambda p: 0.9), 1.0, 0.0, rng) for _ in range(60)]
    assert sum(f["over"][1] for f in found) / sum(f["cells"] for f in found) > 0.8
    assert np.mean(np.concatenate([f["ranks"] for f in found]) <= 0.05) < 0.08


def test_an_imbalance_put_in_the_data_is_rare_under_chance():
    rng = np.random.default_rng(3)
    found = f04.bar(*fills(rng, 2000, lambda p: np.where(p < 106, 0.9, 0.1)), 1.0, 0.0, rng)
    assert np.mean(found["ranks"] <= 0.05) > 0.8


def test_pieces_of_one_order_are_not_separate_chances():
    """Trente ordres coupés en vingt morceaux : comptés un par un, les morceaux font croire à des déséquilibres."""
    rng, split, whole = np.random.default_rng(4), [], []
    for _ in range(80):
        orders = np.repeat(np.arange(30), 20)
        prices = (100 + rng.integers(0, 12, 30) * 1.0)[orders]
        data = prices, rng.exponential(1000, 600), (rng.random(30) < 0.5)[orders], 1.0, 0.0, rng
        split.append(f04.bar(*data)["ranks"])
        whole.append(f04.bar(*data, orders)["ranks"])
    assert np.mean(np.concatenate(split) <= 0.05) > 0.2
    assert np.mean(np.concatenate(whole) <= 0.05) == pytest.approx(0.05, abs=0.02)


def test_the_ratio_is_buys_against_sells_one_price_below():
    bought, sold = f04.footprint(np.array([100.0, 101.0, 103.0]), np.array([10.0, 30.0, 5.0]), np.array([False, True, True]), 1.0)
    assert list(bought) == [0, 30, 0, 5] and list(sold) == [10, 0, 0, 0]
    assert f04.diagonal(bought, sold)[0] == 0.5  # rapport de 3
    assert np.isnan(f04.diagonal(bought, sold)[1]) and f04.diagonal(bought, sold)[2] == 1


def row(bid=99.9, ask=100.1, first=90, buy=None, sell=None, at=1000):
    return ["b", at, "OKX", at, bid, 30, ask, 10, 0, 1, first, buy or [1] * 10 + [0] * 10, sell or [0] * 10 + [3] * 10, at]


def test_book_shares_refuse_what_they_do_not_cover():
    assert f04.top(row()) == 0.5 and f04.top(None) is None
    assert f04.top([*row()[:3], -500, *row()[4:]]) is None  # carnet périmé
    assert f04.band(row(), 1.0, 500) == pytest.approx(-0.5, abs=0.12)
    assert f04.band(row(), 1.0, 2000) is None  # au-delà du carnet connu
    assert f04.band(row(), 1.0, 50) is None  # moins de deux tranches


def test_lifetimes_do_not_mix_seen_and_unseen_ends():
    # la première durée n'a pas de début connu, la dernière pas de fin
    assert f04.lifetimes([1, 1, -1, -1, -1, 1]) == {"ended": 1, "cut": 2, "p50_s": 3.0, "p90_s": 3.0}
    assert f04.lifetimes([1, -1, None, -1, 1])["ended"] == 0
    assert f04.lifetimes([0, 1, 1, 0])["p50_s"] == 2


def test_unread_seconds_stay_unknown():
    flow = Flow("OKX")
    flow.books = [row(at=0), row(at=2000)]
    values = f04.by_second(flow, 0, 4000, f04.top)
    assert values == [0.5, None, 0.5, None]
    assert f04.persistence(values)["known"] == 0.5 and f04.persistence(values)["unchanged"] is None


def test_a_bar_with_a_hole_is_refused():
    flow = Flow("OKX")
    flow.trades.last = 9e9
    flow.trades.gaps = [(1000, 2000)]
    assert f04.footprints(flow, 1.0, 0, f04.BAR_MS, 0.0)[1]["refused_bars"] == 1
