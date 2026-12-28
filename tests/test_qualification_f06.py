"""F06 : positions, financement et écart à l'indice, sur des relevés construits."""

import pytest

from observability.market_tape.sources import Snapshot
from research.qualification import f06_derives as f06

MIN, HOUR = 60_000, 3_600_000


def now(price, usdt):
    return Snapshot(price, usdt, None, None, None)


def test_positions_are_compared_in_quantity_not_in_dollars():
    assert f06.compare([100.0, 1000.0, None], now(110.0, 1100.0), 0) == {"rapport": 1.0, "verdict": "ÉGAL"}
    assert f06.compare([100.0, 1000.0, None], now(100.0, 1250.0), 0) == {"rapport": 0.8, "verdict": "ÉCART"}


@pytest.mark.parametrize("row, there, age", [
    (None, now(100.0, 1000.0), 0), ([100.0, None, None], now(100.0, 1000.0), 0), ([100.0, 1000.0, None], None, 0),
    ([100.0, 1000.0, None], now(100.0, None), 0), ([100.0, 1000.0, None], now(100.0, 1000.0), f06.OLD_MS + 1),
])  # fmt: skip
def test_without_two_close_readings_there_is_no_verdict(row, there, age):
    assert f06.compare(row, there, age) == {"rapport": None, "verdict": "NON COMPARABLE"}


def test_positions_can_rise_while_their_dollar_value_falls():
    samples = [[0, {"OKX": [100.0, 1000.0, None]}], [HOUR, {"OKX": [80.0, 880.0, None]}]]
    assert f06.change(samples, "OKX", 1) == {"quantite_pct": 10.0, "usdt_pct": -12.0, "trompeur": True}
    assert f06.change(samples, "OKX", 2)["quantite_pct"] is None  # rien d'assez ancien : inconnu, pas zéro
    assert f06.change(samples, "HTX", 1)["trompeur"] is None


def test_basis_needs_both_prices():
    assert f06.basis(100.1, 100.0) == 10.0
    assert f06.basis(None, 100.0) is None and f06.basis(100.0, None) is None


def test_the_predicted_rate_is_the_last_one_read_before_the_settlement():
    samples = [[0, {"OKX": [1.0, 1.0, 0.010]}], [5 * MIN, {"OKX": [1.0, 1.0, 0.012]}], [10 * MIN, {"OKX": [1.0, 1.0, 0.5]}]]
    assert f06.predicted(samples, "OKX", [(10 * MIN, 0.013)]) == {"reglements": 1, "ecart_max": 0.001}
    assert f06.predicted(samples, "OKX", [(9 * HOUR, 0.013)]) == {"reglements": 0, "ecart_max": None}


def test_the_history_replay_counts_what_would_have_been_refused():
    held = [1000, 800, 1001, 1002]
    samples = [[k * 5 * MIN, {"HTX": [100.0, value * 100.0, None]}] for k, value in enumerate(held)]
    assert f06.replayed(samples) == {"releves": 4, "refuses": 1, "detail": [[5 * MIN, 800, 1000]]}


@pytest.mark.parametrize("venue, data, scale", [
    ("GATE", [{"t": 20, "r": "0.0002"}, {"t": 10, "r": "0.0001"}], 1000),
    ("MEXC", {"resultList": [{"settleTime": 20, "fundingRate": "0.0002"}, {"settleTime": 10, "fundingRate": "0.0001"}]}, 1),
    ("HTX", {"data": [{"funding_time": "20", "funding_rate": "0.0002"}, {"funding_time": "10", "funding_rate": "0.0001"}]}, 1),
])  # fmt: skip
def test_settled_rates_come_back_oldest_first_in_percent(venue, data, scale):
    client = type("Client", (), {"data": lambda self, path: data})()
    found = f06.settled(client, venue, "X", 0)
    assert [at for at, _ in found] == [10 * scale, 20 * scale]
    assert [rate for _, rate in found] == pytest.approx([0.01, 0.02])
