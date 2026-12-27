"""EX-MKT-06 : relevés, historique du classement, passe et route du contexte, sans réseau."""

import copy
import json
import os
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from observability.operator_api import app as api_app
from observability.operator_api import market_context_reader as reader
from observability.scanner_radar import collect, compute, context, context_collect
from observability.scanner_radar.contract import WINDOW_MS, ContractError

END = 1_798_092_000_000
NOW = END + 100_000


def tick(symbol="A_USDT", **over):
    base = {"symbol": symbol, "timestamp": NOW, "lastPrice": D("2"), "holdVol": 1000, "fundingRate": D("-0.000022")}
    return {**base, "indexPrice": D("2"), "fairPrice": D("1.9"), **over}


def key(symbol):
    return f"OKX:{symbol}"


def photo(end, ranks, held="1000", size="10", price="2", unread=(), facts=None):
    """Relevé dont ``ranks`` donne les actifs classés, dans l'ordre."""
    seen = facts if facts is not None else ranks
    return context.validate_quarter(
        {
            "schema": context.QUARTER_SCHEMA,
            "window_end_ms": end,
            "unread": sorted(unread),
            "ranked": {s: [i + 1, 5.0, "OKX", s, 1] for i, s in enumerate(ranks)},
            "held": {s: [held, size, end + 100_000] for s in seen},
            "prices": {key(s): [price, end + 100_000] for s in seen},
        }
    )


def publish(quarters, ticks=(), symbols=("A_USDT",), sizes=None, since=None):
    sizes = {"A_USDT": D(10)} if sizes is None else sizes
    first = min(quarters, default=None) if since is None else since
    read = context.readings(list(ticks), NOW)
    return context.validate(context.publication({s: s for s in symbols}, read, sizes, quarters, first, END, NOW))


def ago(steps):
    return END - steps * WINDOW_MS


# ── Mesures du moment ───────────────────────────────────────────────────────


def test_open_interest_is_contracts_times_size_times_fair_price():
    asset = publish({}, [tick()])["assets"]["A_USDT"]
    assert (asset["held_contracts"], asset["held_usdt"]) == ("1000", "19000.00")
    assert asset["funding_pct"] == pytest.approx(-0.0022)
    assert asset["gap_pct"] == pytest.approx(-5)
    assert asset["observed_ms"] == NOW


@pytest.mark.parametrize(
    ("change", "lost"),
    [
        ({"holdVol": None}, {"held_contracts", "held_usdt"}),
        ({"holdVol": -1}, {"held_contracts", "held_usdt"}),
        ({"fairPrice": D(0)}, {"held_usdt", "fair_price", "gap_pct"}),
        ({"indexPrice": "2"}, {"index_price", "gap_pct"}),
        ({"fundingRate": D("NaN")}, {"funding_pct"}),
    ],
)
def test_an_unreadable_value_is_missing_alone(change, lost):
    asset = publish({}, [tick(**change)])["assets"]["A_USDT"]
    assert {name for name, value in asset.items() if value is None} == lost


def test_a_true_zero_stays_a_zero():
    asset = publish({}, [tick(holdVol=0, fundingRate=0)])["assets"]["A_USDT"]
    assert (asset["held_contracts"], asset["held_usdt"], asset["funding_pct"]) == ("0", "0.00", 0.0)


@pytest.mark.parametrize("at", [None, 0, NOW + 60_000, "1"])
def test_a_reading_without_a_valid_time_is_refused(at):
    asset = publish({}, [tick(timestamp=at)])["assets"]["A_USDT"]
    assert asset["observed_ms"] is None and asset["held_usdt"] is None


def test_unknown_contract_size_gives_no_amount():
    asset = publish({}, [tick()], sizes={})["assets"]["A_USDT"]
    assert asset["held_contracts"] == "1000" and asset["held_usdt"] is None


# ── Variations des positions ────────────────────────────────────────────────


def test_changes_compare_contracts_so_a_price_move_is_not_a_position():
    quarters = {END: photo(END, ["A_USDT"], held="1100", price="9"), ago(1): photo(ago(1), ["A_USDT"], price="2")}
    changes = publish(quarters)["assets"]["A_USDT"]["held_changes"]
    assert changes["15m"]["pct"] == pytest.approx(10)
    assert (changes["15m"]["from_ms"], changes["15m"]["to_ms"]) == (ago(1) + 100_000, END + 100_000)
    assert [changes[k]["state"] for k in ("1h", "4h", "24h")] == ["PENDING"] * 3


def test_a_hole_in_the_history_is_absent_and_not_pending():
    quarters = {END: photo(END, ["A_USDT"]), ago(5): photo(ago(5), ["A_USDT"])}
    changes = publish(quarters)["assets"]["A_USDT"]["held_changes"]
    assert [changes[k]["state"] for k in context.STEPS] == ["ABSENT", "ABSENT", "PENDING", "PENDING"]
    older = publish(quarters, since=ago(500))["assets"]["A_USDT"]["held_changes"]
    assert {item["state"] for item in older.values()} == {"ABSENT"}


@pytest.mark.parametrize("old", [{"size": "1"}, {"held": "0"}])
def test_a_changed_contract_size_or_a_null_base_gives_no_change(old):
    quarters = {END: photo(END, ["A_USDT"]), ago(1): photo(ago(1), ["A_USDT"], **old)}
    assert publish(quarters)["assets"]["A_USDT"]["held_changes"]["15m"] == {"state": "ABSENT"}


# ── Entrées ─────────────────────────────────────────────────────────────────

TEN = [f"T{i}_USDT" for i in range(10)]


def test_an_entry_needs_the_previous_quarter_and_a_new_place_in_the_first_ten():
    quarters = {
        ago(2): photo(ago(2), TEN),
        ago(1): photo(ago(1), ["A_USDT", *TEN[:9], "B_USDT"], facts=["A_USDT", "B_USDT", *TEN]),
        END: photo(END, ["B_USDT", "A_USDT", *TEN[:8]]),
    }
    doc = publish(quarters)
    got = [(e["symbol"], e["window_end_ms"], e["rank"]) for e in doc["entries"]]
    assert got == [("B_USDT", END, 1), ("A_USDT", ago(1), 1)]  # B était 11e : son entrée est la suivante
    assert doc["history"]["unverified"] == 10  # premier relevé : rien avant lui
    assert doc["history"]["day_read"] == 3


def test_an_asset_unread_before_is_counted_and_never_called_an_entry():
    quarters = {ago(1): photo(ago(1), TEN[:9], unread=["A_USDT"]), END: photo(END, ["A_USDT", *TEN[:9]])}
    doc = publish(quarters)
    assert doc["entries"] == [] and doc["history"]["unverified"] == 9 + 1


def test_a_missing_quarter_creates_no_entry():
    doc = publish({ago(2): photo(ago(2), TEN), END: photo(END, ["A_USDT"])})
    assert doc["entries"] == [] and doc["history"]["unverified"] == 11


def test_later_prices_come_from_later_readings_even_out_of_the_ranking():
    quarters = {ago(6): photo(ago(6), TEN), ago(5): photo(ago(5), ["A_USDT"], price="2")}
    quarters[ago(4)] = photo(ago(4), TEN, price="2.1", facts=["A_USDT", *TEN])
    quarters[ago(1)] = photo(ago(1), TEN, facts=TEN)
    after = publish(quarters)["entries"][-1]["after"]
    assert after["15m"]["pct"] == pytest.approx(5) and after["15m"]["price"] == "2.1"
    assert after["1h"] == {"state": "ABSENT"}  # l'heure est passée, le relevé n'a pas cet actif
    assert after["4h"] == after["24h"] == {"state": "PENDING"}


def test_entries_older_than_a_day_leave_the_publication():
    quarters = {ago(97): photo(ago(97), TEN), ago(96): photo(ago(96), ["A_USDT"]), ago(95): photo(ago(95), ["B_USDT"])}
    assert [e["symbol"] for e in publish(quarters)["entries"]] == ["B_USDT"]


def test_a_price_older_than_the_ranking_is_not_kept():
    read = context.readings([tick(timestamp=END - 1)], NOW)
    kept = context.quarter(radar()["rows"], (), read, {"A_USDT": D(10)}, {("OKX", "A"): (D(2), END - 1)}, set(), END)
    assert (kept["held"], kept["prices"]) == ({}, {}) and kept["ranked"]


def test_the_later_price_stays_on_the_exchange_of_the_entry():
    quarters = {ago(2): photo(ago(2), TEN), ago(1): photo(ago(1), ["A_USDT"]), END: photo(END, ["A_USDT"], price="9")}
    quarters[END]["ranked"]["A_USDT"][2] = "GATE"  # l'exchange de référence change ensuite
    quarters[END]["prices"] = {"GATE:A_USDT": ["9", NOW], "OKX:A_USDT": ["3", NOW]}
    entry = publish(quarters)["entries"][0]
    assert (entry["venue"], entry["after"]["15m"]["price"], entry["after"]["15m"]["pct"]) == ("OKX", "3", 50.0)


def test_followed_prices_are_kept_after_the_asset_leaves_the_ranking():
    latest = {("OKX", "A"): (D(3), NOW), ("GATE", "B"): (D(1), NOW)}
    kept = context.quarter([], (), {}, {}, latest, {("OKX", "A")}, END)
    assert kept["prices"] == {"OKX:A": ["3", NOW]}


def test_an_entry_price_is_for_one_coin():
    quarters = {ago(1): photo(ago(1), TEN), END: photo(END, ["A_USDT"])}
    quarters[END]["ranked"]["A_USDT"][4] = 1000
    assert publish(quarters)["entries"][0]["price"] == "0.002"


def test_readings_from_before_the_six_exchanges_keep_positions_and_forget_their_ranks():
    old = {"schema": "market-context-quarter/1", "window_end_ms": ago(1), "unread": [], "ranked": {"A_USDT": [1, 9.0]},
           "facts": {"A_USDT": ["500", "10", "2", ago(1) + 5]}}  # fmt: skip
    doc = publish({ago(1): context.upgraded(old), END: photo(END, ["A_USDT", *TEN[:9]])})
    assert doc["assets"]["A_USDT"]["held_changes"]["15m"]["pct"] == 100.0
    assert doc["entries"] == [] and doc["history"]["unverified"] == 10


# ── Contrat ─────────────────────────────────────────────────────────────────


def document():
    quarters = {ago(2): photo(ago(2), TEN), ago(1): photo(ago(1), ["A_USDT", "B_USDT"]), END: photo(END, ["A_USDT"])}
    return publish(quarters, [tick()])


BREAKS = {
    "champ inventé": lambda d: d.update(signal="BUY"),
    "étendue": lambda d: d.update(top=5),
    "avant la fin": lambda d: d.update(generated_ms=END - 1),
    "plus de relevés que de quarts": lambda d: d["history"].update(day_read=97),
    "début sans fin": lambda d: d["history"].update(last_ms=None),
    "état inventé": lambda d: d["assets"]["A_USDT"]["held_changes"].update({"1h": {"state": "ZERO"}}),
    "mesure sans heure": lambda d: d["assets"]["A_USDT"]["held_changes"].update({"1h": {"state": "READ", "pct": 1.0}}),
    "valeur sans heure": lambda d: d["assets"]["A_USDT"].update(observed_ms=None),
    "infini": lambda d: d["assets"]["A_USDT"].update(funding_pct=float("inf")),
    "texte": lambda d: d["assets"]["A_USDT"].update(held_usdt=19000.0),
    "exchange": lambda d: d["entries"][0].update(venue="BINANCE"),
    "rang": lambda d: d["entries"][0].update(rank=11),
    "prix antérieur": lambda d: d["entries"][0].update(observed_ms=d["entries"][0]["window_end_ms"] - 1),
    "ordre": lambda d: d["entries"].reverse(),
    "doublon": lambda d: d["entries"].insert(0, copy.deepcopy(d["entries"][0])),
}


@pytest.mark.parametrize("name", BREAKS)
def test_contract_refuses(name):
    doc = json.loads(json.dumps(document()))
    context.validate(doc)
    BREAKS[name](doc)
    with pytest.raises(ContractError):
        context.validate(doc)


# ── Passe ───────────────────────────────────────────────────────────────────


class Source(collect.Client):
    """Client MEXC dont le réseau est remplacé par deux réponses."""

    def __init__(self, ticks):
        super().__init__(get=self.answer, clock=lambda: 0.0, sleep=lambda _: None)
        self.answers = {"ticker": ticks, "detail": [self.card("A_USDT"), self.card("B_USDT")]}
        self.calls = []

    def answer(self, url):
        path = url.removeprefix(self.venue.base)
        self.calls.append(path)
        return {"success": True, "data": self.answers[path]}

    @staticmethod
    def card(symbol):
        coins = {"quoteCoin": "USDT", "settleCoin": "USDT"}
        return {"symbol": symbol, "state": 0, "conceptPlate": [], "contractSize": 10, **coins}


def radar(end=END, reasons=(None, "BELOW_FLOOR")):
    rows = []
    for symbol, reason in zip(("A_USDT", "B_USDT"), reasons):
        status = "RANKED" if reason is None else "EXCLUDED"
        rank, multiple = (1, 3.0) if reason is None else (None, None)
        lead = {"venue": "OKX", "contract": "A", "per": 1} if reason is None else None
        rows.append({"symbol": symbol, "reason": reason, "status": status, "rank": rank, "multiple": multiple,
                     "lead": lead, "left_out": [], "positions": symbol if lead else None})  # fmt: skip
    return {"window": {"end_ms": end}, "rows": rows}


def one(folder, end=END, now=NOW, heard=("ticker",), **kwargs):
    source = Source([tick(timestamp=now), tick("B_USDT", timestamp=now)])
    for path in heard:
        source.data(path)
    source.calls.clear()
    args = (source, folder, radar(end, **kwargs), {("OKX", "A"): (D(2), now)}, collect.write, now)
    return context_collect.publish(*args), source.calls


def test_first_pass_keeps_one_reading_then_reuses_its_sizes(tmp_path):
    history, calls = one(tmp_path)
    assert calls == ["detail"] and history["day_read"] == 1
    kept = json.loads((tmp_path / "quarts" / f"{END}.json").read_text())
    assert kept["held"]["B_USDT"] == ["1000", "10", NOW] and kept["prices"] == {"OKX:A": ["2", NOW]}  # un actif hors classement est relevé aussi
    before = (tmp_path / "quarts" / f"{END}.json").read_bytes()
    assert one(tmp_path, now=NOW + 60_000)[1] == []
    assert (tmp_path / "quarts" / f"{END}.json").read_bytes() == before  # un relevé ne change jamais
    doc = context.validate(json.loads((tmp_path / "contexte.json").read_text()))
    assert set(doc["assets"]) == {"A_USDT"} and doc["generated_ms"] == NOW + 60_000


def test_a_reading_waits_for_broken_contracts_then_says_which_are_missing(tmp_path):
    broken = (None, "FEED_INTERRUPTED")
    assert one(tmp_path, reasons=broken)[0]["day_read"] == 0
    one(tmp_path, now=END + context_collect.WAIT_UNREAD_MS, reasons=broken)
    assert json.loads((tmp_path / "quarts" / f"{END}.json").read_text())["unread"] == ["B_USDT"]


def test_too_late_a_reading_is_left_missing(tmp_path):
    assert one(tmp_path, now=END + context_collect.LATEST_MS + 1)[0]["day_read"] == 0


def test_a_broken_reading_is_missing_and_old_ones_are_removed(tmp_path):
    store = tmp_path / "quarts"
    store.mkdir()
    (store / f"{ago(1)}.json").write_text("{")
    (store / f"{END - context_collect.KEEP_MS - WINDOW_MS}.json").write_text("{}")
    (store / "notes.json").write_text("{}")
    history, _ = one(tmp_path)
    assert history["day_read"] == 1 and history["since_ms"] == ago(1)
    assert sorted(p.name for p in store.iterdir()) == sorted([f"{ago(1)}.json", f"{END}.json", "notes.json"])


def test_without_prices_nothing_is_published(tmp_path):
    with pytest.raises(compute.SourceInvalid):
        one(tmp_path, heard=())
    assert list(tmp_path.iterdir()) == []


def main(tmp_path, monkeypatch, *more):
    """Passe par ``main`` : le classement est simulé, le contexte est réel."""
    source = Source([tick()])
    doc = {**radar(), "coverage": {}, "venues": []}
    monkeypatch.setattr(collect, "run_pass", lambda clients, previous, store: clients["MEXC"].data("ticker") and (doc, {}))
    monkeypatch.setattr(collect.time, "time_ns", lambda: NOW * 1_000_000)
    monkeypatch.setattr(collect.signals, "publish", lambda *_: True)  # essayés dans test_radar_signals.py
    return collect.main(["--output", str(tmp_path / "radar.json"), *more], clients={"MEXC": source})


def test_the_ranking_is_published_even_when_the_context_fails(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "contexte"
    folder.mkdir()
    (folder / "quarts").write_text("pas un dossier")
    assert main(tmp_path, monkeypatch, "--context", str(folder)) == 1
    assert (tmp_path / "radar.json").exists() and "CONTEXT_PASS_FAILED" in capsys.readouterr().err
    (folder / "quarts").unlink()
    assert main(tmp_path, monkeypatch, "--context", str(folder)) == 0
    assert (folder / "contexte.json").exists()


def test_an_absent_or_busy_context_folder_stops_the_pass_before_any_call(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "contexte"
    assert main(tmp_path, monkeypatch, "--context", str(folder)) == 2
    assert "RADAR_CONFIG_INVALID dossier du contexte absent" in capsys.readouterr().err
    folder.mkdir()
    held = collect._lock(folder / ".lock")
    assert main(tmp_path, monkeypatch, "--context", str(folder)) == 0
    os.close(held)
    assert not (tmp_path / "radar.json").exists()
    assert main(tmp_path, monkeypatch) == 0  # sans l'option, rien n'est demandé


# ── Route ───────────────────────────────────────────────────────────────────

URL = "/api/operator/v1/market/context"


def test_route_copies_the_publication_and_names_each_failure(tmp_path, monkeypatch):
    client, path, clock = TestClient(api_app.app), tmp_path / "contexte.json", [NOW]
    monkeypatch.setattr(reader.time, "time_ns", lambda: clock[0] * 1_000_000)

    def code():
        answer = client.get(URL)
        assert answer.status_code == 503 and answer.headers["cache-control"] == "no-store"
        return answer.json()["error_code"]

    monkeypatch.delenv(reader.PATH_ENV, raising=False)
    assert code() == "CONTEXT_NOT_CONFIGURED"
    monkeypatch.setenv(reader.PATH_ENV, str(path))
    assert code() == "CONTEXT_MISSING"
    path.write_text("{}")
    assert code() == "CONTEXT_INVALID"
    doc = document()
    path.write_text(json.dumps(doc))
    assert client.get(URL).json() == {**doc, "served_ms": NOW, "late": False}
    clock[0] = NOW + reader.LATE_AFTER_MS + 1
    assert client.get(URL).json()["late"] is True
    clock[0] = NOW + reader.REFUSE_AFTER_MS + 1
    assert code() == "CONTEXT_TOO_OLD"
    clock[0] = NOW - reader.CLOCK_TOLERANCE_MS - 1
    assert code() == "CONTEXT_FUTURE"
    assert client.post(URL).status_code == 405
