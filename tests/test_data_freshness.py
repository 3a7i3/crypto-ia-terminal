"""SYS-TRIALS-02 L3-0 : sans preuve complète, une anomalie reste de cause inconnue."""
import json

import pytest

from observability.market_pulse.index import BASKET
from observability.operator_api import data_freshness_reader as r
from observability.operator_api.market_pulse_reader import LATE_AFTER_MS

T = 1_798_862_000_000
SEC = 1000
TAPE = ("MEXC", "OKX", "BITGET", "GATE", "KUCOIN", "HTX")


def venue(**change):
    return {"contracts": {"BTC_USDT": "x"}, "trades_ms": T - 10 * SEC, "orders_ms": T - 10 * SEC, "derivatives_ms": T - 20 * SEC, "error": None, **change}


@pytest.fixture
def world(tmp_path, monkeypatch):
    class World:
        vitals = None

        def __init__(self):
            self.tape = {"schema": "market-tape-state/1", "written_ms": T - 5 * SEC, "symbols": ["BTC_USDT"], "venues": {name: venue() for name in TAPE},
                "shared": {"BINANCE": {"contracts": {"BTC_USDT": "x"}, "read_ms": T - 60 * SEC, "error": None}},
                "traders": {"read_ms": T - 5 * SEC, "accounts": 400, "error": None}}
            self.books = {"schema": "market-books-state/1", "written_ms": T - SEC, "disk_full": False, "pack_error": None,
                 "venues": {name: {"connected": True, "error": None} for name in TAPE}}
            self.live = {"assets": {"BTC": {name: {"status": "ok"} for name in r.DEPTH_NAMES}}}

        def read(self, **keep):
            for name, env, doc in (("tape", r.TAPE_ENV, self.tape), ("books", r.BOOKS_ENV, self.books)):
                (tmp_path / name).mkdir(exist_ok=True)
                monkeypatch.setenv(env, str(tmp_path / name))
                if doc is not None:
                    (tmp_path / name / "etat.json").write_text(doc if isinstance(doc, str) else json.dumps(doc))
            doc = r.read_freshness(T, depth=lambda: self.live, vitals=self.vitals)
            self.doc = doc
            return [row for row in doc["anomalies"] if row["scope"] != "access"]
    return World()


def one(rows):
    assert len(rows) == 1, rows
    return rows[0]


def test_all_well(world):
    assert world.read() == []
    assert world.doc["tape"]["state"] == world.doc["books"]["state"] == "READ" and len(world.doc["venues"]) == 7
    access = [row for row in world.doc["anomalies"]]
    assert [(row["subject"], row["code"], row["cause"], row["checked_on"]) for row in access] == [("Binance", 451, "EXCHANGE", "2026-12-27"), ("Bybit", 403, "EXCHANGE", "2026-12-27")]


@pytest.mark.parametrize("text,fact", [("Closed: fermée par l'exchange", "CLOSED"), ("SourceInvalid: refus", "REFUSED"), ("TimeoutError: timed out", "TIMEOUT"),
                                       ("KeyError: 's'", "UNREADABLE"), ("SourceInvalid: carnet croisé", "BOOK"), ("Refused: HTTP 429", "HTTP"),
                                       ("Refused: HTTP 404", "HTTP"), ("Étrange: 503", "OTHER")])
def test_never_blames_without_proof(world, text, fact):
    world.tape["venues"]["MEXC"] = venue(error=[T - SEC, text])
    row = one(world.read())
    assert (row["cause"], row["fact"], row["active"]) == ("UNKNOWN", fact, True)
    assert text not in json.dumps(world.doc, ensure_ascii=False)  # texte brut jamais rendu


def test_explicit_answer_with_witnesses(world):
    world.tape["venues"]["OKX"] = venue(error=[T - SEC, "Refused: HTTP 503"])
    row = one(world.read())
    assert (row["subject"], row["cause"], row["code"]) == ("OKX", "EXCHANGE", 503)


def test_explicit_answer_without_witnesses_is_unknown(world):
    for name in TAPE[:4]:
        world.tape["venues"][name] = venue(error=[T - SEC, "HTTPError: HTTP Error 503: x"])
    assert {row["cause"] for row in world.read()} == {"UNKNOWN"}


def test_recovered(world):
    world.tape["venues"]["GATE"] = venue(error=[T - 3600 * SEC, "SourceInvalid: refus"])
    assert one(world.read())["active"] is False
    world.tape["venues"]["GATE"] = venue(error=[T - 3600 * SEC, "Refused: HTTP 502"])
    assert one(world.read())["cause"] == "EXCHANGE"
    world.tape["venues"]["HTX"] = venue(error=[T - 3590 * SEC, "TimeoutError"])  # un autre au même moment : doute
    assert {row["cause"] for row in world.read()} == {"UNKNOWN"}


def test_one_old_stream_keeps_it_active(world):
    world.tape["venues"]["GATE"] = venue(error=[T - 60 * SEC, "SourceInvalid: refus"], derivatives_ms=T - 90 * SEC)
    assert one(world.read())["active"] is True


def test_late_without_error(world):
    world.tape["venues"]["GATE"] = venue(trades_ms=T - 70 * SEC)
    row = one(world.read())
    assert (row["fact"], row["cause"], row["active"]) == ("SILENT", "UNKNOWN", True)


def test_stopped_collector_is_one_local_fact(world):
    world.tape["written_ms"] = T - 600 * SEC
    row = one(world.read())
    assert (row["cause"], row["fact"], row["scope"], row["subject"]) == ("LOCAL", "STOPPED", "tape", None)
    world.tape = None


def test_missing_and_unreadable(world):
    world.tape, world.books = None, "{"
    rows = {row["scope"]: (row["cause"], row["fact"]) for row in world.read()}
    assert rows == {"tape": ("LOCAL", "MISSING"), "books": ("UNKNOWN", "STATE_UNREADABLE")}
    assert world.doc["venues"] == [] and world.doc["traders"] is None


def test_books(world):
    world.books.update(disk_full=True, pack_error=[T - SEC, "OSError: x"])
    world.books["venues"]["HTX"] = {"connected": False, "error": [T - SEC, "Closed: fermée par l'exchange"]}
    assert sorted((row["cause"], row["fact"]) for row in world.read()) == [("LOCAL", "DISK_ERROR"), ("LOCAL", "DISK_FULL"), ("UNKNOWN", "CLOSED")]


def test_depth(world):
    rows = world.live["assets"]["BTC"]
    rows["mexc"] = {"status": "stale", "since_ms": T - 5 * SEC}  # revient seul
    rows["binanceusdm"] = {"status": "ExchangeNotAvailable", "since_ms": T - 999 * SEC}  # déjà dit
    assert world.read() == []
    rows["okx"] = {"status": "OnMaintenance", "since_ms": T - 90 * SEC}
    row = one(world.read())
    assert (row["cause"], row["fact"], row["assets"]) == ("EXCHANGE", "MAINTENANCE", ["BTC"])
    for name in r.DEPTH_NAMES:
        rows[name] = {"status": "OnMaintenance", "since_ms": T - 90 * SEC}
    assert {row["cause"] for row in world.read()} == {"UNKNOWN"}
    world.live = None
    assert one(world.read())["cause"] == "UNKNOWN"


def test_service_down_needs_two_passes(world):
    row = {"unit": "cat-f01", "continuous": True, "running": False, "down_since_ms": T - 60 * SEC}
    world.vitals = {"observed_ms": T - 60 * SEC, "stale": False, "services": [row]}
    assert world.read() == []
    world.vitals["observed_ms"] = T
    assert one(world.read())["fact"] == "SERVICE_DOWN"
    world.vitals["stale"] = True
    assert world.read() == []


def test_coinalyze_is_never_the_exchange(world):
    world.tape["shared"]["BINANCE"]["error"] = [T - SEC, "Refused: HTTP 503"]
    row = one(world.read())
    assert (row["cause"], row["scope"]) == ("UNKNOWN", "shared")


def candles(folder, now=T, **change):
    """Fichiers de bougies réduits à leur en-tête, écrits comme le fait le Radar."""
    folder.mkdir(exist_ok=True)
    for item in BASKET.instruments:
        doc = {"schema": "market-candles/2", "venue": item.venue, "contract": item.contract, "product": "PERP", "symbol": item.symbol,
               "read_ms": now - 60 * SEC, "change_24h_pct": None, **change.get(item.asset, {}), "series": {"1m": [[1, "1", "1", "1", "1", "1", True]] * 500}}
        (folder / f"{item.symbol}.json").write_text(json.dumps(doc, separators=(",", ":")) + "\n")


def test_pulse_reads_only_the_heads(world, tmp_path, monkeypatch):
    monkeypatch.setenv(r.PULSE_ENV, str(tmp_path / "candles"))
    candles(tmp_path / "candles")
    assert world.read() == []
    assert [row["fault"] for row in world.doc["pulse"]["sources"]] == [None] * 8
    assert r.PULSE_LATE_MS == LATE_AFTER_MS
    (tmp_path / "candles" / "BTC_USDT.json").write_bytes((tmp_path / "candles" / "BTC_USDT.json").read_bytes()[:r.HEAD_BYTES])
    assert world.read() == []  # la fin du fichier n'est jamais lue


def test_pulse_faults_accuse_nobody(world, tmp_path, monkeypatch):
    monkeypatch.setenv(r.PULSE_ENV, str(tmp_path / "candles"))
    candles(tmp_path / "candles", BTC={"read_ms": T - r.PULSE_LATE_MS - 1}, ETH={"venue": "GATE"}, SOL={"read_ms": T + 2 * r.FUTURE_MS}, ADA={"read_ms": T - r.PULSE_LATE_MS})
    (tmp_path / "candles" / "XRP_USDT.json").write_text("{")
    (tmp_path / "candles" / "AVAX_USDT.json").unlink()
    rows = world.read()
    assert {(row["fact"], tuple(row["assets"])) for row in rows} == {
        ("SILENT", ("BTC",)), ("SILENT", ("AVAX",)), ("SOURCE_CHANGED", ("ETH",)), ("UNREADABLE", ("SOL", "XRP"))}
    assert {row["cause"] for row in rows} == {"UNKNOWN"} and {row["scope"] for row in rows} == {"pulse"}


def test_pulse_not_configured_is_not_an_anomaly(world, monkeypatch):
    monkeypatch.delenv(r.PULSE_ENV, raising=False)
    assert world.read() == [] and world.doc["pulse"] is None
