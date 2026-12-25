"""EX-MKT-04 : calcul, passe et route du Scanner Radar, sans réseau."""

import copy
import errno
import json
import os
import runpy
import signal
import subprocess
import sys
import threading
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from observability.operator_api import app as api_app
from observability.operator_api import scanner_radar_reader as reader
from observability.scanner_radar import collect, compute, contract

START = 1_798_091_100_000  # quart d'heure observé
END = START + contract.WINDOW_MS
NOW = END + 30_000
S = START // 1000


def candle(amount, price=10):
    """Bougie dont ``amount`` est bien ``vol × 1 × prix``."""
    price = D(price)
    return (price, price, price, price, D(amount) / price, D(amount))


def history(now=480, usual=100, scale=1000):
    past = {S - 900 * i: candle(usual * scale) for i in range(1, 677)}
    return {**past, S: candle(now * scale)}


# ── Calcul ──────────────────────────────────────────────────────────────────


def test_mandate_example_usual_100_and_480_now():
    assert compute.assess(history(), START, 1) == ((D(100_000), D(100_000)), None)
    row = compute.row("A_USDT", usual=(D(100), D(100)), observed=candle(480), closes=[10.0] * 15)
    assert (row["volume_usdt"], row["usual_usdt"], row["multiple"]) == ("480", "100", 4.8)


def test_observed_window_is_not_in_its_own_reference():
    quarters = history(now=10**6)
    assert compute.assess(quarters, START, 1)[0] == (D(100_000), D(100_000))
    del quarters[S - 900 * 676]  # la plus ancienne compte
    quarters[S - 900 * 677] = candle(100_000)  # trop ancienne : ne la remplace pas
    assert compute.assess(quarters, START, 1) == (None, "HISTORY_SHORT")


def by_hour(quiet, busy, now):
    """Sept jours où l'actif échange ``quiet`` autour de l'heure observée (± 1 h) et ``busy`` le reste du temps."""
    near = {96 * day + k for day in range(1, 8) for k in range(-4, 5)}
    return {**{S - 900 * i: candle(quiet if i in near else busy) for i in range(1, 677)}, S: candle(now)}


def test_the_multiple_compares_with_the_same_hour_and_the_floor_with_the_week():
    assert len(contract.SAME_HOUR_OFFSETS) == contract.SAME_HOUR_WINDOWS == 63
    assert (min(contract.SAME_HOUR_OFFSETS), contract.HISTORY_WINDOWS) == (92, 676)
    # Heure creuse : 60 000 est normal à cette heure, alors que l'ancienne règle donnait ×0,6.
    usual, reason = compute.assess(by_hour(60_000, 100_000, 60_000), START, 1)
    assert (usual, reason) == ((D(60_000), D(100_000)), None)
    # Heure pleine : le même volume que d'habitude n'est plus « inhabituel ».
    assert compute.assess(by_hour(150_000, 100_000, 150_000), START, 1)[0] == (D(150_000), D(100_000))
    # L'entrée au classement dépend des 7 jours, pas de l'heure.
    assert compute.assess(by_hour(9_000, 10_000, 1), START, 1) == ((D(9_000), D(10_000)), None)
    assert compute.assess(by_hour(90_000, 9_999, 1), START, 1) == (None, "BELOW_FLOOR")


@pytest.mark.parametrize("near, usual", [(0, 50_000), (49_999, 50_000), (50_001, 50_001), (199_999, 199_999), (10**7, 200_000)])
def test_the_usual_volume_stays_within_a_factor_two_of_the_week(near, usual):
    """HOME_USDT, 2026-12-25 : 1 107 à cette heure pour 18 594 sur 7 jours donnait un faux ×23,7."""
    assert compute.assess(by_hour(near, 100_000, 1), START, 1) == ((D(usual), D(100_000)), None)


def test_the_hours_just_before_do_not_change_the_multiple():
    """Une hausse déjà en cours ne relève pas l'habitude : le jour même n'y entre pas."""
    quarters = history()
    quarters.update({S - 900 * i: candle(10**7) for i in range(1, 92)})
    assert compute.assess(quarters, START, 1)[0][0] == D(100_000)


def test_a_file_of_the_previous_rule_is_rebuilt_not_reused(tmp_path):
    old = document()
    old["schema"] = "market-radar/2"
    (tmp_path / "radar.json").write_text(json.dumps(old))
    assert collect.load(tmp_path / "radar.json") is None


def test_zero_observed_volume_is_a_ranked_zero():
    assert compute.assess(history(now=0), START, 1) == ((D(100_000), D(100_000)), None)
    row = compute.row("A_USDT", usual=(D(100_000), D(100_000)), observed=candle(0), closes=[10.0] * 15)
    assert (row["status"], row["multiple"]) == ("RANKED", 0.0)


@pytest.mark.parametrize(
    "change, reason",
    [
        (lambda q: q.pop(S), "WINDOW_INCOMPLETE"),
        (lambda q: q.pop(S - 900 * 300), "HISTORY_SHORT"),
        (lambda q: [q.pop(S - 900 * i) for i in range(100, 677)], "HISTORY_SHORT"),
        (lambda q: q.update({k: candle(0) for k in q if k != S}), "MEDIAN_ZERO"),
        (lambda q: q.update({k: candle(9_999) for k in q if k != S}), "BELOW_FLOOR"),
    ],
)
def test_reasons(change, reason):
    quarters = history()
    change(quarters)
    assert compute.assess(quarters, START, 1) == (None, reason)


def test_floor_is_inclusive():
    quarters = {**{k: candle(10_000) for k in history()}, S: candle(20_000)}
    assert compute.assess(quarters, START, 1) == ((D(10_000), D(10_000)), None)


@pytest.mark.parametrize("size", [None, 0, 10, D("0.1"), "1"])
def test_volume_that_is_not_usdt_is_refused(size):
    assert compute.assess(history(), START, size) == (None, "UNIT_UNKNOWN")


def test_one_wrong_unit_in_the_reference_is_enough():
    quarters = history()
    o, h, low, c, vol, amount = quarters[S - 900 * 5]
    quarters[S - 900 * 5] = (o, h, low, c, vol, amount * 2)
    assert compute.assess(quarters, START, 1) == (None, "UNIT_UNKNOWN")


@pytest.mark.parametrize(
    "now, end",
    [
        (END + 14_999, START),  # la bougie vient de fermer : trop tôt
        (END + 15_000, END),
        (END + 900_000 + 14_999, END),  # la suivante est encore ouverte
    ],
)
def test_only_a_closed_window_is_observed(now, end):
    assert compute.last_closed_window(now) == (end - 900_000, end)


def test_minutes_missing_or_not_matching_the_quarter():
    full = {S + 60 * i: candle(100, 10 + i) for i in range(15)}
    observed = (D(10), D(24), D(10), D(24), D(1), D(1500))
    closes, complete = compute.minute_closes(full, START, observed)
    assert complete and closes == [float(10 + i) for i in range(15)]
    hole = {k: v for k, v in full.items() if k != S + 180}
    closes, complete = compute.minute_closes(hole, START, observed)
    assert not complete and closes[3] is None and len(closes) == 15
    assert compute.minute_closes({**full, S: candle(101)}, START, observed)[1] is False


@pytest.mark.parametrize("field", range(4))
def test_minutes_must_give_the_same_open_high_low_close(field):
    full = {S + 60 * i: candle(100, 10 + i) for i in range(15)}
    observed = [D(10), D(24), D(10), D(24), D(1), D(1500)]
    assert compute.minute_closes(full, START, tuple(observed))[1] is True
    observed[field] += D("0.0001")
    assert compute.minute_closes(full, START, tuple(observed))[1] is False


def raw_candles(rows):
    names = ("time", *compute.COLUMNS)
    return {n: [r[i] for r in rows] for i, n in enumerate(names)}


GOOD = [S, D(2), D(3), D(1), D(2), 5, D(10)]


@pytest.mark.parametrize(
    "rows",
    [
        [GOOD, GOOD],
        [[S, D(2), D(3), D(1), D(4), 5, D(10)]],
        [[S, D(2), D(3), D(0), D(2), 5, D(10)]],
        [[S, D(2), D(3), D(1), D(2), -5, D(10)]],
        [[S, D(2), D(3), D(1), D(2), 5, D("NaN")]],
        [[S, D(2), D(3), D(1), D(2), 5, None]],
        [[S, True, D(3), D(1), D(2), 5, D(10)]],
    ],
)
def test_malformed_candles_are_refused(rows):
    assert compute.candles(raw_candles([GOOD]))[S][4] == 5
    with pytest.raises(compute.SourceInvalid):
        compute.candles(raw_candles(rows))


def test_column_missing_or_short_is_refused():
    data = raw_candles([GOOD])
    for broken in ({**data, "amount": []}, {k: v for k, v in data.items() if k != "amount"}, [], None):
        with pytest.raises(compute.SourceInvalid):
            compute.candles(broken)


def contract_card(symbol, **over):
    base = {"symbol": symbol, "quoteCoin": "USDT", "settleCoin": "USDT", "state": 0, "contractSize": 1}
    return {**base, "conceptPlate": [], **over}


def test_universe_keeps_open_crypto_usdt_contracts_only():
    cards = [
        contract_card("BTC_USDT"),
        contract_card("GOLD_USDT", conceptPlate=["mc-trade-zone-tradfi"]),
        contract_card("BTC_USDC", quoteCoin="USDC", settleCoin="USDC"),
        contract_card("BTC_USD", quoteCoin="USD", settleCoin="BTC"),
        contract_card("OLD_USDT", state=3),
        contract_card("HID_USDT", isHidden=True),
        contract_card("WHAT_USDT", conceptPlate=None),
    ]
    assert compute.universe(cards) == ({"BTC_USDT": 1}, 1)


def test_prices_are_native_and_timestamped():
    tickers = [
        {"symbol": "A_USDT", "lastPrice": D("6.10E-7"), "timestamp": NOW},
        {"symbol": "B_USDT", "lastPrice": D("142.60"), "timestamp": NOW - 5},
        {"symbol": "C_USDT", "lastPrice": D(0), "timestamp": NOW},
        {"symbol": "D_USDT", "lastPrice": D(1)},
        {"symbol": "E_USDT", "lastPrice": D(1), "timestamp": NOW + 60_000},
    ]
    assert compute.prices(tickers, NOW) == {
        "A_USDT": {"value": "0.000000610", "observed_ms": NOW},
        "B_USDT": {"value": "142.60", "observed_ms": NOW - 5},
    }


def ranked(symbol, multiple):
    observed = (D(100), D(103), D(99), D("101.5"), D(1), D(multiple) * 100_000)
    closes = [100.5] * 14 + [101.5]
    return compute.row(symbol, usual=(D(100_000), D(100_000)), observed=observed, closes=closes)


def test_multiples_equal_as_floats_are_still_ranked_exactly():
    rows = [ranked("A_USDT", "4.8"), ranked("B_USDT", "4.80000000000000000001")]
    doc = contract.validate(compute.publication(rows, {}, START, NOW, 0))
    assert doc["rows"][0]["multiple"] == doc["rows"][1]["multiple"] == 4.8
    assert [r["symbol"] for r in doc["rows"]] == ["B_USDT", "A_USDT"]
    # Une passe suivante repart du fichier : l'ordre exact y survit.
    again = compute.publication(json.loads(json.dumps(doc))["rows"][::-1], {}, START, NOW, 0)
    assert [r["symbol"] for r in again["rows"]] == ["B_USDT", "A_USDT"]
    doc["rows"].reverse()
    doc["rows"][0]["rank"], doc["rows"][1]["rank"] = 1, 2
    with pytest.raises(contract.ContractError, match="rows.order"):
        contract.validate(doc)


def test_curve_cannot_contradict_the_change():
    """RADAR-01 : la hausse entre l'ouverture et la première minute manquait à la courbe."""
    observed = (D(100), D(103), D(99), D("101.5"), D(1), D(10**6))
    closes = [102.0] * 14 + [101.5]  # descend entre les clôtures, monte depuis l'ouverture
    row = compute.row("A_USDT", usual=(D(100_000), D(100_000)), observed=observed, closes=closes)
    assert row["closes"][-1] < row["closes"][0] and row["change_pct"] > 0
    assert row["open"] == 100.0 and row["closes"][-1] > row["open"]
    doc = contract.validate(compute.publication([row], {}, START, NOW, 0))
    doc["rows"][0]["open"] = 102.0
    with pytest.raises(contract.ContractError, match="ranked.change"):
        contract.validate(doc)


def test_order_uses_the_exact_multiple_then_the_symbol():
    rows = [ranked("B_USDT", "4.81"), ranked("C_USDT", "4.84"), ranked("A_USDT", "4.81")]
    rows += [compute.row("Z_USDT", "BELOW_FLOOR"), compute.row("Y_USDT", "FEED_INTERRUPTED")]
    doc = contract.validate(compute.publication(rows, {}, START, NOW, 0))
    got = [(r["symbol"], r["rank"]) for r in doc["rows"]]
    assert got == [("C_USDT", 1), ("A_USDT", 2), ("B_USDT", 3), ("Y_USDT", None), ("Z_USDT", None)]
    first = doc["rows"][0]
    assert first["change_pct"] == pytest.approx(1.5)
    assert first["observation"]["pct"] == pytest.approx(100 * (103 / 99 - 1))
    assert doc["coverage"] == {"contracts": 5, "read": 4, "ranked": 3, "unclassified": 0}


# ── Contrat ─────────────────────────────────────────────────────────────────


def document():
    rows = [ranked("A_USDT", 3), ranked("B_USDT", 2), compute.row("C_USDT", "BELOW_FLOOR")]
    price = {"A_USDT": {"value": "1.50", "observed_ms": NOW}}
    return compute.publication(rows, price, START, NOW, 0)


BREAKS = {
    "rang": lambda d: d["rows"][1].update(rank=3),
    "ordre": lambda d: d["rows"].reverse(),
    "ordre faux": lambda d: d["rows"][0].update(multiple=1.0),
    "exclu classé": lambda d: d["rows"][2].update(multiple=1.0),
    "motif": lambda d: d["rows"][2].update(reason="AUTRE"),
    "sans motif": lambda d: d["rows"][2].update(reason=None),
    "minute nulle": lambda d: d["rows"][0]["closes"].__setitem__(4, None),
    "minute à zéro": lambda d: d["rows"][0]["closes"].__setitem__(4, 0),
    "champ inventé": lambda d: d["rows"][0].update(baleine=True),
    "gros achats": lambda d: d["rows"][0].update(observation={"kind": "large_trades", "count": 3}),
    "volume": lambda d: d["rows"][0].update(volume_usdt="1"),
    "volume flottant": lambda d: d["rows"][0].update(volume_usdt=300_000.0),
    "sous le plancher": lambda d: d["rows"][0].update(median_7d_usdt="9999.9"),
    "habitude nulle": lambda d: d["rows"][0].update(usual_usdt="0"),
    "habitude trop basse": lambda d: d["rows"][0].update(usual_usdt="49999", multiple=300_000 / 49_999),
    "habitude trop haute": lambda d: d["rows"][1].update(usual_usdt="200001", multiple=200_000 / 200_001),
    "sans médiane des 7 jours": lambda d: d["rows"][0].update(median_7d_usdt=None),
    "ancienne règle": lambda d: d.update(schema="market-radar/2"),
    "ouverture absente": lambda d: d["rows"][0].update(open=None),
    "volume d'un exclu": lambda d: d["rows"][2].update(volume_usdt="1"),
    "infini": lambda d: d["rows"][0].update(multiple=float("inf")),
    "prix sans heure": lambda d: d["rows"][0].update(price={"value": "1"}),
    "prix nul": lambda d: d["rows"][0].update(price={"value": "0", "observed_ms": NOW}),
    "doublon": lambda d: d["rows"].insert(1, copy.deepcopy(d["rows"][0])),
    "paire": lambda d: d["rows"][0].update(base="X"),
    "fenêtre": lambda d: d["window"].update(end_ms=END + 1),
    "avant la fin": lambda d: d.update(generated_ms=END - 1),
    "couverture": lambda d: d["coverage"].update(read=2),
    "vide": lambda d: d.update(rows=[], coverage=contract.coverage([], 0)),
}


@pytest.mark.parametrize("name", BREAKS)
def test_contract_refuses(name):
    doc = document()
    contract.validate(doc)
    BREAKS[name](doc)
    with pytest.raises(contract.ContractError):
        contract.validate(doc)


# ── Passe ───────────────────────────────────────────────────────────────────


class Mexc:
    """MEXC simulé : contrats, volumes et pannes choisis par le test."""

    def __init__(self, **amounts):
        self.amounts, self.down, self.calls, self.lock = amounts, set(), [], threading.Lock()
        self.start, self.now, self.price = S, NOW, "1.50"

    def __call__(self, path):
        with self.lock:
            self.calls.append(path)
        name = path.split("?")[0].removeprefix("kline/")
        if name in self.down:
            raise OSError("coupure")
        if path == "detail":
            data = [contract_card(s) for s in self.amounts]
        elif path == "ticker":
            data = [{"symbol": s, "lastPrice": D(self.price), "timestamp": self.now} for s in self.amounts]
        else:
            query = dict(p.split("=") for p in path.split("?")[1].split("&"))
            step = {"Min15": 900, "Min1": 60}[query["interval"]]
            rows = []
            for at in range(int(query["start"]), int(query["end"]) + 1, step):
                amount = self.amounts[name] if at >= self.start else 100_000
                o, h, low, c, vol, total = candle(D(amount) / (15 if step == 60 else 1))
                rows.append([at, o, h, low, c, vol, total])
            data = raw_candles(rows)
        return {"success": True, "data": data}

    def run(self, previous=None):
        self.calls.clear()
        client = collect.Client(get=self, clock=lambda: 0.0, sleep=lambda _: None)
        return collect.run_pass(client, previous, now_ms=lambda: self.now)


def test_full_pass_then_price_only_pass():
    mexc = Mexc(BTC_USDT=480_000, ETH_USDT=700_000)
    doc = mexc.run()
    assert [(r["symbol"], r["multiple"]) for r in doc["rows"]] == [("ETH_USDT", 7.0), ("BTC_USDT", 4.8)]
    assert len(mexc.calls) == 1 + 2 * 2 + 1
    mexc.now, mexc.price = NOW + 60_000, "1.60"
    again = mexc.run(json.loads(json.dumps(doc)))
    assert mexc.calls == ["ticker"]
    assert again["rows"][0]["price"] == {"value": "1.60", "observed_ms": NOW + 60_000}
    assert [r["multiple"] for r in again["rows"]] == [7.0, 4.8]


def test_broken_contract_is_visible_then_recovers_alone():
    mexc = Mexc(BTC_USDT=480_000, ETH_USDT=700_000)
    mexc.down = {"ETH_USDT"}
    doc = mexc.run()
    lost = doc["rows"][1]
    assert (lost["symbol"], lost["reason"], lost["rank"]) == ("ETH_USDT", "FEED_INTERRUPTED", None)
    assert doc["coverage"]["read"] == 1
    mexc.down = set()
    healed = mexc.run(doc)
    assert [r["symbol"] for r in healed["rows"]] == ["ETH_USDT", "BTC_USDT"]
    assert not any("BTC_USDT" in call for call in mexc.calls)


def test_total_outage_publishes_nothing():
    mexc = Mexc(BTC_USDT=480_000)
    for down in ({"BTC_USDT"}, {"detail"}):
        mexc.down = down
        with pytest.raises(collect.PassFailed):
            mexc.run()


def test_price_outage_keeps_the_old_price_with_its_old_time():
    mexc = Mexc(BTC_USDT=480_000)
    doc = mexc.run()
    mexc.now, mexc.down = NOW + 60_000, {"ticker"}
    with pytest.raises(collect.PassFailed):
        mexc.run(doc)
    mexc.now = NOW + contract.WINDOW_MS
    fresh = mexc.run(doc)
    assert fresh["window"]["start_ms"] == END
    assert fresh["rows"][0]["price"] == {"value": "1.50", "observed_ms": NOW}


def test_older_price_never_replaces_a_newer_one():
    rows = [{**ranked("A_USDT", 1), "price": {"value": "2", "observed_ms": NOW}}]
    doc = compute.publication(rows, {"A_USDT": {"value": "1", "observed_ms": NOW - 1}}, START, NOW, 0)
    assert doc["rows"][0]["price"]["value"] == "2"


def test_late_pass_never_replaces_a_newer_window():
    mexc = Mexc(BTC_USDT=480_000)
    doc = mexc.run()
    mexc.now -= contract.WINDOW_MS
    with pytest.raises(collect.PassFailed):
        mexc.run(doc)


def test_wrong_local_clock_is_refused():
    mexc = Mexc(BTC_USDT=480_000)
    client = collect.Client(get=mexc, clock=lambda: 0.0, sleep=lambda _: None)
    with pytest.raises(collect.PassFailed, match="heure"):
        collect.run_pass(client, None, now_ms=lambda: NOW + 120_000)


def test_client_paces_retries_once_and_stops_at_its_budget():
    t, calls = [0.0], []

    def get(path):
        calls.append(t[0])
        raise OSError

    client = collect.Client(get=get, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    with pytest.raises(OSError):
        client.data("x")
    assert calls == [0.0, collect.MIN_INTERVAL_S]
    t[0] = collect.PASS_BUDGET_S
    with pytest.raises(TimeoutError):
        client.data("x")
    assert len(calls) == 2


def one_pass(tmp_path, monkeypatch, *more):
    """Une passe complète par ``main`` ; renvoie le code et les appels faits à MEXC."""
    mexc = Mexc(BTC_USDT=480_000)
    monkeypatch.setattr(collect.time, "time_ns", lambda: NOW * 1_000_000)
    client = collect.Client(get=mexc, clock=lambda: 0.0, sleep=lambda _: None)
    return collect.main(["--output", str(tmp_path / "radar.json"), *more], client=client), mexc.calls


def free(path) -> bool:
    try:
        os.close(collect._lock(path))
        return True
    except collect.PassRunning:
        return False


real_free = free


@pytest.mark.parametrize("busy", ["radar", "candles"])
def test_a_second_pass_stops_before_any_call_or_write(tmp_path, monkeypatch, capsys, busy):
    monkeypatch.setattr(collect.bars_collect, "publish", lambda *_: {"written": 0, "failed": []})
    folder = tmp_path / "bougies"
    folder.mkdir()
    (tmp_path / "radar.json").write_text("ancien")
    locks = {"radar": tmp_path / ".radar.json.lock", "candles": folder / ".lock"}
    held = collect._lock(locks[busy])
    opened = len(os.listdir("/proc/self/fd"))
    try:
        assert one_pass(tmp_path, monkeypatch, "--candles", str(folder)) == (0, [])
        assert len(os.listdir("/proc/self/fd")) == opened
        assert (tmp_path / "radar.json").read_text() == "ancien"
        assert "RADAR_PASS_SKIPPED" in capsys.readouterr().err
        assert free(locks["radar"]) == (busy != "radar")  # le premier verrou pris est rendu
    finally:
        os.close(held)
    code, calls = one_pass(tmp_path, monkeypatch, "--candles", str(folder))
    assert code == 0 and calls and all(free(path) for path in locks.values())


def test_the_lock_is_released_after_a_failed_or_broken_pass(tmp_path, monkeypatch):
    lock = tmp_path / ".radar.json.lock"

    def refuse(error):
        def run(*_):
            assert not free(lock)
            raise error

        return run

    monkeypatch.setattr(collect, "run_pass", refuse(collect.PassFailed("panne")))
    assert one_pass(tmp_path, monkeypatch)[0] == 1 and free(lock)
    monkeypatch.setattr(collect, "run_pass", refuse(ZeroDivisionError()))
    with pytest.raises(ZeroDivisionError):
        one_pass(tmp_path, monkeypatch)
    assert free(lock)


def test_the_previous_file_is_read_under_the_lock(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(collect, "load", lambda path: seen.append(free(tmp_path / ".radar.json.lock")))
    one_pass(tmp_path, monkeypatch)
    assert seen == [False]


def test_a_killed_pass_does_not_block_the_next_one(tmp_path):
    lock = tmp_path / ".radar.json.lock"
    code = (
        "import sys, time; from pathlib import Path; from observability.scanner_radar import collect;"
        "fd = collect._lock(Path(sys.argv[1])); print('pris', flush=True); time.sleep(60)"
    )
    child = subprocess.Popen([sys.executable, "-c", code, str(lock)], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline() == "pris\n"
        assert not free(lock)
    finally:
        child.kill()
        child.communicate()
    assert lock.exists() and free(lock)


# ── INT-02 : aucune passe sans le verrou de chaque destination demandée ──────


def refused(tmp_path, monkeypatch, capsys, *more):
    """Une configuration invalide : code 2, diagnostic, aucun appel, rien de publié. Renvoie le diagnostic."""
    monkeypatch.setattr(collect, "_run", lambda *_: pytest.fail("passe admise sans verrou"))
    code, calls = one_pass(tmp_path, monkeypatch, *more)
    err = capsys.readouterr().err
    assert (code, calls) == (2, []) and err.startswith("RADAR_CONFIG_INVALID ") and "Traceback" not in err
    assert not (tmp_path / "radar.json").exists() and not list(tmp_path.rglob("*_USDT.json"))
    assert free(tmp_path / ".radar.json.lock")
    return err


def test_int02_a_folder_created_during_a_pass_never_admits_two_passes(tmp_path, monkeypatch, capsys):
    folder, admitted = tmp_path / "bougies", []

    def launch(name):
        return collect.main(["--output", str(tmp_path / name), "--candles", str(folder)], client=object())

    def working(args, client):
        admitted.append(args.output.name)
        folder.mkdir(exist_ok=True)
        if args.output.name == "a.json":
            launch("b.json")  # la seconde collecte arrive pendant la première
        return 0

    monkeypatch.setattr(collect, "_run", working)
    assert launch("a.json") == 2 and admitted == []
    folder.mkdir()
    assert launch("a.json") == 0 and admitted == ["a.json"]  # dossier créé : une passe, la seconde sautée
    assert "RADAR_PASS_SKIPPED" in capsys.readouterr().err
    assert launch("b.json") == 0 and admitted == ["a.json", "b.json"]


@pytest.mark.parametrize("kind", ["absent", "fichier", "lien mort"])
def test_an_absent_or_invalid_candle_folder_is_refused(tmp_path, monkeypatch, capsys, kind):
    folder = tmp_path / "bougies"
    if kind == "fichier":
        folder.write_text("pas un dossier")
    elif kind == "lien mort":
        folder.symlink_to(tmp_path / "ailleurs")
    assert f"absent ou invalide : {folder}" in refused(tmp_path, monkeypatch, capsys, "--candles", str(folder))
    assert kind != "absent" or not folder.exists()


def test_a_read_only_candle_folder_is_refused(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "bougies"
    folder.mkdir()
    monkeypatch.setattr(collect.os, "access", lambda path, mode: not mode & os.W_OK)  # root écrit partout
    assert "écriture" in refused(tmp_path, monkeypatch, capsys, "--candles", str(folder))


@pytest.mark.parametrize("which", ["radar", "candles"])
@pytest.mark.parametrize("kind", ["lien", "dossier"])
def test_an_unusable_lock_is_refused(tmp_path, monkeypatch, capsys, which, kind):
    folder = tmp_path / "bougies"
    folder.mkdir()
    lock = {"radar": tmp_path / ".radar.json.lock", "candles": folder / ".lock"}[which]
    lock.symlink_to(tmp_path / "ailleurs") if kind == "lien" else lock.mkdir()
    monkeypatch.setattr(sys.modules[__name__], "free", lambda path: path == lock or real_free(path))
    assert str(lock) in refused(tmp_path, monkeypatch, capsys, "--candles", str(folder))
    assert not (tmp_path / "ailleurs").exists()


def test_a_refused_system_lock_is_a_configuration_error(tmp_path, monkeypatch, capsys):
    def no_lock(*_):
        raise OSError(errno.ENOLCK, "verrous indisponibles")

    monkeypatch.setattr(collect.fcntl, "flock", no_lock)
    monkeypatch.setattr(sys.modules[__name__], "free", lambda path: True)
    assert "indisponibles" in refused(tmp_path, monkeypatch, capsys)


def test_a_failure_on_the_second_lock_releases_the_first(tmp_path, monkeypatch, capsys):
    folder, taken, real = tmp_path / "bougies", [], collect._lock
    folder.mkdir()

    def vanish(path):
        taken.append(path.name)
        if path.name == ".lock":
            folder.rmdir()  # le dossier disparaît entre la vérification et son verrou
        return real(path)

    monkeypatch.setattr(collect, "_lock", vanish)
    opened = len(os.listdir("/proc/self/fd"))
    refused(tmp_path, monkeypatch, capsys, "--candles", str(folder))
    assert taken[:2] == [".radar.json.lock", ".lock"] and len(os.listdir("/proc/self/fd")) == opened


@pytest.mark.parametrize("shared", ["bougies", "classement"])
def test_sharing_one_destination_is_enough_to_skip(tmp_path, monkeypatch, capsys, shared):
    folders = [tmp_path / "un", tmp_path / "deux"]
    [folder.mkdir() for folder in folders]
    outputs = [tmp_path / "a.json", tmp_path / ("b.json" if shared == "bougies" else "a.json")]
    second = folders[0] if shared == "bougies" else folders[1]
    monkeypatch.setattr(collect, "_run", lambda *_: pytest.fail("deux passes admises"))
    with collect.single_pass(outputs[0], folders[0]):
        assert collect.main(["--output", str(outputs[1]), "--candles", str(second)], client=object()) == 0
    assert "RADAR_PASS_SKIPPED" in capsys.readouterr().err


def test_without_candles_nothing_is_required_nor_created_for_them(tmp_path, monkeypatch):
    code, calls = one_pass(tmp_path, monkeypatch)
    assert code == 0 and calls
    assert {p.name for p in tmp_path.iterdir()} == {"radar.json", ".radar.json.lock"}


def test_the_command_has_a_hard_stop_beyond_the_pass_budget(monkeypatch):
    alarms = []
    monkeypatch.setattr(signal, "signal", lambda *a: alarms.append(a))
    monkeypatch.setattr(signal, "alarm", alarms.append)
    monkeypatch.setattr(sys, "argv", ["collect", "--help"])
    monkeypatch.delitem(sys.modules, "observability.scanner_radar.collect")
    with pytest.raises(SystemExit):
        runpy.run_module("observability.scanner_radar.collect", run_name="__main__")
    assert alarms == [(signal.SIGALRM, signal.SIG_DFL), collect.HARD_STOP_S]
    assert collect.HARD_STOP_S > collect.PASS_BUDGET_S + 2 * collect.TIMEOUT_S


def test_write_is_atomic_and_bounded(tmp_path, monkeypatch):
    path = tmp_path / "radar.json"
    collect.write(path, document())
    assert collect.load(path) == document()
    monkeypatch.setattr(collect, "MAX_BYTES", 10)
    with pytest.raises(contract.ContractError):
        collect.write(path, document())
    monkeypatch.undo()
    assert collect.load(path) == document() and [p.name for p in tmp_path.iterdir()] == ["radar.json"]
    path.write_text("{")
    assert collect.load(path) is None


# ── Route ───────────────────────────────────────────────────────────────────

ROUTE = "/api/operator/v1/market/scanner-radar"


@pytest.fixture
def served(tmp_path, monkeypatch):
    path = tmp_path / "radar.json"
    monkeypatch.setenv(reader.PATH_ENV, str(path))
    clock = [NOW + 1_000]
    monkeypatch.setattr(reader.time, "time_ns", lambda: clock[0] * 1_000_000)
    return path, clock, TestClient(api_app.app)


def test_route_copies_the_publication_and_adds_the_server_time(served):
    path, clock, client = served
    collect.write(path, document())
    answer = client.get(ROUTE)
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    assert answer.json() == {**document(), "served_ms": NOW + 1_000, "late": False}
    clock[0] = END + reader.LATE_AFTER_MS + 1
    assert client.get(ROUTE).json()["late"] is True
    assert client.post(ROUTE).status_code == 405


def test_route_failures_are_explicit(served, monkeypatch):
    path, clock, client = served

    def code():
        answer = client.get(ROUTE)
        assert answer.status_code == 503 and "rows" not in answer.json()
        return answer.json()["error_code"]

    assert code() == "RADAR_MISSING"
    path.write_text("{}")
    assert code() == "RADAR_INVALID"
    path.write_bytes(b" " * (contract.MAX_BYTES + 1))
    assert code() == "RADAR_UNREADABLE"
    collect.write(path, document())
    clock[0] = END + reader.REFUSE_AFTER_MS + 1
    assert code() == "RADAR_TOO_OLD"
    assert client.get(ROUTE).json()["last_window_end_ms"] == END
    clock[0] = NOW - 60_001
    assert code() == "RADAR_FUTURE"
    monkeypatch.delenv(reader.PATH_ENV)
    assert code() == "RADAR_NOT_CONFIGURED"
