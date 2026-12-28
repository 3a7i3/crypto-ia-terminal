"""F02 : rapprochement des transactions et contrôle de leur sens, sans réseau."""

import json

import pytest

from observability.market_books import record
from observability.market_tape.cells import Hour
from research.qualification import f02_transactions as f02
from research.qualification.flux import flows

HOUR = 1_798_304_400_000
MINUTE = 60_000


def fill(at, usdt=1000.0, buy=1, price=101.0, count=1):
    return ["t", HOUR + at, "OKX", price, usdt, buy, count, HOUR + at + 20, str(at), None]


def frame(at, bid=99.0, ask=101.0):
    return ["b", HOUR + at + 5, "OKX", HOUR + at, bid, 10, ask, 10, 1, 1, 98, [5, 5, 0], [0, 0, 7], HOUR + at]


def flow_of(tmp_path, rows, end=HOUR + 3_600_000):
    record.Journal(tmp_path / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0}).write(HOUR, rows)
    return flows(tmp_path, "BTC_USDT", HOUR, end)[1]["OKX"]


@pytest.mark.parametrize("read, known, wanted, what", [
    (1_000_900, True, 1_000_000, f02.EQUAL), (1_001_100, True, 1_000_000, f02.SILENT), (900_000, False, 1_000_000, f02.ANNOUNCED),
    (0, True, 4, f02.EQUAL), (0, True, 6, f02.SILENT), (0, True, None, f02.ABSENT), (0, False, 0, f02.EQUAL),
])  # fmt: skip
def test_a_minute_gets_one_verdict(read, known, wanted, what):
    assert f02.verdict(read, known, wanted) == what


def test_a_silent_loss_is_the_only_alarm(tmp_path):
    cut = [["x", HOUR + 130_000, "OKX", "transactions", "r"], ["o", HOUR + 131_000, "OKX", "transactions"]]
    rows = [fill(0), fill(30_000), fill(70_000), fill(125_000), *cut, fill(170_000), fill(200_000), fill(250_000)]
    read = f02.listened(flow_of(tmp_path, rows, HOUR + 4 * MINUTE), HOUR, HOUR + 4 * MINUTE)
    wanted = {HOUR: 2000.0, HOUR + MINUTE: 1500.0, HOUR + 2 * MINUTE: 9000.0, HOUR + 3 * MINUTE: 1000.0}
    found = f02.reconcile(read, wanted)
    assert found["non_annoncees"] == [HOUR + MINUTE] and found["minutes"] == {f02.EQUAL: 2, f02.SILENT: 1, f02.ANNOUNCED: 1}
    assert found["minutes_dites_completes"] == 3 and found["part_lue"] == round(6000 / 13_500, 5)


def test_the_running_delta_widens_at_a_hole_and_stops_without_an_official_total():
    read = {1: (10.0, 4.0, True), 2: (5.0, 0.0, False), 3: (0.0, 1.0, True), 4: (1.0, 0.0, False), 5: (9.0, 0.0, True)}
    assert f02.cumulative(read, {1: 14.0, 2: 25.0, 3: 1.0}) == [(1, 6.0, 6.0), (2, -9.0, 31.0), (3, -10.0, 30.0), (4, None, None), (5, None, None)]


def test_the_side_is_judged_only_between_two_equal_books(tmp_path):
    books = [frame(0), frame(1000), frame(2000, 100.0, 102.0), frame(9000, 100.0, 102.0)]
    fills = [
        fill(500), fill(600, buy=0, price=99.0), fill(700, buy=0, usdt=500.0), fill(800, price=100.0),
        fill(1500), fill(5000),  # prix qui bouge, puis aucun carnet assez récent
    ]  # fmt: skip
    found = f02.sides(flow_of(tmp_path, [*books, *fills]))
    assert found["stable"]["montants"] == {"accord": 2000, "contraire": 500, "entre_les_deux": 1000, "prix_mobile": 2000}
    assert found["stable"]["accord"] == 0.8 and found["avant"]["montants"]["sans_carnet"] == 1000
    assert f02.sides(flow_of(tmp_path / "vide", [fill(1)]))["stable"]["accord"] is None  # rien à juger n'est pas zéro


def test_an_order_a_line_and_an_execution_are_three_things(tmp_path):
    rows = [fill(1, count=3), fill(1, price=102.0), fill(1, buy=0), ["t", HOUR + 2, "OKX", 1.0, 1.0, 1, 1]]
    assert f02.units(flow_of(tmp_path, rows)) == {
        "executions": 6, "lignes": 4, "ordres": 3, "sans_numero": 1, "part_du_centieme": round(2000 / 3001, 4),
    }  # fmt: skip


def test_a_whole_report_is_repeatable(tmp_path):
    flow_of(tmp_path / "carnets", [frame(0), fill(30_000), fill(3_599_999)])
    hour = Hour("BTC_USDT", HOUR, 1.0)
    hour.add("OKX", HOUR + 30_000, 101.0, 1000.0, True)
    hour.covered("OKX", HOUR, HOUR + 90_000)
    (tmp_path / "heures" / "BTC_USDT").mkdir(parents=True)
    (tmp_path / "heures" / "BTC_USDT" / f"{HOUR}.json").write_text(json.dumps(hour.document()))
    ask = lambda *_: {HOUR + n * MINUTE: 1000.0 if n in (0, 59) else 0.0 for n in range(60)}  # noqa: E731
    one, two = (f02.report(tmp_path / "carnets", tmp_path / "heures", "BTC_USDT", HOUR, HOUR + 3_600_000, ask) for _ in range(2))
    okx = one["venues"]["OKX"]
    assert one == two and okx["https"]["minutes"] == {f02.EQUAL: 59, f02.ANNOUNCED: 1} and okx["https"]["non_annoncees"] == []
    assert okx["ecoute"]["minutes"] == {f02.EQUAL: 60} and okx["ecoute"]["minutes_dites_completes"] == 59  # la dernière n'est pas finie
    assert one["venues"]["GATE"]["ecoute"] is None
    with pytest.raises(ValueError):
        f02.report(tmp_path, tmp_path, "BTC_USDT", HOUR + 1, HOUR + 3_600_000, ask)


def test_the_official_bars_are_asked_by_the_hour():
    class Venue:
        interval_s = 0.0
        asked = []

        def contracts(self, client):
            from observability.scanner_radar.venues import Listing

            return [Listing("X", "BTC", 1000, 1), Listing("Y", "BTC", 1, 1), Listing("Z", "ETH", 1, 1)], 0

        def bars(self, client, contract, step, start, end):
            self.asked.append((contract, step, end - start))
            return {start: (1, 1, 1, 1, 1, 7)}

    client = type("C", (), {"venue": Venue()})()
    assert f02.official("OKX", "BTC", HOUR, HOUR + 7_200_000, client) == {HOUR: 7.0, HOUR + 3_600_000: 7.0}
    assert Venue.asked == [("Y", 60, 3540)] * 2
    with pytest.raises(ValueError):
        f02.official("OKX", "SOL", HOUR, HOUR + 3_600_000, client)
