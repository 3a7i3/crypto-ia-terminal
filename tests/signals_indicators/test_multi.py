"""Jeu v2 : catégories, N plateformes, 5 unités de temps, Fibonacci v0, écarts à la médiane."""
from __future__ import annotations

import copy
import hashlib
import json
from decimal import Decimal as D

import pytest

from observability.signals_indicators.__main__ import main as cli
from observability.signals_indicators.multi import (
    BAR_INDICATORS_V2,
    CATEGORIES,
    NOT_COMPARED_V2,
    SNAPSHOT_INDICATORS,
    TIMEFRAMES_V2_MS,
    InputError,
    build_publication_v2,
    fibonacci,
    macd,
    roc_pct,
)
from observability.signals_indicators.publish import dumps
from observability.signals_indicators.synthetic_v2 import reference_input_v2

# Empreinte des octets publiés pour la fixture SYNTHÉTIQUE (code_sha="TEST").
# Toute modification d'une formule change cette empreinte : c'est une nouvelle version du jeu.
GOLDEN_SHA256 = "5bed64b5ee41232ce021478bf48d9b8367d3796bd5545a60b0837ca0d913bbff"


def _b(c, h=None, lo=None, i=0):
    c = D(c)
    return {"open_ms": i, "o": c, "h": D(h) if h else c, "l": D(lo) if lo else c, "c": c, "v": D(1)}


@pytest.fixture(scope="module")
def pub():
    return build_publication_v2(reference_input_v2(), code_sha="TEST")


# ── Catalogue ──────────────────────────────────────────────────────────────

def test_each_indicator_belongs_to_exactly_one_category():
    names = [n for c in CATEGORIES for n in c["indicators"]]
    assert len(names) == len(set(names))
    assert set(names) == set(BAR_INDICATORS_V2) | set(SNAPSHOT_INDICATORS)
    assert {c["id"] for c in CATEGORIES} >= {"force", "momentum", "fibonacci"}


def test_every_verified_series_publishes_every_bar_indicator(pub):
    for tf in TIMEFRAMES_V2_MS:
        for v, p in pub["timeframes"][tf]["venues"].items():
            if p["check"] == "VERIFIED":
                assert list(p["values"]) == list(BAR_INDICATORS_V2), (tf, v)


# ── Nouvelles formules ─────────────────────────────────────────────────────

def test_roc():
    bars = [_b("100")] + [_b("101")] * 9 + [_b("110")]
    assert roc_pct(bars) == D(10)
    assert roc_pct(bars[:5])["reason"] == "INSUFFICIENT_BARS"


def test_macd_matches_ema_definition():
    from observability.signals_indicators.indicators import ema_series
    closes = [D(100 + (i * 7) % 11) for i in range(60)]
    bars = [_b(str(c)) for c in closes]
    f, s = ema_series(closes, 12), ema_series(closes, 26)
    line = [a - b for a, b in zip(f[14:], s)]
    sig = ema_series(line, 9)
    m = macd(bars)
    assert m["macd_pct"] == line[-1] / closes[-1] * 100
    assert m["macd_hist_pct"] == (line[-1] - sig[-1]) / closes[-1] * 100
    assert macd(bars[:33])["macd_pct"] == {"state": "NOT_AVAILABLE", "reason": "INSUFFICIENT_BARS", "missing": 1}


def test_fibonacci_by_hand():
    # swing bas 100, haut 200 ; clôture 160 -> position 60 %, niveau le plus proche 61,8 %
    bars = [_b("150", "200", "100")] + [_b("150", "150", "150")] * 3 + [_b("160", "160", "160")]
    f = fibonacci(bars, window=5)
    assert f["fib_position_pct"] == D(60)
    assert f["fib_nearest_level"] == D("61.8")
    assert f["fib_level_dist_pct"] == (D(160) - D("161.8")) / D(160) * 100
    assert f["fib_range_pct"] == D(100)
    assert (f["fib_swing_high"], f["fib_swing_low"]) == (D(200), D(100))


def test_fibonacci_tie_goes_to_lower_level_and_short_series():
    bars = [_b("100", "200", "100")] + [_b("130.9", "130.9", "130.9")]  # 30,9 % : à égale distance de 23,6 et 38,2
    assert fibonacci(bars, window=2)["fib_nearest_level"] == D("23.6")
    assert fibonacci(bars, window=5)["fib_position_pct"]["reason"] == "INSUFFICIENT_BARS"


def test_fibonacci_flat_is_not_zero():
    f = fibonacci([_b("1")] * 5, window=5)
    assert f["fib_position_pct"] == {"state": "NOT_AVAILABLE", "reason": "FLAT_SERIES"}


# ── Vérification et états ──────────────────────────────────────────────────

def test_states_from_fixture(pub):
    assert pub["schema"] == "cat.signals.indicators.v2" and pub["status"] == "PARTIAL"
    assert pub["venues"]["binanceusdm_perp"]["check"] == "NOT_LISTED"
    assert "values" not in pub["venues"]["binanceusdm_perp"]
    stale = pub["timeframes"]["5m"]["venues"]["bitfinex_perp"]
    assert stale["check"] == "REJECTED" and stale["reason"] == "STALE_BARS" and "values" not in stale
    assert pub["timeframes"]["1h"]["venues"]["bitfinex_perp"]["check"] == "VERIFIED"
    assert pub["venues"]["kucoinfutures_perp"]["book"]["reason"] == "STALE_BOOK"
    assert pub["venues"]["kucoinfutures_perp"]["values"]["spread_bps"]["snapshot"]["reason"] == "BOOK_REJECTED"
    assert pub["venues"]["mexc_spot"]["values"]["funding_rate"]["snapshot"]["reason"] == "NOT_DEFINED_FOR_KIND"
    vw = pub["timeframes"]["1d"]["venues"]["okx_perp"]["values"]["vwap_session_dist_pct"]["closed"]
    assert vw["reason"] == "NOT_DEFINED_FOR_TIMEFRAME"


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def test_unknown_is_never_zero(pub):
    for cell in _walk(pub):
        if cell.get("state") == "NOT_AVAILABLE":
            assert "value" not in cell


def test_incoherent_venue_rejected_on_that_timeframe_only():
    doc = reference_input_v2()
    bars = doc["venues"]["gate_perp"]["timeframes"]["1h"]["bars"]
    bars[-1]["c"] = format(D(bars[-1]["c"]) * D("1.05"), "f")
    bars[-1]["h"] = format(max(D(bars[-1]["h"]), D(bars[-1]["c"])), "f")
    pub = build_publication_v2(doc)
    assert pub["timeframes"]["1h"]["venues"]["gate_perp"]["reason"] == "PRICE_INCOHERENT"
    assert pub["timeframes"]["15m"]["venues"]["gate_perp"]["check"] == "VERIFIED"
    assert "gate_perp" in pub["timeframes"]["1h"]["consensus"]["perp"]["rsi_14"]["vs_median"]
    assert pub["timeframes"]["1h"]["consensus"]["perp"]["rsi_14"]["vs_median"]["gate_perp"]["reason"] == "SIDE_MISSING"


# ── Écarts ─────────────────────────────────────────────────────────────────

def test_consensus_is_median_of_verified_venues(pub):
    g = pub["timeframes"]["1h"]["consensus"]
    assert set(g) == {"all", "spot", "perp"}
    assert g["all"]["rsi_14"]["venues_used"] == g["perp"]["rsi_14"]["venues_used"] + 1
    assert g["all"]["macd_pct"]["method"] == "MEDIAN_OF_VERIFIED_VENUES"
    assert g["spot"]["rsi_14"]["reason"] == "FEWER_THAN_TWO_VENUES"  # une seule plateforme spot
    perp = g["perp"]["rsi_14"]
    vals = {v: D(p["values"]["rsi_14"]["closed"]["value"])
            for v, p in pub["timeframes"]["1h"]["venues"].items()
            if p["check"] == "VERIFIED" and pub["venues"][v]["kind"] == "perp"}
    s = sorted(vals.values())
    med = s[len(s) // 2] if len(s) % 2 else (s[len(s) // 2 - 1] + s[len(s) // 2]) / 2
    assert perp["venues_used"] == len(vals) and D(perp["value"]) == med.quantize(D("1e-8"))
    for v, x in vals.items():
        assert D(perp["vs_median"][v]["value"]) == (x - med).quantize(D("1e-8"))
    for name in NOT_COMPARED_V2:
        assert name not in g["perp"]
    assert "funding_rate" not in pub["snapshot_consensus"]["spot"]
    assert "funding_rate" not in pub["snapshot_consensus"]["all"]


# ── Enveloppe, déterminisme, CLI ───────────────────────────────────────────

@pytest.mark.parametrize("mutate", [
    lambda d: d.update(schema="cat.signals.input.v1"),
    lambda d: d.update(base="DO-GE"),
    lambda d: d.update(venues={}),
    lambda d: d["venues"].update({"Bad Id": {"kind": "perp", "exchange": "x1"}}),
    lambda d: d["venues"]["okx_perp"].update(kind="option"),
    lambda d: d["venues"]["okx_perp"]["timeframes"].update({"2h": {}}),
])
def test_envelope_rejected(mutate):
    doc = reference_input_v2()
    mutate(doc)
    with pytest.raises(InputError):
        build_publication_v2(doc)


def test_deterministic_and_input_untouched():
    doc = reference_input_v2()
    before = copy.deepcopy(doc)
    a = dumps(build_publication_v2(doc, code_sha="TEST"))
    assert doc == before
    assert a == dumps(build_publication_v2(reference_input_v2(), code_sha="TEST"))


def test_golden():
    got = hashlib.sha256(dumps(build_publication_v2(reference_input_v2(), code_sha="TEST"))).hexdigest()
    assert got == GOLDEN_SHA256


def test_cli_dispatches_v2(tmp_path):
    src, out = tmp_path / "in.json", tmp_path / "out.json"
    src.write_text(json.dumps(reference_input_v2()), encoding="utf-8")
    assert cli(["--input", str(src), "--output", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["schema"] == "cat.signals.indicators.v2"
