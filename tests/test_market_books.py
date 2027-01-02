"""EX-MKT-17 : carnets lus en continu et gardés sur disque, sans réseau. Messages copiés des flux réels du 2026-12-26."""

import gzip
import json
import re
import threading
from decimal import Decimal as D
from pathlib import Path

import pytest

from observability.market_books import collect, minutes, quality, record
from observability.market_books.depth import CROSSED_FRAMES, Depth, Gap, pressure
from observability.market_books.socket_client import Closed, _inflate
from observability.market_books.venues import FEEDS, Change, Fill
from observability.scanner_radar.venues import Listing

HOUR = 1_798_304_400_000
KIT = Path("deploy/market_books")
INSTALL = (KIT / "install.sh").read_text(encoding="utf-8")
UNIT = (KIT / "cat-market-books.service").read_text(encoding="utf-8")
CODE = re.sub(r"(?m)^\s*#.*$", "", INSTALL)

NAMES = {"MEXC": "BTC_USDT", "OKX": "BTC-USDT-SWAP", "BITGET": "BTCUSDT", "GATE": "BTC_USDT", "KUCOIN": "XBTUSDTM", "HTX": "BTC-USDT"}
SIZES = {"MEXC": "0.0001", "OKX": "0.01", "BITGET": "1", "GATE": "0.0001", "KUCOIN": "0.001", "HTX": "0.001"}


def item(venue):
    return Listing(NAMES[venue], "BTC", 1, D(SIZES[venue]))


BOOKS = {
    "OKX": ({"arg": {"channel": "books", "instId": "BTC-USDT-SWAP"}, "action": "update", "data": [{"asks": [["49392.9", "413.67", "0", "17"]], "bids": [["49379", "0", "0", "0"]], "ts": "1798306699003", "checksum": 0, "seqId": 46, "prevSeqId": 45}]},
            Change(45, 46, 1798306699003, [(49379.0, 0.0)], [(49392.9, 4.1367)], True)),
    "BITGET": ({"action": "update", "arg": {"instType": "USDT-FUTURES", "channel": "books", "instId": "BTCUSDT"}, "data": [{"asks": [["49414.4", "1.2274"]], "bids": [["49385.9", "0"]], "ts": "1798306698758", "seq": 9, "pseq": 7}], "ts": 1798306698758},
               Change(7, 9, 1798306698758, [(49385.9, 0.0)], [(49414.4, 1.2274)], True)),
    "GATE": ({"time": 1798306698, "channel": "futures.obu", "event": "update", "result": {"t": 1798306698917, "s": "ob.BTC_USDT.400", "U": 822, "u": 867, "b": [["49395.3", "29945"]]}},
             Change(822, 867, 1798306698917, [(49395.3, 2.9945)], [])),
    "HTX": ({"ch": "market.BTC-USDT.depth.size_150.high_freq", "ts": 1798306698758, "tick": {"asks": [[49440.6, 0], [49581.1, 92]], "bids": [], "event": "update", "ts": 1798306698756, "version": 803}},
            Change(803, 803, 1798306698756, [], [(49440.6, 0.0), (49581.1, 0.092)])),
    "KUCOIN": ({"topic": "/contractMarket/level2:XBTUSDTM", "type": "message", "subject": "level2", "data": {"sequence": 478, "change": "49440.6,buy,6371", "timestamp": 1798306699045}},
               Change(478, 478, 1798306699045, [(49440.6, 6.371)], [])),
    "MEXC": ({"symbol": "BTC_USDT", "data": {"cts": 1798306699959, "asks": [[49396.1, 331341, 1]], "bids": [], "end": 784, "begin": 783, "version": 784}, "channel": "push.depth", "ts": 1798306700006},
             Change(783, 784, 1798306699959, [], [(49396.1, 33.1341)])),
}  # fmt: skip
TRADES = {
    "OKX": ({"arg": {"channel": "trades", "instId": "BTC-USDT-SWAP"}, "data": [{"instId": "BTC-USDT-SWAP", "tradeId": "3356461349", "px": "49392.8", "sz": "4.62", "side": "sell", "ts": "1798306699055", "count": "5"}]}, Fill(1798306699055, 49392.8, 0.0462, False, "3356461349")),
    "BITGET": ({"action": "update", "arg": {"instType": "USDT-FUTURES", "channel": "trade", "instId": "BTCUSDT"}, "data": [{"ts": "1798306700090", "price": "49389.5", "size": "0.0013", "side": "buy", "tradeId": "1"}]}, Fill(1798306700090, 49389.5, 0.0013, True, "1")),
    "GATE": ({"channel": "futures.trades", "event": "update", "result": [{"id": 958907518, "size": -4, "create_time": 1798306700, "create_time_ms": 1798306700804, "price": "49395.3", "contract": "BTC_USDT"}]}, Fill(1798306700804, 49395.3, 0.0004, False, "958907518")),
    "HTX": ({"ch": "market.BTC-USDT.trade.detail", "tick": {"data": [{"id": 1001389680752360000, "amount": 24, "ts": 1798306689057, "price": 49390.2, "direction": "buy"}, {"amount": 2, "ts": 1, "price": 1, "direction": "cancel"}]}}, Fill(1798306689057, 49390.2, 0.012, True, "1001389680752360000")),
    "KUCOIN": ({"topic": "/contractMarket/execution:XBTUSDTM", "type": "message", "data": {"symbol": "XBTUSDTM", "tradeId": "1963463071054", "side": "sell", "size": 1, "price": "49440.6", "ts": 1798306704031000000}}, Fill(1798306704031, 49440.6, 0.001, False, "1963463071054")),
    "MEXC": ({"symbol": "BTC_USDT", "data": [{"p": 49396, "v": 4, "T": 2, "O": 3, "M": 1, "t": 1798306698690, "i": "17545611781"}], "channel": "push.deal"}, Fill(1798306698690, 49396.0, 0.0004, False, "17545611781")),
}  # fmt: skip


@pytest.mark.parametrize("venue", FEEDS)
def test_real_messages_take_one_shape(venue):
    feed, items = FEEDS[venue], {NAMES[venue]: item(venue)}
    (doc, wanted) = BOOKS[venue]
    [(contract, change)] = feed.read(doc, items)
    assert contract == NAMES[venue] and change[:3] == wanted[:3] and change.after == wanted.after
    assert change.bids == [pytest.approx(row) for row in wanted.bids] and change.asks == [pytest.approx(row) for row in wanted.asks]
    (doc, fill) = TRADES[venue]
    [(_, [got])] = feed.read(doc, items)
    assert got[:3] == pytest.approx(fill[:3]) and got[3:] == fill[3:]
    assert feed.read(doc, {}) == []  # contrat jamais demandé


@pytest.mark.parametrize("price, size", [("-5", "1"), ("0", "1"), ("nan", "1"), ("inf", "1"), ("100", "-1"), ("100", "nan")])
def test_an_impossible_level_refuses_the_whole_message(price, size):
    with pytest.raises(ValueError):
        FEEDS["OKX"].rows([("100", "1"), (price, size)], 1.0)
    assert FEEDS["OKX"].rows([("0", "0"), ("100", "0")], 1.0) == [(0.0, 0.0), (100.0, 0.0)]  # KuCoin : numéro sans changement


def test_service_messages_and_refusals():
    items = {"BTC-USDT": item("HTX")}
    assert FEEDS["HTX"].reply({"ping": 5}) == {"pong": 5} and FEEDS["HTX"].reply({"ch": "x"}) is None
    for venue, doc in (("OKX", {"event": "error"}), ("GATE", {"error": {"code": 2}}), ("HTX", {"status": "error"}), ("KUCOIN", {"type": "error"}), ("MEXC", {"channel": "rs.error"})):
        assert FEEDS[venue].refused(doc)
    assert FEEDS["HTX"].read({"status": "ok", "subbed": "x"}, items) == []
    bad = {"arg": {"channel": "trades", "instId": "BTC-USDT-SWAP"}, "data": [{"px": "1", "sz": "1", "side": "?", "ts": "1"}]}
    with pytest.raises(ValueError):
        FEEDS["OKX"].read(bad, {"BTC-USDT-SWAP": item("OKX")})


# ── Carnet ───────────────────────────────────────────────────────────────────
def book(unit=1.0, fixed=False):
    depth = Depth(unit)
    depth.load([(99.5 - n, 1.0) for n in range(60)], [(100.5 + n, 2.0) for n in range(60)], 10, 1_000, fixed_reach=fixed)
    return depth


def test_frame_holds_the_top_and_only_covered_slices():
    depth = Depth(1.0)
    depth.load([(99.5, 1.0), (97.2, 2.0)], [(100.5, 3.0), (103.0, 1.0)], 1, 5)
    kind, at, venue, source, bid, bid_usdt, ask, ask_usdt, push, changes, first, buy, sell, heard = depth.frame(9, "OKX")
    assert (kind, at, venue, source, bid, bid_usdt, ask, ask_usdt) == ("b", 9, "OKX", 5, 99.5, 100, 100.5, 302)
    assert first == 98 and buy == [0, 100, 0, 0, 0] and sell == [0, 0, 302, 0, 103]  # 97,2 : tranche lue en partie, donc absente
    assert push == 0 and changes == 0 and heard is None


def test_slices_equal_a_direct_sum():
    depth = book()
    depth.apply([(99.5, 0), (98.7, 5.0)], [(100.2, 1.5)], 11, 1_100)
    first, buy, sell = depth.slices()
    assert len(buy) == len(sell) <= 81
    for n, (b, s) in enumerate(zip(buy, sell)):
        low, high = first + n, first + n + 1
        assert b == round(sum(p * q for p, q in depth.bids.items() if low <= p < high))
        assert s == round(sum(p * q for p, q in depth.asks.items() if low < p <= high))


def test_best_price_survives_removal_and_pressure_adds_up():
    depth, total, before = book(), 0.0, None
    steps = [([(99.5, 0)], []), ([(99.9, 2.0)], []), ([], [(100.5, 1.0)]), ([], [(100.5, 0)]), ([(99.9, 1.0)], [(100.1, 4.0)])]
    for n, (bids, asks) in enumerate(steps):
        before = depth.best
        depth.apply(bids, asks, 11 + n, 2_000)
        assert depth.best == depth._top()
        total += pressure(before, depth.best)
    assert depth.push == pytest.approx(total)
    row = depth.frame(3_000, "OKX")
    assert row[8] == round(total) and row[9] == len(steps) and depth.push == 0 and depth.changes == 0


def test_a_photo_reloaded_on_an_open_book_counts_like_a_message():
    """KuCoin et MEXC rechargent leur photo quand le prix s'approche du bord : la pression de cet instant était perdue."""
    depth = Depth(1.0)
    depth.load([(100.0, 1.0)], [(101.0, 1.0)], 1, 5)
    depth.load([(100.0, 3.0)], [(101.0, 1.0)], 2, 6, fixed_reach=True)
    assert depth.push == 200
    depth.clear()  # coupure : ce qui a changé entre-temps est inconnu
    depth.load([(100.0, 9.0)], [(101.0, 1.0)], 3, 7)
    assert depth.push == 0


def test_pressure_signs():
    same = (100.0, 1.0, 101.0, 1.0)
    assert pressure(same, same) == 0
    assert pressure(same, (100.0, 3.0, 101.0, 1.0)) == 200  # achat renforcé
    assert pressure(same, (99.0, 5.0, 101.0, 1.0)) == -100  # meilleur achat retiré
    assert pressure(same, (100.0, 1.0, 102.0, 1.0)) == 101  # meilleure vente mangée ou retirée


def test_a_crossed_book_is_silent_then_a_gap():
    depth = book()
    depth.apply([(101.0, 1.0)], [], 11, 1)
    for _ in range(CROSSED_FRAMES - 1):
        assert depth.frame(1, "OKX") is None
    with pytest.raises(Gap):
        depth.frame(1, "OKX")


def test_a_fixed_photo_is_renewed_before_its_edge():
    depth = book(fixed=True)
    assert not depth.near_edge()
    depth.apply([(125.0, 1.0)], [(100.5 + n, 0) for n in range(25)], 11, 1)
    assert depth.near_edge()
    depth.apply([(20.0, 9.0)], [], 12, 1)  # plus loin que la photo : le reste de cette zone n'est pas connu
    assert depth.slices()[0] >= 40


# ── Suite des messages ───────────────────────────────────────────────────────

def reader(venue, monkeypatch, *photos):
    one = collect.Reader(venue, threading.Event())
    line = collect.Line("BTC", item(venue))
    one.lines = {NAMES[venue]: line}
    held = list(photos)
    monkeypatch.setattr(one.feed, "photo", lambda client, found: held.pop(0), raising=False)
    monkeypatch.setattr(one.stop, "wait", lambda seconds=None: False)
    return one, line


SIDES = ([(99.5, 1.0)], [(100.5, 1.0)])


def test_a_missing_number_closes_the_book_and_asks_for_a_new_link(monkeypatch):
    one, line = reader("OKX", monkeypatch)
    one.take([(NAMES["OKX"], Change(None, 5, 1, *SIDES, True))])
    one.take([(NAMES["OKX"], Change(5, 8, 2, [(99.5, 4.0)], [], True))])
    with pytest.raises(Closed):
        one.take([(NAMES["OKX"], Change(9, 10, 3, [(99.5, 7.0)], [], True))])
    rows = one.drain(9)["BTC"]
    assert [row[0] for row in rows] == ["o", "o", "x"] and rows[-1][4] == "message manquant"
    assert line.gaps == 1 and not line.depth.ready


def test_photo_joins_the_messages_already_received(monkeypatch):
    old, good = Change(None, 3, 1, *SIDES), Change(None, 11, 1, *SIDES)
    one, line = reader("KUCOIN", monkeypatch, old, good)
    name = NAMES["KUCOIN"]
    one.take([(name, Change(10, 10, 2, [(99.5, 9.0)], []))])  # la première photo est trop ancienne, la seconde la contient
    assert line.depth.last == 11 and line.depth.bids[99.5] == 1.0
    one.take([(name, Change(11, 11, 2, [(99.5, 8.0)], []))])
    assert line.depth.bids[99.5] == 1.0  # déjà dans la photo
    one.take([(name, Change(12, 12, 2, [(99.5, 6.0)], []))])
    assert line.depth.bids[99.5] == 6.0
    one.take([(name, Change(14, 14, 2, [(99.5, 5.0)], []))])
    assert not line.depth.ready  # trou : le carnet se ferme sans couper la connexion
    assert [row[0] for row in one.drain(9)["BTC"]] == ["o", "o", "x"]


def test_fills_of_one_order_at_one_price_are_joined(monkeypatch):
    one, _ = reader("GATE", monkeypatch)
    one.take([(NAMES["GATE"], [Fill(5, 100.0, 1.0, True), Fill(5, 100.0, 2.0, True), Fill(5, 100.5, 1.0, True), Fill(5, 100.5, 1.0, False)])])
    assert [row[3:7] for row in one.drain(9)["BTC"][1:]] == [[100.0, 300.0, 1, 2], [100.5, 100.5, 1, 1], [100.5, 100.5, 0, 1]]


def test_a_stopped_link_says_so(monkeypatch):
    one, _ = reader("OKX", monkeypatch)
    one.take([(NAMES["OKX"], Change(None, 5, 1, *SIDES, True))])
    one.shut("connexion muette")
    assert sorted(row[3] for row in one.drain(9)["BTC"] if row[0] == "x") == ["carnet", "transactions"]
    one.shut("encore")
    assert one.drain(10)["BTC"] == []


def test_a_compressed_message_is_bounded():
    assert _inflate(gzip.compress(b'{"ping":1}')) == b'{"ping":1}'
    with pytest.raises(Closed):
        _inflate(gzip.compress(b"0" * 9_000_000))
    with pytest.raises(Closed):
        _inflate(gzip.compress(b'{"ping":1}')[:-6])


# ── Disque ───────────────────────────────────────────────────────────────────
def frame(at, bid=99.0, ask=101.0):
    return ["b", at, "OKX", at - 5, bid, 10, ask, 10, 1, 1, 98, [5, 5, 0], [0, 0, 7]]


def test_history_round_trip_through_packing_and_a_brutal_stop(tmp_path):
    folder = tmp_path / "BTC_USDT"
    journal = record.Journal(folder, {"symbol": "BTC_USDT", "unit": 1.0})
    rows = [frame(HOUR + n * 1000) for n in range(3)]
    journal.write(HOUR, rows[:2])
    journal.close()
    with (folder / f"{HOUR}.jsonl").open("ab") as stream:
        stream.write(b'["b",17983')  # arrêt au milieu d'une ligne
    journal = record.Journal(folder, {"symbol": "BTC_USDT", "unit": 1.0})
    journal.write(HOUR + 2000, rows[2:])
    late = ["t", HOUR + record.HOUR_MS - 1, "OKX", 100.0, 5.0, 1, 1]
    journal.write(HOUR + record.HOUR_MS, [late, frame(HOUR + record.HOUR_MS)])  # publiée après son heure
    before = list(record.read(tmp_path, "BTC_USDT", HOUR, HOUR + record.HOUR_MS))
    assert [row for row in before if isinstance(row, list)] == [*rows, late] and before[0]["unit"] == 1.0
    assert record.pack(tmp_path, HOUR + record.HOUR_MS + 30_000) == 0  # l'heure vient de finir
    assert record.pack(tmp_path, HOUR + record.HOUR_MS + 61_000) == 1
    assert sorted(p.name for p in folder.iterdir()) == [f"{HOUR}.jsonl.gz", f"{HOUR + record.HOUR_MS}.jsonl"]
    assert list(record.read(tmp_path, "BTC_USDT", HOUR, HOUR + record.HOUR_MS)) == before
    record.prune(tmp_path, HOUR + record.HOUR_MS)
    assert [p.name for p in folder.iterdir()] == [f"{HOUR + record.HOUR_MS}.jsonl"]


def test_an_unknown_schema_is_refused(tmp_path):
    (tmp_path / "BTC_USDT").mkdir()
    (tmp_path / "BTC_USDT" / f"{HOUR}.jsonl").write_text('{"schema":"autre/9"}\n')
    with pytest.raises(ValueError):
        list(record.read(tmp_path, "BTC_USDT", HOUR, HOUR + 1))


def test_a_full_disk_stops_writing_not_reading(tmp_path, monkeypatch):
    state, live = tmp_path / "s", tmp_path / "l"
    state.mkdir()
    live.mkdir()
    recorder = collect.Recorder(state, live, ("OKX",))
    one = recorder.readers[0]
    one.lines = {NAMES["OKX"]: collect.Line("BTC", item("OKX"))}
    monkeypatch.setattr(collect, "FREE_BYTES", 1 << 62)
    recorder.check_space()
    one.take([(NAMES["OKX"], Change(None, 5, 1, *SIDES, True))])
    recorder.write(HOUR)
    assert recorder.full and not list(state.glob("carnets/*/*"))
    monkeypatch.setattr(collect, "FREE_BYTES", 0)
    recorder.check_space()
    recorder.write(HOUR + 1000)
    recorder.publish(HOUR)
    assert len(list(state.glob("carnets/*/*.jsonl"))) == 1
    doc = json.loads((live / "etat.json").read_text())
    assert doc["venues"]["OKX"]["books"]["BTC"]["open"] and doc["bytes"] == recorder.written


# ── Lecture par un futur agent ───────────────────────────────────────────────
def test_minutes_name_what_is_missing(tmp_path):
    journal, rows = record.Journal(tmp_path / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0}), []
    for minute in range(23):
        start = HOUR + minute * 60_000
        rows += [frame(start + s * 1000, 99.0 + (s == 30), 101.0 + (s == 30)) for s in range(60) if minute != 22 or s < 20]
        rows.append(["t", start + 500, "OKX", 100.0, 300.0 if minute == 21 else 100.0, 1, 1])
        rows.append(["t", start + 900, "OKX", 100.0, 50.0, 0, 2])
    rows.append(["x", HOUR + 22 * 60_000 + 20_000, "OKX", "transactions", "connexion muette"])
    journal.write(HOUR, rows)
    first, loud, cut = minutes.table(tmp_path, "BTC_USDT", HOUR + 20 * 60_000, HOUR + 23 * 60_000)
    assert first["relative_volume"] == 1.0 and first["delta_usdt"] == 50 and first["trades"] == 3 and first["book_seconds"] == 60
    assert loud["relative_volume"] == pytest.approx(350 / 150, abs=1e-3) and loud["range_bps"] == 100 and loud["pressure_usdt"] == 60
    assert loud["near_bid_usdt"] == 10 and loud["near_ask_usdt"] == 7
    assert not cut["trades_known"] and cut["relative_volume"] is None and cut["spread_bps"] is None and cut["bought_usdt"] == 100
    [early] = minutes.table(tmp_path, "BTC_USDT", HOUR, HOUR + 60_000)
    assert early["relative_volume"] is None  # vingt minutes d'avant exigées


# ── Ce qui est vraiment lu ───────────────────────────────────────────────────
def test_fills_keep_their_reading_time_and_numbers(monkeypatch):
    one, line = reader("GATE", monkeypatch)
    monkeypatch.setattr(collect, "now_ms", lambda: 77)
    one.take([(NAMES["GATE"], [Fill(5, 100.0, 1.0, True, "a"), Fill(5, 100.0, 2.0, True, "b"), Fill(4, 100.0, 1.0, True)])])
    joined, alone = one.drain(9)["BTC"][1:]
    assert joined[6:] == [2, 77, "a", "b"] and alone[6:] == [1, 77, None, None]  # numéro absent : inconnu, jamais inventé
    one.shut("connexion muette")
    assert one.drain(9)["BTC"] == [["x", 77, "GATE", "transactions", "connexion muette", 5, 77]]  # la plus récente, pas la dernière venue


def test_a_repeat_is_dropped_and_said_but_a_reused_number_is_kept(monkeypatch):
    one, line = reader("GATE", monkeypatch)
    name, fill = NAMES["GATE"], Fill(5, 100.0, 1.0, True, "a")
    one.take([(name, [fill])])
    one.shut("coupure")
    one.take([(name, [fill, fill._replace(price=101.0), Fill(5, 100.0, 1.0, True), Fill(5, 100.0, 1.0, True)])])
    rows = one.drain(9)["BTC"]
    assert [row[3:7] for row in rows if row[0] == "t"] == [[100.0, 100.0, 1, 1], [101.0, 101.0, 1, 1], [100.0, 200.0, 1, 2]]
    assert [row[3:] for row in rows if row[0] == "m"] == [["transactions", "doublon", 1]] and line.repeats == 1
    monkeypatch.setattr(collect, "SEEN", 3)
    one.take([(name, [Fill(n, 1.0, 1.0, True, str(n)) for n in range(10, 50)])])
    assert len(line.seen) <= 4  # mémoire bornée


def test_a_late_book_is_written_with_its_age_and_is_not_fresh(monkeypatch):
    one, _ = reader("OKX", monkeypatch)
    monkeypatch.setattr(collect, "now_ms", lambda: HOUR + 40_000)
    one.take([(NAMES["OKX"], Change(None, 5, HOUR, *SIDES, True))])
    row = one.drain(HOUR + 40_000)["BTC"][-1]
    assert row[0] == "b" and row[3] == HOUR and row[13] == HOUR + 40_000 and quality.stale(row)
    assert not quality.stale(["b", 2_000, "OKX", 1_000]) and quality.stale(["b", 2_001, "OKX", 1_000])


def test_a_crossed_second_is_named(monkeypatch):
    one, _ = reader("OKX", monkeypatch)
    one.take([(NAMES["OKX"], Change(None, 5, 1, [(101.0, 1.0)], [(100.5, 1.0)], True))])
    seen = [row for n in range(CROSSED_FRAMES) for row in one.drain(n)["BTC"] if row[0] in "mx"]
    assert seen == [["m", n, "OKX", "carnet", "carnet croisé", 1] for n in range(CROSSED_FRAMES - 1)]
    assert one.drain(9)["BTC"][0][3:5] == ["carnet", "carnet croisé"]


def recorder_for(tmp_path):
    for name in ("s", "l"):
        (tmp_path / name).mkdir()
    recorder = collect.Recorder(tmp_path / "s", tmp_path / "l", ("OKX",))
    recorder.readers[0].lines = {NAMES["OKX"]: collect.Line("BTC", item("OKX"))}
    return recorder, recorder.readers[0]


def test_skipped_seconds_are_counted(tmp_path):
    recorder, _ = recorder_for(tmp_path)
    for at in (HOUR + 1, HOUR + 1_002, HOUR + 15_003):
        recorder.write(at)
    rows = [row for row in record.read(tmp_path / "s" / "carnets", "BTC_USDT", HOUR, HOUR + 60_000) if isinstance(row, list)]
    assert rows == [["m", HOUR + 15_003, "OKX", "carnet", "relevé sauté", 13]]


def test_what_a_full_disk_lost_becomes_a_gap(tmp_path, monkeypatch):
    recorder, one = recorder_for(tmp_path)
    fill = lambda second: (NAMES["OKX"], [Fill(HOUR + second * 1000, 100.0, 1.0, True, str(second))])  # noqa: E731
    one.take([fill(30)])
    recorder.write(HOUR + 31_000)
    recorder.full = True
    one.take([fill(90)])
    recorder.write(HOUR + 91_000)
    recorder.full = False
    one.take([fill(150)])
    recorder.write(HOUR + 151_000)
    one.take([fill(200), fill(250)])
    recorder.write(HOUR + 251_000)
    rows = minutes.table(tmp_path / "s" / "carnets", "BTC_USDT", HOUR, HOUR + 4 * 60_000)
    assert [row["trades_known"] for row in rows] == [False, False, False, True]


def test_the_clock_is_bounded_never_guessed(monkeypatch):
    one, line = reader("OKX", monkeypatch)
    monkeypatch.setattr(collect, "now_ms", iter((1_000, 1_080)).__next__)
    monkeypatch.setattr(collect.time, "monotonic", iter((5.0, 5.08)).__next__)
    one.probe(lambda url: {"data": [{"ts": "1050"}]})
    [row] = one.drain(9)["BTC"]
    assert row[:3] == ["c", 1_080, "OKX"] and row[3] <= -30 and row[4] == 51 and row[4] - row[3] <= 83


@pytest.mark.parametrize("venue, doc", [
    ("MEXC", {"success": True, "code": 0, "data": 1798450912185}), ("OKX", {"code": "0", "data": [{"ts": "1798450912185"}]}),
    ("BITGET", {"code": "00000", "data": {"serverTime": "1798450912185"}}), ("GATE", {"server_time": 1798450912185}),
    ("KUCOIN", {"code": "200000", "data": 1798450912185}), ("HTX", {"status": "ok", "ts": 1798450912185}),
])  # fmt: skip
def test_real_clock_answers(venue, doc):
    assert FEEDS[venue].clock(doc) == 1798450912185 and FEEDS[venue].clock_url.startswith("https://")


def trade(second):
    return ["t", HOUR + int(second * 1000), "OKX", 100.0, 10.0, 1, 1]


def known(rows, minute):
    flow = quality.Trades()
    for row in rows:
        flow.take(row)
    return flow.known(HOUR + minute * 60_000, HOUR + (minute + 1) * 60_000)


def test_a_cut_with_33_seconds_waiting_spoils_the_minute_it_really_lost():
    # Cas réel : lue avec 33 s de retard, la connexion tombe à 11:23. Ce qui manque commence à 10:50, pas à 11:23.
    cut = [["x", HOUR + 683_000, "OKX", "transactions", "fermée"], ["o", HOUR + 684_000, "OKX", "transactions"]]
    rows = [trade(590), trade(650), *cut, trade(684.5), trade(730), trade(800)]
    assert [known(rows, minute) for minute in (9, 10, 11, 12)] == [True, False, False, True]


def test_what_is_known_of_the_trades():
    x, o = ["x", HOUR, "OKX", "transactions", "r"], ["o", HOUR, "OKX", "transactions"]
    assert known([trade(5), trade(61)], 0) and not known([trade(5), trade(59)], 0)  # minute pas encore lue jusqu'au bout
    assert known([trade(50), trade(61), trade(40)], 0)  # désordre
    assert not known([trade(5), x, trade(61)], 0) and not known([trade(5), trade(59), x], 0)
    assert not known([trade(5), o, trade(61)], 0)  # arrêt brutal : reprise sans fermeture écrite
    assert not known([o, trade(5), trade(61)], 0) and known([o, trade(5), trade(61), trade(121)], 1)
    lost = ["x", HOUR, "OKX", "carnet", "message manquant"]
    assert not known([trade(5), lost, trade(61)], 0) and known([trade(5), ["x", HOUR, "OKX", "carnet", "carnet croisé"], trade(61)], 0)


def test_a_date_in_the_future_never_proves_anything():
    later = [*trade(600)[:7], HOUR + 30_000, "1", None]  # reçue à la seconde 30, datée dix minutes plus tard
    cut = [["x", HOUR + 70_000, "OKX", "transactions", "r"], ["o", HOUR + 71_000, "OKX", "transactions"]]
    rows = [trade(5), later, trade(65), *cut, trade(90), trade(130)]
    assert known(rows, 0) and not known(rows, 1) and not known(rows, 5)
    ahead = frame(HOUR)
    ahead[3] = HOUR + 600_000
    assert quality.stale(ahead) and not quality.stale(frame(HOUR))


def test_an_old_trade_sent_again_after_a_cut_does_not_close_the_gap():
    x, o = ["x", HOUR, "OKX", "transactions", "r"], ["o", HOUR, "OKX", "transactions"]
    assert not known([trade(5), trade(30), x, o, trade(20), trade(50), trade(61)], 0)


def test_a_minute_never_uses_a_stale_book_nor_the_future(tmp_path):
    rows = [frame(HOUR + s * 1000) for s in range(60)]
    for row in rows[:10]:
        row[3] -= 40_000
    more = [trade(1), trade(61), trade(119), trade(125)]
    record.Journal(tmp_path / "a" / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0}).write(HOUR, [*rows, *more])
    [first] = minutes.table(tmp_path / "a", "BTC_USDT", HOUR, HOUR + 60_000)
    assert first["book_seconds"] == 60 and first["book_fresh_seconds"] == 50 and first["spread_bps"] is None and first["trades_known"]
    assert first["trades"] == 1  # la suite sert à savoir ce qui manque, jamais à compter
    # Plus d'histoire ensuite ne change pas une minute déjà connue ; deux relectures donnent les mêmes octets.
    record.Journal(tmp_path / "b" / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0}).write(HOUR, [*rows, *more, trade(300), trade(3000)])
    texts = [json.dumps(list(minutes.table(tmp_path / side, "BTC_USDT", HOUR, HOUR + 60_000))) for side in "aab"]
    assert len(set(texts)) == 1


def test_the_former_format_is_still_read(tmp_path):
    folder = tmp_path / "BTC_USDT"
    folder.mkdir()
    old = [{"schema": "market-books/1", "symbol": "BTC_USDT", "unit": 1.0}, frame(HOUR), trade(1)]
    (folder / f"{HOUR}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in old))
    record.Journal(folder, {"symbol": "BTC_USDT", "unit": 1.0}).write(HOUR + 2000, [[*trade(2), HOUR + 2100, "9", None]])
    assert len([row for row in record.read(tmp_path, "BTC_USDT", HOUR, HOUR + 60_000) if isinstance(row, list)]) == 3


# ── Installation ─────────────────────────────────────────────────────────────
def test_no_other_service_is_touched():
    verbs = re.findall(r"systemctl (?:start|stop|restart|enable --now|disable --now) ([^\s;|]+)", CODE)
    assert verbs and all(name.strip('"') == "$N.service" for name in verbs)
    assert 'merge-base --is-ancestor "$sha" origin/main' in CODE and "N=cat-market-books;" in CODE


def test_unit_is_bounded_unprivileged_and_keyless():
    for line in ("User=cat-market", "NoNewPrivileges=yes", "ProtectSystem=strict", "MemoryMax=256M", "CPUQuota=30%", "Restart=always"):
        assert f"\n{line}\n" in UNIT
    assert "--state /var/lib/cat-market-books --live /run/cat-market-books\n" in UNIT and "EnvironmentFile" not in UNIT
    assert "169.254.0.0/16" in re.search(r"^IPAddressDeny=(.*)$", UNIT, re.MULTILINE).group(1)


def test_everything_the_service_imports_is_installed_and_standard():
    shipped = re.search(r"archive \"\$sha\" (.*?)\n\s*\|", CODE, re.DOTALL).group(1)
    for path in Path("observability/market_books").glob("*.py"):
        code = path.read_text(encoding="utf-8")
        for package, name in re.findall(r"(?m)^from observability\.(\w+)(?:\.(\w+))? import", code):
            assert f"observability/{package} " in shipped + " " or f"observability/{package}/{name}.py" in shipped or package == "radar_composite"
        for name in re.findall(r"(?m)^(?:from|import) ([a-z_]+)", code):
            assert name in {"__future__", "argparse", "collections", "fcntl", "gzip", "http", "json", "observability", "os", "pathlib", "shutil",
                            "signal", "socket", "ssl", "statistics", "sys", "tempfile", "threading", "time", "typing", "urllib", "zlib"}, name  # fmt: skip
    assert "observability/radar_composite/__init__.py observability/radar_composite/bbo_wire.py" in shipped
