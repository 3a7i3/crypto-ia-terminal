"""EX-MKT-24 : exchanges ajoutés, connexions continues et carte du carnet."""
# ruff: noqa: F811

import json
from decimal import Decimal as D

import pytest

from observability.market_tape import cells, collect, more, orders, wires
from observability.market_tape.collect import Client, Pace
from observability.operator_api import market_tape_reader as reader
from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import Listing
from tests.test_market_tape import (  # noqa: F401  (montages partagés)
    CLOCK,
    MIN,
    folders,
    lit,
    served,
)

BTC = Listing("BTC", "BTC", 1, D(1))


def client(name, answers):
    def get(url, body=None):
        key = body or url.removeprefix(more.VENUES[name].base)
        return next(value for start, value in answers.items() if key.startswith(start))

    return Client(more.VENUES[name], Pace(0), get)


def test_hyperliquid_reads_names_positions_and_a_rounding_that_fits():
    meta = {"universe": [{"name": "BTC"}, {"name": "kPEPE"}, {"name": "OLD", "isDelisted": True}]}
    states = [{"markPx": "50000", "openInterest": "2", "funding": "0.0000125"}, {"markPx": "0.004", "openInterest": "1000", "funding": None}, {}]
    book = {"levels": [[{"px": "49995", "sz": "2"}], [{"px": "50005", "sz": "1"}]]}
    asked = client("HYPERLIQUID", {'{"type": "metaAndAssetCtxs"': [meta, states], '{"type": "meta"': meta, '{"type": "l2Book"': book})
    found = {item.asset: item for item in more.VENUES["HYPERLIQUID"].contracts(asked)[0]}
    assert set(found) == {"BTC", "PEPE"} and found["PEPE"].per == 1000
    held = more.READERS["HYPERLIQUID"].snapshots(asked, found)
    assert held["BTC"][:4] == (50_000, 100_000, pytest.approx(0.00125), 1) and held["PEPE"].price == pytest.approx(4e-6)
    assert held["PEPE"].rate_pct is None  # absent, jamais zéro
    assert more.Hyper.rounding(50_000, 5.0) == {"nSigFigs": 5, "mantissa": 5}
    assert more.Hyper.rounding(50_000, 10.0) == {"nSigFigs": 4} and more.Hyper.rounding(50_000, 0.3) == {}
    assert more.READERS["HYPERLIQUID"].orders(asked, BTC, 5.0)["bids"] == [("49995", "2")]


def test_coinbase_counts_dollars_once_and_names_who_was_forced_out():
    names = [
        {"instrument_name": "BTC-PERPETUAL", "base_currency": "BTC", "instrument_type": "reversed"},
        {"instrument_name": "BTC_USDC-PERPETUAL", "base_currency": "BTC", "instrument_type": "linear"},
        {"instrument_name": "SOL_USDC-PERPETUAL", "base_currency": "SOL", "instrument_type": "linear"},
    ]
    names = [{**row, "settlement_period": "perpetual", "underlying_type": "crypto", "is_active": True} for row in names]
    names.append({**names[2], "instrument_name": "AAPL_USDC-PERPETUAL", "base_currency": "AAPL", "underlying_type": "equity"})
    summary = {"result": [{"instrument_name": "BTC-PERPETUAL", "mark_price": 50_000, "open_interest": 7_000, "funding_8h": D("0.0001")}]}
    book = {"result": {"bids": [[50_000, 1_000]], "asks": [[50_010, 500]]}}
    asked = client("COINBASE", {"get_instruments": {"result": names}, "get_book_summary": summary, "get_order_book": book})
    found = {item.asset: item for item in more.VENUES["COINBASE"].contracts(asked)[0]}
    assert {item.contract for item in found.values()} == {"BTC-PERPETUAL", "SOL_USDC-PERPETUAL"}
    btc, read = found["BTC"], more.READERS["COINBASE"]
    assert read.snapshots(asked, {"BTC": btc})["BTC"][:4] == (50_000, 7_000, pytest.approx(0.01), 8)
    assert orders.levels(read.orders(asked, btc, 5.0)["bids"], btc) == [(50_000, pytest.approx(1_000))]
    row = {"trade_seq": 9, "timestamp": CLOCK, "price": 50_000, "amount": 1_000, "direction": "sell"}
    plain = read.trade(row, btc)
    assert plain.usdt == pytest.approx(1_000) and plain.forced is None and not plain.buy
    assert read.trade({**row, "liquidation": "T"}, btc).forced is True  # vendu de force : c'était un long
    assert read.trade({**row, "liquidation": "M"}, btc).forced is False


def test_kraken_reads_newest_first_and_leaves_transfers_out():
    rows = [
        {"time": f"2026-12-27T09:39:5{n}.490891408Z", "price": 100, "size": 2, "side": "sell", "type": kind, "uid": f"u{n}"}
        for n, kind in enumerate(("fill", "assignment", "liquidation"))
    ]
    asked, item = client("KRAKEN", {"history": {"result": "success", "history": rows}}), Listing("PF_XBTUSD", "BTC", 1, D(1))
    page = more.READERS["KRAKEN"].page(asked, item, None)
    assert [trade.key[-2:] for trade in page] == ["u2", "u0"] and [trade.forced for trade in page] == [True, None]
    assert page[0].at_ms % 1000 == 490 and page[0].usdt == 200
    assert more.iso_ms("1970-01-01T00:00:01Z") == 1_000
    with pytest.raises(SourceInvalid):
        more.iso_ms("hier")


def test_a_name_is_read_only_once_its_price_agrees(folders, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    tape = collect.Tape(*folders, assets=("BTC", "AI"))
    tape._listings["KRAKEN"] = {"BTC": BTC, "AI": Listing("PF_AIUSD", "AI", 1, D(1))}
    assert tape.items("KRAKEN") == {} and len(tape.items("KRAKEN", all_names=True)) == 2
    tape.confirm("KRAKEN", {"BTC": 50_100.0, "AI": 3.0})
    assert tape.items("KRAKEN") == {}  # rien à comparer : rien n'est affirmé
    tape.latest["BTC"]["OKX"], tape.latest["AI"]["OKX"] = [CLOCK, 50_000.0, 1, 0, 8, None], [CLOCK, 0.05, 1, 0, 8, None]
    tape.confirm("KRAKEN", {"BTC": 50_100.0, "AI": 3.0})
    assert set(tape.items("KRAKEN")) == {"BTC"} and tape.status["KRAKEN"]["contracts"] == {"BTC_USDT": "BTC"}


# ── Connexions continues ─────────────────────────────────────────────────────
class Wire:
    """Rend les messages prévus, puis arrête la collecte."""

    def __init__(self, tape, messages):
        self.tape, self.messages, self.sent = tape, list(messages), []

    def send(self, value):
        self.sent.append(value)

    def receive(self):
        if self.messages:
            return self.messages.pop(0)
        self.tape.stop.set()
        return None


def test_streams_fill_hours_and_forced_exits(folders, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    monkeypatch.setattr(collect, "STREAM_EVERY_S", 0.0)
    tape = collect.Tape(*folders, assets=("BTC",))
    tape._listings.update(HYPERLIQUID={"BTC": BTC}, BITGET={"BTC": Listing("BTCUSDT", "BTC", 1, D(1))})
    tape.agreed["HYPERLIQUID"] = {"BTC": True}
    row = {"coin": "BTC", "side": "B", "px": "50000", "sz": "0.1", "time": CLOCK, "tid": 5}
    old = {**row, "time": CLOCK - 60_000, "tid": 4}  # rendu à l'abonnement, d'avant l'écoute
    wire = Wire(tape, [{"channel": "trades", "data": [old, row, row]}, None])
    tape.read_stream(more.HyperStream(), wire)
    assert wire.sent == [{"method": "subscribe", "subscription": {"type": "trades", "coin": "BTC"}}]
    hour = tape.books["BTC"].hours[CLOCK // cells.HOUR_MS * cells.HOUR_MS]
    assert sum(minute[4] for minute in hour.venues["HYPERLIQUID"]["minutes"].values()) == 1

    tape.stop.clear()
    book = tape.books["BTC"].derivatives
    book["heard"], book["liquidations_since"]["BITGET"] = {"BITGET": CLOCK - 9_000}, CLOCK - cells.HOUR_MS
    data = [{"symbol": "BTCUSDT", "side": "buy", "price": "49000", "amount": "37.5", "ts": str(CLOCK)}, {"symbol": "XRPUSDT"}]
    wire = Wire(tape, [{"event": "subscribe"}, "pong", {"arg": {"topic": "liquidation"}, "data": data}, None])
    tape.read_stream(more.BitgetForced(), wire)
    assert book["liquidations"] == [[CLOCK, "BITGET", 1, 49_000.0, 37.5]] and len(wire.sent) == 1
    assert book["liquidations_holes"] == [["BITGET", CLOCK - 9_000, CLOCK]]  # l'écoute interrompue reste visible


def test_frames_are_cut_joined_and_refused():
    mask = b"abcd"
    for size in (5, 300, 70_000):
        sent = wires.frame(wires.TEXT, b"x" * size, mask)
        at = 2 + (0 if size < 126 else 2 if size < 65_536 else 8)
        assert sent[at : at + 4] == mask and sent[at + 4] == ord("x") ^ mask[0]
        plain = bytes([sent[0], sent[1] & 0x7F]) + sent[2:at] + b"x" * size
        assert wires.parse(plain[:-1]) is None and wires.parse(plain + b"rest") == (True, wires.TEXT, b"x" * size, len(plain))
    with pytest.raises(wires.Closed):
        wires.parse(b"\xc1\x00")


# ── Carte du carnet ──────────────────────────────────────────────────────────
def test_the_map_averages_minutes_then_adds_exchanges():
    def line(name, first, buy):
        return {"venues": {name: {"first": first, "buy": buy, "sell": [0] * len(buy)}}}

    found = orders.average([line("OKX", 10, [4, 8]), line("OKX", 10, [6, 8]), line("HTX", 11, [2, 1])], ("OKX", "HTX"))
    assert found["buy"] == [5, 10, 1] and found["count"] == [1, 2, 1] and found["venues"] == ["HTX", "OKX"]
    assert orders.column(found, 1) == [10, [5, 10, 1], [0, 0, 0], [1, 2, 1]]
    assert orders.column(found, 2) == [5, [15], [0], [1]]  # 12-13 est entamée : elle n'est pas rendue
    assert orders.average([], ("OKX",)) is None


def test_bookmap(lit):
    reader._columns.clear()
    doc = lit("bookmap", interval="1m")
    held = [column for column in doc["columns"] if column]
    assert held and None in doc["columns"] and len(doc["columns"]) == len(doc["funding"]) == reader.BOOK_BARS["1m"]
    assert doc["read"] == ["OKX", "HTX"] and doc["now"][1] == held[-1][1]
    total = sum(held[-1][2])
    assert 0 < total and len(held[-1][2]) == len(held[-1][3]) == len(held[-1][4])
    assert sum(next(c for c in reversed(lit("bookmap", interval="1m", source="OKX")["columns"]) if c)[2]) < total
    assert [row[1] for row in doc["exits"]] == ["HTX", "OKX"] and doc["exits_total"] == 2
    assert doc["funding"][-1][0] == pytest.approx(0.03) and doc["funding_venues"] == ["OKX"]  # HTX : période non publiée
    lit("bookmap", 404, source="KRAKEN")
    # Une heure compressée se lit comme l'autre.
    for path in (lit.state / "carnets/BTC_USDT").glob("*.jsonl"):
        packed = path.with_suffix(".jsonl.gz")
        packed.write_bytes(__import__("gzip").compress(path.read_bytes()))
        path.unlink()
    reader._columns.clear()
    reader._cache.clear()
    assert lit("bookmap", interval="1m")["columns"] == doc["columns"]


def test_real_liquidations_are_kept_apart_from_the_estimate(lit):
    doc = lit("derivatives")["levers"]
    assert [row[0] for row in doc["real"]] == ["long"] and doc["real"][0][3:] == [50_000, 1, 10]  # l'autre est à 30 %
    assert doc["real"][0][1] <= 4_950 < doc["real"][0][2] and doc["real_read_ms"] is not None


def test_a_new_exchange_does_not_erase_older_variations(served):
    path = served.state / "derives/BTC_USDT.json"
    held = json.loads(path.read_text())
    for row in held["samples"][-3:]:
        row[1]["KRAKEN"] = [5_000.0, 9e6, 0.001]
    path.write_text(json.dumps(held))
    state = json.loads((served.live / "etat.json").read_text())
    state["venues"]["KRAKEN"]["contracts"] = {"BTC_USDT": "PF_XBTUSD"}
    (served.live / "etat.json").write_text(json.dumps(state))
    doc = served("derivatives")
    assert doc["oi"]["sources"] == ["OKX", "HTX"] and doc["oi"]["window_pct"] is not None and "KRAKEN" in doc["oi"]["missing"]


def test_a_hole_in_the_listening_makes_the_bar_a_minimum(served):
    path = served.state / "derives/BTC_USDT.json"
    held = json.loads(path.read_text())
    held["liquidations_holes"] = [["OKX", CLOCK - 21 * MIN, CLOCK - 20 * MIN]]
    path.write_text(json.dumps(held))
    doc = served("derivatives", interval="1m")
    assert not doc["liquidations"]["known"] and sum(not bar["liq_known"] for bar in doc["bars"]) in (1, 2)


def test_an_older_collector_is_still_read(served):
    state = json.loads((served.live / "etat.json").read_text())
    for name in more.MORE:
        del state["venues"][name]
    (served.live / "etat.json").write_text(json.dumps(state))
    assert served("derivatives")["listed"] == ["OKX", "HTX"] and served("live")["venues"][-1]["listed"] is False
