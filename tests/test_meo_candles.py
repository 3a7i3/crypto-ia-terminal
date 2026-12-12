"""MEO-INST-01 I2 : collecte REST des bougies par plateforme, avec de fausses plateformes (aucun réseau)."""
from __future__ import annotations

import asyncio
import json

import pytest

from observability import meo_candles as mc
from observability.signals_indicators.multi import TIMEFRAMES_V2_MS

NOW = 1_797_120_005_000  # 2026-12-12T23:20:05Z
CALLS: list = []


class FakeEx:
    def __init__(self, exchange, kind, *, fail_markets=False, listed=True, gap=False, offset=0.0, no_book=False):
        self.exchange, self.kind = exchange, kind
        self.fail_markets, self.gap, self.offset, self.no_book = fail_markets, gap, offset, no_book
        self.timeframes = {tf: tf for tf in TIMEFRAMES_V2_MS}
        self.has = {"fetchFundingRate": kind == "perp"}
        self.markets = {}
        self.listed = listed
        self.closed = False
        self.calls = []

    async def load_markets(self):
        if self.fail_markets:
            raise ConnectionError("down")
        for a in ("DOGE", "BTC"):
            sym = mc.symbol(a, self.kind)
            if self.listed:
                self.markets[sym] = {"id": sym.replace("/", "_"), "active": True, "swap": self.kind == "perp",
                                     "linear": self.kind == "perp", "contractSize": 100.0 if self.kind == "perp" else None}

    async def fetch_ohlcv(self, sym, tf, limit):
        CALLS.append("ohlcv")
        ms = TIMEFRAMES_V2_MS[tf]
        last = NOW - NOW % ms  # barre en cours
        rows = []
        for i in range(limit):
            o = last - (limit - 1 - i) * ms
            if self.gap and i == limit - 10:
                continue
            c = 0.0476 + 0.00001 * ((i * 7) % 5) + self.offset
            rows.append([o, c - 0.00001, c + 0.00003, c - 0.00004, c, 1.5e6 + i])
        return rows

    async def fetch_order_book(self, sym, limit):
        CALLS.append("book")
        self.calls.append(limit)
        if self.no_book:
            raise TimeoutError
        return {"timestamp": NOW - 1_000, "bids": [[0.04769, 1000.0]], "asks": [[0.04771, 2000.0]]}

    async def fetch_funding_rate(self, sym):
        return {"fundingRate": 5e-05, "timestamp": NOW - 3_000}

    async def close(self):
        self.closed = True


def run(factory, assets=("DOGE",)):
    return asyncio.run(mc.collect(assets, factory, lambda: NOW))


def test_dec_never_uses_exponent():
    assert mc.dec(4.712e-05) == "0.00004712"
    assert mc.dec(1.5e6) == "1500000"
    assert mc.dec(0.1 + 0.2) == "0.30000000000000004"
    with pytest.raises(ValueError):
        mc.dec(float("nan"))
    with pytest.raises(ValueError):
        mc.dec(None)


def test_split_bars_keeps_forming_apart():
    ms = TIMEFRAMES_V2_MS["5m"]
    last = NOW - NOW % ms
    rows = [[last - 2 * ms, 1, 1, 1, 1, 1], [last, 1, 1, 1, 1, 1], [last - ms, 1, 1, 1, 1, 1]]
    closed, forming = mc.split_bars(rows, ms, NOW)
    assert [b["open_ms"] for b in closed] == [last - 2 * ms, last - ms]
    assert forming["open_ms"] == last


def test_full_run_and_publication(tmp_path):
    made = []

    def factory(exchange, kind):
        ex = FakeEx(exchange, kind,
                    fail_markets=(exchange == "binanceusdm"),
                    listed=(exchange != "htx"),
                    gap=(exchange == "bitfinex"),
                    no_book=(exchange == "kucoinfutures"))
        made.append(ex)
        return ex

    inputs, report = run(factory)
    assert all(ex.closed for ex in made)
    venues = inputs["DOGE"]["venues"]
    assert set(venues) == {vid for vid, _, _ in mc.venue_plan()}
    assert report["venues"]["binanceusdm_perp"]["DOGE"]["status"] == "ConnectionError"
    assert report["venues"]["htx_perp"]["DOGE"]["status"] == "NOT_LISTED"
    assert report["venues"]["okx_perp"]["DOGE"]["timeframes"]["1h"]["closed"] == mc.CLOSED_BARS
    assert report["venues"]["okx_perp"]["DOGE"]["contract_size"] == "100"
    summary = mc.write_run(tmp_path, inputs, report, "TEST")
    assert summary == {"DOGE": "PARTIAL"}
    pub = json.loads((tmp_path / "indicators-DOGE.json").read_text())
    tf = pub["timeframes"]["1h"]
    assert tf["venues"]["bitfinex_perp"]["reason"] == "BAR_GAP"
    assert tf["venues"]["binanceusdm_perp"]["reason"] == "SOURCE_MISSING"
    assert pub["venues"]["htx_perp"]["check"] == "NOT_LISTED"
    assert pub["venues"]["kucoinfutures_perp"]["book"]["reason"] == "SOURCE_MISSING"
    macd = tf["consensus"]["all"]["macd_pct"]
    assert macd["state"] == "OK" and macd["venues_used"] == 10  # 8 perps − binance, htx, bitfinex + 5 spots
    # Une bougie OHLCV ne sépare pas acheteurs et vendeurs : delta non disponible, jamais 0.
    assert tf["venues"]["okx_perp"]["values"]["delta_pct_volume"]["closed"]["reason"] == "INPUT_MISSING"
    assert json.loads((tmp_path / "report.json").read_text())["execution_authority"] is False


def test_incoherent_venue_rejected_by_publication(tmp_path):
    def factory(exchange, kind):
        return FakeEx(exchange, kind, offset=0.01 if exchange == "gate" and kind == "perp" else 0.0)

    inputs, report = run(factory)
    mc.write_run(tmp_path, inputs, report, "TEST")
    pub = json.loads((tmp_path / "indicators-DOGE.json").read_text())
    assert pub["timeframes"]["5m"]["venues"]["gate_perp"]["reason"] == "PRICE_INCOHERENT"


def test_module_imports_no_ccxt_at_import_time():
    src = open(mc.__file__, encoding="utf-8").read()
    top = src.split("def ccxt_factory")[0]
    assert "import ccxt" not in top


def test_books_read_after_every_candle_and_bitfinex_depth():
    CALLS.clear()
    made = {}

    def factory(exchange, kind):
        made[(exchange, kind)] = FakeEx(exchange, kind)
        return made[(exchange, kind)]

    run(factory, assets=("DOGE", "BTC"))
    first_book = CALLS.index("book")
    assert "ohlcv" not in CALLS[first_book:]  # carnets en dernière phase : ils ont < 10 s à as_of
    assert made[("bitfinex", "perp")].calls == [25, 25]
    assert made[("okx", "perp")].calls == [20, 20]


def test_funding_dated_at_reading_not_next_settlement(tmp_path):
    class Future(FakeEx):
        async def fetch_funding_rate(self, sym):
            return {"fundingRate": 1e-4, "timestamp": NOW + 3_600_000}

    inputs, report = run(lambda e, k: Future(e, k))
    assert inputs["DOGE"]["venues"]["okx_perp"]["funding"] == [{"at_ms": NOW, "value": "0.0001"}]
    mc.write_run(tmp_path, inputs, report, "TEST")
    pub = json.loads((tmp_path / "indicators-DOGE.json").read_text())
    assert pub["venues"]["okx_perp"]["values"]["funding_rate"]["snapshot"]["state"] == "OK"
