"""EX-MKT-17 : carnets lus en continu et gardés sur disque, sans réseau. Messages copiés des flux réels du 2026-12-26."""

import gzip
import json
import re
import threading
from decimal import Decimal as D
from pathlib import Path

import pytest

from observability.market_books import collect, minutes, record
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
    "OKX": ({"arg": {"channel": "trades", "instId": "BTC-USDT-SWAP"}, "data": [{"instId": "BTC-USDT-SWAP", "tradeId": "3356461349", "px": "49392.8", "sz": "4.62", "side": "sell", "ts": "1798306699055", "count": "5"}]}, Fill(1798306699055, 49392.8, 0.0462, False)),
    "BITGET": ({"action": "update", "arg": {"instType": "USDT-FUTURES", "channel": "trade", "instId": "BTCUSDT"}, "data": [{"ts": "1798306700090", "price": "49389.5", "size": "0.0013", "side": "buy", "tradeId": "1"}]}, Fill(1798306700090, 49389.5, 0.0013, True)),
    "GATE": ({"channel": "futures.trades", "event": "update", "result": [{"id": 958907518, "size": -4, "create_time": 1798306700, "create_time_ms": 1798306700804, "price": "49395.3", "contract": "BTC_USDT"}]}, Fill(1798306700804, 49395.3, 0.0004, False)),
    "HTX": ({"ch": "market.BTC-USDT.trade.detail", "tick": {"data": [{"amount": 24, "ts": 1798306689057, "price": 49390.2, "direction": "buy"}, {"amount": 2, "ts": 1, "price": 1, "direction": "cancel"}]}}, Fill(1798306689057, 49390.2, 0.012, True)),
    "KUCOIN": ({"topic": "/contractMarket/execution:XBTUSDTM", "type": "message", "data": {"symbol": "XBTUSDTM", "side": "sell", "size": 1, "price": "49440.6", "ts": 1798306704031000000}}, Fill(1798306704031, 49440.6, 0.001, False)),
    "MEXC": ({"symbol": "BTC_USDT", "data": [{"p": 49396, "v": 4, "T": 2, "O": 3, "M": 1, "t": 1798306698690, "i": "17545611781"}], "channel": "push.deal"}, Fill(1798306698690, 49396.0, 0.0004, False)),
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
    assert got == pytest.approx(fill)
    assert feed.read(doc, {}) == []  # contrat jamais demandé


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
    kind, at, venue, source, bid, bid_usdt, ask, ask_usdt, push, changes, first, buy, sell = depth.frame(9, "OKX")
    assert (kind, at, venue, source, bid, bid_usdt, ask, ask_usdt) == ("b", 9, "OKX", 5, 99.5, 100, 100.5, 302)
    assert first == 98 and buy == [0, 100, 0, 0, 0] and sell == [0, 0, 302, 0, 103]  # 97,2 : tranche lue en partie, donc absente
    assert push == 0 and changes == 0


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
    assert [row[3:] for row in one.drain(9)["BTC"][1:]] == [[100.0, 300.0, 1, 2], [100.5, 100.5, 1, 1], [100.5, 100.5, 0, 1]]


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
