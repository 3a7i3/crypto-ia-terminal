"""F08 sur des prix construits : l'état connu d'avance ressort, et une bougie absente ne fait pas un marché calme."""

import numpy as np
import pytest

from research.ex_mkt_03.dynamique import mesurer
from research.ex_mkt_03.mouvements import Parametres
from research.ex_mkt_03.series import Grille
from research.qualification import f08_regimes as f08


def walk(moves, start=50_000.0):
    return start * np.exp(np.cumsum(moves) / 1e4)


def normal(n, size, seed):
    return np.random.default_rng(seed).normal(size=n) * size


def test_grandeurs_done_by_hand():
    closes = np.array([100.0, 110.0, 105.0, 115.0])
    assert f08.trend(closes, 3)[-1] == pytest.approx(15 / 25) and np.isnan(f08.trend(closes, 3)[2])
    assert f08.volatility(np.array([1.0, np.e**0.03, np.e**0.07]), 2)[-1] == pytest.approx(500)
    assert f08.trend(np.full(5, 7.0), 3)[-1] == 0


def test_a_louder_market_is_agitated_and_a_quieter_one_calm():
    closes = walk(np.concatenate([normal(1500, 10, 1), normal(200, 40, 2)]))
    assert f08.states(f08.votes(closes, "agitation"), "agitation")[0][-1] == "AGITÉ"
    closes = walk(np.concatenate([normal(1500, 10, 1), normal(200, 2, 2)]))
    assert f08.states(f08.votes(closes, "agitation"), "agitation")[0][-1] == "CALME"
    assert f08.rank(f08.compression(closes, 12, 96), 96)[1520] < 0.05


@pytest.mark.parametrize("drift, name", [(12, "HAUSSE"), (-12, "BAISSE")])
def test_a_straight_move_has_a_direction(drift, name):
    closes = walk(np.concatenate([normal(1500, 10, 3), normal(150, 4, 4) + drift]))
    names, share = f08.states(f08.votes(closes, "direction"), "direction")
    assert names[-1] == name and share[-1] == 1


def test_a_missing_candle_gives_no_state_and_never_calm():
    closes = walk(normal(1700, 10, 5))
    closes[1650] = np.nan
    names, _ = f08.states(f08.votes(closes, "agitation"), "agitation")
    assert names[1649] is not None and names[1650:] == [None] * 50
    assert f08.states(f08.votes(closes[:500], "agitation"), "agitation")[0] == [None] * 500  # passé trop court
    rows = [[0, 1.0], [300, 2.0], [900, 3.0]]
    assert np.isnan(f08.regular(rows)[2])


def test_durations_that_disagree_are_undetermined():
    found = np.array([[1, 1], [1, 1], [1, 1], [0, 1], [0, 0]], dtype=float)
    names, share = f08.states(found, "agitation")
    assert names == [f08.UNSURE, "AGITÉ"] and list(share) == [0.6, 0.8]


def test_the_state_never_changes_when_the_future_arrives():
    closes = walk(normal(1700, 10, 6))
    for kind in f08.NAMES:
        whole = f08.states(f08.votes(closes, kind), kind)[0]
        assert f08.states(f08.votes(closes[:1400], kind), kind)[0] == whole[:1400]


def test_speeds_are_those_of_the_existing_module():
    closes = walk(normal(1700, 10, 7))
    before, after = f08.speeds(closes, 12)
    i = 1650
    moves = np.abs(closes[12:] / closes[:-12] - 1)
    usual = float(np.median(moves[: i - 24 - 12 + 1]))
    held = closes.tolist()
    there = mesurer(Grille(300_000, 0, held, held, held, held, held), i, 12, usual, Parametres())
    assert (before[i], after[i]) == pytest.approx((there["z_avant"], there["z_apres"]))


def test_random_states_are_not_called_lasting():
    rng = np.random.default_rng(8)
    names = [str(v) for v in rng.choice(["CALME", "AGITÉ"], 200_000)]
    found = f08.lasting(names, np.ones(200_000))[1.0]
    assert found["same"] == pytest.approx(found["chance"], abs=0.04)
