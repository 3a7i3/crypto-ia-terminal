"""EX-MKT-14 : volume en plus, propagation, cycle de vie."""

import json
import random
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from observability.operator_api import app as api_app
from observability.operator_api import market_signals_reader as reader
from observability.scanner_radar import collect, compute, signals, volumes
from observability.scanner_radar.contract import HISTORY_WINDOWS, WINDOW_MS

END = 2_000_000 * WINDOW_MS
SPAN = HISTORY_WINDOWS + 1


def _book(tail: dict) -> dict:
    """Un contrat par exchange : volume habituel, puis les derniers quarts d'heure donnés."""
    start = (END - WINDOW_MS) // 1000
    return {
        venue: {"A": {"start": start, "amounts": [usual] * (SPAN - len(last)) + last}} for venue, (usual, last) in tail.items()
    }


def _radar(book: dict, change=0.0) -> dict:
    parts = {
        (v, "A"): {"reason": None, "price": Decimal(1), "amounts": [Decimal(x) for x in e["A"]["amounts"]]} for v, e in book.items()
    }
    total, venues, _, reason = compute.add_up(parts)
    assert reason is None
    ratio = float(Decimal(total["volume_usdt"]) / Decimal(total["usual_usdt"]))
    row = {"symbol": "X_USDT", "status": "RANKED", "multiple": ratio, "change_pct": change, "venues": venues, **total}
    return {"window": {"start_ms": END - WINDOW_MS, "end_ms": END}, "rows": [row]}


def _asset(tail: dict) -> tuple[dict, dict]:
    book = _book(tail)
    doc = signals.validate(signals.publication(_radar(book), book))
    return doc["assets"]["X_USDT"], doc


def test_new_on_one_exchange():
    asset, doc = _asset({"OKX": ("20000", ["100000"]), "MEXC": ("10000", ["10000"])})
    assert Decimal(asset["excess_usdt"]) == 80000
    assert asset["spread"] == "ONE"
    assert asset["episode"]["phase"] == "NEW" and asset["episode"]["since_ms"] == END - WINDOW_MS
    assert doc["market"]["new"] == doc["market"]["unusual"] == 1


def test_propagation_keeps_each_start():
    asset, _ = _asset({"OKX": ("20000", ["90000", "90000", "90000"]), "MEXC": ("10000", ["10000", "10000", "50000"])})
    since = {v["venue"]: v["since_ms"] for v in asset["venues"]}
    assert asset["spread"] == "ALL"
    assert since == {"OKX": END - 3 * WINDOW_MS, "MEXC": END - WINDOW_MS}


def test_small_exchange_is_not_judged():
    asset, _ = _asset({"OKX": ("20000", ["100000"]), "GATE": ("10", ["900"])})
    assert asset["spread"] == "UNKNOWN"
    assert {v["venue"]: v["multiple"] for v in asset["venues"]}["GATE"] is None


def test_unknown_quarter_stays_unknown_and_start_is_not_claimed():
    assert signals.multiples([1.0] * (SPAN - 1) + [None])[-2:] == [1.0, None]
    episode = signals._episode([1.0, None, 5.0, 5.0], END)
    assert episode["quarters"] == 2 and episode["since_known"] is False


@pytest.mark.parametrize(
    "values, expected",
    [([3], "NEW"), ([3, 4], "RISING"), ([3, 3], "STEADY"), ([8, 4], "FADING"), ([8, 5], "STEADY"), ([20, 4, 5], "RISING")],
)
def test_phase(values, expected):
    assert signals.phase(values) == expected


def test_other_window_is_refused():
    book = _book({"OKX": ("20000", ["100000"])})
    row = {"symbol": "X_USDT", "status": "RANKED", "venues": [{"venue": "OKX", "contract": "A"}], "volume_usdt": "1", "usual_usdt": "1"}
    with pytest.raises(ValueError):
        signals.publication({"window": {"start_ms": END, "end_ms": END + WINDOW_MS}, "rows": [row]}, book)


def test_the_sliding_week_gives_the_rule_of_the_ranking():
    """Le dernier multiple recalculé est exactement celui du classement, et chaque semaine glissée celle relue entière."""
    draw = random.Random(14)
    amounts = [round(draw.lognormvariate(9, 1), 2) for _ in range(SPAN)]
    usual, _ = compute.habit([Decimal(str(v)) for v in amounts])
    assert signals.multiples(amounts)[-1] == pytest.approx(amounts[-1] / float(usual))
    for back in (1, 40, 95):
        assert signals.multiples(amounts)[-1 - back] == signals.multiples(amounts[:-back], 1)[-1]


def test_published_once_per_ranking_and_served_as_is(tmp_path, monkeypatch):
    book = _book({"OKX": ("20000", ["100000"])})
    radar, store = _radar(book), tmp_path / "volumes.json"
    monkeypatch.setattr(volumes, "load", lambda path: book)
    assert signals.publish(tmp_path, radar, store, collect.write) is True
    assert signals.publish(tmp_path, radar, store, collect.write) is False
    changed = {**radar, "rows": [{**radar["rows"][0], "change_pct": 1.0}]}
    assert signals.publish(tmp_path, changed, store, collect.write) is True

    client, url = TestClient(api_app.app), "/api/operator/v1/market/signals"
    monkeypatch.delenv(reader.PATH_ENV, raising=False)
    assert client.get(url).json() == {"error_code": "SIGNALS_NOT_CONFIGURED"}
    monkeypatch.setenv(reader.PATH_ENV, str(tmp_path / "contexte.json"))
    now = [END]
    monkeypatch.setattr(reader.time, "time_ns", lambda: now[0] * 1_000_000)
    answer = client.get(url)
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    assert answer.json() == json.loads((tmp_path / signals.NAME).read_bytes())
    now[0] = END + reader.REFUSE_AFTER_MS + 1
    assert client.get(url).json() == {"error_code": "SIGNALS_TOO_OLD"}
    (tmp_path / signals.NAME).write_text("{}")
    assert client.get(url).status_code == 503 and client.get(url).json() == {"error_code": "SIGNALS_INVALID"}
    (tmp_path / signals.NAME).unlink()
    assert client.get(url).json() == {"error_code": "SIGNALS_MISSING"}
    assert client.post(url).status_code == 405


@pytest.mark.parametrize("change", [{"rank_excess": 2}, {"spread": "MANY"}, {"history": []}, {"excess_usdt": "x"}, {"rank_recent": None}])
def test_contract_refuses(change):
    _, doc = _asset({"OKX": ("20000", ["100000"])})
    doc["assets"]["X_USDT"] |= change
    with pytest.raises(ValueError):
        signals.validate(doc)
