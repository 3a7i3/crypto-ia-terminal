"""Lecture commune des mesures F02 à F08 : rien d'inventé, rien du futur."""

from observability.market_books import record
from research.qualification.flux import AsOf, flows

HOUR = 1_798_304_400_000


def frame(at, source=None, bid=99.0, ask=101.0):
    return ["b", at, "OKX", at - 5 if source is None else source, bid, 10, ask, 10, 1, 1, 98, [5, 5, 0], [0, 0, 7], at]


def fill(at, price=100.0, usdt=10.0, buy=1):
    return ["t", at, "OKX", price, usdt, buy, 1, at + 20, str(at), None]


def test_flows_separate_what_was_read_from_what_was_not(tmp_path):
    rows = [frame(HOUR + 1000), frame(HOUR + 41_000, HOUR), fill(HOUR + 900), fill(HOUR + 500), ["c", HOUR, "OKX", -5, 9], fill(HOUR + 60_500)]
    record.Journal(tmp_path / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0}).write(HOUR, rows)
    unit, found = flows(tmp_path, "BTC_USDT", HOUR, HOUR + 60_000)
    flow = found["OKX"]
    assert unit == 1.0 and [row[1] - HOUR for row in flow.fills] == [500, 900] and flow.clocks == [["c", HOUR, "OKX", -5, 9]]
    assert len(flow.books) == 2 and len(flow.fresh()) == 1
    assert flow.trades.known(HOUR, HOUR + 60_000)  # grâce à la suite, qui n'est pas rendue


def test_a_value_does_not_depend_on_the_period_asked_around_it(tmp_path):
    # Entendu après la fin, mais daté d'avant : il était le carnet valable à la fin. Vu sur HTX, SOL, le 28/12.
    rows = [frame(HOUR + 59_100, HOUR + 59_000, 99.0), frame(HOUR + 60_100, HOUR + 59_900, 98.0), frame(HOUR + 61_000, HOUR + 60_900, 97.0)]
    record.Journal(tmp_path / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0}).write(HOUR, rows)
    parts = [flows(tmp_path, "BTC_USDT", *period)[1]["OKX"] for period in ((HOUR, HOUR + 60_000), (HOUR, HOUR + 120_000), (HOUR + 60_000, HOUR + 120_000))]
    assert [AsOf(flow.fresh()).at(HOUR + 60_000)[4] for flow in parts] == [98.0] * 3
    assert [len(flow.books) for flow in parts] == [1, 3, 2]


def test_as_of_never_reads_the_future_nor_an_old_book():
    books = AsOf([frame(5_000, 4_990), frame(2_000, 1_990)])
    assert books.at(1_989) is None and books.at(1_990)[1] == 2_000 and books.at(2_990)[1] == 2_000
    assert books.at(2_991) is None and books.at(4_990)[1] == 5_000
