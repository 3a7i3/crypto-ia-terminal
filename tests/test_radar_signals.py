"""EX-MKT-14 : volume en plus, propagation, cycle de vie."""

from decimal import Decimal

import pytest

from observability.scanner_radar import compute, signals
from observability.scanner_radar.contract import HISTORY_WINDOWS, WINDOW_MS

END = 2_000_000 * WINDOW_MS
SPAN = HISTORY_WINDOWS + 1


def _book(tail: dict) -> dict:
    """Un contrat par exchange : volume habituel, puis les derniers quarts d'heure donnés."""
    start = (END - WINDOW_MS) // 1000
    return {
        venue: {"A": {"start": start, "amounts": [usual] * (SPAN - len(last)) + last}} for venue, (usual, last) in tail.items()
    }


def _asset(tail: dict, change=0.0) -> tuple[dict, dict]:
    book = _book(tail)
    parts = {
        (v, "A"): {"reason": None, "price": Decimal(1), "amounts": [Decimal(x) for x in e["A"]["amounts"]]} for v, e in book.items()
    }
    total, venues, _, reason = compute.add_up(parts)
    assert reason is None
    row = {"symbol": "X_USDT", "status": "RANKED", "change_pct": change, "venues": venues, **total}
    doc = signals.publication({"window": {"start_ms": END - WINDOW_MS, "end_ms": END}, "rows": [row]}, book)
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
    assert signals.multiple_at([Decimal(1)] * (SPAN - 1) + [None], 0) is None
    episode = signals._episode([Decimal(1), None, Decimal(5), Decimal(5)], END)
    assert episode["quarters"] == 2 and episode["since_known"] is False


@pytest.mark.parametrize(
    "values, expected",
    [([3], "NEW"), ([3, 4], "RISING"), ([3, 3], "STEADY"), ([8, 4], "FADING"), ([8, 5], "STEADY"), ([20, 4, 5], "RISING")],
)
def test_phase(values, expected):
    assert signals.phase([Decimal(v) for v in values]) == expected


def test_other_window_is_refused():
    book = _book({"OKX": ("20000", ["100000"])})
    row = {"symbol": "X_USDT", "status": "RANKED", "venues": [{"venue": "OKX", "contract": "A"}]}
    with pytest.raises(ValueError):
        signals.publication({"window": {"start_ms": END, "end_ms": END + WINDOW_MS}, "rows": [row]}, book)
