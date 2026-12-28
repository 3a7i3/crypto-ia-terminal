"""F07 sur deux carnets construits : le décalage mis dedans ressort, et rien n'est annoncé sans horloge."""

import numpy as np
import pytest

from research.qualification import f07_relations as f07
from research.qualification.flux import Flow


def venue(name, prices, offset=0, clock=(-20, 20)):
    flow = Flow(name)
    for n, price in enumerate(prices):
        at = n * 1000 + offset
        flow.books.append(["b", at + 5, name, at, price - 0.005, 1, price + 0.005, 1, 0, 1, 0, [1], [1], at])
    if clock:
        flow.clocks = [["c", 0, name, *clock]]
    return flow


def path(n, seed):
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(size=n)) / 1e4)


def test_a_one_second_lead_is_found_with_its_direction():
    prices = path(3601, 1)
    first, second = venue("A", prices[1:]), venue("B", prices[:-1])
    found = f07.precedence(first, second, 0, 3_500_000)
    assert found["best_lag_s"] == 1 and found["verdict"] == "PREMIER AVANT"
    assert f07.precedence(second, first, 0, 3_500_000)["verdict"] == "SECOND AVANT"


def test_no_lead_is_announced_when_there_is_none_or_when_clocks_are_unknown():
    prices = path(3601, 2)
    noise = 1 + np.random.default_rng(3).normal(size=3601) / 1e5
    together = f07.precedence(venue("A", prices), venue("B", prices * noise), 0, 3_500_000)
    assert together["best_lag_s"] == 0 and "AVANT" not in together["verdict"]
    blind = f07.precedence(venue("A", prices[1:], clock=None), venue("B", prices[:-1]), 0, 3_500_000)
    assert blind["verdict"].startswith("NON JUGEABLE") and blind["best_lag_s"] == 1
    vague = f07.precedence(venue("A", prices[1:], clock=(-900, 900)), venue("B", prices[:-1], clock=(-900, 900)), 0, 3_500_000)
    assert vague["verdict"] == "ASYMÉTRIE SANS AVANCE MESURABLE" and vague["clock_ms"] == 1800


def test_hayashi_keeps_a_link_that_the_grid_loses():
    """Même prix, vu par l'un une demi-seconde après l'autre : la grille d'une seconde perd une part du lien."""
    fine = path(7202, 4)
    one, other = venue("A", fine[::2]), venue("B", fine[1::2], offset=500)
    x, y = f07.grid(one, 0, 3_500_000, 1), f07.grid(other, 1000, 3_501_000, 1)
    by_grid = f07.stats.correlation(x[1:], y[:-1])
    assert by_grid < 0.6 and f07.hayashi(one, other) == pytest.approx(1, abs=0.05)
    assert abs(f07.hayashi(one, venue("B", path(3601, 5)))) < 0.1


def test_pairs_too_far_apart_are_refused_with_a_reason():
    prices = path(100, 6)
    found = f07.pairs(venue("A", prices), venue("B", prices, offset=600), 1000, 90_000)
    assert found["pairs"] == 89 and found["apart_p50_ms"] == 400
    tight = f07.pairs(venue("A", prices), venue("B", prices, offset=600), 1000, 90_000, 300)
    assert tight["pairs"] == 0 and tight["refused"]["non synchrone"] == 89 and tight["gap_p50_bps"] is None


def test_assets_are_compared_only_on_their_common_instants():
    a = {n * 60: float(v) for n, v in enumerate(path(500, 7))}
    b = {t: v * 2 for t, v in a.items() if t != 6000}
    found = f07.assets({"A": a, "B": b}, 60, 10)["A/B"]
    assert found["value"] == pytest.approx(1) and found["n"] == 497
