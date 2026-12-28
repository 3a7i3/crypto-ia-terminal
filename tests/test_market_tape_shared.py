"""EX-MKT-24 : Binance et Bybit reçus par Coinalyze, sans clé rien n'est lu."""
# ruff: noqa: F811

import json
import urllib.parse
from decimal import Decimal as D

import pytest

from observability.market_tape import cells, collect, shared
from observability.operator_api import market_tape_reader as reader
from observability.scanner_radar.compute import SourceInvalid
from tests.test_market_tape import CLOCK, MIN, folders, served  # noqa: F401  (montages partagés)

KEY = "0123456789abcdef-test"
EXCHANGES = [{"name": "Binance", "code": "A"}, {"name": "Bybit", "code": "6"}, {"name": "OKX", "code": "3"}]
SLOT = CLOCK // shared.SLOT_MS * shared.SLOT_MS


def market(symbol, exchange, base, **changes):
    return {"symbol": symbol, "exchange": exchange, "base_asset": base, "quote_asset": "USDT", "is_perpetual": True, **changes}


MARKETS = [
    market("BTCUSDT_PERP.A", "A", "BTC"), market("BTCUSDT.6", "6", "BTC"), market("BTCUSD_PERP.A", "A", "BTC", quote_asset="USD"),
    market("BTCUSDT_261225.A", "A", "BTC", is_perpetual=False), market("1000PEPEUSDT_PERP.A", "A", "1000PEPE"), market("BTCUSDT_PERP.3", "3", "BTC"),
]  # fmt: skip


@pytest.fixture
def keyed(tmp_path, monkeypatch):
    folder = tmp_path / "cles"
    folder.mkdir()
    (folder / "coinalyze").write_text(KEY + "\n")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(folder))
    return folder


def test_without_a_real_key_nothing_is_started(folders, keyed, monkeypatch):
    assert shared.key() == KEY
    (keyed / "coinalyze").write_text("aucune")  # valeur de repli du service
    assert shared.key() is None and collect.Tape(*folders, assets=("BTC",)).shared == {}
    monkeypatch.delenv("CREDENTIALS_DIRECTORY")
    assert shared.key() is None


def test_the_key_travels_in_a_header_only():
    wire = collect.Wire({"api_key": KEY})
    assert wire._headers["api_key"] == KEY and "api_key" not in collect.HEADERS
    assert KEY not in shared.address("open-interest", symbols="A,B") and shared.address("x", symbols="A,B").endswith("symbols=A,B")


def test_only_usdt_perpetuals_of_both_exchanges_are_kept():
    found = shared.listed(EXCHANGES, MARKETS)
    assert found == {("BINANCE", "BTC"): ("BTCUSDT_PERP.A", 1), ("BYBIT", "BTC"): ("BTCUSDT.6", 1), ("BINANCE", "PEPE"): ("1000PEPEUSDT_PERP.A", 1000)}
    with pytest.raises(SourceInvalid):
        shared.listed(EXCHANGES[1:], MARKETS)


def test_the_price_decides_the_unit_or_refuses_the_contract():
    assert shared.unit(10, 50_500, 1, [5_000.0]) == 1
    assert shared.unit(10, 50, 1000, [0.005]) == 1000 and shared.unit(10_000, 50, 1000, [0.005]) == 1
    assert shared.unit(10, 90_000, 1, [5_000.0]) == 0 and shared.unit(None, 1, 1, [1.0]) == 0 and shared.unit(1, 1, 1, []) == 0


def test_the_funding_period_is_read_from_its_changes_or_left_unknown():
    def rows(every_min, count=480):
        return [{"t": n * 900, "c": D(n * 15 // every_min) / 1000} for n in range(count)]

    assert shared.funding(rows(480))[1] == 8 and shared.funding(rows(240))[1] == 4 and shared.funding(rows(60))[1] == 1
    assert shared.funding(rows(45))[1] is None and shared.funding(rows(15))[1] is None  # bouge sans cesse : pas un taux réglé
    late = lambda hours, by: [{"t": n * 900, "c": D((n - by[n // (hours * 4) % len(by)]) // (hours * 4)) / 1000} for n in range(480)]  # noqa: E731
    assert [shared.funding(late(h, (0, 1, 2, 0)))[1] for h in (8, 4, 2)] == [8, 4, 2]  # Binance arrive en retard, inégalement
    assert shared.funding(late(1, (0, 1)))[1] == 1 and shared.funding(late(1, (0, 2)))[1] is None
    assert shared.funding(late(8, (0, 5)))[1] is None  # plus d'une heure après : rien n'est supposé
    assert shared.funding(rows(480, 100)) == (pytest.approx(0.003), None)  # trop peu de changements
    assert shared.funding([]) == (None, None)


def answers(calls, missing=()):
    """Coinalyze simulé : 1 000 BTC sur Binance, 500 sur Bybit, taux réglé toutes les huit heures."""
    held = {"BTCUSDT_PERP.A": 1_000, "BTCUSDT.6": 500}

    def get(url, body=None):
        calls.append(url)
        parts = urllib.parse.urlsplit(url)
        path, asked = parts.path.rsplit("/", 1)[1], dict(urllib.parse.parse_qsl(parts.query))
        if path in ("exchanges", "future-markets"):
            return EXCHANGES if path == "exchanges" else MARKETS
        names = [name for name in asked["symbols"].split(",") if name not in missing]
        if path == "open-interest":
            return [{"symbol": n, "value": held[n] * (5_000 if "convert_to_usd" in asked else 1), "update": 0} for n in names]
        first, last = int(asked["from"]), int(asked["to"])
        if path == "open-interest-history":
            times = range(-(-first // 300) * 300, last + 1, 300)
            return [{"symbol": n, "history": [{"t": t, "o": held[n], "h": 1, "l": 1, "c": held[n]} for t in times]} for n in names]
        if path == "funding-rate-history":
            times = range(-(-first // 900) * 900, last + 1, 900)
            return [{"symbol": n, "history": [{"t": t, "c": D(1 + t // 28_800 % 2) / 100} for t in times]} for n in names]
        times = [t for t in range(CLOCK // 1000 - 3_000, last + 1, 600) if t >= first]
        return [{"symbol": n, "history": [{"t": t, "l": 1_000, "s": 0} for t in times]} for n in names]

    return get


def read_once(served, calls, missing=()):
    tape = collect.Tape(served.state, served.live, assets=("BTC",), get=answers(calls, missing))
    tape.latest["BTC"] = {"OKX": [CLOCK - 9_000, 5000.0, 5e6, 0.01, 8, None], "HTX": [CLOCK - 9_000, 5000.0, 1e6, -0.02, None, None]}
    waits = []
    # Un tour, puis l'arrêt : chaque attente est notée sans être faite.
    tape.stop.wait = lambda seconds: waits.append(seconds) or waits.count(1.0) > 1
    tape.follow_shared()
    del tape.stop.wait
    for name in ("OKX", "HTX"):
        tape.status[name].update(contracts={"BTC_USDT": f"BTC-{name}"}, trades_ms=CLOCK - 2_000, derivatives_ms=CLOCK - 9_000)
    tape.flush(everything=True)
    return tape, waits


def test_binance_and_bybit_enter_positions_cost_and_liquidations(served, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    calls = []
    tape, waits = read_once(served, calls)
    assert all(row["error"] is None and row["read_ms"] == CLOCK for row in tape.shared.values())
    assert sum(waits) >= shared.CALL_S * 11  # chaque contrat d'une demande compte pour un appel
    assert not any(KEY in url for url in calls)
    for path in [*served.live.glob("*"), *served.state.glob("derives/*")]:
        assert KEY not in path.read_text()

    doc = reader.derivatives(reader.Request({"symbol": "BTC_USDT"}, CLOCK))
    rows = {row["venue"]: row for row in doc["venues"]}
    assert set(rows) == {"OKX", "HTX", "BINANCE", "BYBIT"} and doc["sources"] == ["OKX", "HTX"]
    assert rows["BINANCE"]["oi_usdt"] == 5e6 and rows["BYBIT"]["oi_usdt"] == 2.5e6 and rows["BINANCE"]["hours"] == 8
    assert rows["BINANCE"]["per_day_pct"] == pytest.approx(rows["BINANCE"]["rate_pct"] * 3) and rows["BINANCE"]["liquidations"]
    assert set(doc["oi"]["sources"]) == {"OKX", "HTX", "BINANCE", "BYBIT"} and doc["oi"]["usdt"] == 5e6 + 1e6 + 7.5e6
    assert {row[1] for row in doc["liquidations"]["largest"]} <= {"OKX", "HTX"}  # un total par minute n'a pas de prix
    assert doc["liquidations"]["long"] > 1_234
    assert not doc["bars"][-1]["liq_known"]  # les deux dernières minutes de Coinalyze ne sont pas encore tenues pour complètes

    alone = reader.derivatives(reader.Request({"symbol": "BTC_USDT", "source": "OKX"}, CLOCK))
    assert [row["venue"] for row in alone["venues"]] == ["OKX"] and alone["liquidations"]["long"] == 1_234


def test_reading_again_never_counts_a_minute_twice(served, keyed, monkeypatch):
    clock = [CLOCK]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    tape, _ = read_once(served, [])
    first = [row for row in tape.books["BTC"].derivatives["liquidations"] if row[1] == "BINANCE"]
    items = [shared.Contract("BINANCE", "BTC", "BTCUSDT_PERP.A", 1)]
    ask = answers([])
    for _ in range(2):
        tape.take_shared(lambda path, cost=1, **params: ask(shared.address(path, **params)), items)
    assert [row for row in tape.books["BTC"].derivatives["liquidations"] if row[1] == "BINANCE"] == first
    clock[0] = CLOCK + 3 * cells.HOUR_MS  # lecteur muet trois heures, puis reprise courte : le vide est dit
    tape.take_shared(lambda path, cost=1, **params: ask(shared.address(path, **params)), items)
    assert ["BINANCE", CLOCK // MIN * MIN - 2 * MIN, clock[0] // MIN * MIN - 32 * MIN] in tape.books["BTC"].derivatives["liquidations_holes"]


def test_a_contract_that_is_not_published_stays_absent(served, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    read_once(served, [], missing=("BTCUSDT.6",))
    doc = reader.derivatives(reader.Request({"symbol": "BTC_USDT"}, CLOCK))
    assert "BYBIT" not in {row["venue"] for row in doc["venues"]} and "BYBIT" not in doc["liquidations"]["venues"]


def test_a_refused_key_is_told_without_being_shown(served, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)

    def refused(url, body=None):
        raise collect.Refused(401)

    tape = collect.Tape(served.state, served.live, assets=("BTC",), get=refused)
    waits = []
    tape.stop.wait = lambda seconds: waits.append(seconds) or waits.count(1.0) > 1
    tape.follow_shared()
    assert "401" in tape.shared["BINANCE"]["error"][1] and KEY not in json.dumps(tape.shared) and 60.0 in waits


def test_the_limit_holds_over_any_minute():
    assert 60 / shared.CALL_S + shared.BATCH <= 40


def test_a_reached_limit_repeats_the_same_request(served, keyed, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    calls, ask, refused = [], answers([]), []

    def get(url, body=None):
        calls.append(url)
        if "liquidation-history" in url and len(refused) < 2:
            refused.append(url)
            raise collect.Refused(429, "7")
        return ask(url)

    monkeypatch.setitem(globals(), "answers", lambda *_: get)
    tape, waits = read_once(served, [])
    assert calls.count(refused[0]) == 3 and 7 + shared.CALL_S * 2 in waits and 60.0 not in waits
    assert all(row["error"] is None and row["read_ms"] == CLOCK for row in tape.shared.values())
    assert collect.Refused(429, None).retry_s == collect.Refused(429, "x").retry_s == 60 and collect.Refused(429, "9999").retry_s == 120


def test_a_failed_batch_does_not_stop_the_next_ones(served, keyed, monkeypatch):
    monkeypatch.setattr(shared, "BATCH", 1)
    monkeypatch.setattr(collect, "now_ms", lambda: CLOCK)
    ask = answers([])

    def get(url, body=None):
        if "open-interest-history" in url and "BTCUSDT_PERP.A" in url:
            raise collect.Refused(500)
        return ask(url)

    monkeypatch.setitem(globals(), "answers", lambda *_: get)
    tape, waits = read_once(served, [])
    assert tape.shared["BINANCE"]["read_ms"] is None and tape.shared["BYBIT"]["read_ms"] == CLOCK
    assert "500" in tape.shared["BYBIT"]["error"][1] and waits.count(60.0) == 1


def test_recent_samples_keep_the_last_quantity_for_ten_minutes():
    def row(k, **more):
        return [SLOT + k * shared.SLOT_MS, {"OKX": [100.0 + k, 1e6, 0.01], **more}]

    rows = reader._carried([row(0, BINANCE=[100.0, 1_000.0, 0.02]), row(1), row(2)])
    assert [r[1]["BINANCE"] for r in rows] == [[100.0, 1_000.0, 0.02], [101.0, 1_010.0, 0.02], [102.0, 1_020.0, 0.02]]
    late = reader._carried([row(0, BINANCE=[100.0, 1_000.0, 0.02]), row(1), row(2), row(3)])
    assert "BINANCE" not in late[-1][1]
