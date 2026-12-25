"""
EX-MKT-03, lot 1 : lecteurs du LMI (C1 a C5).

Un sens inconnu n'est jamais une vente ; une liquidite indisponible ne produit
ni zero, ni classement, dans aucun chemin de lecture.
"""

from __future__ import annotations

import json

import pytest

from market_data.connectors.hyperliquid import HyperliquidConnector
from market_data.models import (
    MarketEvent,
    NormalizedCoverage,
    NormalizedOrderBook,
    NormalizedTrade,
)
from market_data.stream import MultiExchangeStream
from observability.market_microstructure_snapshot import build_microstructure_snapshot
from trade_analysis.flow_analyzer import FlowAnalyzer
from trade_analysis.integrations.dashboard_adapter import (
    lmi_events,
    lmi_status,
    lmi_symbol,
    lmi_table,
)
from trade_analysis.integrations.radar_adapter import (
    format_lmi_message,
    format_lmi_overview,
)
from trade_analysis.liquidity_tracker import LiquidityTracker
from trade_analysis.lmi_engine import LMIEngine
from trade_analysis.observatory import LiveStateStore

T0 = 1_700_000_000_000


def _trade(ts, size=1.0, side="buy", price=100.0) -> NormalizedTrade:
    return NormalizedTrade("mexc", "BTCUSDT", ts, price, size, side)


def _book(ts, bid=10.0, ask=10.0, **changes) -> NormalizedOrderBook:
    fields = dict(status="VALID", epoch=1)
    fields.update(changes)
    return NormalizedOrderBook(
        "mexc",
        "BTCUSDT",
        ts,
        [(99.0, bid), (98.0, 5.0)],
        [(101.0, ask), (102.0, 5.0)],
        **fields,
    )


def _engine() -> LMIEngine:
    return LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=100)


def _run(engine, items):
    """Injecte transactions et carnets ; rend le dernier champ emis."""
    last = None
    for item in items:
        wrap = (
            MarketEvent.from_trade
            if isinstance(item, NormalizedTrade)
            else MarketEvent.from_orderbook
        )
        last = engine.process_event(wrap(item)) or last
    return last


def _busy(start, side="buy", n=30, step=100, size=20.0):
    """Assez de volume pour sortir de l'etat QUIET (5 000 USD)."""
    return [_trade(start + i * step, size, side) for i in range(n)]


# --------------------------------------------------------------------------


def test_c1_volume_inconnu_jamais_compte_en_vente():
    flow = FlowAnalyzer(window_ms=10_000)
    for i in range(2):
        flow.update(_trade(T0 + i, 1.0, "unknown"))
    out = flow._build_snapshot(T0 + 1)
    assert (out.buy_volume_usd, out.sell_volume_usd) == (0.0, 0.0)
    assert out.unknown_volume_usd == 200.0
    assert out.total_volume_usd == 200.0
    assert out.dominant_side == "unknown"
    assert out.pressure_ratio is None and out.net_flow_usd is None
    assert (out.pressure_ratio_min, out.pressure_ratio_max) == (0.0, 1.0)
    assert flow.current_buy_pressure is None
    assert flow._current_bucket.sell_usd == 0.0  # acceleration vendeuse intacte


@pytest.mark.parametrize(
    "buy,sell,unknown,expected",
    [
        (9, 1, 0, "buy"),
        (9, 1, 2, "buy"),  # 9/12 : achat quoi que soit l'inconnu
        (6, 4, 5, "unknown"),  # l'inconnu peut renverser le cote
        (1, 9, 1, "sell"),
        (5, 5, 0, "neutral"),
    ],
)
def test_c1_dominante_seulement_si_l_inconnu_ne_peut_la_renverser(
    buy, sell, unknown, expected
):
    flow = FlowAnalyzer(window_ms=10_000)
    for side, size in (("buy", buy), ("sell", sell), ("unknown", unknown)):
        if size:
            flow.update(_trade(T0, float(size), side))
    out = flow._build_snapshot(T0)
    assert out.dominant_side == expected


def test_c2_execution_inconnue_non_imputee():
    tracker = LiquidityTracker()
    tracker.on_book(_book(T0))
    tracker.on_trade(_trade(T0 + 10, 2.0, "unknown", 99.0))
    out = tracker.on_book(_book(T0 + 20, bid=8.0))
    assert (out.bid_consumed_usd, out.ask_consumed_usd) == (0.0, 0.0)
    assert out.unknown_consumed_usd == 198.0
    assert out.cancellation_rate_bid is None and out.cancellation_rate_ask is None


def test_c4_aucune_difference_entre_carnets_non_comparables():
    tracker = LiquidityTracker()
    assert tracker.on_book(_book(T0)) is None
    assert tracker.on_book(_book(T0 + 1, status="VERSION_GAP")) is None
    assert tracker.on_book(_book(T0 + 2, bid=1.0)) is None  # rien avant la rupture
    assert tracker.on_book(_book(T0 + 3, bid=2.0, epoch=2)) is None
    assert tracker.on_book(_book(T0 + 4, epoch=2, is_snapshot=False)) is None
    assert tracker.on_book(_book(T0 + 5, epoch=2)) is None
    assert tracker.on_book(_book(T0 + 6, epoch=2)) is not None


@pytest.mark.parametrize(
    "books",
    [
        [],
        [_book(T0)],
        [_book(T0), _book(T0 + 1, status="VERSION_GAP")],
        [_book(T0, is_snapshot=False), _book(T0 + 1, is_snapshot=False)],
        [_book(T0 - 60_000), _book(T0 - 59_000)],  # perime
    ],
    ids=["absent", "un_seul", "trou", "increments", "perime"],
)
def test_c4_sans_liquidite_aucun_classement(books):
    engine = _engine()
    field = _run(engine, books + _busy(T0 + 10))
    assert field.liquidity is None
    assert field.state is None and field.state_confidence is None
    assert engine.last_state is None  # chemin de calcul secondaire
    doc = json.loads(json.dumps(field.as_dict()))
    assert doc["contract"] == "lmi/2"
    assert doc["liquidity"] is None and doc["state"] is None


def test_c4_avec_liquidite_le_classement_reste():
    engine = _engine()
    trades = _busy(T0 + 10)
    items = [_book(T0), *trades[:15], _book(T0 + 1_500, ask=4.0), *trades[15:]]
    field = _run(engine, items)
    assert field.liquidity is not None
    assert field.state is not None
    assert engine.last_state == field.state


def test_c4_la_liquidite_expire_entre_deux_mesures():
    engine = _engine()
    _run(engine, [_book(T0), _trade(T0 + 5), _book(T0 + 10)])
    assert _run(engine, _busy(T0 + 200, n=2)).liquidity is not None
    assert _run(engine, _busy(T0 + 6_000, n=30)).liquidity is None
    assert engine.last_state is None


def test_quiet_ne_depend_que_du_volume():
    field = _run(_engine(), [_trade(T0 + i * 100, 0.1) for i in range(5)])
    assert field.state.value == "quiet" and field.liquidity is None


def test_transaction_sans_heure_ou_sans_taille_comptee_a_part():
    engine = _engine()
    _run(engine, [_trade(None), _trade(T0, None)])
    assert engine.skipped_trades == 2


# --------------------------------------------------------------------------
# Tableau de bord et messages
# --------------------------------------------------------------------------


@pytest.fixture
def sidecar(tmp_path):
    """Sidecar ecrit par le vrai magasin d'etat, liquidite indisponible."""
    trades = _busy(T0) + [_trade(T0 + 3_100, 5.0, "unknown")]
    field = _run(_engine(), trades)
    path = tmp_path / "lmi_live_state.json"
    store = LiveStateStore(path)
    store.set_watchlist(["BTCUSDT"])
    store.update(field)
    store.flush()
    return path


def test_tableau_de_bord_ne_classe_pas_sans_liquidite(sidecar):
    row = lmi_table(sidecar)["data"][0]
    assert row["state"] is None and row["state_confidence"] is None
    assert row["liquidity_status"] == "UNAVAILABLE"
    assert row["buy_pressure"] is None and row["sell_pressure"] is None
    detail = lmi_symbol("BTCUSDT", sidecar)
    assert detail["summary"]["executed_unknown_usd"] == 500
    assert detail["liquidity"]["status"] == "UNAVAILABLE"
    assert detail["liquidity"]["consumed_usd"] is None
    assert detail["liquidity"]["cancellation_rate_bid"] is None
    assert lmi_events(sidecar, min_confidence=0.0)["data"] == []
    lmi_status(sidecar)
    text = format_lmi_message("BTCUSDT", sidecar)
    assert "indisponible" in text and "NON DETERMINE" in text
    assert "NON DETERMINE" in format_lmi_overview(sidecar)


def test_projection_operateur_garde_l_inconnu(sidecar):
    doc = build_microstructure_snapshot(sidecar)
    row = next(r for r in doc["rows"] if r["symbol"] == "BTCUSDT")
    assert row["state"] is None and row["notable"] is None
    assert row["buy_flow_usd"] is None and row["sell_flow_usd"] is None


# --------------------------------------------------------------------------
# Autre connecteur et faits de collecte
# --------------------------------------------------------------------------


def test_c5_hyperliquid_sens_inconnu():
    conn = HyperliquidConnector()
    rows = [
        {"px": "100", "sz": "1", "side": s, "time": T0 + i, "tid": i}
        for i, s in enumerate(["B", "A", "Z", None])
    ]
    conn._post = lambda *_a, **_k: rows
    sides = [t.side for t in conn.fetch_trades("BTCUSDT")]
    assert sorted(sides) == ["buy", "sell", "unknown", "unknown"]


def test_un_ping_n_est_pas_une_activite_de_marche():
    import asyncio

    class Conn:
        exchange_name = "mexc"
        coverage_sink = None

        async def stream_trades(self, symbol):
            self.coverage_sink(
                NormalizedCoverage("mexc", symbol, T0, "ALIVE", channel="trade")
            )
            yield _trade(T0)
            await asyncio.sleep(3600)

    async def run():
        stream = MultiExchangeStream().add_connector(Conn())
        got = []
        async for event in stream.stream_live("BTCUSDT", ["trade", "coverage"]):
            got.append(event.event_type)
            if len(got) == 2:
                return got

    assert asyncio.run(run()) == ["coverage", "trade"]


def test_evenement_exige_un_etat(tmp_path):
    """Une confiance sans etat, venue d'un autre producteur, n'est pas un evenement."""
    path = tmp_path / "etat.json"
    state = {"state": None, "state_confidence": 0.9, "age_ms": 0}
    path.write_text(json.dumps({"symbols": {"BTCUSDT": state}}))
    assert lmi_events(path, min_confidence=0.0)["data"] == []
