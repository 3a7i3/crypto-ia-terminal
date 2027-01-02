"""Outils statistiques : ils retrouvent ce qu'on a mis dans les données, et se taisent quand il n'y a rien."""

import numpy as np
import pytest

from research.qualification import stats


def memory(n, rho, seed):
    noise, out = np.random.default_rng(seed).normal(size=n), np.zeros(n)
    for k in range(1, n):
        out[k] = rho * out[k - 1] + noise[k]
    return out


def test_an_interval_holds_the_true_slope_about_95_times_out_of_100():
    held, values = 0, []
    for k in range(120):
        x = memory(600, 0.5, 3 * k)
        found = stats.blocks([x, 3 * x + memory(600, 0.5, 3 * k + 1)], stats.slope, 15, 200, seed=k)
        held, values = held + (found["low"] < 3 < found["high"]), [*values, found["value"]]
    assert 0.88 <= held / 120 <= 0.99 and np.mean(values) == pytest.approx(3, rel=0.02)


def test_dependent_points_give_a_wider_interval_than_independent_ones():
    x = memory(3000, 0.9, 3)
    wide, narrow = (stats.blocks([x], lambda v: float(v.mean()), size, 400) for size in (60, 1))
    assert wide["high"] - wide["low"] > 2 * (narrow["high"] - narrow["low"])
    assert stats.effective(x) < 400 and stats.effective(np.random.default_rng(4).normal(size=3000)) > 2000


def test_too_few_blocks_give_no_interval():
    found = stats.blocks([np.arange(50.0)], lambda v: float(v.mean()), 10)
    assert found["value"] == 24.5 and found["low"] is None


def test_two_smooth_unrelated_series_are_rarely_called_related():
    """Sans décalage gardant la mémoire, ce taux serait bien plus haut que 5 %."""
    false = [stats.shifted(memory(400, 0.95, 2 * k), memory(400, 0.95, 2 * k + 1), stats.correlation, 30, 99) for k in range(200)]
    assert np.mean([p <= 0.05 for p in false]) < 0.10
    x = memory(400, 0.95, 9)
    assert stats.shifted(x, x + 0.1 * memory(400, 0.5, 10), stats.correlation, 30, 99) <= 0.02


def test_holm_counts_impossible_tests_too():
    assert stats.holm({"a": 0.01, "b": 0.04, "c": None}) == {"a": pytest.approx(0.03), "b": pytest.approx(0.08), "c": None}
    assert stats.holm({"a": 0.9, "b": 0.8}) == {"a": 1.0, "b": 1.0}


def test_absent_values_never_count_as_zero():
    assert stats.autocorrelation([1, None, 1, None, 1, None], 1) is None
    assert stats.correlation([1, 2, 3, np.nan], [2, 4, 6, 0]) == pytest.approx(1)
    assert stats.spread_of([]) == {"n": 0, "p50": None, "p95": None, "p99": None, "max": None}
    assert stats.spread_of([-3, 1, 2])["max"] == 3
