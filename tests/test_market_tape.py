"""EX-MKT-10 : transactions, footprint, profil et dérivés réels, sans réseau."""

import gzip
import importlib
import json
import math
import threading
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from observability.market_tape import (
    cells,
    collect,
    orders,
    past,
    sources,
    traders,
    views,
)
from observability.operator_api import app as api_app
from observability.operator_api import market_tape_reader as reader
from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import VENUES, Listing

DAY = 1_798_156_800_000  # minuit UTC
HOUR = DAY + 10 * cells.HOUR_MS
MIN = cells.MINUTE_MS
BTC = Listing("BTC_USDT", "BTC", D(1), D("0.001"))


def trade(key, at, price=100.0, usdt=10.0, buy=True):
    return sources.Trade(str(key), at, price, usdt, buy)


# ── Lecture des exchanges ────────────────────────────────────────────────────
class Answers:
    """Client simulé : une réponse par début d'adresse."""

    def __init__(self, **found):
        self.found, self.asked = found, []

    def data(self, path, plain=False):
        self.asked.append(path)
        return next(value for start, value in self.found.items() if path.replace("-", "_").replace("/", "_").startswith(start))


def test_every_venue_gives_the_same_trade_shape():
    at = HOUR + 5
    rows = {
        "MEXC": [{"i": "9", "t": at, "p": D(100), "v": D(20), "T": 2}],
        "OKX": [{"tradeId": "9", "ts": str(at), "px": "100", "sz": "20", "side": "sell"}],
        "BITGET": [{"tradeId": "9", "ts": str(at), "price": "100", "size": "20", "side": "Sell"}],
        "GATE": [{"id": 9, "create_time_ms": D(at) / 1000, "price": "100", "size": "-20"}],
        "KUCOIN": [{"tradeId": "9", "ts": at * 1_000_000, "price": "100", "size": 20, "side": "sell"}],
        # HTX compte les deux côtés de l'échange.
        "HTX": [{"data": [{"id": 9, "ts": at, "price": D(100), "amount": D(40), "direction": "sell"}]}],
    }
    for name, data in rows.items():
        client = type("Client", (), {"data": lambda self, path, plain=False, data=data: data})()
        assert sources.READERS[name].page(client, BTC, None) == [trade(9, at, 100.0, 2.0, False)], name


def test_pages_are_newest_first_whatever_the_venue_order():
    data = [{"data": [{"id": n, "ts": HOUR + n, "price": D(1), "amount": D(2), "direction": "buy"}]} for n in (1, 2, 3)]
    client = Answers(linear_swap_ex=data)
    assert [t.key for t in sources.READERS["HTX"].page(client, BTC, None)] == ["3", "2", "1"]


@pytest.mark.parametrize("row", [
    {"tradeId": "9", "ts": "1", "px": "0", "sz": "1", "side": "buy"},
    {"tradeId": "9", "ts": "1", "px": "1", "sz": "0", "side": "buy"},
    {"tradeId": "9", "ts": "1", "px": "1", "sz": "1", "side": "both"},
    {"tradeId": "9", "ts": "1", "px": "1", "sz": "1"},
])  # fmt: skip
def test_an_unusable_trade_refuses_the_page(row):
    with pytest.raises(SourceInvalid):
        sources.READERS["OKX"].page(Answers(market_trades=[row]), BTC, None)


def test_liquidation_side_is_the_closed_position():
    okx = [{"instId": "BTC_USDT", "details": [{"side": "sell", "bkPx": "100", "sz": "1000", "ts": str(HOUR)}]}]
    assert sources.READERS["OKX"].liquidations(Answers(public=okx), BTC) == [(HOUR, True, 100.0, 100.0)]
    gate = [{"order_size": "1000", "fill_price": "100", "time": HOUR // 1000}]  # achat forcé : un short est fermé
    assert sources.READERS["GATE"].liquidations(Answers(liq_orders=gate), BTC) == [(HOUR, False, 100.0, 100.0)]
    htx = {"code": 200, "data": [{"price": D(100), "volume": D(1000), "direction": "buy", "created_at": HOUR}]}
    assert sources.READERS["HTX"].liquidations(Answers(linear=htx), BTC) == [(HOUR, False, 100.0, 100.0)]


def test_an_absent_measure_is_none_never_zero():
    rows = [{"symbol": "BTC_USDT", "lastPrice": "100"}]
    found = sources.READERS["MEXC"].snapshots(Answers(ticker=rows, funding=[]), {"BTC": BTC})["BTC"]
    assert found == (100.0,) + (None,) * 7


def test_mark_and_index_are_kept_apart_from_the_last_price():
    rows = [{"symbol": "BTC_USDT", "lastPrice": "100", "holdVol": "1000", "fairPrice": "101", "indexPrice": "102"}]
    found = sources.READERS["MEXC"].snapshots(Answers(ticker=rows, funding=[]), {"BTC": BTC})["BTC"]
    assert (found.price, found.oi_usdt, found.mark, found.index, found.settled_pct) == (100.0, 100.0, 101.0, 102.0, None)


def test_an_optional_reading_that_fails_keeps_the_positions():
    class Client:
        def data(self, path, plain=False):
            if path.startswith(("public/mark-price", "market/index-tickers")):
                raise SourceInvalid("refus")
            row = {"instId": "BTC_USDT", "oi": "1000", "last": "100", "fundingRate": "0.0001", "settFundingRate": "0.0002"}
            return [row]

    found = sources.READERS["OKX"].snapshots(Client(), {"BTC": BTC})["BTC"]
    assert found.oi_usdt == 100.0 and (found.mark, found.index) == (None, None)
    assert (found.rate_pct, found.settled_pct) == pytest.approx((0.01, 0.02))


# ── Positions douteuses ──────────────────────────────────────────────────────
def held(quantity, price=100.0):
    return sources.Snapshot(price, quantity * price, 0.01, None, None)


def test_a_short_jump_of_positions_becomes_unknown_never_corrected():
    guard = sources.Doubt()
    assert guard.check(HOUR, held(1000)) == (held(1000), None)
    value, refused = guard.check(HOUR + MIN, held(800))
    assert (value.oi_usdt, value.price, value.rate_pct, refused) == (None, 100.0, 0.01, [800, 1000])
    assert guard.check(HOUR + 2 * MIN, held(1001)) == (held(1001), None)


def test_a_price_move_alone_is_not_a_jump_of_positions():
    guard = sources.Doubt()
    guard.check(HOUR, held(1000, 100.0))
    assert guard.check(HOUR + MIN, held(1000, 130.0))[1] is None


def test_a_lasting_jump_is_admitted_after_ten_minutes():
    guard = sources.Doubt()
    guard.check(HOUR, held(1000))
    refused = [guard.check(HOUR + n * MIN, held(1300))[1] is not None for n in range(1, 13)]
    assert refused == [True] * 10 + [False] * 2


def test_after_a_long_silence_nothing_is_left_to_compare():
    guard = sources.Doubt()
    guard.check(HOUR, held(1000))
    assert guard.check(HOUR + 61 * MIN, held(1300))[1] is None


def test_limit_a_guard_that_starts_on_a_false_value_refuses_the_right_ones_first():
    """Limite connue : au démarrage, rien ne dit laquelle des deux quantités est vraie."""
    guard = sources.Doubt()
    guard.check(HOUR, held(800))
    assert guard.check(HOUR + MIN, held(1000))[0].oi_usdt is None
    assert guard.check(HOUR + 11 * MIN, held(1000))[0].oi_usdt == 100_000


# ── Continuité ───────────────────────────────────────────────────────────────
class Feedable:
    limit, pages, numbered = 3, 4, False

    def __init__(self, trades):
        self.trades = trades

    def page(self, client, item, before):
        rows = sorted(self.trades, key=lambda t: -int(t.key))
        return [t for t in rows if before is None or int(t.key) < int(before)][:3]


def test_catch_up_pages_back_to_the_last_known_trade():
    source = Feedable([trade(n, HOUR + n) for n in range(1, 11)])
    fresh, joined = collect.catch_up(source, None, BTC, {"1", "2", "3"})
    assert ([t.key for t in fresh], joined) == ([str(n) for n in range(4, 11)], True)
    source.pages = 2  # 5 à 10 seulement : la 4 est perdue, et cela se sait
    fresh, joined = collect.catch_up(source, None, BTC, {"1", "2", "3"})
    assert ([t.key for t in fresh], joined) == ([str(n) for n in range(5, 11)], False)


def test_a_recent_page_with_holes_is_filled_from_the_history():
    """OKX, en forte activité : la page récente saute des numéros que l'historique donne."""
    trades = [trade(n, HOUR + n) for n in range(1, 41)]

    class Okx:
        limit, pages, numbered = 40, 4, True
        lost, asked = set(), 0

        def page(self, client, item, before):
            self.asked += 1
            hidden = {20, 21, 30} | self.lost if before is None else self.lost
            rows = [t for t in reversed(trades) if int(t.key) not in hidden and (before is None or int(t.key) < int(before))]
            return rows[: 35 if before is None else 5]

    source, seen = Okx(), {str(n) for n in range(1, 11)}
    fresh, joined = collect.catch_up(source, None, BTC, seen)
    assert ([int(t.key) for t in fresh], joined, source.asked) == (list(range(11, 41)), True, 3)
    source.lost = {8, 9, 11}  # la reprise elle-même manque : la page touche du déjà lu, sans rejoindre la dernière
    fresh, joined = collect.catch_up(source, None, BTC, seen)
    assert ([int(t.key) for t in fresh], joined) == (list(range(12, 41)), False)
    source.lost = {25}  # introuvable partout : la suite sans trou, et un trou déclaré
    fresh, joined = collect.catch_up(source, None, BTC, set())
    assert ([int(t.key) for t in fresh], joined) == (list(range(26, 41)), False)


def taken(*steps):
    book, feed = (book := collect.Book("BTC")), collect.Feed("OKX", BTC, book)
    for trades, joined, asked in steps:
        book.take(feed, trades, joined, asked)
    return book


def test_cover_grows_and_a_gap_opens_a_new_span():
    at = HOUR + 10 * MIN
    book = taken(([trade(1, at)], False, at + 5_000), ([], True, at + 9_000), ([trade(9, at + 30_000)], False, at + 40_000))
    assert book.hours[HOUR].venues["OKX"]["cover"] == [[at + 1, at + 8_000], [at + 30_001, at + 39_000]]


def test_cover_crosses_the_hour():
    end = HOUR + cells.HOUR_MS
    book = taken(([trade(1, end - 9_000)], False, end - 5_000), ([trade(2, end + 100)], True, end + 5_000))
    assert book.hours[HOUR].venues["OKX"]["cover"] == [[end - 8_999, end]]
    assert book.hours[end].venues["OKX"]["cover"] == [[end, end + 4_000]]


def test_a_trade_later_than_its_closed_hour_is_a_gap():
    end = HOUR + cells.HOUR_MS
    asked = end + 6 * MIN
    book = taken(([trade(1, end + MIN)], False, end + 2 * MIN), ([trade(2, end - 5)], True, asked))
    assert HOUR not in book.hours
    assert book.hours[end].venues["OKX"]["cover"] == [[end + MIN + 1, end + 2 * MIN - 1_000], [asked, asked]][:1]


def test_neighbour_fills_become_one_execution():
    at = HOUR + 1
    rows = [trade(1, at, 100, 10), trade(2, at, 102, 30), trade(3, at, 99, 5, False), trade(4, at + 1, 99, 5, False)]
    assert collect.executions(rows) == [[at, 101.5, 40, True], [at, 99, 5, False], [at + 1, 99, 5, False]]


def test_a_fast_venue_does_not_push_out_the_others():
    rows = [[n, "HTX", 1.0, 1.0, 1] for n in range(100)] + [[100 + n, "OKX" if n % 100 else "HTX", 1.0, 1.0, 1] for n in range(400)]
    kept = collect.latest_rows(rows)
    assert kept[-300:] == rows[-300:] and kept == sorted(kept, key=lambda row: row[0])
    assert sum(row[1] == "HTX" for row in kept) == 60 and sum(row[1] == "OKX" for row in kept) == 297
    assert collect.latest_rows(rows[:50]) == rows[:50] and collect.latest_rows(kept) == kept


def test_htx_fills_of_one_order_keep_their_sequence():
    """HTX publie du plus ancien au plus récent : dans une même milliseconde, le dernier prix servi reste le dernier."""
    fills = [{"id": n + 1, "ts": HOUR + 5, "price": D(100 - n), "amount": D(40), "direction": "sell"} for n in range(3)]
    data = [{"data": fills}, {"data": [{**fills[0], "id": 9, "ts": HOUR + 9, "price": D(90)}]}]
    found, _ = collect.catch_up(sources.READERS["HTX"], Answers(linear_swap_ex=data), BTC, set())
    assert [trade.price for trade in found] == [100.0, 99.0, 98.0, 90.0]


def test_hour_document_round_trip_and_refusals():
    at = HOUR + 10 * MIN
    doc = json.loads(json.dumps(taken(([trade(1, at), trade(2, at + 9, 101, 7, False)], False, at + 5_000)).hours[HOUR].document()))
    assert cells.Hour.restore(doc).document() == doc
    row = doc["venues"]["OKX"]["minutes"]["10"]
    assert row[:5] == [100.0, 101, 100.0, 101, 2] and sum(c[1] for c in row[5]) == 10 and sum(c[2] for c in row[5]) == 7
    for change in (
        lambda d: d.update(tick=0), lambda d: d.update(hour_ms=1), lambda d: d["venues"]["OKX"].update(cover=[[HOUR, HOUR]]),
        lambda d: d["venues"]["OKX"]["minutes"].update({"60": d["venues"]["OKX"]["minutes"]["10"]}),
        lambda d: d["venues"]["OKX"]["minutes"]["10"].__setitem__(2, 500),
    ):  # fmt: skip
        bad = json.loads(json.dumps(doc))
        change(bad)
        with pytest.raises((ValueError, KeyError)):
            cells.validate(bad)


@pytest.mark.parametrize("price,tick", [(50_000, 10), (62, 0.01), (0.05, 0.00001), (1_800, 0.2), (1, 0.0002)])
def test_nice_tick(price, tick):
    assert cells.nice_tick(price) == pytest.approx(tick)
    assert cells.level(price, cells.nice_tick(price)) == round(price / tick)


# ── Service ──────────────────────────────────────────────────────────────────
@pytest.fixture
def folders(tmp_path):
    state, live = tmp_path / "state", tmp_path / "live"
    state.mkdir()
    live.mkdir()
    return state, live


def test_restart_does_not_count_twice(folders, monkeypatch):
    now = HOUR + 20 * MIN
    monkeypatch.setattr(collect, "now_ms", lambda: now)
    trades = [trade(n, now - 60_000 + n * 10_000) for n in range(6)]
    for expected in (6, 6):
        tape = collect.Tape(*folders, assets=("BTC",))
        tape.books["BTC"].take(collect.Feed("OKX", BTC, tape.books["BTC"]), trades, False, now)
        tape.flush(everything=True)
        doc = json.loads((folders[0] / "heures/BTC_USDT" / f"{HOUR}.json").read_text())
        assert sum(row[4] for row in doc["venues"]["OKX"]["minutes"].values()) == expected


def test_closed_hour_goes_to_disk_and_old_hours_leave(folders, monkeypatch):
    clock = [HOUR + 59 * MIN]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    tape = collect.Tape(*folders, assets=("BTC",))
    feed, book = collect.Feed("OKX", BTC, tape.books["BTC"]), tape.books["BTC"]
    book.take(feed, [trade(1, clock[0] - 5)], False, clock[0])
    tape.flush()
    closed = folders[0] / "heures/BTC_USDT" / f"{HOUR}.json"
    assert not closed.exists() and (folders[1] / f"BTC_USDT.{HOUR}.json").exists()
    clock[0] = HOUR + 67 * MIN
    book.take(feed, [trade(2, clock[0] - 5)], True, clock[0])
    tape.flush()
    assert closed.exists() and not (folders[1] / f"BTC_USDT.{HOUR}.json").exists() and HOUR not in book.hours
    clock[0] += (collect.KEEP_DAYS + 1) * views.DAY_MS
    tape.prune()
    assert not closed.exists()


def test_books_stay_on_disk_one_line_per_minute(folders, monkeypatch):
    clock = [HOUR + 10 * MIN]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    tape = collect.Tape(*folders, assets=("BTC",))
    row = orders.summary([(99.0, 5.0), (90.0, 1.0)], [(101.0, 7.0), (110.0, 1.0)], 1.0, clock[0])
    tape.orders["BTC"].update(unit=1.0, venues={"OKX": row})
    for shift in (0, 20_000, 60_000):
        tape.write_orders("BTC", HOUR + 10 * MIN + shift)
    path = folders[0] / "carnets/BTC_USDT" / f"{HOUR}.jsonl"
    lines = [json.loads(line) for line in path.read_bytes().splitlines() if line]
    assert [line["minute"] for line in lines] == [HOUR + 10 * MIN, HOUR + 11 * MIN]
    assert lines[0]["venues"]["OKX"] == {"first": 90, "buy": row["buy"], "sell": row["sell"], "at": clock[0], "bid": 99.0, "ask": 101.0, "bands": row["bands"]}
    raw = path.read_bytes()
    tape.pack_orders()
    assert path.exists()  # heure en cours
    clock[0] = HOUR + 66 * MIN
    tape.pack_orders()
    assert not path.exists() and gzip.decompress(path.with_suffix(".jsonl.gz").read_bytes()) == raw
    clock[0] = HOUR + (collect.BOOK_DAYS + 1) * views.DAY_MS
    tape.prune()
    assert not list(path.parent.iterdir())


def test_a_lone_absurd_open_interest_is_unknown_and_a_real_move_is_kept():
    five = 5 * MIN
    rows = [[HOUR + k * five, {"HTX": [100.0, held * 100.0, 0.01], "OKX": [100.0, 5e5, None]}] for k, held in enumerate((1654, 1305, 1659, 1300, 1301))]
    cleaned = reader._without_lone_values(rows)
    assert [row[1]["HTX"][1] for row in cleaned] == [165400.0, None, 165900.0, 130000.0, 130100.0]
    assert cleaned[1][1]["HTX"][::2] == [100.0, 0.01] and cleaned[1][1]["OKX"] == rows[1][1]["OKX"]
    assert rows[1][1]["HTX"][1] == 130500.0  # le relevé d'origine n'est pas modifié
    assert reader._held_series({"samples": cleaned}, ["HTX"], [rows[1][0]])["usdt"] == [None]
    assert reader._without_lone_values(rows[:2]) == rows[:2]  # sans relevé suivant, rien ne prouve l'erreur


def test_samples_hold_only_values_read_in_their_slot(folders, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: HOUR)
    tape = collect.Tape(*folders, assets=("BTC",))
    tape.latest["BTC"] = {"OKX": [HOUR + 5, 100.0, 1e6, 0.01, 8, None], "HTX": [HOUR - 5, 100.0, 1e6, 0.01, None, None]}
    tape.sample(HOUR + 30_000)
    assert tape.books["BTC"].derivatives["samples"] == []
    tape.sample(HOUR + 80_000)
    tape.sample(HOUR + 90_000)
    assert tape.books["BTC"].derivatives["samples"] == [[HOUR, {"OKX": [100.0, 1e6, 0.01]}]]
    assert tape.books["BTC"].derivatives["marks"] == [[HOUR, {}]]  # relevé sans ces mesures : rien n'est inventé


def test_marks_and_refusals_are_written_beside_the_samples(folders, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: HOUR)
    tape = collect.Tape(*folders, assets=("BTC",))
    good, false = held(1000)._replace(mark=101.0, index=102.0, hours=8), held(800)._replace(mark=101.0, index=102.0, hours=8)
    tape.doubt("HTX", "BTC", HOUR - 5, good)
    tape.latest["BTC"]["HTX"] = [HOUR + 5, *tape.doubt("HTX", "BTC", HOUR + 5, false)]
    tape.sample(HOUR + 80_000)
    found = tape.books["BTC"].derivatives
    assert found["samples"] == [[HOUR, {"HTX": [100.0, None, 0.01]}]]
    assert found["marks"] == [[HOUR, {"HTX": [HOUR + 5, 101.0, 102.0, None, 8]}]]
    assert found["refused"] == [[HOUR + 5, "HTX", "positions", 800, 1000]]
    again = collect.Tape(*folders, assets=("BTC",))
    assert {name: again.books["BTC"].derivatives[name] for name in ("samples", "marks", "refused")} == {
        name: found[name] for name in ("samples", "marks", "refused")
    }


def test_client_waits_after_a_rate_refusal(monkeypatch):
    slept, calls = [], []
    monkeypatch.setattr(collect.time, "sleep", slept.append)

    def get(url):
        calls.append(url)
        if len(calls) == 1:
            raise collect.Refused(429)
        return {"success": True, "data": [1]}

    client = collect.Client(VENUES["MEXC"], collect.Pace(0.1), get)
    assert client.data("ticker") == [1] and slept[-1] > 1


# ── Calculs ──────────────────────────────────────────────────────────────────
def minute(n, levels, venue="OKX", o=None, c=None, count=3):
    """``levels`` : {rang: (ventes, achats)}, pas de 1."""
    low, high = min(levels), max(levels) + 0.9
    row = [o or low + 0.5, high, low, c or high, count, [[y, b, s] for y, (s, b) in sorted(levels.items())], []]
    return views.Minute(HOUR + n * MIN, venue, row)


def series(found, count, group=1, spans=None):
    return views.bars(found, spans or {"OKX": [[HOUR, HOUR + cells.HOUR_MS]]}, "OKX", HOUR, MIN, count, group)


def test_bars_follow_one_venue_and_add_every_amount():
    found = [minute(0, {10: (1, 2)}), minute(0, {90: (5, 1)}, "HTX"), minute(2, {11: (0, 4)})]
    first, empty, last = series(found, 3, spans={"OKX": [[HOUR, HOUR + 9 * MIN]], "HTX": [[HOUR, HOUR + MIN]]})
    assert (first["l"], first["h"], first["buy"], first["sell"], first["delta"], first["poc"]) == (10, 10.9, 3, 6, -3, 90)
    assert first["gaps"] == [] and last["gaps"] == ["HTX"]
    assert empty["o"] is None and empty["levels"] == [] and empty["poc"] is None


def test_cumulative_delta_and_vwap_restart_at_midnight():
    end = DAY + views.DAY_MS
    found = [views.Minute(end + n * MIN, "OKX", [1, 2, 1, 2, 1, [[y, b, s]], []]) for n, (y, s, b) in enumerate(
        [(10, 0, 5), (20, 0, 15), (30, 3, 1)], start=-1)]  # fmt: skip
    out = views.bars(found, {}, "OKX", end - MIN, MIN, 3, 1)
    views.with_cumulative(found, out, MIN)
    views.with_vwap(found, out, MIN, 1.0)
    assert [bar["cvd"] for bar in out] == [5, 15, 13]
    assert out[0]["vwap"] == 10.5 and out[1]["vwap"] == 20.5
    assert out[2]["vwap"] == pytest.approx((20.5 * 15 + 30.5 * 4) / 19)
    assert out[2]["sigma"] == pytest.approx(math.sqrt(15 * 4 / 19**2) * 10)


def test_value_area():
    assert views.value_area([]) is None
    assert views.value_area([[1, 5], [2, 50], [3, 25], [4, 10], [5, 10]]) == {"poc": 2, "vah": 3, "val": 2}
    assert views.value_area([[7, 3]]) == {"poc": 7, "vah": 7, "val": 7}


def test_imbalance_is_diagonal_and_silent_without_a_counterpart():
    levels = {1: (10, 0), 2: (0, 30), 3: (5, 0)}
    assert views.imbalance(levels, 2, 3) == (False, True)
    assert views.imbalance(levels, 2, 3.1) == (False, False)
    assert views.imbalance(levels, 3, 1.5) == (False, False)
    assert views.imbalance({1: (90, 0), 2: (0, 30)}, 1, 3) == (True, False)


def test_readings():
    climb = {10: (10, 1), 11: (10, 40), 12: (10, 40), 13: (1, 40)}
    out = series([minute(0, climb, c=13.5), minute(1, {13: (1, 1), 14: (0, 9)}), minute(2, {9: (1, 0), 10: (3, 1)}, o=10.5, c=9.2)], 3)
    marks = views.readings(out, 1.0, 3)
    assert marks["zones"] == [{"bar": 0, "side": "buy", "low": 11, "high": 13, "until": 2}]
    assert {"bar": 0, "level": 13, "side": "high"} not in marks["unfinished"]  # dépassé par la bougie suivante
    assert {"bar": 2, "level": 10, "side": "high"} in marks["unfinished"]
    assert marks["naked_poc"] == [{"bar": 0, "level": out[0]["poc"]}, {"bar": 1, "level": 14}]


def test_absorption_and_divergence():
    out = series([minute(0, {10: (80, 20), 11: (5, 5), 12: (5, 5)}, o=10.2, c=12.5)], 1)
    marks = views.readings(out, 1.0, 3)
    assert marks["absorption"] == [{"bar": 0, "level": 10, "side": "buyers"}]
    assert marks["divergence"] == [{"bar": 0, "delta": "negative"}]


def test_a_gap_hides_the_rate_not_the_amounts():
    found = [minute(n, {10: (1, 1)}) for n in range(60)]
    whole = views.flow(found, {"OKX": [[HOUR, HOUR + 60 * MIN]]}, "OKX", HOUR + 60 * MIN)
    assert [round(item["rate"], 6) if item["rate"] else None for item in whole] == [1, 1, 1, None]
    holed = views.flow(found, {"OKX": [[HOUR + MIN, HOUR + 60 * MIN]]}, "OKX", HOUR + 60 * MIN)
    assert holed[0]["gaps"] == [] and holed[0]["rate"] is None and holed[3]["gaps"] == ["OKX"] and holed[3]["buy"] == 60


def test_lever_zones_disappear_once_touched():
    bar = {"at": 0, "o": 100.0, "h": 100.0, "l": 100.0, "c": 100.0, "buy": 100.0, "sell": 50.0}
    zones = views.lever_zones([bar], 0.5)
    assert {(side, lever) for side, lever, *_ in zones} == {(side, lever) for side in ("long", "short") for lever in views.LEVERAGE}
    ten = next(row for row in zones if row[:2] == ["long", 10])
    assert ten[2] <= 100 * (1 - 0.1 + views.MAINTENANCE) < ten[3] and ten[4] == 0
    assert max(row[5] for row in zones) == 1  # une force relative, jamais un montant
    later = views.lever_zones([bar, {**bar, "l": 95.0, "buy": 0.0, "sell": 0.0}], 0.5)
    assert {lever for side, lever, *_ in later if side == "long"} == {10} and len(later) == 5


# ── API ──────────────────────────────────────────────────────────────────────
CLOCK = HOUR + 40 * MIN + 30_000


@pytest.fixture
def served(folders, monkeypatch):
    """Deux exchanges pendant 30 h, HTX muet pendant la dernière demi-heure."""
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    tape = collect.Tape(*folders, assets=("BTC",))
    book, first = tape.books["BTC"], CLOCK - 30 * cells.HOUR_MS
    book.tick = 1.0
    for venue, every, stop in (("OKX", 20_000, CLOCK), ("HTX", 60_000, CLOCK - 30 * MIN)):
        for n, at in enumerate(range(first, stop, every)):
            hour = book._hour(at)
            price, usdt = 5_000 + 30 * math.sin(at / 3e6) + (n % 7), 100 + n % 13 * 50
            hour.add(venue, at, price, usdt, n % 3 > 0)
            hour.biggest(venue, at, price, usdt, n % 3 > 0)
        for start in range(first // cells.HOUR_MS * cells.HOUR_MS, CLOCK, cells.HOUR_MS):
            book._hour(start).covered(venue, first, stop)
    book.recent = [[CLOCK - 900, "OKX", 5001.0, 250.0, 1], [CLOCK - 500, "HTX", 5002.0, 90.0, 0]]
    book.derivatives["samples"] = [
        [at, {"OKX": [5000.0, 5e6 + (at - first) / 1e3, 0.01], "HTX": [5000.0, 1e6, -0.02]}]
        for at in range(first // 300_000 * 300_000, CLOCK, 300_000)
    ]  # fmt: skip
    book.derivatives.update(
        liquidations=[[CLOCK - 20 * MIN, "OKX", 1, 4990.0, 1234.0], [CLOCK - 21 * MIN, "HTX", 0, 5030.0, 99.0]],
        liquidations_since={"OKX": first, "HTX": first},
    )
    tape.latest["BTC"] = {"OKX": [CLOCK - 9_000, 5000.0, 5e6, 0.01, 8, HOUR], "HTX": [CLOCK - 9_000, 5001.0, 1e6, -0.02, None, None]}
    for name in ("OKX", "HTX"):
        tape.status[name].update(contracts={"BTC_USDT": f"BTC-{name}"}, trades_ms=CLOCK - 2_000, derivatives_ms=CLOCK - 9_000)
    tape.flush(everything=True)
    monkeypatch.setenv(reader.STATE_ENV, str(folders[0]))
    monkeypatch.setenv(reader.LIVE_ENV, str(folders[1]))
    monkeypatch.setattr(reader.time, "time_ns", lambda: CLOCK * 1_000_000)
    reader._cache.clear()
    client = TestClient(api_app.app)

    def get(view, status=200, **params):
        response = client.get(f"/api/operator/v1/market/tape/{view}", params={"symbol": "BTC_USDT", **params})
        assert response.status_code == status, response.text
        assert response.headers["cache-control"] == "no-store"
        return response.json()

    get.client, get.state, get.live = client, *folders
    return get


def test_footprint_adds_up(served):
    for interval, (_, count) in views.INTERVALS.items():
        doc = served("footprint", interval=interval)
        assert len(doc["bars"]) == count and doc["end_ms"] % doc["step_ms"] == 0
        for bar in (bar for bar in doc["bars"] if bar["delta"] is not None):
            assert abs(sum(row[2] - row[1] for row in bar["levels"]) - bar["delta"]) <= len(bar["levels"]) + 1
            assert bar["min"] <= bar["delta"] <= bar["max"]
            if bar["levels"]:
                assert bar["levels"][0][0] * doc["price_step"] <= bar["l"] and bar["h"] < (bar["levels"][-1][0] + 1) * doc["price_step"]
    assert doc["bars"][0]["o"] is None and "OKX" in doc["bars"][0]["gaps"]  # 4 h : la collecte n'existait pas encore
    doc = served("footprint")
    assert doc["reference"] == "OKX" and doc["bars"][-1]["gaps"] == ["HTX"] and doc["bars"][0]["gaps"] == []
    assert sum(volume for _, volume, _ in doc["profile"]) == pytest.approx(sum(b["buy"] + b["sell"] for b in doc["bars"] if b["buy"] is not None), abs=99)
    assert served("footprint", source="OKX")["bars"][-1]["gaps"] == []


def test_footprint_fits_the_bars_on_screen(served):
    free = served("footprint")
    for fit, rows in ((4, 8), (4, 12), (9, 12)):
        doc = served("footprint", fit=fit, rows=rows)
        shown = [row[0] for bar in doc["bars"][-fit:] for row in bar["levels"]]
        assert shown and max(shown) - min(shown) < rows
        for a, b in zip(doc["bars"], free["bars"]):  # seul le regroupement change, pas les totaux
            assert all(a[key] == b[key] for key in ("at", "o", "h", "l", "c", "buy", "sell", "delta", "cvd", "gaps"))
    for bad in ({"fit": 49}, {"fit": -1}, {"fit": 4, "rows": 5}, {"fit": 4, "rows": 121}):
        assert served("footprint", 400, **bad)["error_code"] == "TAPE_BAD_REQUEST"


def test_footprint_can_end_at_a_past_instant(served):
    now = served("footprint", interval="15m")
    end = now["end_ms"] - 20 * now["step_ms"]
    past = served("footprint", interval="15m", end=end)
    assert past["end_ms"] == end and len(past["bars"]) == len(now["bars"])
    held = {bar["at"]: bar for bar in now["bars"]}
    shared = [bar for bar in past["bars"] if bar["at"] in held]
    assert len(shared) == len(now["bars"]) - 20
    assert all(bar[key] == held[bar["at"]][key] for bar in shared for key in ("o", "h", "l", "c", "buy", "sell", "gaps"))
    assert served("footprint", interval="15m", end=now["end_ms"] + 10 * now["step_ms"])["end_ms"] == now["end_ms"]  # jamais le futur


def test_thirty_minutes_everywhere(served):
    for view in ("footprint", "micro", "derivatives", "history"):
        doc = served(view, interval="30m")
        assert doc["step_ms"] == 1_800_000 and all(row is None or (row["at"] if isinstance(row, dict) else row[0]) % 1_800_000 == 0 for row in doc.get("bars", []))
    half, quarter = served("micro", interval="30m")["bars"][-1], served("micro", interval="15m")["bars"]
    parts = [bar for bar in quarter if half["at"] <= bar["at"] < half["at"] + 1_800_000]
    assert len(parts) == 2 and half["buy"] == pytest.approx(sum(bar["buy"] for bar in parts), abs=2)


def test_footprint_profile_and_positions(served):
    doc = served("footprint")
    assert doc["liq_sources"] == ["OKX", "HTX"] and all(bar["liq_known"] for bar in doc["bars"])
    held = [bar for bar in doc["bars"] if bar["levels"]]
    assert sum(buy for _, _, buy in doc["profile"]) == pytest.approx(sum(bar["buy"] for bar in held), abs=99)
    assert doc["profile_delta"] == pytest.approx(sum(bar["delta"] for bar in held), abs=99)
    average = sum(row[1] for row in doc["profile"]) / len(doc["profile"])
    assert doc["area"]["poc"] in doc["nodes"]["high"] and all(
        dict((row[0], row[1]) for row in doc["profile"])[y] <= 0.5 * average + 1 for y in doc["nodes"]["low"]
    )
    bars = [{"o": 10, "c": c, "oi_delta": change} for c, change in ((11, 5), (9, 7), (11, -2), (9, -3), (10, 4), (11, None), (11, 1))]
    reader._with_positions(bars)
    assert [bar["oi_kind"] for bar in bars] == ["new_longs", "new_shorts", "short_cover", "long_exit", None, None, "new_longs"]
    assert [(bar["net_longs"], bar["net_shorts"]) for bar in bars] == [(5, 0), (5, 7), (5, 5), (2, 5), (2, 5), (None, None), (3, 5)]
    for a, b in zip(doc["bars"], served("derivatives")["bars"]):
        assert all(a[key] == b[key] for key in ("at", "long_liq", "short_liq", "liq_known"))
    live = served("live")
    assert live["per_second"] is None or live["per_second"] > 0
    assert reader._pace([[0], [30_000], [70_000], [90_000]]) == 0.03 and reader._pace([[0], [10_000]]) == 0.2
    assert reader._pace([]) is None and reader._pace([[5]]) is None


def test_activity_compares_with_the_twenty_bars_before(served):
    doc = served("footprint", source="OKX")
    *before, last = [bar["buy"] + bar["sell"] for bar in doc["bars"][-21:]]
    assert doc["activity"] == {"relative_volume": pytest.approx(last / sorted(before)[10], rel=0.1), "bars": 20}
    assert served("footprint")["activity"] is None  # HTX n'est pas lu jusqu'au bout


def test_one_venue_plus_the_other_is_everything(served):
    total, okx, htx = (served("micro", source=source, interval="1h")["bars"] for source in ("ALL", "OKX", "HTX"))
    for a, b, c in zip(total, okx, htx):
        assert abs(a["buy"] - b["buy"] - c["buy"]) <= 1 and a["c"] == b["c"]


def test_profile_ranges(served):
    doc = served("profile")
    assert [c["name"] for c in doc["columns"]] == ["Asie", "Londres", "New York"]
    assert [c["running"] for c in doc["columns"]] == [False, True, False]
    assert doc["columns"][2]["end_ms"] < DAY  # New York : la séance d'hier
    tpo = served("profile", kind="tpo")["columns"]
    assert len(tpo) == 4 and max(row[3] for row in tpo[2]["rows"]) <= 24 and tpo[2]["first_hour"]
    assert tpo[1]["first_hour"] is None and tpo[1]["gaps"] == ["OKX"]  # sa première heure n'a pas été lue
    fixed = served("profile", range="fixed", **{"from": "9", "to": "11"})["columns"][0]
    assert fixed["start_ms"] == DAY + 9 * cells.HOUR_MS - views.DAY_MS
    served("profile", 400, range="fixed", **{"from": "9", "to": "9"})
    few = served("profile", range="bars", rows="12")["columns"][0]["rows"]
    assert few[-1][0] - few[0][0] <= 12 and tpo[-1]["poc_open"] is None and all(c["shape"] in ("P", "D", "b", None) for c in tpo)


def test_profile_shape_and_open_poc():
    rows = [[y, 0, 0, 1] for y in range(10)]
    assert [reader._shape({"poc": poc}, rows) for poc in (0, 5, 9)] == ["b", "D", "P"] and reader._shape(None, []) is None
    columns = [{"area": {"poc": poc}, "rows": [[y, 0, 0, 1] for y in held], "gaps": gaps} for poc, held, gaps in
               ((1, (1, 2), []), (5, (4, 5), []), (3, (2, 3), []))]  # fmt: skip
    reader._with_open_poc(columns)
    assert [column["poc_open"] for column in columns] == [True, True, None]
    columns[2]["gaps"] = ["OKX"]
    reader._with_open_poc(columns)
    assert columns[0]["poc_open"] is None  # une lecture à trou ne prouve pas l'absence de retour
    columns[2]["rows"].append([1, 0, 0, 1])
    reader._with_open_poc(columns)
    assert columns[0]["poc_open"] is False


def test_whale_tape_is_latest_first(served):
    span = {"from": str(CLOCK // cells.HOUR_MS * cells.HOUR_MS - cells.HOUR_MS), "to": str(CLOCK // cells.HOUR_MS * cells.HOUR_MS)}
    doc = served("executions", **span)
    assert doc["latest"] == [] and doc["largest"]
    floor = doc["largest"][len(doc["largest"]) // 2][3]
    latest = served("executions", **span, min_usd=str(floor))["latest"]
    assert latest and all(row[3] >= floor for row in latest) and [row[0] for row in latest] == sorted((row[0] for row in latest), reverse=True)


def test_derivatives(served):
    doc = served("derivatives")
    assert doc["oi"]["usdt"] == 6e6 and doc["oi"]["sources"] == ["OKX", "HTX"] and doc["oi"]["changes_pct"]["1"] > 0
    assert doc["liquidations"]["long"] == 1234 and doc["liquidations"]["short"] == 99 and doc["liquidations"]["known"]
    okx, htx = doc["venues"]
    assert okx["per_day_pct"] == pytest.approx(0.03) and htx["per_day_pct"] is None  # période non publiée : aucun coût par jour
    assert doc["funding"]["per_day_pct"] == pytest.approx(0.03)
    assert doc["levers"]["zones"] and doc["levers"]["real"] == [] and doc["levers"]["real_read_ms"] is None  # adresses pas lues
    assert doc["bars"][0]["delta"] is not None and doc["bars"][-1]["cvd"] is not None
    flows = [bar["oi_flow"] for bar in doc["bars"] if bar["oi_flow"] is not None]
    assert flows and sum(flows) == pytest.approx(doc["oi"]["window_pct"] / 100 * 6e6, rel=0.05)  # la somme des bougies fait la période
    assert doc["reading"]["oi"] in (0, 1) and doc["usual_pct"]["oi"] > 0
    assert doc["funding"]["level"] == "usual"


# ── Passé public ─────────────────────────────────────────────────────────────
class Archive:
    """OKX et Gate, jusqu'à ``now`` : une ligne toutes les cinq minutes ou toutes les heures. Gate peut tomber."""

    def __init__(self, now_s):
        self.now, self.down, self.calls = now_s, False, []

    def __call__(self, url):
        self.calls.append(url)
        query = {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}
        if "open-interest-history" in url:
            step, end = {"5m": 300, "1H": 3600}[query["period"]], int(query["end"]) // 1000
            rows = [at for at in range((end - 1) // step * step, self.now - past.DAY_S * 70, -step)][:100]
            return {"code": "0", "data": [[str(at * 1000), str(1000 + at // step % 7), "1", "1"] for at in rows]}
        if "candles" in url and "okx" in url:
            step, end = {"5m": 300, "1H": 3600}[query["bar"]], int(query["after"]) // 1000
            rows = [at for at in range((end - 1) // step * step, self.now - past.DAY_S * 70, -step)][: int(query["limit"])]
            return {"code": "0", "data": [[str(at * 1000), "100", "102", "99", "101", "5", "5", "500", "1"] for at in rows]}
        if self.down:
            raise OSError("coupure")
        step = {"5m": 300, "1h": 3600}[query["interval"]]
        rows = range(-(-int(query["from"]) // step) * step, self.now, step)[:1000]
        return [{"time": at, "open_interest": 4000, "long_liq_usd_new": D("7.5"), "short_liq_usd_new": 0} for at in rows]


def reading_past(folders, monkeypatch, archive):
    clock = [archive.now * 1000]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    tape = collect.Tape(*folders, assets=("BTC",), get=archive)
    tape.paces = {name: collect.Pace(0) for name in collect.VENUES}
    items = {"OKX": BTC, "GATE": BTC}
    clients = {name: tape.client(name) for name in past.VENUES}

    def read(now_s=None):
        archive.now = now_s or archive.now
        clock[0] = archive.now * 1000
        done = tape.take_past("BTC", clients, items)
        return done, past.validate(json.loads((folders[0] / "passe/BTC_USDT.json").read_bytes()), "BTC_USDT")

    return read


def test_past_holds_closed_periods_and_fills_a_silent_venue_later(folders, monkeypatch):
    now = CLOCK // 1000
    archive = Archive(now)
    read = reading_past(folders, monkeypatch, archive)
    archive.down = True
    done, doc = read()
    size = float(BTC.size)
    assert not done and doc["price_venue"] == "OKX"
    assert len(doc["fine"]) == 5 * 288 and len(doc["coarse"]) == 60 * 24
    assert all(row[1:5] == [100, 102, 99, 101] and row[6:9] == [None] * 3 for row in doc["fine"])  # Gate muet : inconnu, pas zéro
    assert all(row[9] == 500 for row in doc["fine"] + doc["coarse"])  # volume en USDT de l'exchange des bougies
    assert doc["fine"][-1][0] // 1000 + 300 <= now - past.SETTLE_S
    archive.down = False
    done, doc = read()
    assert done and all(row[6:9] == [2000 * size, 7.5, 0] for row in doc["fine"] + doc["coarse"])  # un seul côté compté
    archive.calls.clear()
    done, doc = read(now + 3600)
    assert done and len(archive.calls) <= 8 and len(doc["fine"]) == 5 * 288 + 12  # seulement ce qui manque
    assert [b[0] - a[0] for a, b in zip(doc["fine"], doc["fine"][1:])] == [300_000] * (len(doc["fine"]) - 1)


def test_past_written_before_the_volume_is_read_then_completed(folders, monkeypatch):
    """Un fichier à neuf colonnes reste lisible ; son volume, inconnu, est relu une fois sans rien perdre."""
    now = CLOCK // 1000
    archive = Archive(now)
    read = reading_past(folders, monkeypatch, archive)
    done, doc = read()
    path = folders[0] / "passe/BTC_USDT.json"
    old = json.loads(path.read_bytes())
    for name in past.SERIES:
        old[name] = [row[:9] for row in old[name]]
    path.write_text(json.dumps(old))
    assert all(row[9] is None for row in past.validate(json.loads(path.read_bytes()), "BTC_USDT")["fine"])
    done, doc = read()
    assert all(row[9] == 500 for row in doc["fine"] + doc["coarse"]) and all(row[6] is not None for row in doc["fine"])


def test_past_rows_join_without_inventing():
    rows = [[at, 10, 12 + k, 9 - k, 11, 100 + k, 50, 1.0, 2.0, 40.0] for k, at in enumerate(range(0, 6 * 300_000, 300_000))]
    assert past.grouped(rows, 900_000, 300_000)[0] == [0, 10, 14, 7, 11, 102, 50, 3.0, 6.0, 120.0]
    hole = past.grouped(rows[:1] + rows[2:], 900_000, 300_000)
    assert hole[0][7:] == [None, None, None] and hole[0][5] == 102 and hole[1][7] == 3.0 and hole[1][9] == 120.0
    assert len(past.grouped(rows[:5], 900_000, 300_000)) == 1  # la dernière bougie n'est pas finie


def forget():
    """Vide les réponses gardées par le module que l'API utilise : une autre suite a pu le recharger."""
    importlib.import_module(reader.__name__)._cache.clear()


def test_history_joins_public_past_and_own_readings(served, folders, monkeypatch):
    assert served("history")["bars"] == [] and served("history")["price_venue"] is None  # passé pas encore lu
    reading_past(folders, monkeypatch, Archive(CLOCK // 1000))()
    forget()
    first = CLOCK - 30 * cells.HOUR_MS
    for interval, least in (("5m", 1400), ("15m", 470), ("1h", 1400), ("4h", 350)):
        doc = served("history", interval=interval)
        assert len(doc["bars"]) >= least and doc["price_venue"] == "OKX" and doc["past_sources"] == ["OKX"]  # Gate ne cote pas cette crypto
        assert all(row[0] > first - 300_000 for row in doc["bars"] if row[9])
        assert doc["bars"][0][9] is False and doc["bars"][0][7] is None and doc["bars"][1][6] is not None
        assert all(b[0] - a[0] == doc["step_ms"] for a, b in zip(doc["bars"], doc["bars"][1:]))
        pieces = doc["step_ms"] // (300_000 if doc["step_ms"] < cells.HOUR_MS else cells.HOUR_MS)
        assert doc["bars"][-1][10] == 500 * pieces  # volume de l'exchange des bougies, sommé sur la période
    own, shown = {row[0]: row for row in served("history")["bars"]}, served("derivatives")["bars"]
    for bar in shown[:-1]:  # la période lue et l'historique disent la même chose
        assert own[bar["at"]][5:7] == [round(bar["oi_usdt"]), bar["oi_flow"]] and own[bar["at"]][7:9] == [bar["long_liq"], bar["short_liq"]]
    minute_by_minute = served("history", interval="1m")["bars"]
    assert len(minute_by_minute) == reader.PAST_MINUTES and minute_by_minute[-1][4] is not None
    assert all(row[10] is None for row in minute_by_minute)  # à une minute, le ruban lu donne déjà le volume
    served("history", 400, interval="2h")
    (folders[0] / "passe/BTC_USDT.json").write_text('{"schema": "autre"}')
    forget()
    served("history", 503)


def test_reading_is_calm_below_half_of_the_usual_move():
    five, day = 5 * MIN, 24 * 60 * MIN
    rows = [[n * five, {"OKX": [100.0 * (1 + 0.01 * (n % 2)), 1000.0 * (1 + 0.01 * (n % 2)) * (1 + 0.02 * (n % 2)), 0]}] for n in range(1, 400)]
    usual = reader._usual({"samples": rows}, ["OKX"], five)
    assert usual["price"] == pytest.approx(1, abs=0.02) and usual["oi"] == pytest.approx(2, abs=0.05)
    assert reader._reading(0.4, -1.1, usual) == {"price": 0, "oi": -1}
    assert reader._reading(0.6, 0.9, usual) == {"price": 1, "oi": 0}
    assert reader._usual({"samples": rows}, ["OKX"], day) == {"oi": None, "price": None}  # trop court : rien d'habituel n'est inventé
    assert reader._usual({"samples": []}, ["OKX"], five) == {"oi": None, "price": None}
    assert reader._reading(None, 1.0, usual) is None and reader._reading(0.2, 0.05, {"oi": None, "price": None}) == {"price": 1, "oi": 0}


def test_funding_level_compares_with_the_base_rate():
    assert [reader._funding_level(v) for v in (None, 0.0, -0.005, 0.03, -0.045, 0.06, -0.09)] == [None, "tiny", "tiny", "usual", "usual", "raised", "high"]


def test_a_price_move_alone_does_not_open_positions():
    rows = [[HOUR, {"OKX": [100.0, 1000.0, 0]}], [HOUR + MIN, {"OKX": [110.0, 1100.0, 0]}]]
    held = reader._held_series({"samples": rows}, ["OKX"], [HOUR - 1, HOUR, HOUR + MIN, HOUR + 20 * MIN])
    assert held["quantity"] == [None, 10, 10, None] and reader._change(held["quantity"][1:3]) == 0


def test_venues_exclude_an_interrupted_source_from_shares(served):
    doc = served("venues")
    okx, htx = doc["rows"]
    assert okx["share_pct"] == 100 and htx["share_pct"] is None and htx["price"] is None and not htx["complete"]
    assert doc["carry"]["pairs"] == [] and doc["carry"]["cost"] == 24


def test_executions_and_live(served, monkeypatch):
    start = HOUR + 30 * MIN
    doc = served("executions", **{"from": str(start), "to": str(start + 5 * MIN)})
    assert doc["count"] == 15 and len(doc["largest"]) == 15 and doc["gaps"] == ["HTX"]
    served("executions", 400, **{"from": str(start), "to": str(start + 30_000)})
    served("executions", 400, **{"from": "0", "to": str(start)})
    doc = served("live")
    assert doc["price"] == {"value": 5001.0, "venue": "OKX", "at_ms": CLOCK - 900}
    assert [row[1] for row in doc["recent"]] == ["HTX", "OKX"]
    assert served("live", source="HTX")["price"]["venue"] == "HTX"
    monkeypatch.setattr(reader, "RECENT", 1)
    assert [[row[1] for row in served("live", source=name)["recent"]] for name in ("ALL", "OKX")] == [["HTX"], ["OKX"]]
    assert [row["listed"] for row in doc["venues"]] == [False, True, False, False, False, True, False, False, False]


def test_refusals(served, monkeypatch):
    assert served("nope", 400)["error_code"] == "TAPE_BAD_REQUEST"
    for bad in ({"interval": "2m"}, {"source": "BINANCE"}, {"ratio": "2.5"}, {"ratio": "nan"}, {"symbol": "../x"}, {"x": "1"}):
        assert served("footprint", 400, **bad)["error_code"] == "TAPE_BAD_REQUEST"
    assert served("micro", 404, symbol="ETH_USDT")["error_code"] == "TAPE_ASSET_NOT_COLLECTED"
    assert served("micro", 404, source="GATE")["error_code"] == "TAPE_VENUE_WITHOUT_ASSET"
    assert served.client.post("/api/operator/v1/market/tape/micro").status_code == 405
    monkeypatch.setattr(reader.time, "time_ns", lambda: (CLOCK + 10 * MIN) * 1_000_000)
    late = served("micro")
    assert late["late"] and late["until_ms"] == HOUR + 40 * MIN  # les vues s'arrêtent à la dernière écriture
    monkeypatch.setattr(reader.time, "time_ns", lambda: (CLOCK - 10 * MIN) * 1_000_000)
    assert served("micro", 503)["error_code"] == "TAPE_FUTURE"


def test_assets_name_what_the_radar_brought_in(served):
    def ask(status=200, query=""):
        response = served.client.get(f"/api/operator/v1/market/tape/assets{query}")
        assert response.status_code == status and response.headers["cache-control"] == "no-store"
        return response.json()

    assert (ask()["fixed"], ask()["followed"], ask()["late"]) == (["BTC_USDT"], [], False)
    state = json.loads((served.live / "etat.json").read_text())
    rows = {"AAA_USDT": (HOUR, 4), "CCC_USDT": (HOUR + MIN, 2), "BBB_USDT": (HOUR + MIN, 1)}
    state["symbols"] += list(rows)
    state["followed"] = {name: {"since_ms": HOUR, "seen_ms": seen, "rank": rank} for name, (seen, rank) in rows.items()}
    state["radar_error"] = [HOUR, "OSError"]
    (served.live / "etat.json").write_text(json.dumps(state))
    doc = ask()
    assert doc["fixed"] == ["BTC_USDT"] and [row["symbol"][:3] for row in doc["followed"]] == ["BBB", "CCC", "AAA"]
    assert doc["radar_read"] is False and doc["top"] == 10
    assert ask(400, "?symbol=BTC_USDT")["error_code"] == "TAPE_BAD_REQUEST"
    del state["followed"], state["radar_error"]  # collecteur d'avant
    state["symbols"] = ["BTC_USDT"]
    (served.live / "etat.json").write_text(json.dumps(state))
    assert ask()["followed"] == []


def test_broken_or_absent_files_are_errors(served, monkeypatch):
    path = served.live / f"BTC_USDT.{HOUR}.json"
    good = path.read_text()
    path.write_text(good.replace('"tick":1.0', '"tick":-1'))
    assert served("micro", 503)["error_code"] == "TAPE_INVALID"
    path.write_text(good)
    (served.live / "etat.json").unlink()
    assert served("micro", 503)["error_code"] == "TAPE_MISSING"
    monkeypatch.delenv(reader.LIVE_ENV)
    assert served("micro", 503)["error_code"] == "TAPE_NOT_CONFIGURED"


def test_a_bar_never_read_is_unknown_not_zero(served):
    """Capture du 2026-12-25 : les bougies d'avant l'installation affichaient un delta et un volume de 0."""
    for view in ("footprint", "micro"):
        bars = served(view, interval="4h")["bars"]
        unread = [bar for bar in bars if bar["c"] is None]
        assert unread and all(bar["gaps"] for bar in unread)
        keys = ("buy", "sell", "delta", "count") + (("max", "min", "cvd") if view == "footprint" else ())
        assert {bar[key] for bar in unread for key in keys} == {None}
        assert all(bar[key] is not None for bar in bars if bar["c"] is not None for key in keys)


def test_a_quiet_bar_read_in_full_stays_zero():
    bar = {"at": 0, "buy": 0.0, "sell": 0.0, "delta": 0.0, "levels": [], "gaps": []}
    assert reader._plain(bar)["buy"] == 0 and reader._plain({**bar, "gaps": ["OKX"]})["buy"] is None


# ── Carnets d'ordres ─────────────────────────────────────────────────────────
def test_every_venue_gives_the_same_book_shape():
    rows = {
        "MEXC": {"bids": [[D(100), D(20), 3]], "asks": [[D(101), D(10), 1]]},
        "OKX": [{"bids": [["100", "20", "3"]], "asks": [["101", "10", "1"]]}],
        "GATE": {"bids": [{"p": "100", "s": "20"}], "asks": [{"p": "101", "s": "10"}]},
        "KUCOIN": {"bids": [[100, 20]], "asks": [[101, 10]]},
        "HTX": {"tick": {"bids": [[100, 20]], "asks": [[101, 10]]}},
        "BITGET": {"scale": "1", "bids": [[100, 20]], "asks": [[101, 10]]},
    }
    for name, data in rows.items():
        client = type("Client", (), {"data": lambda self, path, plain=False, data=data: data})()
        found = sources.READERS[name].orders(client, BTC, 1.0)
        assert orders.levels(found["bids"], BTC) == [(100.0, 2.0)], name
        assert orders.levels(found["asks"], BTC) == [(101.0, pytest.approx(1.01))], name


def test_bitget_takes_the_widest_rounding_that_fits_a_bucket():
    class Rounded:
        def __init__(self):
            self.asked = []

        def data(self, path):
            self.asked.append(path[-6:])
            return {"scale": {"scale3": "100", "scale2": "10", "scale1": "5", "scale0": "0.1"}[path[-6:]]}

    reader_, client = type(sources.READERS["BITGET"])(), Rounded()
    assert reader_.orders(client, BTC, 5.0)["scale"] == "5" and client.asked == ["scale3", "scale2", "scale1"]
    reader_.orders(client, BTC, 5.0)
    assert client.asked[3:] == ["scale1"]  # le choix est gardé
    assert reader_.orders(client, BTC, 7.0)["scale"] == "0.1"


def test_a_bucket_outside_the_published_book_is_unknown():
    book = orders.summary([(100.0, 5.0), (97.0, 7.0)], [(101.0, 3.0), (102.5, 4.0)], 1.0, HOUR)
    # L'offre à 101 va dans la tranche 100–101 ; celle de 102,5 est dans une tranche lue en partie seulement.
    assert (book["first"], book["buy"], book["sell"]) == (97, [7, 0, 0, 5, 0], [0, 0, 0, 3, 0])
    assert book["bands"][0] == [0, 0] and book["bands"][-1] == [5, 3]
    near = orders.summary([(100.0, 5.0)], [(100.1, 3.0)], 1.0, HOUR)
    assert near["bands"] == [None] * 5 or near["bands"][-1] is None
    assert orders.rows({"A": book, "B": {**book, "first": 99, "buy": [1], "sell": [2]}}, 1)[2] == [99, 1, 2, 0]
    assert orders.rows({"A": book, "B": {**book, "first": 99, "buy": [1], "sell": [2]}}, 1)[0] == [97, 7, 0, 1]
    assert [row[0] for row in orders.rows({"A": book}, 2)] == [49, 50]  # 97 seul ne fait pas une tranche de deux


@pytest.mark.parametrize("bids, asks", [([(101.0, 1.0)], [(100.0, 1.0)]), ([(100.0, 1.0)], [(100.0, 1.0)])])
def test_a_crossed_book_is_refused(bids, asks):
    with pytest.raises(SourceInvalid):
        orders.summary(bids, asks, 1.0, HOUR)
    with pytest.raises(SourceInvalid):
        orders.levels([], BTC)


def test_a_thin_book_is_shown_with_a_wider_step():
    sides = lambda gap: ([(1000.0 - gap * n, 5.0) for n in range(1, 40)], [(1000.0 + gap * n, 5.0) for n in range(1, 40)])  # noqa: E731
    steps = [orders.readable({"HTX": orders.summary(*sides(gap), 1.0, HOUR)}, 1000.0, 1.0, 7) for gap in (1, 3, 12)]
    assert steps == [1, 2, 10]
    almost_empty = {"KUCOIN": orders.summary([(990.0, 5.0), (930.0, 5.0), (800.0, 5.0)], [(1012.0, 5.0), (1085.0, 5.0), (1200.0, 5.0)], 1.0, HOUR)}
    assert orders.readable(almost_empty, 1000.0, 1.0, 7) == 20  # aucun pas ne suffit : celui qui en montre le plus
    assert orders.readable({}, 1000.0, 1.0, 7) == 1


def test_walls_and_their_presence():
    book = {"first": 90, "buy": [10, 10, 60, 10, 0], "sell": [0] * 5, "bid": 94.0, "ask": 95.0}
    past = {"first": 90, "buy": [10, 10, 60, 10, 0], "sell": [0] * 5}
    gone = {**past, "buy": [10] * 5}
    minutes = [[0, {"A": past}, 94.5], [1, {"A": gone}, 94.5], [2, {"A": past}, 94.5], [3, {"A": past}, 94.5]]
    (wall,) = orders.walls({"A": book}, minutes, 5, 1.0)
    assert (wall["price"], wall["usdt"], wall["minutes"], wall["side"]) == (92.0, 60, 2, "buy")
    assert orders.walls({"A": book}, [*minutes, [4, {}, None]], 5, 1.0)[0]["minutes"] == 0  # relevé absent
    assert orders.walls({"A": book}, minutes, 7, 1.0) == []


def test_htx_cancelled_trade_does_not_refuse_the_page():
    row = {"id": 1, "ts": HOUR, "price": D(1), "amount": D(2), "direction": "buy"}
    data = [{"data": [row, {**row, "id": 2, "direction": "cancel"}]}]
    assert [t.key for t in sources.READERS["HTX"].page(Answers(linear_swap_ex=data), BTC, None)] == ["1"]


# ── Adresses ─────────────────────────────────────────────────────────────────
ONE, TWO = "0x" + "1" * 40, "0x" + "2" * 40


def account(quantity, usd=100_000.0, liquidation="120.5", coin="BTC", kind="cross"):
    return {
        "marginSummary": {"accountValue": "5000.5"},
        "assetPositions": [{"position": {
            "coin": coin, "szi": str(quantity), "entryPx": "100", "positionValue": str(usd), "unrealizedPnl": "-3.5",
            "leverage": {"type": kind, "value": 20}, "liquidationPx": liquidation, "marginUsed": "50",
        }}],
    }  # fmt: skip


def test_positions_keep_an_unpublished_liquidation_unknown():
    equity, found = traders.positions(account(-2, liquidation=None))
    assert equity == 5000.5 and found["BTC"]["quantity"] == -2 and found["BTC"]["liquidation"] is None
    assert list(traders.positions(account(1, coin="DYDX"))[1]) == ["DYDX"]
    with pytest.raises(ValueError):
        traders.positions(account("nan"))


def test_events_come_from_two_readings():
    changes = [(None, 2), (2, 3), (3, 1), (1, -1), (-1, None), (2, 2)]
    rows = [[None if q is None else {"quantity": q} for q in pair] for pair in changes]
    assert [traders.changed(before, now) for before, now in rows] == ["open", "increase", "reduce", "flip", "close", None]


def follow(answers):
    book = traders.Traders(("BTC",), threading.Event(), post=lambda body: answers[body["type"]])
    book.info.ask = lambda weight, **body: answers[body["type"]]
    return book


def test_moves_are_kept_with_their_amount():
    answers = {"clearinghouseState": account(2)}
    book = follow(answers)
    book.read(ONE, HOUR)
    for minute, quantity in ((3, 3), (6, -1), (9, -1)):
        answers["clearinghouseState"] = account(quantity)
        book.read(ONE, HOUR + minute * MIN)
    price = 100_000 / 3
    assert [row[3:7] for row in book.moves] == [["BTC", "increase", 2, 3], ["BTC", "flip", 3, -1]]
    assert [row[7] for row in book.moves] == [round(price), (-4 * 100_000)]
    answers["clearinghouseState"] = account(2)
    book.read(ONE, HOUR + 9 * MIN + traders.LONGEST_GAP_MS + 1)  # après un arrêt : noté, mais sans heure sûre
    assert len(book.take_moves()) == 3 and book.take_moves() == []
    doc = book.flow_document("BTC", HOUR + cells.HOUR_MS)
    assert [row[1:4] for row in doc["slots"]] == [[round(price), 0, 1], [0, 400_000, 1]]
    again = follow(answers)
    again.restore_flows("BTC", json.loads(json.dumps(doc)))
    assert again.flows == book.flows and again.flows_since == HOUR


def test_a_small_adjustment_is_not_an_event():
    answers = {"clearinghouseState": account(2)}
    book = follow(answers)
    book.read(ONE, HOUR)
    answers["clearinghouseState"] = account(2.001)
    book.read(ONE, HOUR + MIN)
    assert book.accounts[ONE]["positions"]["BTC"]["event"] is None and book.moves == []


def test_a_record_is_read_once_and_survives_a_strange_answer():
    def period(pnl):
        return {"accountValueHistory": [], "pnlHistory": [[0, "0"], [1, pnl]], "vlm": "300"}

    answers = {"clearinghouseState": account(2), "portfolio": [["perpWeek", period("-5")], ["perpMonth", period("7.5")], ["perpAllTime", period("9")]]}
    book = follow(answers)
    book.read(ONE, HOUR)
    book.read_record(HOUR)
    assert book.accounts[ONE]["record"] == {"week": -5, "month": 7.5, "all": 9, "volume_month": 300, "at": HOUR}
    assert book.accounts[ONE]["curve"] == [[0, 0], [1, 8]]
    answers["portfolio"] = [["day", {}]]
    book.read_record(HOUR + MIN)
    assert book.accounts[ONE]["record"]["at"] == HOUR
    book.read_record(HOUR + traders.RECORD_AGAIN_MS)
    assert book.accounts[ONE]["record"] == {"at": HOUR + traders.RECORD_AGAIN_MS}


def fill(at, size, pnl, way="Close Long", coin="BTC", **more):
    return {"coin": coin, "px": "100", "sz": str(size), "time": at, "dir": way, "closedPnl": str(pnl)} | more


def test_executions_are_grouped_and_realized_pnl_says_what_it_covers(monkeypatch):
    now = DAY + 12 * cells.HOUR_MS
    answers = {"clearinghouseState": account(2), "userFills": [
        fill(now - 1_000, 1, 5), fill(now - 2_000, 3, -1, px="200", liquidation={"liquidatedUser": ONE.upper().replace("X", "x")}),
        fill(now - cells.HOUR_MS * 24, 1, 40), fill(now, 1, 999, coin="@107"), fill(now, 1, 999, coin="xyz:TSLA"),
    ]}  # fmt: skip
    book = follow(answers)
    book.read(ONE, now)
    assert book.read_fills(now) == 5 and book.read_fills(now + MIN) == 0  # rien n'a bougé depuis
    held = book.accounts[ONE]["fills"]
    assert held["rows"][0] == [now - 1_000, "BTC", "Close Long", 4, 175, 4, 2, True] and len(held["rows"]) == 2
    done = traders.realized(json.loads(json.dumps(held)), now)
    assert (done["day"], done["week"], done["month"], done["covered"]) == (4, 44, 44, 44) and len(done["bars"]) == 30
    short = traders.realized({**held, "from_ms": now - cells.HOUR_MS * 24}, now)
    assert (short["day"], short["week"], short["month"], short["covered"]) == (4, None, None, 44) and len(short["bars"]) == 2
    answers["clearinghouseState"], answers["userFillsByTime"] = account(3), [fill(now + 11 * MIN, 1, 6)]
    book.read(ONE, now + 11 * MIN)
    assert book.read_fills(now + 12 * MIN) == 1
    assert traders.realized(book.accounts[ONE]["fills"], now + 12 * MIN)["day"] == 10 and len(book.accounts[ONE]["fills"]["rows"]) == 3


def test_a_crossed_threshold_is_said_once():
    answers = {"clearinghouseState": account(2, liquidation="92")}
    book = follow(answers)
    book.prices = {"BTC": 100.0}
    book.read(ONE, HOUR)
    row = book.accounts[ONE]
    assert row["levels"] == {"BTC": 1} and row.get("alerts") is None  # état connu à la première lecture, pas un franchissement
    for minute, price in enumerate((96, 97.5, 96, 105, 96, 93.5)):  # 4,2 % ; 5,6 % puis 4,2 % : encore le même franchissement ; 12 % : réarmé
        book.prices["BTC"] = price
        book.watch(ONE, HOUR + minute)
    assert [(alert[1], alert[2], alert[3]) for alert in row["alerts"]] == [("liquidation", "BTC", 2.0), ("liquidation", "BTC", 5.0), ("liquidation", "BTC", 5.0)]
    row["margin"] = {"free": 0, "used": 1, "maintenance": 10.0, "cross": 30.0}
    book.watch(ONE, HOUR + 9)
    row["margin"]["cross"] = 12.0
    book.watch(ONE, HOUR + 10)
    assert row["alerts"][0][:5] == [HOUR + 10, "margin", None, 1.25, 1.2]


def test_other_coins_are_kept_without_inventing_an_opening():
    both = account(2)
    both["assetPositions"] += account(-5, coin="DYDX")["assetPositions"]
    book = follow({"clearinghouseState": both})
    book.accounts[ONE] = {"since_ms": 0, "read_ms": HOUR - MIN, "equity": 1.0, "positions": {"BTC": traders.positions(account(2))[1]["BTC"] | {"event": None}}}
    book.read(ONE, HOUR)  # relevé d'une version qui ne gardait que les actifs suivis
    assert set(book.accounts[ONE]["positions"]) == {"BTC", "DYDX"} and book.moves == []
    book.info.ask = lambda weight, **body: account(2)
    book.read(ONE, HOUR + MIN)
    assert [row[3:5] for row in book.moves] == [["DYDX", "close"]] and all(not slots for slots in book.flows.values())
    assert book.accounts[ONE]["alerts"][0][:3] == [HOUR + MIN, "close", "DYDX"]


def test_small_accounts_are_dropped_and_closed_positions_fade():
    answers = {"clearinghouseState": account(2, usd=100)}
    book = follow(answers)
    book.read(ONE, HOUR)
    assert book.accounts == {} and book.small == {ONE: HOUR} and book.checked == 1
    answers["clearinghouseState"] = account(2)
    book.read(TWO, HOUR)
    assert book.accounts[TWO]["positions"]["BTC"]["event"] is None  # rien n'est connu d'avant
    answers["clearinghouseState"] = {"marginSummary": {"accountValue": "1"}, "assetPositions": []}
    book.read(TWO, HOUR + MIN)
    closed = book.accounts[TWO]["positions"]["BTC"]
    assert closed["event"] == ["close", HOUR + MIN, -100_000] and closed["usd"] == 0 and closed["liquidation"] is None
    book.read(TWO, HOUR + 2 * MIN)
    assert book.accounts[TWO]["positions"]["BTC"]["event"] == ["close", HOUR + MIN, -100_000]
    book.read(TWO, HOUR + MIN + traders.CLOSED_MS + 1)
    assert TWO not in book.accounts


def test_discovery_ignores_known_small_and_malformed_addresses():
    trades = [{"px": "100", "sz": "3", "users": [ONE.upper().replace("X", "x"), "0xzz"]}, {"px": "100", "sz": "1", "users": [ONE, TWO]}]
    book = follow({"recentTrades": trades})
    book.small[TWO] = HOUR
    book.discover("BTC", HOUR + MIN)
    assert book.queue == {ONE: 300.0} and book.next_address() == ONE
    book.discover("BTC", HOUR + traders.AGAIN_MS)
    assert set(book.queue) == {ONE, TWO}


def test_only_the_largest_accounts_stay(monkeypatch):
    monkeypatch.setattr(traders, "KEPT", 1)
    answers = {"clearinghouseState": account(1, usd=30_000)}
    book = follow(answers)
    book.read(ONE, HOUR)
    answers["clearinghouseState"] = account(1, usd=90_000)
    book.read(TWO, HOUR)
    assert list(book.accounts) == [TWO] and ONE in book.small


def test_restored_accounts_keep_their_history():
    answers = {"clearinghouseState": account(2), "metaAndAssetCtxs": [{"universe": [{"name": "BTC", "maxLeverage": 40}]}, [{"markPx": "100", "openInterest": "5"}]]}
    book = follow(answers)
    assert book.document(HOUR) is None
    book.read_marks(HOUR)
    book.read(ONE, HOUR)
    again = follow({"clearinghouseState": account(3)})
    again.restore(json.loads(json.dumps(book.document(HOUR))))
    again.read(ONE, HOUR + MIN)
    assert again.accounts[ONE]["positions"]["BTC"]["event"] == ["increase", HOUR + MIN, 33_333] and again.accounts[ONE]["since_ms"] == HOUR


@pytest.fixture
def lit(served):
    """Ajoute aux heures publiées deux carnets et trois adresses, écrits par le collecteur."""
    tape = collect.Tape(served.state, served.live, assets=("BTC",))
    middle = 5_000.0
    near = orders.summary([(middle - 5 * i, 100.0) for i in range(1, 9)], [(middle + 5 * i, 50.0) for i in range(1, 9)], 1.0, CLOCK - 5_000)
    wide = orders.summary([(4_990.0, 900.0), (4_700.0, 1.0)], [(5_010.0, 100.0), (5_300.0, 1.0)], 1.0, CLOCK - 6_000)
    tape.orders["BTC"] = {"unit": 1.0, "venues": {"OKX": near, "HTX": wide}, "minutes": []}
    for n in range(7):
        tape.write_orders("BTC", CLOCK - (6 - n) * MIN if n < 6 else CLOCK)
        if n < 6:
            for row in tape.orders["BTC"]["venues"].values():
                row["at"] = CLOCK - (5 - n) * MIN - 5_000
    book = tape.traders
    book.marks, book.since_ms, book.read_ms = {"BTC": {"price": 5_000.0, "max_leverage": 40, "oi_usd": 1_000_000.0}}, CLOCK - MIN, CLOCK - 1_000
    held = [(ONE, 10.0, 4_900.0, 4_950.0), (TWO, -20.0, 5_005.0, 6_500.0), ("0x" + "3" * 40, 5.0, 5_004.0, None)]
    for address, quantity, entry, liquidation in held:
        row = {"quantity": quantity, "entry": entry, "usd": abs(quantity) * 5_000, "pnl": quantity * (5_000 - entry), "leverage": 10,
               "cross": True, "liquidation": liquidation, "margin": 1.0, "event": None}  # fmt: skip
        book.accounts[address] = {"since_ms": CLOCK, "read_ms": CLOCK, "equity": 9.0, "positions": {"BTC": row}}
    book.accounts[ONE].update(total_usd=50_000.0, equity=10_000.0, record={"at": CLOCK, "month": 7.0, "week": None, "all": 1.0, "volume_month": 100_000.0})
    book.accounts[TWO].update(total_usd=100_000.0, equity=0.0, record={"at": CLOCK, "month": -7.0, "week": 1.0, "all": 1.0, "volume_month": 3_000_000.0})
    tape.write(served.live / "traders.json", book.document(CLOCK))
    book.flows_since = CLOCK - 5 * cells.HOUR_MS
    slot = CLOCK // traders.SLOT_MS * traders.SLOT_MS
    book.flows["BTC"] = {slot - 3 * cells.HOUR_MS: [5, 0, 1, 5, 0], slot: [100, 40, 3, 60, 0]}
    tape.write(served.state / "adresses" / "BTC_USDT.json", book.flow_document("BTC", CLOCK))
    return served


def test_orders_add_up_and_name_what_is_missing(lit):
    doc = lit("orders")
    held = {row[0]: row for row in doc["rows"]}
    assert doc["middle"] == 5_000 and doc["missing"] == [] and held[4_990][1:] == [1_000, 0, 0]
    assert held[4_950][3] == 1 and 4_600 not in held  # OKX s'arrête à 4 960, aucun ne publie 4 600
    wide = next(band for band in doc["bands"] if band["pct"] == 1.0)
    assert wide["venues"] == ["HTX"] and (wide["buy"], wide["sell"]) == (900, 100) and wide["buy_pct"] == 90
    assert lit("orders", source="OKX")["sources"] == ["OKX"]
    grouped = {row[0]: row for row in lit("orders", step=10)["rows"]}
    assert grouped[499][1] == 1_000 + 100 and lit("orders", step=10)["price_step"] == 10
    assert doc["spread"] == {"venue": "OKX", "price": 10, "bps": pytest.approx(20)}
    assert doc["balance"] == {"pct": 0.5, "buy_pct": next(band["buy_pct"] for band in doc["bands"] if band["pct"] == 0.5)}
    depth = {row[0]: row for row in doc["depth"]}
    assert depth[4_990][1:3] == [held[4_990][1] + held[4_995][1], 0] and depth[4_995][2] == 0
    assert depth[min(depth)][1] == sum(row[1] for row in doc["rows"]) and depth[max(depth)][2] == sum(row[2] for row in doc["rows"])
    assert (depth[4_990][3], depth[4_950][3], depth[max(depth)][3]) == (0, 1, 1)
    assert len(doc["minutes"]) == 7 and doc["minutes"][-1][1] == 5_000


def test_an_old_book_is_not_shown_as_current(lit, monkeypatch):
    path = lit.live / "carnet-BTC_USDT.json"
    old = json.loads(path.read_bytes())
    path.write_text(json.dumps({**old, "written_ms": CLOCK - 61_000}))
    doc = lit("orders")
    assert doc["middle"] is None and doc["rows"] == [] and doc["walls"] == [] and doc["missing"] == ["OKX", "HTX"]
    assert doc["spread"] is None and doc["balance"] is None and doc["depth"] == []
    assert all(band["buy_pct"] is None for band in doc["bands"])
    path.write_text("{}")
    assert lit("orders", 503)["error_code"] == "TAPE_INVALID"
    path.unlink()
    assert lit("orders", 503)["error_code"] == "TAPE_ORDERS_MISSING"
    lit("footprint")  # sans carnet, le footprint répond toujours


def test_footprint_landmarks_use_walls_and_liquidations(lit):
    assert reader._wall_marks(reader.Request({"symbol": "BTC_USDT"}, CLOCK), ["HTX"], 1.0) == {}
    assert reader._liquidation_marks(reader.Request({"symbol": "BTC_USDT"}, CLOCK), 10.0) == {495: "liquidation"}  # 6 500 est trop loin
    old = views.readings([], 1, 3)
    near = reader._landmarks(old, 100.5, 1.0, {98: "wall", 103: "wall"}, {98: "liquidation"})
    assert near["below"]["why"] == ["liquidation", "wall"] and near["above"]["why"] == ["wall"]


def test_a_portfolio_shows_every_position(lit):
    doc = lit("portfolio", address=TWO)
    row = doc["positions"][0]
    assert doc["address"] == TWO and (row["coin"], row["side"], row["share_pct"]) == ("BTC", "short", 100) and doc["camps"]["lean"] == -1
    assert doc["realized"] is None and doc["fills"] == [] and doc["health"] is None  # rien n'est inventé
    (lit.live / "portefeuilles.json").write_text(json.dumps({"schema": traders.DETAIL_SCHEMA, "written_ms": CLOCK, "accounts": {TWO: {
        "alerts": [[CLOCK, "margin", None, 2.0, 1.9, 5.0]], "curve": [[0, 1]],
        "fills": {"at": CLOCK, "from_ms": None, "until_ms": CLOCK, "behind": False, "rows": [], "days": {}}}}}))  # fmt: skip
    doc = lit("portfolio", address=TWO)
    assert doc["alerts"][0][1] == "margin" and doc["realized"]["month"] == 0 and doc["curve"] == [[0, 1]]
    assert lit("portfolio", 400, address="0x12")["error_code"] == "TAPE_BAD_REQUEST"
    assert lit("portfolio", 404, address="0x" + "9" * 40)["error_code"] == "TAPE_ADDRESS_NOT_READ"
    assert [found["address"] for found in lit("traders")["fragile"]] == [ONE]


def test_waiting_orders_and_third_market_are_read_apart():
    order = {"coin": "BTC", "side": "B", "limitPx": "90", "sz": "2", "isTrigger": False, "triggerPx": "0.0", "reduceOnly": False, "orderType": "Limit"}
    stop = {**order, "side": "A", "sz": "0.0", "isTrigger": True, "triggerPx": "80", "reduceOnly": True, "orderType": "Stop Market"}
    answer = [order, stop, {**order, "coin": "@107"}, {**order, "coin": "SOL", "side": "A", "limitPx": "10"}]
    asked = []

    def post(body):
        asked.append(body)
        return ([] if body.get("dex") else answer) if body["type"] == "frontendOpenOrders" else account(3, coin="xyz:GOLD") if body.get("dex") else account(2)

    book = traders.Traders(("BTC",), threading.Event(), post=post)
    book.info.ask = lambda weight, **body: post(body)
    book.read(ONE, 1_000)
    book.read_side(2_000)
    side = book.accounts[ONE]["side"]
    assert side["count"] == 3 and side["orders"]["BTC"] == {"count": 2, "buy": 180, "sell": 0, "stops": 1, "rows": [["stop", False, 80, None, True], ["limit", True, 90, 180, False]]}
    assert list(book.accounts[ONE]["positions"]) == ["BTC"] and list(side["third"]) == ["xyz:GOLD"]  # jamais mêlés
    doc = {"accounts": {ONE: book.accounts[ONE]}, "marks": {"BTC": {"price": 100.0}}, "prices": {}}
    found = traders.portfolio(doc, ONE, {"side": side}, 3_000)
    assert found["waiting"]["at"] == 2_000 and [row["coin"] for row in found["waiting"]["coins"]] == ["BTC", "SOL"] and found["third"][0]["coin"] == "xyz:GOLD"
    assert found["positions"][0]["exits"] == [["sl", 80, None]]  # l'achat en attente n'est pas une sortie
    assert traders.portfolio(doc, ONE, {}, 3_000)["waiting"] is None


def test_exits_are_take_profit_and_stop_only():
    rows = [["stop", False, 80, None, True], ["take", False, 130, 50, True], ["limit", False, 120, 60, True], ["limit", False, 110, 60, False], ["limit", True, 90, 60, True]]
    assert traders.exits({"rows": rows}, "long") == [["sl", 80, None], ["tp", 130, 50], ["tp", 120, 60]]
    assert traders.exits({"rows": rows}, "short") == [["tp", 90, 60]] and traders.exits({}, "long") == [] and traders.exits(None, "long") is None


def test_charts_cover_every_held_coin_in_turn(served):
    bar = {"t": 0, "o": "1", "h": "3", "l": "0.5", "c": "2"}
    book = follow({"candleSnapshot": [bar]})
    def coin(usd):
        return {"quantity": 1.0, "usd": usd}

    book.accounts[ONE] = {"positions": {"BTC": coin(5.0), "ETH": {"quantity": 0.0, "usd": 9.0}}, "side": {"third": {"xyz:GOLD": coin(8.0)}}}
    for at in (CLOCK, CLOCK + 1, CLOCK + 2):  # le troisième tour attend un quart d'heure
        book.read_chart(at)
    tape = collect.Tape(served.state, served.live, assets=("BTC",))
    tape.traders.charts = book.charts
    assert [doc["coin"] for doc in book.charts] == ["xyz:GOLD", "BTC"]
    tape.write_charts()
    assert json.loads((served.state / "bougies" / "xyz_GOLD.json").read_bytes())["rows"] == [[0, 1, 3, 0.5, 2]]
    again = collect.Tape(served.state, served.live, assets=("BTC",))
    assert again.traders.charted == {"xyz:GOLD": CLOCK, "BTC": CLOCK + 1}


def test_a_portfolio_carries_the_chart_asked_for(lit):
    assert lit("portfolio", address=TWO, coin="BTC")["chart"] is None and "chart" not in lit("portfolio", address=TWO)
    (lit.state / "bougies").mkdir(exist_ok=True)
    (lit.state / "bougies" / "BTC.json").write_text(json.dumps({"schema": traders.CHART_SCHEMA, "coin": "BTC", "at": 7, "rows": [[0, 1, 3, 0.5, 2]]}))
    assert lit("portfolio", address=TWO, coin="BTC")["chart"] == {"coin": "BTC", "at": 7, "step_ms": cells.HOUR_MS, "bars": [[0, 1, 3, 0.5, 2]]}
    assert lit("portfolio", 400, address=TWO, coin="../traders")["error_code"] == "TAPE_BAD_REQUEST"


def test_signals_are_kept_with_the_price(lit):
    tape = collect.Tape(lit.state, lit.live, assets=("BTC",))
    doc = json.loads((lit.live / "traders.json").read_bytes())
    tape.write_signals(doc, CLOCK)
    tape.write_signals(doc, CLOCK + collect.SAMPLE_MS + 60_000)  # lecture arrêtée : pas de ligne
    (row,) = lit("signals-history")["rows"]
    assert (row["asset"], row["price"], row["long"][:2], row["short"][:2]) == ("BTC", 5_000, [75_000, 2], [100_000, 1])
    assert row["signals"]["bias"][0] == lit("signals")["signals"][0]["state"]


def test_signals_are_short_and_say_unknown(lit):
    doc, full = lit("signals"), lit("traders")
    assert doc["signals"] == full["signals"] and "rows" not in doc and [row["address"] for row in doc["alerts"]] == [ONE]
    bias, flow, winners, near = doc["signals"]
    assert (bias["state"], winners["state"], flow["state"], flow["hours"], flow["net_usd"]) == ("split", "long", "buy", 4, 65)
    assert (near["key"], near["state"], near["tone"], near["count"]) == ("exposure", "danger", "red", 1) and near["value"] == pytest.approx(100 * 50 / 175)
    few = [{"usd": 995.0, "distance_pct": 40.0}, {"usd": 5.0, "distance_pct": 0.4}]
    assert traders._exposed(few)["state"] == "ok" and traders._exposed([*few, {"usd": 20.0, "distance_pct": -4.0}])["state"] == "watch"  # pesé en dollars
    assert [row["state"] for row in lit("signals", address=TWO)["signals"]] == ["short", "none", "ok"]  # marge jamais lue : pas de couleur
    (lit.state / "adresses" / "BTC_USDT.json").unlink()
    assert lit("signals")["signals"][1]["state"] == "unknown"  # pas de relevé n'est pas « aucun mouvement »
    assert [row["state"] for row in traders.signals([], None)] == ["none", "unknown", "none", "none"]
    assert [traders.tone(value, (5, 2)) for value in (None, 2, 5, 5.1)] == [None, "red", "amber", "green"]


def test_traders_filter_then_add(lit):
    doc = lit("traders")
    assert [row["side"] for row in doc["rows"]] == ["short", "long", "long"] and doc["held"] == 3
    camps = doc["camps"]
    assert (camps["long"]["usd"], camps["short"]["usd"], doc["unliquidated"], doc["maintenance_pct"]) == (75_000, 100_000, 1, 1.25)
    assert camps["long"]["entry"] == pytest.approx((10 * 4_900 + 5 * 5_004) / 15) and camps["long"]["winning"] == 1
    assert [(band["side"], band["from_pct"], band["usd"]) for band in doc["bands"]] == [(1, 30, 100_000), (-1, 0, 50_000)]
    assert doc["rows"][1]["distance_pct"] == pytest.approx(-1) and doc["rows"][2]["distance_pct"] is None
    chart = doc["entries"]
    assert sum(chart["long"]) + sum(chart["short"]) + chart["above"] + chart["below"] == 175_000
    long = lit("traders", side="long", max_distance=2)
    assert [row["address"] for row in long["rows"]] == [ONE]
    assert all(long[key] == doc[key] for key in ("camps", "bands", "zones", "groups", "held"))  # un filtre ne change aucun total
    assert len(lit("traders", address="0x22")["rows"]) == 1 and lit("traders", event="open")["rows"] == []
    for wrong in ({"side": "up"}, {"address": "<script>"}, {"min_usd": "nan"}, {"event": "x"}, {"who": "x"}):
        assert lit("traders", 400, **wrong)["error_code"] == "TAPE_BAD_REQUEST"
    assert [[row["address"] for row in lit("traders", who=who)["rows"]] for who in ("winners", "losers", "slow", "fast")] == [[ONE], [TWO], [ONE], [TWO]]
    assert doc["groups"]["winners"]["long_pct"] == 100 and doc["groups"]["losers"]["long_pct"] == 0 and doc["groups"]["unknown"] == 1
    assert [row["real_leverage"] for row in doc["rows"]] == [None, 5, None] and doc["near"] == {"pct": 5, "long": 50_000, "short": 0, "lean": 1}
    assert (camps["lean"], camps["count"], round(camps["largest_pct"])) == (0, 3, 57)
    assert doc["read_pct"] == {"long": 7.5, "short": 10}
    flow = doc["flows"]
    assert flow["spans"]["1"] == {"buy": 100, "sell": 40, "moves": 3, "lean": 1, "net": 60, "slow_net": 0}
    assert flow["spans"]["4"]["buy"] == 105 and flow["spans"]["24"] is None and flow["bars"][-1][1:] == [100, 40, 3, 60, 0]
    (lit.state / "adresses" / "BTC_USDT.json").unlink()
    assert lit("traders")["flows"] is None
    (lit.live / "traders.json").unlink()
    assert lit("traders", 503)["error_code"] == "TAPE_TRADERS_MISSING"


def test_depth_starts_at_the_price():
    levels = [[1, 10, 0, 0], [2, 20, 5, 0], [3, 4, 30, 0], [4, 0, 40, 1]]  # le rang 3 garde un achat d'un exchange décalé
    assert orders.depth(levels, 2) == [[1, 30, 0, 0], [2, 20, 5, 0], [3, 0, 35, 0], [4, 0, 75, 1]]
