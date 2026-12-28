"""F03 sur des séries construites : la pente mise dedans ressort, et rien ne ressort quand il n'y a rien."""

import numpy as np
import pytest

from research.qualification import f03_microstructure as f03
from research.qualification.flux import Flow

S = 1000


def built(seconds, effect, seed=1, noise=0.2):
    """Un achat ou une vente par seconde ; le milieu bouge de ``effect`` pb par million, au début de la seconde suivante."""
    rng = np.random.default_rng(seed)
    flow, price = Flow("OKX"), 100.0
    flow.trades.take(["o", 0, "OKX", "transactions"])
    flow.trades.take(["t", -1, "OKX", 1, 1, 1, 1])
    for n in range(seconds + 1):
        flow.books.append(["b", n * S, "OKX", n * S, price - 0.01, 50, price + 0.01, 50, 100, 1, 0, [1000], [2000], n * S])
        usdt, buy = float(rng.exponential(1e5)), int(rng.random() < 0.5)
        row = ["t", n * S + 500, "OKX", price, usdt, buy, 1]
        flow.fills.append(row)
        flow.trades.take(row)
        price *= 1 + ((usdt if buy else -usdt) / 1e6 * effect + rng.normal() * noise) / 1e4
    return flow


def test_the_response_put_in_the_data_is_found_within_five_percent():
    found = f03.response(f03.windows(built(7200, 20.0), 0, 7200 * S, 10), 10)
    assert found["bps_per_million"] == pytest.approx(20, rel=0.05) and found["low"] < 20 < found["high"]
    assert found["windows"] == 720 and found["refused"] == 0 and found["p_shift"] < 0.01


def test_no_response_is_not_called_one():
    found = f03.response(f03.windows(built(7200, 0.0), 0, 7200 * S, 10), 10)
    assert found["low"] < 0 < found["high"] and found["p_shift"] > 0.05


def test_a_late_book_hides_the_response():
    flow = built(7200, 20.0)
    right, late = (f03.response(f03.windows(flow, 0, 7200 * S, 10, ms), 10)["correlation"] for ms in (0, 5000))
    assert right > 0.95 and late < 0.7


def test_a_window_with_a_hole_or_an_old_book_does_not_exist():
    flow = built(60, 0.0)
    flow.books = [row for row in flow.books if not 19_000 <= row[1] <= 21_000]
    flow.trades.gaps.append((45_000, 46_000))
    assert [w is None for w in f03.windows(flow, 0, 60 * S, 10)] == [False, True, True, False, True, False]
    assert f03.aggressiveness(None)["share"] is None


def test_aggressiveness_keeps_its_volume():
    window = f03.Window(0, 0.0, 30.0, 10.0, 2, None)
    assert f03.aggressiveness(window) == {"share": 0.5, "usdt": 40.0, "count": 2}
    assert f03.aggressiveness(window._replace(bought=0.0, sold=0.0, count=0)) == {"share": None, "usdt": 0.0, "count": 0}


def test_absorption_is_told_from_chance():
    rng = np.random.default_rng(3)
    delta = rng.normal(size=900) * 1e5
    follow = [f03.Window(0, float(d / 1e4 + rng.normal()), max(d, 0), max(-d, 0), 1, None) for d in delta]
    pinned = [w._replace(move_bps=float(w.move_bps * (-0.3 if abs(w.delta) > 1.6e5 else 1))) for w in follow]
    assert f03.absorption(follow, 10)["against_large"] < 0.02
    assert f03.absorption(pinned, 10)["against_large"] > 0.8
    unrelated = [w._replace(move_bps=float(rng.normal())) for w in follow]
    assert f03.absorption(unrelated, 10)["p_shift"] > 0.05


def test_exhaustion_follows_the_written_definition():
    def w(move, delta):
        return f03.Window(0, move, max(delta, 0), max(-delta, 0), 1, None)

    tired, plain = [w(3, 1), w(2, 2), w(1, 3)], [w(1, 1), w(2, 2), w(3, 3)]
    assert f03.exhaustion([*tired, w(-1, 0)]) == {"events": 1, "reversed": 1.0, "others": 0, "others_reversed": None}
    assert f03.exhaustion([*plain, w(1, 0)]) == {"events": 0, "reversed": None, "others": 1, "others_reversed": 0.0}
    assert f03.exhaustion([*tired[:2], None, w(-1, 0)])["events"] == 0


def test_a_sweep_is_measured_against_the_book_before_it():
    flow = Flow("OKX")
    flow.books = [["b", 0, "OKX", 0, 99, 1, 101, 1, 0, 1, 0, [400], [1000], 0], ["b", 1000, "OKX", 1000, 99, 1, 101, 1, 0, 1, 0, [400], [10], 0]]
    flow.fills = [["t", 1000, "OKX", 101, 60, 1, 1], ["t", 1000, "OKX", 102, 40, 1, 1], ["t", 1000, "OKX", 99, 100, 0, 1]]
    found = f03.sweeps(flow)
    assert (found["sweeps"], found["volume_share"], found["depth_share_p50"]) == (1, 0.5, 0.1)
