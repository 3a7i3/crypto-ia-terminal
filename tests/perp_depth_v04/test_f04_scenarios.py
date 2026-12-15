"""F04 — 40 simulated pairs: Binance absent, MEXC slow, initial failure then return, stream break,
session change and Bitfinex. No OK state is inherited; the reference is invalidated; recovery is visible."""
import asyncio
import json

import ccxt
import pytest

from observability import perp_depth as pd
from observability.operator_api.depth_health import Unavailable, assess
from tests.perp_depth_v04.fakes import Feeds, Script


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(pd, "CONNECT_DELAYS", (0.05, 0.1))
    monkeypatch.setattr(pd, "RETRY_DELAY", 0.05)
    monkeypatch.setattr(pd, "WATCH_TIMEOUT", 1)


def scripts(**special):
    out = {v: Script() for v in pd.VENUES}
    out.update(special)
    return out


async def run(path, plan, seconds, sample=0.03):
    """Run the collector on fakes and sample the strict reader. Returns samples and the plan."""
    samples = []
    task = asyncio.create_task(pd.collect(path, 0, feeds=Feeds(plan), foreign_wait=0.01, period=0.02))
    loop = asyncio.get_running_loop()
    end = loop.time() + seconds
    while loop.time() < end:
        await asyncio.sleep(sample)
        try:
            samples.append(assess(path))
        except Unavailable as exc:
            samples.append(exc.cause)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    return samples


def rows(samples, asset, venue):
    return [s["assets"][asset][venue] for s in samples if isinstance(s, dict)]


def generation(row):
    return json.loads(row["book_ref"])[4]


async def test_binance_absent_three_bounded_attempts_then_explicit_unavailability(tmp_path):
    plan = scripts(binanceusdm=Script(load_failures=10**6))
    samples = await run(tmp_path / "books.json", plan, 1.2)
    b = plan["binanceusdm"]
    assert (b.created, b.loads, b.closes_done, b.open_sessions, b.watches) == (3, 3, 3, 0, 0)
    last = samples[-1]
    for asset in pd.ASSETS:
        assert last["assets"][asset]["binanceusdm"]["status"] == "ExchangeNotAvailable"
        assert last["assets"][asset]["binanceusdm"]["exhausted"] is True
        assert last["assets"][asset]["binanceusdm"]["attempt"] == 3
    cov = last["coverage"]
    assert cov["universe"] == 40 and cov["ok"] == 35 and cov["verdict"] == "PARTIAL"
    assert cov["venues_without_ok"] == ["binanceusdm"]
    # Other venues are not declared down because of Binance.
    assert all(cov["by_venue"][v]["ok"] == 5 for v in pd.VENUES if v != "binanceusdm")


async def test_initial_failure_then_return(tmp_path):
    plan = scripts(okx=Script(load_failures=2, load_exc=ccxt.NetworkError))
    samples = await run(tmp_path / "books.json", plan, 1.0)
    seq = [r["status"] for r in rows(samples, "BTC", "okx")]
    assert "NetworkError" in seq and seq[-1] == "ok"
    first_ok = seq.index("ok")
    assert all(s != "ok" for s in seq[:first_ok])
    o = plan["okx"]
    assert (o.loads, o.created, o.closes_done, o.open_sessions) == (3, 3, 3, 0)   # 2 failed clients + the live one, all closed at stop


async def test_mexc_slow_source_is_stale_without_prices(tmp_path):
    plan = scripts(mexc=Script(lag_ms=2500))
    samples = await run(tmp_path / "books.json", plan, 0.6)
    for asset in pd.ASSETS:
        seq = rows(samples, asset, "mexc")
        for r in seq:
            assert r["status"] in ("pending", "stale")
            assert "bid" not in r and "ask" not in r
        stale = [r["since_ms"] for r in seq if r["status"] == "stale"]
        assert len(stale) > 3 and len(set(stale)) == 1      # "since" = start of the lagged run, stable


async def test_stream_break_invalidates_reference_and_recovers(tmp_path):
    plan = scripts(gate=Script(break_after=6, break_count=1, period=0.03))
    samples = await run(tmp_path / "books.json", plan, 1.2, sample=0.01)
    seq = rows(samples, "BTC", "gate")
    states = [r["status"] for r in seq]
    assert "NetworkError" in states, states
    cut = states.index("NetworkError")
    before = [r for r in seq[:cut] if r["status"] == "ok"]
    after = [r for r in seq[cut:] if r["status"] == "ok"]
    assert before and after
    assert generation(after[0]) > generation(before[-1])          # reference invalidated
    assert after[0]["since_ms"] > before[-1]["received_ms"]        # "OK since" restarted, not inherited
    assert all("bid" not in r for r in seq if r["status"] != "ok")


async def test_restart_changes_session_and_never_inherits_ok(tmp_path):
    path = tmp_path / "books.json"
    first = await run(path, scripts(), 0.5)
    with pytest.raises(Unavailable) as err:          # producer gone: the old file is refused
        assess(path)
    assert err.value.cause == "UNLOCKED"
    second = await run(path, scripts(), 0.5)
    old = {json.loads(r["book_ref"])[3] for r in rows(first, "BTC", "okx") if r["status"] == "ok"}
    new = {json.loads(r["book_ref"])[3] for r in rows(second, "BTC", "okx") if r["status"] == "ok"}
    assert old and new and not old & new
    first_doc = next(s for s in second if isinstance(s, dict))
    for asset in pd.ASSETS:
        for venue in pd.VENUES:
            r = first_doc["assets"][asset][venue]
            assert r["status"] != "ok" or json.loads(r["book_ref"])[3] in new


async def test_absent_market_and_reason_mapping(tmp_path):
    plan = scripts(htx=Script(absent={"SUI"}), kucoinfutures=Script(break_after=1, break_count=10**6,
                                                                    break_exc=ccxt.DDoSProtection))
    samples = await run(tmp_path / "books.json", plan, 0.6)
    assert rows(samples, "SUI", "htx")[-1]["status"] == "absent"
    assert {r["status"] for r in rows(samples, "BTC", "kucoinfutures")} <= {"pending", "ok", "DDoSProtection"}
    assert pd.reason(ccxt.RequestTimeout("x")) == "RequestTimeout"
    assert pd.reason(type("VendorNetError", (ccxt.NetworkError,), {})("x")) == "NetworkError"
    assert pd.reason(KeyError("secret path /etc")) == "Error"
    assert pd.reason(asyncio.TimeoutError()) == "TimeoutError"


# ── Bitfinex adapter: P0 snapshots only, delta before snapshot rejected, checksum handler kept ──

class Client:
    def __init__(self):
        self.subscriptions = {"book:tBTCF0:USTF0": 1, "17": 1}
        self.rejected = []

    def reject(self, error, key):
        self.rejected.append((type(error).__name__, key))


class Base:
    def __init__(self):
        self.orderbooks, self.handled = {}, []

    def safe_symbol(self, market_id):
        return "BTC/USDT:USDT"

    def handle_order_book(self, client, message, subscription):
        self.handled.append(message)
        self.orderbooks["BTC/USDT:USDT"] = message


SUB = {"symbol": "tBTCF0:USTF0", "prec": "P0"}


@pytest.mark.parametrize("message,sub,accepted", [
    ([17, [[100.0, 2, 1.5], [101.0, 1, -2.0]]], SUB, True),
    ([17, [100.0, 1, 1.0]], SUB, False),                                 # delta before snapshot
    ([17, [[100.0, 2, 1.5]]], {**SUB, "prec": "R0"}, False),             # raw books refused
    ([17, [[100.0, 0, 1.5]]], SUB, False),                               # count 0 in a snapshot
    ([17, [[100.0, 2, 1.5], [100.0, 1, -1.0]]], SUB, False),             # duplicate price
    ([17, [[100.0, 2, float("nan")]]], SUB, False),
    ([17, [[100.0, 2]]], SUB, False),
    ([17, []], SUB, False),
])
def test_bitfinex_adapter(message, sub, accepted):
    ex, client = pd._bitfinex_adapter(Base)(), Client()
    ex.handle_order_book(client, message, sub)
    assert bool(ex.handled) is accepted
    if not accepted:
        assert client.rejected == [("InvalidBook", "book:tBTCF0:USTF0")]
        assert "BTC/USDT:USDT" not in ex.orderbooks and not client.subscriptions


def test_bitfinex_delta_after_snapshot_is_forwarded():
    ex, client = pd._bitfinex_adapter(Base)(), Client()
    ex.handle_order_book(client, [17, [[100.0, 2, 1.5]]], SUB)
    ex.handle_order_book(client, [17, [100.5, 0, 1.0]], SUB)               # removal delta, count 0
    assert len(ex.handled) == 2 and not client.rejected
