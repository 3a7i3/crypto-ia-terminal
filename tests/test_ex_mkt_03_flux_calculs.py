"""EX-MKT-03, lot 2 : calculs de flux (A1 a A7, F1, F7 a F9, D1, D2)."""

from __future__ import annotations

import random
from decimal import Decimal

import pytest

from market_data.metrics.coverage import CoverageTracker
from market_data.metrics.flow import (
    NO_THRESHOLD,
    AbsorptionTracker,
    CumulativeDeltaTracker,
    DeltaWindow,
    PersistenceTracker,
    SweepDetector,
    VolumeSums,
    WindowGrid,
)
from market_data.models import (
    NormalizedCoverage,
    NormalizedOrderBook,
    NormalizedTrade,
)


def _t(ts, price=100.0, size=1.0, side="buy", **extra) -> NormalizedTrade:
    return NormalizedTrade("mexc", "BTCUSDT", ts, price, size, side, **extra)


# --------------------------------------------------------------------------
# Fenetres
# --------------------------------------------------------------------------


def test_a1_f9_fenetres_exactes_et_fin_de_fichier():
    grid = WindowGrid(5_000)
    closed = []
    for trade in (
        _t(0, size=20.0),
        _t(4_999, size=30.0),
        _t(5_000, size=70.0),  # ouvre la deuxieme fenetre, n'appartient pas a la 1re
        _t(10_000, size=80.0),
    ):
        closed += grid.update(trade)
    assert [(w.start_ms, w.end_ms, float(w.sums.value())) for w in closed] == [
        (0, 5_000, 5_000.0),
        (5_000, 10_000, 7_000.0),
    ]
    assert [w.last_trade_ms for w in closed] == [4_999, 5_000]
    assert [w.detected_at_ms for w in closed] == [5_000, 10_000]
    tail = grid.flush()
    assert float(tail.sums.value()) == 8_000.0
    assert (tail.partial, tail.partial_reason) == (True, "OPEN_AT_END")
    assert grid.flush() is None


def test_a1_grille_independante_de_la_premiere_transaction():
    a, b = WindowGrid(5_000), WindowGrid(5_000)
    trades = [_t(ts) for ts in range(1_200, 22_000, 700)]
    full = [w for t in trades for w in a.update(t)]
    late = [w for t in trades[5:] for w in b.update(t)]
    assert full[0].partial_reason == "OPEN_AT_START"
    assert [w.start_ms for w in full][-3:] == [w.start_ms for w in late][-3:]


def test_a1_une_fenetre_partielle_n_est_jamais_qualifiee():
    tracker = AbsorptionTracker(5_000, min_volume_usd=1.0)
    events = [tracker.update(_t(ts)) for ts in (1_000, 5_000, 10_000)]
    assert events[1] is None  # [0, 5000) a commence avant l'observation
    assert events[2].start_ms == 5_000


def test_a1_fenetres_vides_resumees():
    grid = WindowGrid(5_000)
    grid.update(_t(1_000))
    first, empty = grid.update(_t(31_000))
    assert (empty.start_ms, empty.end_ms, empty.windows) == (5_000, 30_000, 5)
    assert empty.n_trades == 0
    assert empty.as_dict()["volume"] is None  # absence, pas un volume nul
    assert empty.net_move_bps is None


def test_a2_aller_retour_n_est_pas_immobile():
    grid = WindowGrid(5_000)
    for ts, price in ((0, 100.0), (1_000, 106.0), (2_000, 100.0)):
        grid.update(_t(ts, price))
    window = grid.update(_t(5_000))[0]
    assert window.net_move_bps == 0.0
    assert window.excursion_bps == 600.0

    tracker = AbsorptionTracker(5_000, min_volume_usd=1.0, max_price_move_bps=5.0)
    events = [
        tracker.update(_t(ts, p))
        for ts, p in ((0, 100.0), (1_000, 106.0), (2_000, 100.0), (5_000, 100.0))
    ]
    assert events == [None] * 4


@pytest.mark.parametrize(
    "volumes,expected",
    [
        ({"buy": 5, "sell": 5}, None),  # egalite : ni achat ni vente
        ({"buy": 6, "sell": 1, "unknown": 9}, None),
        ({"buy": 9, "sell": 1, "unknown": 2}, ("buy", "ask")),
        ({"buy": 1, "sell": 9}, ("sell", "bid")),
    ],
)
def test_a2_cotes_agresseur_et_passif(volumes, expected):
    tracker = AbsorptionTracker(5_000, min_volume_usd=1.0)
    for i, (side, size) in enumerate(volumes.items()):
        tracker.update(_t(i, size=float(size), side=side))
    event = tracker.update(_t(5_000))
    if expected is None:
        assert event is None
        return
    assert (event.side, event.passive_side) == expected
    assert event.qualification == "CANDIDATE"
    assert (event.timestamp_ms, event.detected_at_ms) == (len(volumes) - 1, 5_000)


# --------------------------------------------------------------------------
# Delta
# --------------------------------------------------------------------------


def test_a3_l_inconnu_borne_le_delta():
    window = DeltaWindow(60_000)
    for ts, (size, side) in enumerate(((7.0, "buy"), (3.0, "sell"), (2.0, "unknown"))):
        window.update(_t(ts, size=size, side=side))
    assert (window.buy_volume, window.sell_volume, window.unknown_volume) == (7, 3, 2)
    assert window.total_volume == 12
    assert window.delta is None and window.delta_pct is None
    assert window.delta_bounds == (2.0, 6.0)


def test_a3_une_transaction_sans_heure_ou_sans_taille_reste_dehors():
    cvd = CumulativeDeltaTracker([60_000])
    for trade in (_t(None), _t(0, size=None), _t(0)):
        cvd.update(trade)
    assert cvd.windows[60_000].n_trades == 1
    assert cvd.session_delta == 1.0


def test_sommes_exactes_apres_eviction():
    """Ajouts et retraits ne laissent aucun residu, contrairement aux flottants."""
    window = DeltaWindow(1_000)
    rng = random.Random(1)
    for ts in range(0, 200_000, 40):
        window.update(_t(ts, size=rng.choice((0.1, 0.2, 0.0003)), side="buy"))
    window.update(_t(500_000, size=0.3, side="sell"))
    assert window.sums.volume("buy") == 0
    assert window.sums.volume() == Decimal("0.3")


def test_fenetre_glissante_ouverte_a_gauche():
    window = DeltaWindow(1_000)
    for ts in (0, 1_000):
        window.update(_t(ts))
    assert window.n_trades == 1  # (0, 1000]
    window.update(_t(500, size=4.0))  # retardataire encore dans la fenetre
    assert window.total_volume == 5.0
    window.update(_t(1_500))
    assert window.total_volume == 2.0


def test_d2_auto_transactions_conservees():
    sums = VolumeSums()
    for size, flag in ((1.1, True), (2.2, False), (3.3, None)):
        sums.add(_t(0, size=size, self_trade=flag))
    out = {k: Decimal(v) for k, v in sums.as_dict().items()}
    assert out["total"] == Decimal("6.6")
    assert (
        out["self_trade"] + out["not_self_trade"] + out["self_trade_unknown"]
        == out["total"]
    )
    assert out["total_excluding_self_trade"] == Decimal("5.5")


# --------------------------------------------------------------------------
# Detecteurs
# --------------------------------------------------------------------------


def test_d1_sans_seuil_les_detecteurs_sont_desactives():
    absorption, sweep, walls = (
        AbsorptionTracker(),
        SweepDetector(),
        PersistenceTracker(),
    )
    closed = 0
    for i in range(200):
        trade = _t(i * 100, 100.0 + i, 1e6)
        assert absorption.update(trade) is None
        closed += len(absorption.closed_windows)
        assert sweep.update(trade) is None
    assert walls.update(_wall_book(0)) == [] and walls.active_wall_count == 0
    assert closed == 3  # les mesures descriptives continuent
    for detector in (absorption, sweep, walls):
        assert detector.disabled_reason == NO_THRESHOLD


@pytest.mark.parametrize(
    "side,extra,end,expected",
    [
        ("buy", None, 101.0, "buy"),
        ("sell", None, 99.0, "sell"),
        ("sell", None, 101.0, "non_directional"),  # volume et prix se contredisent
        ("buy", "unknown", 101.0, "non_directional"),  # l'inconnu peut renverser
    ],
)
def test_f1_cote_du_balayage_accorde_au_prix(side, extra, end, expected):
    sweep = SweepDetector(min_volume_usd=100.0, min_move_bps=5.0)
    trades = [_t(0, 100.0, 5.0, side), _t(100, end, 5.0, extra or side)]
    event = [sweep.update(t) for t in trades][-1]
    assert event.side == expected
    assert event.detected_at_ms == event.timestamp_ms == 100


# --------------------------------------------------------------------------
# Murs
# --------------------------------------------------------------------------


def _wall_book(ts, walls=((95.0, 50.0),), low=90.0, **changes) -> NormalizedOrderBook:
    """Dix achats de 1 unite, un ou plusieurs murs, une vente."""
    bids = {100.0 - i * (100.0 - low) / 9: 1.0 for i in range(10)}
    bids.update({p: q for p, q in walls})
    fields = dict(status="VALID", epoch=1)
    fields.update(changes)
    return NormalizedOrderBook(
        "mexc",
        "BTCUSDT",
        ts,
        sorted(bids.items(), reverse=True),
        [(101.0, 1.0)],
        **fields,
    )


def _gone(fills=(), *, after=(), feed=True, **book):
    """Mur vu a 0, disparu a 1 000, ferme a 5 000. Rend le cycle de vie."""
    tracker = PersistenceTracker(min_wall_usd=1_000.0, max_gap_ms=2_000)
    tracker.update(_wall_book(0))
    assert tracker.active_wall_count == 1
    if feed:
        tracker.on_trade(_t(1, 100.0, 1.0, "sell"))  # flux present, autre prix
    for ts, size, side in fills:
        tracker.on_trade(_t(ts, 95.0, size, side))
    assert tracker.update(_wall_book(1_000, after, **book)) == []
    assert (tracker.active_wall_count, tracker.pending_wall_count) == (0, 1)
    closed = tracker.update(_wall_book(5_000, after, **book))
    assert len(closed) == 1 and tracker.pending_wall_count == 0
    return closed[0]


@pytest.mark.parametrize(
    "case,fate,reason",
    [
        (dict(), "withdrawal_observed", ""),
        (dict(fills=[(500, 20.0, "sell")]), "partial_execution_compatible", ""),
        (dict(fills=[(500, 50.0, "sell")]), "execution_compatible", ""),
        (dict(fills=[(500, 50.0, "unknown")]), "execution_compatible", ""),
        # Un achat agresseur n'execute pas un mur d'achat ; hors intervalle non plus.
        (dict(fills=[(500, 50.0, "buy")]), "withdrawal_observed", ""),
        (dict(fills=[(1_500, 50.0, "sell")]), "withdrawal_observed", ""),
        (dict(feed=False), "undetermined", "NO_TRADE_FEED"),
        (dict(low=97.0), "undetermined", "INSUFFICIENT_DEPTH"),
        (dict(status="UNATTESTED"), "undetermined", "CONTINUITY_NOT_ATTESTED"),
    ],
)
def test_a7_f8_destin_d_un_mur_disparu(case, fate, reason):
    wall = _gone(**case)
    assert (wall.fate, wall.reason) == (fate, reason)
    assert wall.attribution == "NOT_DEMONSTRATED"
    assert wall.detected_at_ms == 5_000 and wall.last_seen_ms == 0


@pytest.mark.parametrize("rupture", [dict(epoch=2), dict(status="VERSION_GAP")])
def test_a7_perte_de_sequence(rupture):
    tracker = PersistenceTracker(min_wall_usd=1_000.0)
    tracker.update(_wall_book(0))
    closed = tracker.update(_wall_book(100, **rupture))
    assert [(w.fate, w.reason) for w in closed] == [("undetermined", "SEQUENCE_LOSS")]


def test_a7_reconstitution_mesuree():
    tracker = PersistenceTracker(min_wall_usd=1_000.0, max_gap_ms=0)
    tracker.update(_wall_book(0))
    tracker.on_trade(_t(50, 95.0, 30.0, "sell"))
    tracker.update(_wall_book(100))  # 50 - 30 + 30 reapparus
    closed = tracker.update(_wall_book(200, walls=()))
    assert closed[0].replenished == 30.0


def test_f7_deplacement_candidat_dans_la_tolerance():
    tracker = PersistenceTracker(min_wall_usd=1_000.0, price_tolerance_bps=20.0)
    tracker.update(_wall_book(0))
    tracker.update(_wall_book(100, walls=((95.1, 50.0),)))  # 10,5 pb
    assert (tracker.active_wall_count, tracker.pending_wall_count) == (1, 0)
    wall = tracker.break_sequence(200, "TEST")[0]
    assert wall.migration_candidate is True
    assert (wall.initial_price, wall.final_price) == (95.0, 95.1)
    assert wall.fate == "undetermined"


def test_f7_deux_candidats_restent_ambigus():
    tracker = PersistenceTracker(
        min_wall_usd=1_000.0, price_tolerance_bps=20.0, max_gap_ms=0
    )
    tracker.on_trade(_t(0))
    tracker.update(_wall_book(0))
    closed = tracker.update(_wall_book(100, walls=((94.9, 50.0), (95.1, 50.0))))
    assert [(w.fate, w.reason) for w in closed] == [("undetermined", "AMBIGUOUS_MATCH")]
    assert closed[0].migration_candidate is False
    assert tracker.active_wall_count == 2


def test_f7_hors_tolerance_aucun_rattachement():
    tracker = PersistenceTracker(min_wall_usd=1_000.0, price_tolerance_bps=5.0)
    tracker.update(_wall_book(0))
    tracker.update(_wall_book(100, walls=((95.1, 50.0),)))
    assert (tracker.active_wall_count, tracker.pending_wall_count) == (1, 1)


# --------------------------------------------------------------------------
# Couverture : cinq faits distincts
# --------------------------------------------------------------------------


def _fact(ts, kind, reason="", channel="trade") -> NormalizedCoverage:
    return NormalizedCoverage("mexc", "BTCUSDT", ts, kind, channel, reason)


def _covered(*facts) -> CoverageTracker:
    tracker = CoverageTracker()
    for fact in facts:
        tracker.on_fact(fact)
    return tracker


def test_un_ping_ne_certifie_jamais_l_exhaustivite():
    pings = [_fact(ts, "ALIVE") for ts in range(15_000, 120_001, 15_000)]
    state = _covered(_fact(0, "SUBSCRIBED"), *pings)
    out = state.as_dict(120_000)
    assert out["connection"] == "ALIVE"
    assert out["subscription"] == "CONFIRMED"
    assert out["trade_exhaustiveness"] == "NOT_ATTESTED"
    assert out["book_continuity"] == "UNKNOWN"
    assert state.status(0, 100_000, 0) == "NO_TRADE_RECEIVED_ON_LIVE_CONNECTION"
    assert state.status(0, 100_000, 3) == "OBSERVED"


def test_un_ping_sans_abonnement_confirme_ne_prouve_rien():
    state = _covered(_fact(0, "CONNECTED"), _fact(10_000, "ALIVE"))
    assert state.as_dict()["subscription"] == "UNKNOWN"
    assert state.status(0, 10_000, 0) == "SILENCE_NOT_ATTESTED"


def test_silences_distincts():
    subscribed = _fact(0, "SUBSCRIBED")
    live = [_fact(ts, "ALIVE") for ts in range(15_000, 90_001, 15_000)]
    assert CoverageTracker().status(0, 60_000, 0) == "SILENCE_NOT_ATTESTED"
    assert (
        _covered(subscribed, _fact(90_000, "ALIVE")).status(0, 60_000, 0)
        == "SILENCE_NOT_ATTESTED"  # 90 s sans signe de vie
    )
    assert (
        _covered(subscribed, *live, _fact(95_000, "LOSS", "UNREADABLE_MESSAGE")).status(
            0, 96_000, 0
        )
        == "LOSS_DEMONSTRATED"
    )
    lost = _covered(
        subscribed,
        _fact(20_000, "DISCONNECTED", "RECV_TIMEOUT"),
        _fact(50_000, "SUBSCRIBED"),
    )
    assert lost.status(0, 60_000, 0) == "CONNECTION_LOST"
    ended = _covered(subscribed, _fact(20_000, "DISCONNECTED"))
    assert ended.as_dict()["connection"] == "LOST"
    # Une deconnexion n'est pas la preuve qu'une transaction a ete perdue.
    assert lost.as_dict()["trade_exhaustiveness"] == "NOT_ATTESTED"


def test_la_continuite_du_carnet_ne_dit_rien_des_transactions():
    state = _covered(
        _fact(0, "SUBSCRIBED", channel="orderbook"),
        _fact(1, "BOOK_SYNCED", channel="orderbook"),
    )
    out = state.as_dict()
    assert out["book_continuity"] == "CONTIGUOUS"
    assert (out["connection"], out["subscription"]) == ("UNKNOWN", "UNKNOWN")
    state.on_fact(_fact(2, "BOOK_BROKEN", "VERSION_GAP", "orderbook"))
    assert state.as_dict()["book_continuity"] == "BROKEN:VERSION_GAP"
    assert state.as_dict()["loss"]["count"] == 0


def test_transactions_sans_temoin_de_connexion():
    state = CoverageTracker()
    state.on_trade(1_000)
    out = state.as_dict()
    assert out["subscription"] == "INFERRED_FROM_TRADES"
    assert out["connection"] == "UNKNOWN"
    assert state.status(0, 5_000, 1) == "OBSERVED_CONTINUITY_NOT_ATTESTED"
