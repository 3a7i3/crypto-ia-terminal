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
from observability.scanner_radar import collect, compute, contract, venues, volumes

START = 1_798_091_100_000  # quart d'heure observé
END = START + contract.WINDOW_MS
NOW = END + 30_000
S = START // 1000


def candle(amount, price=10):
    """Bougie dont ``amount`` est bien ``vol × 1 × prix``."""
    price = D(price)
    return (price, price, price, price, D(amount) / price, D(amount))


def past(usual=100_000, now=480_000):
    """Volumes du plus ancien quart d'heure au quart d'heure observé."""
    return [D(usual)] * 676 + [D(now)]


def by_hour(quiet, busy, now):
    """Sept jours où l'actif échange ``quiet`` autour de l'heure observée (± 1 h) et ``busy`` le reste du temps."""
    near = {96 * day + k for day in range(1, 8) for k in range(-4, 5)}
    return [D(quiet if i in near else busy) for i in range(676, 0, -1)] + [D(now)]


def part(usual=100_000, now=480_000, price=10, amounts=None):
    return {"reason": None, "price": D(price), "amounts": amounts or past(usual, now)}


def broken(reason):
    return {"reason": reason}


# ── Habitude ────────────────────────────────────────────────────────────────


def test_mandate_example_usual_100_and_480_now():
    total, entries, out, reason = compute.add_up({("OKX", "A"): part()})
    assert (total["volume_usdt"], total["usual_usdt"], reason, out) == ("480000", "100000", None, [])
    assert entries[0]["multiple"] == 4.8 and entries[0]["share_pct"] == 100.0


def test_observed_window_is_not_in_its_own_reference():
    assert compute.habit(past(now=10**9)) == (D(100_000), D(100_000))


def test_the_multiple_compares_with_the_same_hour_and_the_floor_with_the_week():
    assert len(contract.SAME_HOUR_OFFSETS) == contract.SAME_HOUR_WINDOWS == 63
    assert (min(contract.SAME_HOUR_OFFSETS), contract.HISTORY_WINDOWS) == (92, 676)
    # Heure creuse : 60 000 est normal à cette heure ; heure pleine : 150 000 aussi.
    assert compute.habit(by_hour(60_000, 100_000, 60_000)) == (D(60_000), D(100_000))
    assert compute.habit(by_hour(150_000, 100_000, 150_000)) == (D(150_000), D(100_000))
    # L'entrée au classement dépend des 7 jours, pas de l'heure.
    assert compute.add_up({("OKX", "A"): part(amounts=by_hour(9_000, 10_000, 1))})[3] is None
    assert compute.add_up({("OKX", "A"): part(amounts=by_hour(90_000, 9_999, 1))})[3] == "BELOW_FLOOR"


@pytest.mark.parametrize("near, usual", [(0, 50_000), (49_999, 50_000), (50_001, 50_001), (199_999, 199_999), (10**7, 200_000)])
def test_the_usual_volume_stays_within_a_factor_two_of_the_week(near, usual):
    """HOME_USDT, 2026-12-25 : 1 107 à cette heure pour 18 594 sur 7 jours donnait un faux ×23,7."""
    assert compute.habit(by_hour(near, 100_000, 1)) == (D(usual), D(100_000))


def test_the_hours_just_before_do_not_change_the_multiple():
    amounts = past()
    amounts[-92:-1] = [D(10**7)] * 91
    assert compute.habit(amounts)[0] == D(100_000)


# ── Addition des exchanges ──────────────────────────────────────────────────


def test_volumes_add_up_and_each_exchange_keeps_its_own_multiple():
    total, entries, _, _ = compute.add_up(
        {("MEXC", "A_USDT"): part(9_000, 90_000), ("OKX", "A-USDT-SWAP"): part(91_000, 210_000, price="10.1")}
    )
    assert total == {"volume_usdt": "300000", "usual_usdt": "100000", "median_7d_usdt": "100000"}
    assert [(e["venue"], e["share_pct"], e["rank"]) for e in entries] == [("OKX", 70.0, 0), ("MEXC", 30.0, None)]
    assert entries[1]["multiple"] is None  # 9 000 : sous le plancher à elle seule, comptée quand même


def test_the_habit_is_the_one_of_the_sum_and_not_the_sum_of_habits():
    odd = [D(300_000 if i % 2 else 0) for i in range(676)] + [D(150_000)]
    even = [D(0 if i % 2 else 300_000) for i in range(676)] + [D(150_000)]
    assert compute.add_up({("OKX", "A"): part(amounts=odd), ("GATE", "A"): part(amounts=even)})[0]["usual_usdt"] == "300000"


def test_an_exchange_not_read_leaves_the_volume_and_the_habit_together():
    total, _, out, reason = compute.add_up({("OKX", "A"): part(), ("GATE", "A"): broken("FEED_INTERRUPTED")})
    assert (total["volume_usdt"], total["usual_usdt"], reason) == ("480000", "100000", None)
    assert out == [{"venue": "GATE", "contract": "A", "reason": "FEED_INTERRUPTED"}]


@pytest.mark.parametrize("price, kept", [("12", 2), ("12.01", 1), ("8", 2), ("7.99", 1)])
def test_a_price_beyond_twenty_percent_is_another_asset(price, kept):
    _, entries, out, _ = compute.add_up({("OKX", "A"): part(), ("GATE", "A"): part(50_000, price=price)})
    assert len(entries) == kept and [o["reason"] for o in out] == ["PRICE_MISMATCH"] * (2 - kept)


def test_two_contracts_of_one_exchange_count_once():
    _, entries, out, _ = compute.add_up({("MEXC", "AX_USDT"): part(20_000), ("MEXC", "A_USDT"): part(90_000)})
    assert [e["contract"] for e in entries] == ["A_USDT"] and out[0]["reason"] == "DUPLICATE"


@pytest.mark.parametrize(
    "parts, reason",
    [
        ([part(now=0)], None),  # un volume nul observé est un vrai ×0
        ([part(0)], "MEDIAN_ZERO"),
        ([part(9_999)], "BELOW_FLOOR"),
        ([part(10_000)], None),
        ([part(6_000), part(4_000)], None),  # le plancher porte sur la somme
        ([broken("HISTORY_SHORT"), broken("WINDOW_INCOMPLETE")], "WINDOW_INCOMPLETE"),  # la panne d'abord
    ],
)
def test_reasons(parts, reason):
    total, _, _, got = compute.add_up({(name, "A"): p for name, p in zip(contract.VENUE_NAMES, parts)})
    assert got == reason and (total is None) == (reason is not None)


# ── Minutes et bougies ──────────────────────────────────────────────────────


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


OBSERVED = (D(10), D(24), D(10), D(24), D(1), D(1500))
MINUTES = {S + 60 * i: candle(100, 10 + i) for i in range(15)}


def test_minutes_missing_or_not_matching_the_quarter():
    closes, complete = compute.minute_closes(MINUTES, START, OBSERVED)
    assert complete and closes == [float(10 + i) for i in range(15)]
    hole = {k: v for k, v in MINUTES.items() if k != S + 180}
    closes, complete = compute.minute_closes(hole, START, OBSERVED)
    assert not complete and closes[3] is None and len(closes) == 15
    assert compute.minute_closes({**MINUTES, S: candle(101)}, START, OBSERVED)[1] is False


@pytest.mark.parametrize("field, wide", [(1, False), (2, False), (3, False), (3, True), (5, True)])
def test_minutes_must_give_the_same_high_low_close_and_volume(field, wide):
    observed = list(OBSERVED)
    observed[field] += D("0.01")
    assert compute.minute_closes(MINUTES, START, tuple(observed), wide=wide)[1] is False


def test_the_opening_price_may_differ_and_a_wide_minute_may_only_contain_the_quarter():
    assert compute.minute_closes(MINUTES, START, (D(11), *OBSERVED[1:]))[1] is True
    inside = (D(11), D(24), D(11), D(24), D(1), D(1500))
    assert compute.minute_closes(MINUTES, START, inside)[1] is False
    assert compute.minute_closes(MINUTES, START, inside, wide=True)[1] is True
    assert compute.minute_closes(MINUTES, START, (D(9), D(24), D(9), *OBSERVED[3:]), wide=True)[1] is False


def test_a_silent_exchange_keeps_its_last_price_but_its_volume_must_still_match():
    hole = {k: v for k, v in MINUTES.items() if k != S + 180}
    observed = (*OBSERVED[:5], D(1400))
    closes, complete = compute.minute_closes(hole, START, observed, silent=True)
    assert complete and closes[2] == closes[3] == 12.0
    assert compute.minute_closes(hole, START, OBSERVED, silent=True)[1] is False
    assert compute.minute_closes({}, START, OBSERVED, silent=True)[1] is False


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


# ── Publication ─────────────────────────────────────────────────────────────


def states(rows=(), **over):
    out = []
    for name in contract.VENUE_NAMES:
        read = sum(e["venue"] == name for r in rows for e in r["venues"])
        out.append({"venue": name, "listed": True, "contracts": read, "read": read, "unclassified": 0, **over})
    return out


def ranked(base, multiple, volumes=None, per=1):
    """Actif classé sur OKX et MEXC, ou sur les exchanges de ``volumes``."""
    volumes = volumes or {"OKX": (80_000, D(multiple) * 80_000), "MEXC": (20_000, D(multiple) * 20_000)}
    parts = {(name, f"{base}_USDT"): part(*pair) for name, pair in volumes.items()}
    total, entries, out, reason = compute.add_up(parts)
    assert reason is None
    observed = (D(100), D(103), D(99), D("101.5"), D(1), D(1))
    lead = {"venue": next(iter(volumes)), "contract": f"{base}_USDT", "per": per}
    return compute.ranked(base, total, entries, out, lead, observed, [100.5] * 14 + [101.5])


def publication(rows, latest=None, venues=None):
    return compute.publication(rows, latest or {}, START, NOW, venues or states(rows))


def test_multiples_equal_as_floats_are_still_ranked_exactly():
    rows = [ranked("A", "4.8"), ranked("B", "4.80000000000000000001")]
    doc = contract.validate(publication(rows))
    assert doc["rows"][0]["multiple"] == doc["rows"][1]["multiple"] == 4.8
    assert [r["symbol"] for r in doc["rows"]] == ["B_USDT", "A_USDT"]
    # Une passe suivante repart du fichier : l'ordre exact y survit.
    again = publication(json.loads(json.dumps(doc))["rows"][::-1])
    assert [r["symbol"] for r in again["rows"]] == ["B_USDT", "A_USDT"]
    doc["rows"].reverse()
    doc["rows"][0]["rank"], doc["rows"][1]["rank"] = 1, 2
    with pytest.raises(contract.ContractError, match="rows.order"):
        contract.validate(doc)


def test_curve_cannot_contradict_the_change():
    """RADAR-01 : la hausse entre l'ouverture et la première minute manquait à la courbe."""
    row = {**ranked("A", 3), "closes": [102.0] * 14 + [101.5]}  # descend entre les clôtures, monte depuis l'ouverture
    assert row["change_pct"] > 0 and row["open"] == 100.0
    doc = contract.validate(publication([row]))
    doc["rows"][0]["open"] = 102.0
    with pytest.raises(contract.ContractError, match="ranked.change"):
        contract.validate(doc)


def test_order_uses_the_exact_multiple_then_the_symbol():
    rows = [ranked("B", "4.81"), ranked("C", "4.84"), ranked("A", "4.81")]
    rows += [compute.excluded("Z", "BELOW_FLOOR", []), compute.excluded("Y", "FEED_INTERRUPTED", [])]
    doc = contract.validate(publication(rows))
    got = [(r["symbol"], r["rank"]) for r in doc["rows"]]
    assert got == [("C_USDT", 1), ("A_USDT", 2), ("B_USDT", 3), ("Y_USDT", None), ("Z_USDT", None)]
    first = doc["rows"][0]
    assert first["change_pct"] == pytest.approx(1.5)
    assert first["observation"]["pct"] == pytest.approx(100 * (103 / 99 - 1))
    assert doc["coverage"] == {"contracts": 5, "read": 4, "ranked": 3, "unclassified": 0}


def test_each_exchange_has_its_own_ranking():
    a = ranked("A", 0, {"OKX": (80_000, 400_000), "MEXC": (20_000, 20_000)})  # ×5 sur OKX, ×1 sur MEXC
    b = ranked("B", 0, {"OKX": (80_000, 160_000), "MEXC": (20_000, 60_000)})  # ×2 sur OKX, ×3 sur MEXC
    c = ranked("C", 0, {"GATE": (80_000, 80_000), "MEXC": (9_000, 900_000)})  # MEXC sous le plancher
    doc = contract.validate(publication([a, b, c]))
    ranks = {(r["base"], e["venue"]): e["rank"] for r in doc["rows"] for e in r["venues"]}
    assert [r["base"] for r in doc["rows"]] == ["C", "A", "B"]
    assert (ranks["A", "OKX"], ranks["B", "OKX"], ranks["A", "MEXC"], ranks["B", "MEXC"]) == (1, 2, 2, 1)
    assert ranks["C", "MEXC"] is None and doc["rows"][0]["positions"] == "C_USDT"
    assert {v["venue"]: v["ranked"] for v in doc["venues"]}["MEXC"] == 2


def test_the_price_comes_from_the_reference_exchange_for_one_coin():
    latest = {("OKX", "A_USDT"): (D("6.10E-4"), NOW), ("MEXC", "A_USDT"): (D(9), NOW)}
    doc = contract.validate(publication([ranked("A", 3, per=1000)], latest))
    assert doc["rows"][0]["price"] == {"value": "0.00000061", "observed_ms": NOW}


def test_older_price_never_replaces_a_newer_one():
    row = {**ranked("A", 1), "price": {"value": "2", "observed_ms": NOW}}
    doc = publication([row], {("OKX", "A_USDT"): (D(1), NOW - 1)})
    assert doc["rows"][0]["price"]["value"] == "2"


def test_a_file_of_the_previous_rule_is_rebuilt_not_reused(tmp_path):
    (tmp_path / "radar.json").write_text(json.dumps({**document(), "schema": "market-radar/3"}))
    assert collect.load(tmp_path / "radar.json") is None


# ── Contrat ─────────────────────────────────────────────────────────────────


def document():
    rows = [ranked("A", 3), ranked("B", 2), compute.excluded("C", "BELOW_FLOOR", [])]
    return publication(rows, {("OKX", "A_USDT"): (D("1.50"), NOW)})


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
    "ancienne règle": lambda d: d.update(schema="market-radar/3"),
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
    "somme": lambda d: d["rows"][0]["venues"].pop(),
    "exchange en double": lambda d: d["rows"][0]["venues"][1].update(venue="OKX"),
    "exchange inconnu": lambda d: d["rows"][0]["venues"][1].update(venue="BINANCE"),
    "ordre des exchanges": lambda d: d["rows"][0]["venues"].reverse(),
    "rang d'un exchange": lambda d: d["rows"][0]["venues"][0].update(rank=2),
    "référence absente": lambda d: d["rows"][0]["lead"].update(venue="GATE"),
    "positions ailleurs": lambda d: d["rows"][0].update(positions="B_USDT"),
    "exchanges d'un exclu": lambda d: d["rows"][2].update(venues=d["rows"][0]["venues"]),
    "motif d'un écarté": lambda d: d["rows"][0]["left_out"].append({"venue": "HTX", "contract": "A", "reason": "?"}),
    "exchange retiré": lambda d: d["venues"].pop(),
    "compte d'un exchange": lambda d: d["venues"][0].update(ranked=1),
    "lus de trop": lambda d: d["venues"][0].update(read=9),
}


@pytest.mark.parametrize("name", BREAKS)
def test_contract_refuses(name):
    doc = document()
    contract.validate(doc)
    BREAKS[name](doc)
    with pytest.raises(contract.ContractError):
        contract.validate(doc)


# ── Lecture des exchanges ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "base, asset, per",
    [
        ("BTC", "BTC", 1), ("1000BONK", "BONK", 1000), ("1000000MOG", "MOG", 10**6), ("1MBABYDOGE", "BABYDOGE", 10**6),
        ("10000SATS", "SATS", 10**4), ("1INCH", "1INCH", 1), ("PUMPFUN", "PUMP", 1), ("4", "4", 1),
    ],
)  # fmt: skip
def test_names_are_brought_back_to_one_coin(base, asset, per):
    found = venues.listing("X", base, "1")
    assert (found.asset, found.per) == (asset, per)


@pytest.mark.parametrize("fields", [("X", "\u5e01\u5b89", 1), ("X", None, 1), ("X", "BTC", 0), ("X", "BTC", "x"), (None, "BTC", 1)])
def test_an_unreadable_contract_is_counted_and_never_guessed(fields):
    assert venues.listing(*fields) is None


def answers(name, step, start, end, given):
    """Réponse brute d'un exchange aux bougies ``given`` (``{heure: (o, h, l, c, contrats, USDT)}``)."""
    rows = [(at, given[at]) for at in sorted(given) if start <= at <= end]
    text = [[f"{at}000", *(str(v) for v in bar)] for at, bar in rows]
    if name == "OKX":
        return {"code": "0", "data": [[*r[:6], "0", r[6], "1"] for r in text][::-1]}
    if name == "BITGET":
        return {"code": "00000", "data": text}
    if name == "GATE":
        return [dict(zip(("t", "o", "h", "l", "c", "v", "sum"), (at, *map(str, bar[:4]), int(bar[4]), str(bar[5])))) for at, bar in rows]
    if name == "KUCOIN":
        return {"code": "200000", "data": [[at * 1000, *bar] for at, bar in rows]}
    if name == "HTX":
        fields = ("open", "high", "low", "close", "vol", "trade_turnover")
        return {"status": "ok", "data": [{"id": at, **dict(zip(fields, (*bar[:4], bar[4] * 2, bar[5] * 2)))} for at, bar in rows]}
    return {"success": True, "data": raw_candles([[at, *bar] for at, bar in rows])}


class Exchange:
    """``http_get`` d'un exchange, avec ses propres règles de page et de bornes."""

    def __init__(self, name, given):
        self.name, self.given, self.urls = name, given, []

    def __call__(self, url):
        self.urls.append(url)
        q = dict(p.split("=") for p in url.split("?")[1].split("&"))
        page = {"OKX": 300, "BITGET": 1000, "KUCOIN": 200}.get(self.name, 2000)
        if self.name == "OKX":
            end = int(q["after"]) // 1000 - 1
            times = sorted(t for t in self.given if t <= end)[-min(page, int(q["limit"])) :]
            return answers(self.name, 900, times[0] if times else 1, end, self.given)
        names = {"BITGET": ("startTime", "endTime"), "GATE": ("from", "to"), "KUCOIN": ("from", "to"), "HTX": ("from", "to")}
        first, last = (int(q[k]) // (1000 if len(q[k]) > 10 else 1) for k in names.get(self.name, ("start", "end")))
        first += self.name == "BITGET"  # borne exclue
        given = dict(self.given)
        if self.name == "GATE" and last in given:
            given[last] = (*given[last][:4], D(0), D(0))  # dernière bougie demandée : revient vide
        times = [t for t in sorted(given) if first <= t <= last][:page]
        return answers(self.name, 900, first, times[-1] if times else first, given)


def client_of(name, get, **over):
    return collect.Client(venues.VENUES[name], get=get, clock=lambda: 0.0, sleep=lambda _: None, **over)


@pytest.mark.parametrize("name", contract.VENUE_NAMES)
def test_every_exchange_gives_the_same_candles(name):
    given = {S - 900 * i: candle(100 * (i + 5), (10, 20, 25)[i % 3]) for i in range(-1, 700)}
    client = client_of(name, Exchange(name, given))
    found = client.venue.bars(client, "A", 900, S - 900 * 676, S)
    assert found == {S - 900 * i: given[S - 900 * i] for i in range(677)}


def test_the_empty_last_candle_of_gate_is_missing_and_not_zero():
    given = {S - 900 * i: candle(1_000) for i in range(5)}  # la bougie d'après n'existe pas encore
    given[S] = (*given[S][:4], D(0), D(0))
    client = client_of("GATE", Exchange("GATE", given))
    assert S not in client.venue.bars(client, "A", 900, S - 3600, S)


@pytest.mark.parametrize("name", contract.VENUE_NAMES)
@pytest.mark.parametrize("answer", [None, {}, [], {"success": False}, {"code": "1", "data": []}, {"status": "error"}, "x"])
def test_a_refusal_is_never_an_empty_history(name, answer):
    client = client_of(name, lambda url: answer)
    if name == "GATE" and answer == []:
        assert client.venue.bars(client, "A", 900, S, S) == {}  # Gate n'a pas d'enveloppe : la bougie manque
        return
    with pytest.raises(compute.SourceInvalid):
        client.venue.bars(client, "A", 900, S, S)


LISTS = {
    "MEXC": [
        {"symbol": "A_USDT", "quoteCoin": "USDT", "settleCoin": "USDT", "state": 0, "contractSize": 1, "conceptPlate": []},
        {"conceptPlate": ["mc-trade-zone-tradfi"]}, {"settleCoin": "USDC"}, {"state": 3}, {"isHidden": True},
    ],
    "OKX": [
        {"instId": "A-USDT-SWAP", "settleCcy": "USDT", "state": "live", "instCategory": "1", "ctVal": "0.5", "ctMult": "2"},
        {"instCategory": "3"}, {"settleCcy": "USDC"}, {"state": "suspend"},
    ],
    "BITGET": [
        {"symbol": "AUSDT", "baseCoin": "A", "quoteCoin": "USDT", "symbolStatus": "normal", "symbolType": "perpetual", "isRwa": "NO"},
        {"isRwa": "YES"}, {"symbolStatus": "off"}, {"symbolType": "delivery"},
    ],
    "GATE": [
        {"name": "A_USDT", "status": "trading", "in_delisting": False, "contract_type": "", "quanto_multiplier": "1"},
        {"contract_type": "stocks"}, {"in_delisting": True}, {"status": "prelaunch"},
    ],
    "KUCOIN": [
        {"symbol": "AUSDTM", "displayBaseCurrency": "A", "type": "FFWCSX", "settleCurrency": "USDT", "status": "Open",
         "assetClass": "CRYPTO", "multiplier": 1, "firstOpenDate": 5},
        {"assetClass": "STOCK"}, {"type": "FFICSX"}, {"status": "Paused"},
    ],
    "HTX": [
        {"contract_code": "A-USDT", "symbol": "A", "contract_status": 1, "contract_type": "swap", "trade_partition": "USDT",
         "labels": [], "contract_size": 1},
        {"labels": ["stock"]}, {"contract_status": 8}, {"contract_type": "quarter"},
    ],
}  # fmt: skip
WRAP = {
    "MEXC": lambda d: {"success": True, "data": d},
    "OKX": lambda d: {"code": "0", "data": d},
    "BITGET": lambda d: {"code": "00000", "data": d},
    "GATE": lambda d: d,
    "KUCOIN": lambda d: {"code": "200000", "data": d},
    "HTX": lambda d: {"status": "ok", "data": d},
}


@pytest.mark.parametrize("name", contract.VENUE_NAMES)
def test_only_open_crypto_contracts_in_usdt_are_kept(name):
    first, *others = LISTS[name]
    client = client_of(name, lambda url: WRAP[name]([first, *({**first, **change} for change in others)]))
    found, unclassified = client.venue.contracts(client)
    assert [(item.asset, item.size) for item in found] == [("A", 1)] and unclassified == 0


@pytest.mark.parametrize(
    "name, item",
    [
        ("MEXC", {"symbol": "A", "lastPrice": D(2), "timestamp": NOW}),
        ("OKX", {"instId": "A", "last": "2", "ts": str(NOW)}),
        ("BITGET", {"symbol": "A", "lastPr": "2", "ts": str(NOW)}),
        ("GATE", {"contract": "A", "last": "2"}),
        ("KUCOIN", {"symbol": "A", "price": "2", "ts": NOW * 1_000_000 + 5}),
        ("HTX", {"contract_code": "A", "close": D(2), "ts": NOW}),
    ],
)
def test_prices_are_dated_and_a_wrong_one_is_left_out(name, item):
    field = next(k for k, v in item.items() if v in (2, "2"))
    client = client_of(name, lambda url: WRAP[name]([item, {**item, field: "0"}, {**item, field: None}]))
    assert client.venue.prices(client, NOW) == {"A": (D(2), NOW)}
    if name != "GATE":
        assert client.venue.prices(client, NOW - 60_000) == {}  # daté du futur


# ── Mémoire des volumes ─────────────────────────────────────────────────────


class Venue(venues.Venue):
    """Exchange simulé : contrats, volumes et pannes choisis par le test."""

    interval_s = 0.0

    def __init__(self, name, **amounts):
        self.name, self.amounts, self.down, self.calls = name, amounts, set(), []
        self.start, self.now, self.price, self.size, self.holes = S, NOW, "1.50", D(1), set()
        self.lock = threading.Lock()

    def _heard(self, what):
        with self.lock:
            self.calls.append(what)
        if what.split(":")[0] in self.down:
            raise OSError("coupure")

    def contracts(self, client):
        self._heard("liste")
        return [venues.Listing(name, name, 1, self.size) for name in self.amounts], 0

    def bars(self, client, contract, step, start, end):
        self._heard(f"{contract}:{step}:{(end - start) // step + 1}")
        out = {}
        for at in range(start, end + 1, step):
            amount = self.amounts[contract] if at >= self.start else 100_000
            if at not in self.holes:
                out[at] = candle(D(amount) / (15 if step == 60 else 1))
        return out

    def prices(self, client, read_ms):
        self._heard("prix")
        return {name: (D(self.price), self.now) for name in self.amounts}


def listing(size=1, since=0):
    return venues.Listing("BTC", "BTC", 1, D(size), since)


def refresh(venue, old=None, start=S, item=None):
    venue.calls.clear()
    return volumes.refresh(venue, None, item or listing(), old, start)


def test_a_quarter_later_only_the_last_candles_are_read():
    venue = Venue("OKX", BTC=480_000)
    first = refresh(venue)
    assert venue.calls == ["BTC:900:677"] and first["reason"] is None
    later = refresh(venue, json.loads(json.dumps(first)), S + 900)
    assert venue.calls == ["BTC:900:5"]
    assert later == refresh(venue, start=S + 900)


@pytest.mark.parametrize("late", [0, 1, 40, 96, 97, -1])
def test_any_delay_gives_the_same_file_as_a_full_reading(late):
    venue = Venue("OKX", BTC=480_000)
    first = refresh(venue)
    assert refresh(venue, first, S + 900 * late) == refresh(venue, start=S + 900 * late)


def test_a_changed_past_or_a_changed_contract_is_fully_read_again():
    venue = Venue("OKX", BTC=480_000)
    first = refresh(venue)
    tampered = copy.deepcopy(first)
    tampered["amounts"][-2] = "7"
    assert refresh(venue, tampered, S + 900)["amounts"][-3:] == ["100000", "480000", "480000"]
    assert venue.calls[-1] == "BTC:900:677"
    refresh(venue, first, S + 900, listing(size=2))
    assert venue.calls == ["BTC:900:677"]


def test_a_hole_is_missing_then_filled_when_the_exchange_gives_it():
    venue = Venue("OKX", BTC=480_000)
    venue.holes = {S - 900 * 10}
    first = refresh(venue)
    assert first["reason"] == "HISTORY_SHORT" and first["amounts"].count(None) == 1
    venue.holes = {S}
    assert refresh(venue)["reason"] == "WINDOW_INCOMPLETE"
    venue.holes = set()
    assert refresh(venue, first, S + 900)["reason"] is None


def test_a_missing_candle_is_a_zero_only_where_the_exchange_says_nothing_without_trades():
    venue = Venue("KUCOIN", BTC=480_000)
    venue.holes = {S - 900 * 10, S}
    assert refresh(venue)["reason"] == "WINDOW_INCOMPLETE"
    venue.silent_gaps = True
    quiet = refresh(venue)
    assert (quiet["reason"], quiet["amounts"][-1], quiet["bar"]) == (None, "0", None)
    recent = refresh(venue, item=listing(since=(S - 900 * 5) * 1000))  # coté depuis peu : le passé reste inconnu
    assert recent["reason"] == "HISTORY_SHORT"
    venue.holes = {S - 900 * i for i in range(677)}
    assert refresh(venue)["reason"] == "WINDOW_INCOMPLETE"  # rien du tout : aucune preuve


@pytest.mark.parametrize("size", [10, "0.1"])
def test_volume_that_is_not_usdt_is_refused(size):
    assert refresh(Venue("GATE", BTC=480_000), item=listing(size))["reason"] == "UNIT_UNKNOWN"


def test_an_unreadable_memory_is_only_a_full_reading(tmp_path):
    path, book = tmp_path / "volumes.json", {"OKX": {"BTC": refresh(Venue("OKX", BTC=480_000))}}
    assert volumes.load(path) == {}
    collect.write(path, volumes.document(book), volumes.MAX_BYTES)
    assert volumes.load(path)["OKX"] == book["OKX"]
    for change in ({"schema": "x"}, {"venues": {}}, {"venues": {**volumes.document(book)["venues"], "OKX": {"BTC": {}}}}):
        path.write_text(json.dumps({**volumes.document(book), **change}))
        assert volumes.load(path) == {}


# ── Passe ───────────────────────────────────────────────────────────────────


class World:
    """Six exchanges simulés. ``FILL`` occupe ceux qui n'ont pas de rôle dans le test."""

    def __init__(self, store, **amounts):
        self.venues = {name: Venue(name, **amounts.get(name, {"FILL": 0})) for name in contract.VENUE_NAMES}
        self.store, self.now = store / "volumes.json", NOW

    def clients(self):
        quiet = {"clock": lambda: 0.0, "sleep": lambda _: None}
        return {name: collect.Client(venue, get=None, **quiet) for name, venue in self.venues.items()}

    def run(self, previous=None):
        for venue in self.venues.values():
            venue.calls.clear()
            venue.now = self.now
        return collect.run_pass(self.clients(), previous, self.store, now_ms=lambda: self.now)[0]

    def calls(self):
        return [call for venue in self.venues.values() for call in venue.calls]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path, OKX={"BTC": 480_000, "ETH": 700_000}, MEXC={"BTC": 480_000})


def classed(doc):
    return {r["base"]: r["multiple"] for r in doc["rows"] if r["rank"]}


def test_full_pass_then_price_only_pass(world):
    doc = world.run()
    assert classed(doc) == {"ETH": 7.0, "BTC": 4.8, "FILL": 0.0}
    btc = next(r for r in doc["rows"] if r["base"] == "BTC")
    assert (btc["volume_usdt"], [v["venue"] for v in btc["venues"]], btc["positions"]) == ("960000", ["MEXC", "OKX"], "BTC")
    world.now = NOW + 60_000
    world.venues["OKX"].price = "1.60"
    again = world.run(json.loads(json.dumps(doc)))
    assert world.calls() == ["prix"] * 6 and classed(again) == classed(doc)
    assert again["rows"][0]["price"] == {"value": "1.60", "observed_ms": NOW + 60_000}


def test_broken_contract_is_visible_then_recovers_alone(world):
    world.venues["OKX"].down = {"BTC"}
    doc = world.run()
    btc = next(r for r in doc["rows"] if r["base"] == "BTC")
    assert (btc["volume_usdt"], btc["left_out"][0]["reason"]) == ("480000", "FEED_INTERRUPTED")
    assert doc["coverage"]["read"] == 2 and doc["venues"][1]["read"] == 1
    world.venues["OKX"].down = set()
    healed = world.run(doc)
    assert not any("ETH" in call for call in world.calls()) and world.venues["GATE"].calls == ["prix"]
    assert next(r for r in healed["rows"] if r["base"] == "BTC")["volume_usdt"] == "960000"


def test_a_lost_exchange_is_named_and_the_others_still_rank(world):
    world.venues["OKX"].down = {"liste", "BTC", "ETH", "prix"}
    doc = world.run()
    assert doc["venues"][1] | {"ranked": 0} == {"venue": "OKX", "listed": False, "contracts": 0, "read": 0, "ranked": 0, "unclassified": 0}
    assert classed(doc) == {"BTC": 4.8, "FILL": 0.0}
    world.venues["OKX"].down = set()
    assert "ETH" in classed(world.run(doc))


def test_without_its_list_an_exchange_is_read_from_the_known_contracts(world):
    doc = world.run()
    world.now = NOW + contract.WINDOW_MS
    world.venues["OKX"].down = {"liste"}
    fresh = world.run(doc)
    assert fresh["venues"][1]["listed"] is False and fresh["venues"][1]["read"] == 2
    assert "ETH" in classed(fresh)


def test_minutes_come_from_the_next_exchange_when_the_first_has_a_hole(world):
    world.venues["OKX"].amounts["BTC"] = 480_000
    world.venues["MEXC"].holes = {S + 120}  # la minute manque sur MEXC, premier par l'ordre à volume égal
    btc = next(r for r in world.run()["rows"] if r["base"] == "BTC")
    assert btc["lead"]["venue"] == "OKX" and len(btc["venues"]) == 2
    world.venues["OKX"].holes = {S + 120}
    lost = next(r for r in world.run()["rows"] if r["base"] == "BTC")
    assert (lost["status"], lost["reason"]) == ("EXCLUDED", "WINDOW_INCOMPLETE")


def test_total_outage_publishes_nothing(world):
    for venue in world.venues.values():
        venue.down = {"liste"}
    with pytest.raises(collect.PassFailed):
        world.run()
    assert not world.store.exists()


def test_price_outage_keeps_the_old_price_with_its_old_time(world):
    doc = world.run()
    world.now = NOW + 60_000
    for venue in world.venues.values():
        venue.down = {"prix"}
    with pytest.raises(collect.PassFailed):
        world.run(doc)
    world.now = NOW + contract.WINDOW_MS
    fresh = world.run(doc)
    assert fresh["window"]["start_ms"] == END
    assert fresh["rows"][0]["price"] == {"value": "1.50", "observed_ms": NOW}


def test_late_pass_never_replaces_a_newer_window(world):
    doc = world.run()
    world.now -= contract.WINDOW_MS
    with pytest.raises(collect.PassFailed):
        world.run(doc)


def test_wrong_local_clock_is_refused_but_one_wrong_exchange_is_only_ignored(world):
    world.run()
    world.venues["OKX"].now = NOW - 120_000
    latest = collect._prices(world.clients(), lambda: NOW, optional=True)
    assert ("MEXC", "BTC") in latest and ("OKX", "BTC") not in latest
    for name, venue in world.venues.items():
        venue.now = NOW - (120_000 if name != "GATE" else 0)  # Gate ne date rien : son accord ne prouve rien
    with pytest.raises(collect.PassFailed, match="heure"):
        collect._prices(world.clients(), lambda: NOW, optional=True)


def test_kucoin_waits_before_calling_a_missing_candle_a_silence(world):
    slept = []
    clients = world.clients()
    world.venues["KUCOIN"].settle_ms = 60_000
    for name, client in clients.items():
        client._sleep = lambda s, name=name: slept.append((name, s))
    collect.run_pass(clients, None, world.store, now_ms=lambda: NOW)
    assert ("KUCOIN", 30.0) in slept and ("OKX", 0.0) in slept


def test_client_paces_retries_once_and_stops_at_its_budget():
    t, calls = [0.0], []

    def get(path):
        calls.append(t[0])
        raise OSError

    client = collect.Client(get=get, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    with pytest.raises(OSError):
        client.data("x")
    assert calls == [0.0, venues.VENUES["MEXC"].interval_s]
    t[0] = collect.PASS_BUDGET_S
    with pytest.raises(TimeoutError):
        client.data("x")
    assert len(calls) == 2


def one_pass(tmp_path, monkeypatch, *more):
    """Une passe complète par ``main`` ; renvoie le code et les appels faits aux exchanges."""
    world = World(tmp_path, OKX={"BTC": 480_000})
    monkeypatch.setattr(collect.time, "time_ns", lambda: NOW * 1_000_000)
    return collect.main(["--output", str(tmp_path / "radar.json"), *more], clients=world.clients()), world.calls()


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
        return collect.main(["--output", str(tmp_path / name), "--candles", str(folder)], clients={})

    def working(args, clients):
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
        assert collect.main(["--output", str(outputs[1]), "--candles", str(second)], clients={}) == 0
    assert "RADAR_PASS_SKIPPED" in capsys.readouterr().err


def test_without_candles_nothing_is_required_nor_created_for_them(tmp_path, monkeypatch):
    code, calls = one_pass(tmp_path, monkeypatch)
    assert code == 0 and calls
    assert {p.name for p in tmp_path.iterdir()} == {"radar.json", "volumes.json", ".radar.json.lock"}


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
