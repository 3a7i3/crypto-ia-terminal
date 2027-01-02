"""EX-MKT-04 : bougies réelles de Microstructure, sans réseau."""

import copy
import json
import os
from decimal import Decimal as D
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient

from observability.operator_api import app as api_app
from observability.operator_api import market_candles_reader as reader
from observability.scanner_radar import bars, bars_collect, collect, compute, contract, venues

HOUR = 1_798_102_800  # une heure ronde
NOW = (HOUR + 40 * 60 + 30) * 1000  # 40 min 30 s plus tard : une minute et un quart d'heure en cours
SYMBOL = "BTC_USDT"
MARKET = bars_collect.Market(SYMBOL, "MEXC", SYMBOL, 1)


def minute(at):
    """Minute reproductible, dont toutes les valeurs dépendent de l'heure."""
    n = at // 60
    o, c = D(100 + n % 7), D(100 + (n + 1) % 7)
    return (o, max(o, c) + D("0.5"), min(o, c) - D("0.25"), c, D(n % 11) + D("0.1"))


def merged(start, step):
    rows = [minute(at) for at in range(start, start + step, 60)]
    return (rows[0][0], max(r[1] for r in rows), min(r[2] for r in rows), rows[-1][3], sum(r[4] for r in rows))


class Mexc:
    """MEXC simulé : ``http_get`` du client. ``lost`` : minutes que la source ne donne pas."""

    def __init__(self, now=NOW):
        self.now, self.paths, self.lost, self.changed, self.broken, self.drift = now, [], set(), {}, set(), 0

    def __call__(self, url):
        path = url.removeprefix(venues.VENUES["MEXC"].base)
        self.paths.append(path)
        if path == "ping":
            return {"success": True, "data": self.now + self.drift}
        symbol, query = path.removeprefix("kline/").split("?")
        if symbol in self.broken:
            raise OSError("panne")
        args = dict(part.split("=") for part in query.split("&"))
        step = {"Min1": 60, "Min15": 900}[args["interval"]]
        first = -(-int(args["start"]) // step) * step
        times = [t for t in range(first, int(args["end"]) + 1, step) if step != 60 or t not in self.lost]
        found = [self.changed.get(t) or minute(t) if step == 60 else merged(t, step) for t in times]
        names = ("open", "high", "low", "close", "amount")
        return {"success": True, "data": {"time": times, "vol": [D(1)] * len(times),
                                          **{n: [r[i] for r in found] for i, n in enumerate(names)}}}  # fmt: skip


def client(mexc):
    return collect.Client(get=mexc, clock=lambda: 0.0, sleep=lambda s: None)


def read(mexc, previous=None):
    return bars_collect.read_market(client(mexc), MARKET, previous, lambda: mexc.now)


def opens(doc, name):
    return [row[0] // 1000 for row in doc["series"][name]]


# ── Calcul ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name, step", [("1m", 60), ("5m", 300), ("15m", 900), ("1h", 3600)])
def test_every_closed_bar_is_the_exact_sum_of_its_minutes(name, step):
    rows = read(Mexc())["series"][name]
    assert len(rows) in (bars.KEEP[name], bars.KEEP[name] - 1)
    assert [b[0] - a[0] for a, b in pairwise(rows)] == [step * 1000] * (len(rows) - 1)
    for row in rows:
        if row[6]:
            assert tuple(map(D, row[1:6])) == merged(row[0] // 1000, step)


def test_running_bars_use_only_what_is_known_and_stay_open():
    series = read(Mexc())["series"]
    last = {name: series[name][-1] for name in series}
    assert {name: (row[0] // 1000 - HOUR) // 60 for name, row in last.items()} == {
        "1m": 40,
        "5m": 40,
        "15m": 30,
        "1h": 0,
    }
    assert not any(row[6] for row in last.values())
    assert D(last["15m"][5]) == sum(minute(HOUR + 60 * m)[4] for m in range(30, 41))
    assert D(last["1h"][5]) == sum(minute(HOUR + 60 * m)[4] for m in range(41))


@pytest.mark.parametrize("late_ms, done", [(-1, False), (0, True)])
def test_a_bar_closes_after_its_end_and_the_settling_delay(late_ms, done):
    assert bars.closed(HOUR, 60, (HOUR + 60) * 1000 + compute.SETTLE_MS + late_ms) is done


def test_a_missing_minute_leaves_a_hole_and_never_a_partial_bar():
    mexc = Mexc()
    mexc.lost = {HOUR + 60 * 33}
    doc = read(mexc)
    assert HOUR + 60 * 33 not in opens(doc, "1m")
    assert HOUR + 60 * 30 not in opens(doc, "5m") and HOUR + 60 * 25 in opens(doc, "5m")
    assert HOUR + 60 * 30 not in opens(doc, "15m") and HOUR not in opens(doc, "1h")


def test_the_running_minute_may_be_absent():
    mexc = Mexc()
    mexc.lost = {HOUR + 60 * 40}
    doc = read(mexc)
    assert opens(doc, "1m")[-1] == HOUR + 60 * 39
    assert D(doc["series"]["15m"][-1][5]) == sum(minute(HOUR + 60 * m)[4] for m in range(30, 40))


def test_24h_change_starts_at_the_same_minute_the_day_before():
    mexc = Mexc()
    now, before = minute(HOUR + 2400), minute(HOUR + 2400 - 86_400)
    assert read(mexc)["change_24h_pct"] == float((now[3] / before[0] - 1) * 100)
    mexc.lost = {HOUR + 2400 - 86_400}
    assert read(mexc)["change_24h_pct"] is None


def test_minutes_that_contradict_a_quarter_are_refused():
    mexc = Mexc()
    mexc.changed = {HOUR - 60: (D(1), D(200), D(1), D(2), D(3))}
    with pytest.raises(compute.SourceInvalid):
        read(mexc)


def test_a_late_source_is_refused():
    mexc = Mexc()
    mexc.lost = set(range(HOUR + 60 * 37, HOUR + 60 * 41, 60))
    with pytest.raises(compute.SourceInvalid):
        read(mexc)


# ── Lecture suivante ────────────────────────────────────────────────────────


@pytest.mark.parametrize("minutes", [1, 6, 21, 300, 1400])
def test_incremental_reading_gives_the_same_file_as_a_full_one(minutes):
    first = read(Mexc())
    mexc = Mexc(NOW + minutes * 60_000)
    after = read(mexc, first)
    assert len(mexc.paths) == 1 and "Min1" in mexc.paths[0]
    assert after == read(Mexc(mexc.now))


def test_running_bar_is_replaced_by_its_final_value():
    mexc = Mexc()
    mexc.changed = {HOUR + 2400: (D(100), D(101), D(99), D(100), D("0.1"))}
    first = read(mexc)
    after = read(Mexc(NOW + 60_000), first)
    assert tuple(map(D, after["series"]["1m"][-2][1:6])) == minute(HOUR + 2400)


def test_a_corrected_history_or_a_long_stop_is_fully_read_again():
    first = read(Mexc())
    mexc = Mexc(NOW + 60_000)
    tampered = copy.deepcopy(first)
    tampered["series"]["1m"][-3][5] = "999"
    assert read(mexc, tampered) == read(Mexc(NOW + 60_000))
    assert len(mexc.paths) == 3
    later = Mexc(NOW + 1600 * 60_000)
    read(later, first)
    assert len(later.paths) == 2


# ── Minute passée absente : même fichier à froid et en continu (MICRO-01) ───


def after(steps, lost, found_at=None):
    """Lectures successives aux minutes ``steps`` ; la minute perdue revient à partir de ``found_at``."""
    doc = None
    for step in steps:
        mexc = Mexc(NOW + step * 60_000)
        mexc.lost = set() if found_at is not None and step >= found_at else lost
        doc = read(mexc, doc)
    return doc, mexc


@pytest.mark.parametrize(
    "gap",
    [HOUR + 60, HOUR - 60, HOUR - 86_400, HOUR + 60 * 33, HOUR + 60 * 40 - 1499 * 60],
    ids=["heure en cours", "heure close", "veille", "quart en cours", "première minute gardée"],
)
def test_a_lost_minute_gives_the_same_file_cold_and_incremental(gap):
    for steps in ([0, 1], [0, 1, 2], [-30, 0, 1, 7], [-120, 0, 65]):
        doc, mexc = after(steps, {gap})
        cold = Mexc(mexc.now)
        cold.lost = {gap}
        assert doc == read(cold)
        kept = gap < bars.covered_from(mexc.now)
        for name, step in bars.STEP_S.items():
            start = gap // step * step
            if name in ("5m", "15m", "1h") and not kept:
                assert start not in opens(doc, name)
                assert start - step in opens(doc, name) or start - step < opens(doc, name)[0]


def test_a_native_quarter_older_than_the_minutes_is_kept_and_comes_back():
    first = bars.covered_from(NOW)
    gap = -(-first // 900) * 900 + 60  # premier quart d'heure entièrement couvert par les minutes
    quarter = gap // 900 * 900
    doc, _ = after([0], {gap})
    assert quarter not in opens(doc, "15m") and quarter - 900 in opens(doc, "15m")
    seen = [False]
    for step in range(1, (quarter - first) // 60 + 3):
        mexc, cold = Mexc(NOW + step * 60_000), Mexc(NOW + step * 60_000)
        mexc.lost = cold.lost = {gap}
        doc = read(mexc, doc)
        seen.append(quarter in opens(doc, "15m"))
        assert doc == read(cold)
    assert seen[0] is False and seen[-1] is True and seen == sorted(seen)
    row = next(r for r in doc["series"]["15m"] if r[0] == quarter * 1000)
    assert tuple(map(D, row[1:6])) == merged(quarter, 900)


@pytest.mark.parametrize("gap", [HOUR + 60, HOUR - 7200])
def test_a_minute_given_back_by_the_source_restores_every_bar(gap):
    doc, mexc = after([0, 1, 20], {gap}, found_at=20)
    assert len(mexc.paths) == 1
    assert doc == read(Mexc(mexc.now))
    assert all(gap // step * step in opens(doc, name) for name, step in bars.STEP_S.items())


# ── Contrat ─────────────────────────────────────────────────────────────────


def _set(path, value):
    def change(doc):
        *parents, leaf = path
        for key in parents:
            doc = doc[key]
        doc[leaf] = value

    return change


@pytest.mark.parametrize(
    "change",
    [
        _set(["schema"], "market-candles/1"),
        _set(["venue"], "BINANCE"),
        _set(["contract"], "a b"),
        _set(["symbol"], "../etc"),
        _set(["read_ms"], NOW + 200_000),
        _set(["change_24h_pct"], float("nan")),
        _set(["series", "1m"], []),
        _set(["series", "5m", 3, 0], 7),
        _set(["series", "5m", 3, 1], 100.0),
        _set(["series", "5m", 3, 2], "1"),
        _set(["series", "5m", -1, 6], True),
        lambda d: d["series"]["1h"].reverse(),
        lambda d: d["series"]["1h"].append(d["series"]["1h"][-1]),
        lambda d: d["series"]["1h"].__setitem__(5, d["series"]["1h"][4]),
        lambda d: d.update(note="x"),
    ],
)
def test_contract_refuses(change):
    doc = read(Mexc())
    bars.validate(doc)
    change(doc)
    with pytest.raises(contract.ContractError):
        bars.validate(doc)


# ── Dossier ─────────────────────────────────────────────────────────────────


def publish(mexc, folder, symbols):
    markets = {bars_collect.Market(s, "MEXC", s, 1) for s in symbols}
    return bars_collect.publish({"MEXC": client(mexc)}, folder, markets, collect.write, 2, 60_000, lambda: mexc.now)


def test_one_broken_contract_keeps_its_old_file_and_does_not_stop_the_others(tmp_path):
    assert publish(Mexc(), tmp_path, {SYMBOL, "ETH_USDT"}) == {"written": 2, "failed": []}
    before = (tmp_path / "ETH_USDT.json").read_bytes()
    mexc = Mexc(NOW + 60_000)
    mexc.broken = {"ETH_USDT"}
    assert publish(mexc, tmp_path, {SYMBOL, "ETH_USDT"}) == {"written": 1, "failed": ["ETH_USDT"]}
    assert (tmp_path / "ETH_USDT.json").read_bytes() == before
    assert json.loads((tmp_path / f"{SYMBOL}.json").read_text())["read_ms"] == mexc.now
    assert sorted(p.name for p in tmp_path.iterdir()) == ["BTC_USDT.json", "ETH_USDT.json"]


def test_any_exchange_time_is_enough_and_without_one_nothing_is_written(tmp_path):
    mexc, okx = Mexc(), collect.Client(venues.VENUES["OKX"], sleep=lambda _: None)
    okx._get = lambda url: {"code": "0", "data": [{"ts": str(NOW)}]}
    broken = client(lambda url: (_ for _ in ()).throw(OSError("panne")))
    assert bars_collect._on_time({"MEXC": broken, "OKX": okx}, lambda: NOW, 60_000)
    assert not bars_collect._on_time({"MEXC": broken, "OKX": broken}, lambda: NOW, 60_000)
    assert bars_collect._on_time({"MEXC": client(mexc)}, lambda: NOW, 60_000)


def test_another_reference_exchange_never_mixes_two_histories():
    first = read(Mexc())
    mexc = Mexc(NOW + 60_000)
    assert read(mexc, {**first, "venue": "OKX"}) == read(Mexc(NOW + 60_000))
    assert len(mexc.paths) == 2


def test_prices_are_given_for_one_coin_of_a_contract_quoted_by_the_thousand():
    whole = read(Mexc())
    market = MARKET._replace(per=1000)
    small = bars_collect.read_market(client(Mexc()), market, None, lambda: NOW)
    big, one = whole["series"]["1m"][-1], small["series"]["1m"][-1]
    assert [D(v) / 1000 for v in big[1:5]] == [D(v) for v in one[1:5]] and big[5] == one[5]


class Silent(venues.Venue):
    """Exchange qui ne publie rien quand rien ne s'échange."""

    silent_gaps, settle_ms = True, 60_000

    def __init__(self, found):
        self.found = found

    def bars(self, client, contract, step, start, end):
        return {at: bar for at, bar in self.found.items() if start <= at <= end}


def test_a_minute_without_trades_keeps_the_price_with_a_null_volume():
    bar = (D(1), D(3), D(1), D(2), D(1), D(50))
    found = Silent({HOUR: bar, HOUR + 180: bar}).minutes(None, "A", 1, 60, HOUR, HOUR + 60 * 7 + 5)
    flat = (D(2), D(2), D(2), D(2), D(0))
    assert found[HOUR + 60] == found[HOUR + 120] == flat
    assert max(found) == HOUR + 60 * 5  # la dernière minute close peut encore être publiée


def test_a_wrong_clock_writes_nothing(tmp_path):
    mexc = Mexc()
    mexc.drift = 60_001
    assert publish(mexc, tmp_path, {SYMBOL}) == {"written": 0, "failed": [SYMBOL]}
    assert not list(tmp_path.iterdir()) and mexc.paths == ["ping"] * len(mexc.paths)


def test_prune_removes_only_old_candles_of_unranked_contracts(tmp_path):
    names = ["BTC_USDT.json", "OLD_USDT.json", "NEW_USDT.json", "note.txt"]
    for name in names:
        (tmp_path / name).write_text("{}")
        old = NOW / 1000 - (7_201 if name != "NEW_USDT.json" else 7_199)
        os.utime(tmp_path / name, (old, old))
    bars_collect.prune(tmp_path, {SYMBOL}, NOW)
    assert {p.name for p in tmp_path.iterdir()} == set(names) - {"OLD_USDT.json"}


def test_known_contracts_are_read_before_the_ranking_and_new_ones_after(tmp_path, monkeypatch):
    calls = []
    lead = {"venue": "OKX", "contract": "A-USDT-SWAP", "per": 1}
    row = {"symbol": "A_USDT", "status": "RANKED", "lead": lead}
    out = {"symbol": "C_USDT", "status": "EXCLUDED"}
    monkeypatch.setattr(collect, "load", lambda path: {"rows": [row, out]})
    doc = {"rows": [row, {**row, "symbol": "B_USDT"}, out], "window": {"end_ms": 1}, "coverage": {}, "venues": []}
    monkeypatch.setattr(collect, "run_pass", lambda c, p, s: calls.append("classement") or (doc, {}))
    monkeypatch.setattr(
        bars_collect, "publish", lambda c, f, s, *a: calls.append(sorted(m.symbol for m in s)) or {"written": len(s), "failed": []}
    )
    args = ["--output", str(tmp_path / "radar.json")]
    assert collect.main([*args, "--candles", str(tmp_path)], clients={}) == 0
    assert calls == [["A_USDT"], "classement", ["B_USDT"]]
    calls.clear()
    assert collect.main(args, clients={}) == 0  # sans dossier : comportement inchangé
    assert calls == ["classement"]


# ── Route ───────────────────────────────────────────────────────────────────

URL = "/api/operator/v1/market/candles"


@pytest.fixture
def served(tmp_path, monkeypatch):
    collect.write(tmp_path / f"{SYMBOL}.json", read(Mexc()), bars.MAX_BYTES)
    monkeypatch.setenv(reader.PATH_ENV, str(tmp_path))
    monkeypatch.setattr(reader.time, "time_ns", lambda: (NOW + 1000) * 1_000_000)
    return TestClient(api_app.app), tmp_path


def test_route_copies_one_series(served):
    http, folder = served
    doc = json.loads((folder / f"{SYMBOL}.json").read_text())
    for name in bars.STEP_S:
        answer = http.get(URL, params={"symbol": SYMBOL, "interval": name})
        body = answer.json()
        assert (answer.status_code, answer.headers["cache-control"]) == (200, "no-store")
        assert body["rows"] == doc["series"][name][-500:] and body["step_ms"] == bars.STEP_S[name] * 1000
        assert (body["price"], body["late"], body["served_ms"]) == (doc["series"]["1m"][-1][4], False, NOW + 1000)
    assert http.post(URL).status_code == 405


@pytest.mark.parametrize("age, late", [(180_000, False), (180_001, True)])
def test_route_says_when_candles_are_late(served, age, late):
    assert reader.read(SYMBOL, "5m", NOW + age)["late"] is late


@pytest.mark.parametrize(
    "symbol, interval, age, code, status",
    [
        ("../BTC_USDT", "5m", 0, "CANDLES_BAD_REQUEST", 400),
        (SYMBOL, "2m", 0, "CANDLES_BAD_REQUEST", 400),
        ("ETH_USDT", "5m", 0, "CANDLES_MISSING", 503),
        (SYMBOL, "5m", 7_200_001, "CANDLES_TOO_OLD", 503),
        (SYMBOL, "5m", -60_001, "CANDLES_FUTURE", 503),
    ],
)
def test_route_failures_are_explicit(served, monkeypatch, symbol, interval, age, code, status):
    http, _ = served
    monkeypatch.setattr(reader.time, "time_ns", lambda: (NOW + age) * 1_000_000)
    answer = http.get(URL, params={"symbol": symbol, "interval": interval})
    assert (answer.status_code, answer.json()["error_code"]) == (status, code)


def test_route_refuses_a_broken_or_misnamed_file_and_a_missing_setting(served, monkeypatch):
    http, folder = served
    params = {"symbol": "ETH_USDT", "interval": "5m"}
    (folder / "ETH_USDT.json").write_bytes((folder / f"{SYMBOL}.json").read_bytes())
    assert http.get(URL, params=params).json()["error_code"] == "CANDLES_INVALID"
    (folder / "ETH_USDT.json").write_text("{")
    assert http.get(URL, params=params).json()["error_code"] == "CANDLES_INVALID"
    monkeypatch.delenv(reader.PATH_ENV)
    assert http.get(URL, params=params).json()["error_code"] == "CANDLES_NOT_CONFIGURED"


# ── Heure de lecture et heure du prix (MICRO-02) ────────────────────────────


def serve(tmp_path, monkeypatch, lost=()):
    mexc = Mexc()
    mexc.lost = set(lost)
    doc = read(mexc)
    collect.write(tmp_path / f"{SYMBOL}.json", doc, bars.MAX_BYTES)
    monkeypatch.setenv(reader.PATH_ENV, str(tmp_path))
    return doc


def test_the_price_never_borrows_the_reading_time(tmp_path, monkeypatch):
    serve(tmp_path, monkeypatch, [HOUR + 60 * 39, HOUR + 60 * 40])
    body = reader.read(SYMBOL, "5m", NOW + 120_000)
    assert (body["read_ms"], body["late"]) == (NOW, False)
    assert (body["price_minute_ms"], body["price_until_ms"]) == ((HOUR + 60 * 38) * 1000, NOW - 90_000)
    assert body["price"] == format(minute(HOUR + 60 * 38)[3], "f") and body["price_late"] is True


@pytest.mark.parametrize("lost, behind", [((), 0), ((40,), 30_000), ((39, 40), 90_000)])
@pytest.mark.parametrize("age, late", [(180_000, False), (180_001, True)])
def test_price_and_reading_each_have_their_own_limit(tmp_path, monkeypatch, lost, behind, age, late):
    serve(tmp_path, monkeypatch, [HOUR + 60 * m for m in lost])
    assert reader.read(SYMBOL, "1h", NOW - behind + age)["price_late"] is late
    assert reader.read(SYMBOL, "1h", NOW + age)["late"] is late
    if behind:
        early = reader.read(SYMBOL, "1h", NOW - behind + 180_001)
        assert (early["late"], early["price_late"]) == (False, True) and early["rows"]


def test_the_price_recovers_with_the_next_minute(tmp_path, monkeypatch):
    doc = serve(tmp_path, monkeypatch, [HOUR + 60 * 39, HOUR + 60 * 40])
    assert reader.read(SYMBOL, "1m", NOW + 91_000)["price_late"] is True
    mexc = Mexc(NOW + 60_000)
    collect.write(tmp_path / f"{SYMBOL}.json", read(mexc, doc), bars.MAX_BYTES)
    body = reader.read(SYMBOL, "1m", NOW + 91_000)
    assert (body["price_late"], body["price_until_ms"]) == (False, mexc.now)


@pytest.mark.parametrize("damage", ["{", '{"schema": "market-candles/2"}', "series", "value"])
def test_a_damaged_file_is_only_a_full_reading(tmp_path, damage):
    path = tmp_path / f"{SYMBOL}.json"
    doc = read(Mexc())
    if damage == "series":
        doc["series"] = {"1m": [[1]], "15m": []}
    elif damage == "value":
        doc["series"]["1m"][9][1] = "x"
    path.write_text(json.dumps(doc) if damage in ("series", "value") else damage)
    mexc = Mexc(NOW + 60_000)
    assert publish(mexc, tmp_path, {SYMBOL})["written"] == 1 and len(mexc.paths) == 3
    assert json.loads(path.read_text()) == read(Mexc(mexc.now))


def test_thirty_minutes_join_two_published_quarters():
    from observability.operator_api.market_candles_reader import half_hours

    half = 1_800_000
    quarters = [
        [0, "10", "12", "9", "11", "1.10", True],
        [900_000, "11", "15", "10.5", "14", "2.25", True],
        [half, "14", "14", "13", "13", "3", True],  # le second quart manque : un trou, pas une demi-bougie
        [2 * half + 900_000, "13", "13", "12", "12", "1", True],  # le premier manque
        [3 * half, "12", "12.5", "9.5", "10", "4", False],  # en cours
    ]
    assert half_hours(quarters) == [
        [0, "10", "15", "9", "14", "3.35", True],
        [3 * half, "12", "12.5", "9.5", "10", "4", False],
    ]
    assert half_hours([]) == []
