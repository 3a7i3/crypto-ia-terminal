"""
EX-MKT-03 R3 : ce qu'une donnee douteuse retire, a qui et pour combien de temps.

References GPT-06 (la qualification dependait de la cadence de publication),
GPT-07 (conversions inconnues ou refusees restees qualifiees), GPT-08 (fiches de
contrat lues apres l'evenement), R3-a a R3-d et R3-GPT-A a R3-GPT-C.

Les cadences sont comparees transaction par transaction, par identifiant : deux
transactions de la meme milliseconde sont deux coupures differentes.
"""

from __future__ import annotations

import dataclasses
from unittest.mock import patch

import pytest

import market_data.connectors.mexc as mexc
from market_data import quality
from market_data.metrics.flow import FlowSnapshot
from market_data.models import MarketEvent
from tests.test_ex_mkt_03_flux_connecteur import (  # noqa: F401 (conn : fixture)
    T0,
    _deal,
    conn,
)
from tests.test_ex_mkt_03_flux_r2_lecture import (  # noqa: F401 (replay : fixture)
    UNPROVEN,
    UNSAID,
    H,
    book,
    event,
    fact,
    replay,
    trade,
)
from trade_analysis.lmi_engine import LMIEngine
from trade_analysis.observatory import LiveStateStore

Q, D, N = quality.QUALIFIED, quality.DESCRIPTIVE, quality.NOT_QUALIFIED
OFF = quality.UNAVAILABLE
WALL = [(99.0, 1000.0), (98.0, 1.0), (97.0, 1.0)]
FLAT = [(99.0, 1.0), (98.0, 1.0), (97.0, 1.0)]
LATER = dict(contract_fetched_at_ms=H + 10**9)
UNDATED = dict(contract_fetched_at_ms=None)
DEGRADED = dict(conversion="DEGRADED", contract_source="fallback")
REFUSED = dict(UNPROVEN, conversion="REFUSED:NO_MULTIPLIER", contract_source="unknown")
OPTIONS = dict(
    wall_min_usd=5_000.0,
    absorption_min_vol_usd=1e12,
    sweep_min_vol_usd=1e12,
)
CADENCES = (0, 100, 1_000, 5_000)

BAD_TRADES = {
    "RECEPTION": (dict(received_ms=None), D, "TRADE_RECEPTION_UNKNOWN"),
    "UNKNOWN": (UNSAID, D, "TRADE_CONVERSION_UNKNOWN"),
    "UNPROVEN": (UNPROVEN, D, "TRADE_CONVERSION_UNPROVEN"),
    "SPEC_LATER": (LATER, D, "TRADE_SPEC_NOT_YET_AVAILABLE"),
    "SPEC_UNDATED": (UNDATED, D, "TRADE_SPEC_TIME_UNKNOWN"),
    "DEGRADED": (DEGRADED, N, "TRADE_CONVERSION_DEGRADED"),
    "ROUNDED": (dict(price_text="100.0000000000000001"), N, "TRADE_PRECISION_LOSS"),
    "NO_SIZE": (dict(REFUSED, size=None), N, "UNCONVERTED_TRADES"),
}
BAD_BOOKS = {
    "RECEPTION": (dict(received_ms=None), D, "BOOK_RECEPTION_UNKNOWN"),
    "UNKNOWN": (UNSAID, N, "BOOK_CONVERSION_UNKNOWN"),
    "UNPROVEN": (UNPROVEN, N, "BOOK_CONVERSION_UNPROVEN"),
    "SPEC_LATER": (LATER, D, "BOOK_SPEC_NOT_YET_AVAILABLE"),
    "SPEC_UNDATED": (UNDATED, D, "BOOK_SPEC_TIME_UNKNOWN"),
    "DEGRADED": (DEGRADED, N, "BOOK_CONVERSION_DEGRADED"),
    "ROUNDED": (dict(precision="LOSSY"), N, "BOOK_PRECISION_LOSS"),
}
CONTRADICTIONS = [
    REFUSED,
    dict(conversion="OK", contract_source="fallback"),
    dict(conversion="OK", contract_source="static"),
]


def status(row):
    """Statut de chaque famille d'un instantane ou d'un champ."""
    return {k: f["status"] for k, f in row["assessment"]["families"].items()}


def reasons(row, name):
    return row["assessment"]["families"][name]["reasons"]


def lmi(items, cadence=0):
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=cadence)
    found = (engine.process_event(event(item)) for item in items)
    return engine, [f.as_dict() for f in found if f]


def stream(until=10_000, extra=(), drop=()):
    """
    Deux transactions par instant, tous les 100 ms, et un carnet 20 ms apres ;
    ``extra`` s'insere a son heure source.
    """
    items = []
    for ts in range(0, until + 1, 100):
        items += [trade(ts, trade_id=f"{ts}a"), trade(ts, trade_id=f"{ts}b")]
        if ts + 20 not in drop:
            items.append(book(ts + 20, WALL, last_version=ts + 1))
    return sorted([*items, *extra], key=lambda item: item.timestamp_ms)


# --------------------------------------------------------------------------
# GPT-06 : meme transaction, meme verdict, quelle que soit la cadence
# --------------------------------------------------------------------------

HIDDEN = [("t", name) for name in BAD_TRADES] + [("b", name) for name in BAD_BOOKS]


def _hidden(kind, name):
    """L'anomalie tombe entre deux publications des cadences lentes."""
    if kind == "t":
        return stream(extra=[trade(5_250, trade_id="x", **BAD_TRADES[name][0])])
    bad = book(5_220, WALL, last_version=5_201, **BAD_BOOKS[name][0])
    return stream(extra=[bad], drop=(5_220,))


@pytest.mark.parametrize("kind, name", HIDDEN)
def test_gpt06_rejeu_meme_transaction_meme_verdict(replay, kind, name):  # noqa: F811
    items = _hidden(kind, name)
    want = BAD_TRADES[name][1] if kind == "t" else BAD_BOOKS[name][1]
    runs = {}
    for cadence in CADENCES:
        engine, snaps = replay(items, **OPTIONS, snapshot_interval_ms=cadence)
        used = [i.trade_id for i in items if getattr(i, "size", None)]
        if cadence == 0:
            assert len(snaps) == len(used)
            runs[0] = dict(zip(used, snaps))
            continue
        # Rang d'arrivee : la premiere transaction de l'instant publie.
        rank = {}
        for tid, snap in runs[0].items():
            rank.setdefault(snap["timestamp_ms"], tid)
        runs[cadence] = {rank[s["timestamp_ms"]]: s for s in snaps}
        assert engine.stats.fates["ACCEPTED"] > len(snaps) > 1
    for cadence in CADENCES[1:]:
        for tid, snap in runs[cadence].items():
            same = runs[0][tid]
            assert snap["assessment"] == same["assessment"], (cadence, tid)
            assert snap["quality_flags"] == same["quality_flags"]
            assert snap["qualified"] == same["qualified"]
            assert snap["volume_1m"] == same["volume_1m"]
    after = [s for s in runs[0].values() if s["timestamp_ms"] >= H + 5_300]
    assert after[0]["assessment"]["scientific"] == want
    before = [s for s in runs[0].values() if s["timestamp_ms"] <= H + 5_200]
    assert all(s["qualified"] for s in before)


@pytest.mark.parametrize("kind, name", HIDDEN)
def test_gpt06_lmi_meme_transaction_meme_verdict(kind, name):
    """
    L'acceleration compare au champ precedent : elle seule, et l'etat qui
    l'utilise, dependent par definition de la cadence.
    """
    items = _hidden(kind, name)
    runs = {}
    for cadence in CADENCES:
        engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=cadence)
        runs[cadence] = {}
        for item in items:
            field = engine.process_event(event(item))
            if field:
                runs[cadence][item.trade_id] = field.as_dict()
    for cadence in CADENCES[1:]:
        assert len(runs[cadence]) > 1
        for tid, row in runs[cadence].items():
            for name_ in ("flow", "liquidity"):
                got, want = (
                    r["assessment"]["families"][name_] for r in (row, runs[0][tid])
                )
                assert got == want, (cadence, tid, name_)


# --------------------------------------------------------------------------
# Matrice : transactions
# --------------------------------------------------------------------------


@pytest.mark.parametrize("name", BAD_TRADES)
def test_matrice_transaction_au_rejeu(replay, name):  # noqa: F811
    change, want, reason = BAD_TRADES[name]
    items = [
        trade(0, trade_id="0"),
        book(5, WALL),
        trade(10, trade_id="1"),
        trade(20, trade_id="2", **change),
        trade(30, trade_id="3"),
    ]
    snaps = replay(items, **OPTIONS)[1]
    assert set(status(snaps[1]).values()) == {Q, OFF}
    last = snaps[-1]
    for family in ("trades_1m", "trades_5m", "detectors"):
        assert status(last)[family] == want
        assert reasons(last, family) == [reason]
    # Le carnet et ses murs ne dependent pas de cette transaction.
    assert status(last)["book"] == status(last)["walls"] == Q
    assert last["assessment"]["scientific"] == want and last["qualified"] is False
    assert last["quality_flags"] == ([reason] if want == N else [])


@pytest.mark.parametrize("name", BAD_TRADES)
def test_matrice_transaction_au_lmi(name):
    change, want, reason = BAD_TRADES[name]
    items = [trade(0), book(5, WALL), trade(10, **change), book(15, WALL), trade(20)]
    row = lmi(items)[1][-1]
    for family in ("flow", "liquidity"):
        assert status(row)[family] == want
        assert reasons(row, family) == [reason]
    assert (row["state"] is None) is (want == N)
    assert status(row)["state"] == (OFF if want == N else want)
    assert row["assessment"]["scientific"] == want
    assert row["assessment"]["reasons"] == ([reason] if want == N else [])


@pytest.mark.parametrize("text, lossy", [("9007199254740993", True), ("0.1", False)])
def test_arrondi_vu_des_seize_chiffres(text, lossy):
    item = trade(0, size=float(text), size_text=text)
    assert ("TRADE_PRECISION_LOSS" in quality.trade_doubts(item)) is lossy


@pytest.mark.parametrize("change", CONTRADICTIONS)
def test_gpt07_conversion_contradictoire_refusee(replay, change):  # noqa: F811
    """Une taille sur une conversion refusee : ni volume, ni prix, ni silence."""
    items = [trade(0), book(5, WALL), trade(10, price=500.0, **change), trade(20)]
    engine, snaps = replay(items, **OPTIONS)
    assert engine.stats.fates["CONVERSION_CONTRADICTION"] == 1
    assert snaps[-1]["volume_1m"]["total"] == "40.0"
    assert snaps[-1]["quality_flags"] == ["CONVERSION_CONTRADICTION"]
    for family in ("trades_1m", "trades_5m", "detectors", "book", "walls"):
        assert status(snaps[-1])[family] == N
    moteur, rows = lmi(items)
    assert moteur.skipped_trades == 1
    assert rows[-1]["flow"]["buy_volume_usd"] == 4_000.0
    assert rows[-1]["assessment"]["reasons"] == ["CONVERSION_CONTRADICTION"]
    assert rows[-1]["state"] is None


@pytest.mark.parametrize("change", CONTRADICTIONS)
def test_gpt07_carnet_contradictoire_refuse(replay, change):  # noqa: F811
    items = [trade(0), book(5, WALL), book(6, FLAT, **change), trade(10)]
    engine, snaps = replay(items, **OPTIONS)
    assert engine.stats.fates["CONVERSION_CONTRADICTION"] == 1
    assert snaps[-1]["book_timestamp_ms"] == H + 5
    assert snaps[-1]["quality_flags"] == ["BOOK_CONVERSION_CONTRADICTION"]
    # Le carnet manquant touche le carnet et ses murs, pas les transactions.
    assert (status(snaps[-1])["book"], status(snaps[-1])["walls"]) == (N, N)
    assert status(snaps[-1])["trades_1m"] == status(snaps[-1])["detectors"] == Q
    # Le carnet suivant repare le carnet du moment ; le mur a traverse le trou.
    snaps = replay([*items, book(20, WALL), trade(30)], **OPTIONS)[1]
    assert (status(snaps[-1])["book"], status(snaps[-1])["walls"]) == (Q, N)
    row = lmi([*items[:2], book(5, WALL, last_version=2), *items[2:]])[1][-1]
    assert row["liquidity"] is None and row["state"] is None
    assert row["liquidity_reason"].startswith("BOOK_CONVERSION_")


# --------------------------------------------------------------------------
# Matrice : carnets
# --------------------------------------------------------------------------


@pytest.mark.parametrize("name", BAD_BOOKS)
def test_matrice_carnet_au_rejeu(replay, name):  # noqa: F811
    change, want, reason = BAD_BOOKS[name]
    items = [trade(0), book(5, WALL, **change), trade(10)]
    snaps = replay(items, **OPTIONS)[1]
    last = snaps[-1]
    assert status(last)["trades_1m"] == status(last)["detectors"] == Q
    assert (status(last)["book"], reasons(last, "book")) == (want, [reason])
    walls = OFF if name == "ROUNDED" else want
    assert (status(last)["walls"], reasons(last, "walls")) == (walls, [reason])
    assert last["assessment"]["scientific"] == want


@pytest.mark.parametrize("name", BAD_BOOKS)
@pytest.mark.parametrize("which", [0, 1])
def test_matrice_carnet_au_lmi(name, which):
    change, want, reason = BAD_BOOKS[name]
    changes = [{}, {}]
    changes[which] = change
    items = [trade(0), book(5, WALL, **changes[0]), book(8, WALL, **changes[1])]
    row = lmi([*items, trade(10)])[1][-1]
    assert status(row)["flow"] == Q
    if name in ("DEGRADED", "ROUNDED"):
        assert row["liquidity"] is None
        if which:  # meme "quiet" : le carnet du moment a des quantites fausses
            assert row["state"] is None and row["liquidity_reason"] == reason
        return
    assert (status(row)["liquidity"], reasons(row, "liquidity")) == (want, [reason])
    assert status(row)["state"] == want


def test_carnet_douteux_encore_inconnu_sans_effet(replay):  # noqa: F811
    """Un carnet futur ou non recu ne doit rien changer a la sortie de T."""
    ahead = book(500, WALL, received_ms=H + 60, **DEGRADED)
    late = book(50, WALL, received_ms=H + 900, **DEGRADED)
    for items in (
        [book(5, WALL), ahead, trade(100)],
        [book(5, WALL), trade(100), late],
    ):
        engine, snaps = replay(items, **OPTIONS)
        assert snaps[0]["qualified"] is True
        assert "BOOK_CONVERSION_DEGRADED" not in engine.tail[0]["anomalies"]
        engine, snaps = replay([*items, trade(1_000)], **OPTIONS)
        assert snaps[0]["qualified"] is True and snaps[1]["qualified"] is False
        assert engine.tail[0]["anomalies"]["BOOK_CONVERSION_DEGRADED"] == 1


def test_carnet_douteux_cache_entre_deux_carnets_admis(replay):  # noqa: F811
    """Admis puis remplace dans la meme avance : aucun champ ne le montre."""
    items = [trade(0), book(5, WALL), book(6, WALL, **DEGRADED), book(7, WALL)]
    last = replay([*items, trade(10)], **OPTIONS)[1][-1]
    assert last["book_timestamp_ms"] == H + 7
    assert status(last)["book"] == Q  # le carnet du moment est sain
    assert status(last)["walls"] == N  # le mur a traverse l'autre


def test_gpt07_carnet_contradictoire_encore_inconnu_ou_depasse(replay):  # noqa: F811
    """Meme horloge que les autres carnets, meme quand la ligne est refusee."""
    late = book(6, FLAT, received_ms=H + 900, **REFUSED)
    items = [book(5, WALL), trade(10), late]
    engine, snaps = replay(items, **OPTIONS)
    assert snaps[0]["qualified"] is True
    assert "BOOK_CONVERSION_CONTRADICTION" not in engine.tail[0]["anomalies"]
    ahead = book(500, FLAT, received_ms=H + 6, **REFUSED)
    snaps = replay([book(5, WALL), ahead, trade(10), trade(600)], **OPTIONS)[1]
    assert [status(s)["book"] for s in snaps] == [Q, N]
    # Un carnet plus recent est admis avec lui : seul le mur garde le trou.
    items += [book(950, WALL), trade(1_000)]
    last = replay(items, **OPTIONS)[1][-1]
    assert (status(last)["book"], status(last)["walls"]) == (Q, N)


def test_gpt07_trop_de_carnets_refuses_le_dit(replay):  # noqa: F811
    items = [trade(0)] + [book(5, FLAT, **REFUSED) for _ in range(3)] + [trade(10)]
    with patch("market_data.replay_engine._PENDING_BOOKS", 2):
        assert replay(items)[1][-1]["quality_flags"] == ["PENDING_BOOKS_DROPPED"]
    assert replay(items)[1][-1]["quality_flags"] == []  # aucun carnet publie


def test_gpt07_autre_marche_epargne(replay):  # noqa: F811
    """Le marche d'une ligne contradictoire est connu : les autres n'y sont pour rien."""
    bad = trade(10, session_id="A", **REFUSED)
    items = [trade(0, session_id="A"), bad, trade(20, session_id="B")]
    assert replay(items)[1][-1]["qualified"] is True


def test_gpt07_rupture_oublie_les_carnets_refuses(replay):  # noqa: F811
    items = [book(5, WALL), book(6, FLAT, **REFUSED), fact(7, "BOOK_BROKEN")]
    items += [book(8, WALL, epoch=2), trade(10)]
    assert replay(items, **OPTIONS)[1][-1]["qualified"] is True


# --------------------------------------------------------------------------
# GPT-08 : la fiche ne sert qu'une fois recue
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fetched, want",
    [(-1, Q), (0, Q), (1, D), (None, D)],
)
def test_gpt08_heure_de_la_fiche(replay, fetched, want):  # noqa: F811
    def spec(ts):
        at = None if fetched is None else H + ts + fetched
        return dict(contract_fetched_at_ms=at)

    items = [trade(0, **spec(0)), book(5, WALL, **spec(5)), book(6, WALL, **spec(6))]
    items.append(trade(10, **spec(10)))
    snap, row = replay(items, **OPTIONS)[1][-1], lmi(items)[1][-1]
    for family in ("trades_1m", "book", "walls"):
        assert status(snap)[family] == want
    for family in ("flow", "liquidity", "state"):
        assert status(row)[family] == want
    causality = "ATTESTED" if want == Q else "NOT_ATTESTED"
    assert snap["assessment"]["causality"] == causality
    assert row["assessment"]["causality"] == causality
    # Memes motifs dans les deux moteurs.
    for one, other in (("trades_1m", "flow"), ("book", "liquidity")):
        assert [r for r in reasons(row, other) if r in reasons(snap, one)] == (
            reasons(snap, one)
        )


def test_gpt08_rejeu_retrospectif_sans_verdict_causal(replay):  # noqa: F811
    """Arithmetique seulement : jamais atteste, jamais qualifie."""
    items = [trade(0, **LATER), book(5, WALL, **LATER), trade(10, **LATER)]
    last = replay(items, **OPTIONS, mode="RETROSPECTIVE")[1][-1]
    assert last["volume_1m"]["total"] == "40.0"
    assert last["assessment"]["causality"] == "RETROSPECTIVE"
    assert last["assessment"]["causality_reasons"] == []
    assert last["qualified"] is False
    assert {s for s in status(last).values()} == {D, OFF}


@pytest.mark.parametrize("fetched, want", [(T0 - 1, Q), (T0 + 10**6, D)])
def test_gpt08_vrai_connecteur_fiche_lue_avant_ou_apres(
    replay, conn, fetched, want  # noqa: F811
):
    """
    Forme reduite des 1 511 transactions rejouees avec une fiche lue apres elles :
    les quantites sont les memes, le verdict non.
    """
    spec = conn._CONTRACT_SPECS["BTC_USDT"]
    conn._CONTRACT_SPECS["BTC_USDT"] = dataclasses.replace(spec, fetched_at_ms=fetched)
    deals = [_deal(i=str(n), t=T0 + n) for n in range(50)]
    with patch.object(mexc, "_now_ms", return_value=T0 + 60):
        trades = conn._trades_from_batch("BTC_USDT", deals, batch_seq=0, mode="x")[0]
    events = [MarketEvent.from_trade(t) for t in trades]
    snaps = replay([e.as_dict() for e in events])[1]
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=0)
    fields = [f for f in map(engine.process_event, events) if f]
    assert len(snaps) == len(fields) == 50
    assert snaps[-1]["volume_1m"]["total"] == "0.0250"
    assert {s["assessment"]["scientific"] for s in snaps} == {want}
    assert {f.assessment["scientific"] for f in fields} == {want}


# --------------------------------------------------------------------------
# Durees : jusqu'au dernier usage, ni plus ni moins
# --------------------------------------------------------------------------


@pytest.mark.parametrize("name", BAD_TRADES)
@pytest.mark.parametrize(
    "family, window", [("trades_1m", 60_000), ("trades_5m", 300_000)]
)
def test_duree_volumes(replay, name, family, window):  # noqa: F811
    change, want, _ = BAD_TRADES[name]
    items = [trade(0), trade(10, **change), trade(9 + window), trade(10 + window)]
    snaps = replay(items)[1]
    assert status(snaps[-2])[family] == want
    assert status(snaps[-1])[family] == Q


def test_duree_detecteurs(replay):  # noqa: F811
    options = dict(OPTIONS, event_ttl_ms=1_000, absorption_window_ms=2_000)
    items = [trade(0), trade(10, **DEGRADED), trade(3_010), trade(3_011)]
    found = [status(s)["detectors"] for s in replay(items, **options)[1]]
    assert found == [Q, N, N, Q]


def test_detecteurs_sans_seuil_hors_portee(replay):  # noqa: F811
    assessment = replay([trade(0)])[1][0]["assessment"]
    assert assessment["families"]["detectors"]["status"] == OFF
    assert assessment["scope"] == ["trades_1m", "trades_5m"]


def test_r3a_mur_ne_d_un_carnet_douteux_jamais_requalifie(replay):  # noqa: F811
    items = [trade(0), book(5, WALL, **DEGRADED), trade(10)]
    for ts in range(10_000, 400_001, 10_000):
        items += [book(ts, WALL), trade(ts + 1)]
    items += [book(400_100, FLAT), trade(400_101)]
    # Ferme apres une absence confirmee, puis rien ne le retient plus.
    for ts in range(410_000, 800_001, 10_000):
        items += [book(ts, FLAT), trade(ts + 1)]
    snaps = replay(items, **OPTIONS)[1]
    alive = [s for s in snaps if s["timestamp_ms"] <= H + 400_001][1:]
    assert {status(s)["walls"] for s in alive} == {N}
    assert {status(s)["trades_5m"] for s in alive} == {Q}
    closed = [(s, w) for s in snaps for w in s["wall_closures"]]
    assert len(closed) == 1
    snap, wall = closed[0]
    assert wall["doubts"] == ["BOOK_CONVERSION_DEGRADED"]
    assert status(snap)["wall_closures"] == N and snap["qualified"] is False
    assert status(snap)["walls"] == Q  # plus aucun mur suivi ne l'a connu
    end = wall["detected_at_ms"] + 300_000
    for s in snaps[snaps.index(snap) :]:
        inside = s["timestamp_ms"] < end
        assert status(s)["wall_closures"] == (N if inside else OFF)
    assert snaps[-1]["timestamp_ms"] >= end and snaps[-1]["qualified"] is True


def test_fermeture_porte_les_transactions_de_la_vie_du_mur(replay):  # noqa: F811
    items = [trade(0), book(5, WALL), trade(10), trade(20, **UNSAID)]
    items += [book(1_000, FLAT), trade(1_001), book(40_000, FLAT), trade(40_001)]
    last = replay(items, **OPTIONS)[1][-1]
    assert last["wall_closures"][0]["doubts"] == ["TRADE_CONVERSION_UNKNOWN"]
    assert status(last)["wall_closures"] == D
    # Anterieure au mur, la meme transaction n'y est pour rien.
    items = [trade(0, **UNSAID), trade(4), *items[1:3], *items[4:]]
    last = replay(items, **OPTIONS)[1][-1]
    assert last["wall_closures"][0]["doubts"] == []
    assert status(last)["wall_closures"] == Q


def test_fenetre_close_porte_ses_propres_doutes(replay):  # noqa: F811
    """La transaction qui ferme une fenetre n'en fait pas partie."""
    items = [trade(0), trade(1_000, **UNSAID), trade(5_000), trade(10_000, **DEGRADED)]
    snaps = replay([*items, trade(15_000), trade(310_001)])[1]
    found = {w["start_ms"] - H: w["doubts"] for s in snaps for w in s["windows"]}
    assert found[0] == ["TRADE_CONVERSION_UNKNOWN"]
    assert found[5_000] == []
    assert found[10_000] == ["TRADE_CONVERSION_DEGRADED"]
    by_ts = {s["timestamp_ms"] - H: status(s)["windows"] for s in snaps}
    assert (by_ts[1_000], by_ts[5_000], by_ts[10_000]) == (OFF, D, D)
    assert by_ts[15_000] == N


def test_duree_registre_de_doutes():
    """Un doute plus ancien n'avance pas l'expiration ; non date, il attend."""
    log = quality.DoubtLog()
    log.note(["A"], 100)
    log.note(["A"], 50)
    log.note(["B"], None)
    assert (log.since(100), log.since(101)) == ({"A", "B"}, {"B"})
    log.settle(200)
    assert (log.since(200), log.since(201)) == ({"B"}, set())


def test_duree_doute_anterieur_a_toute_transaction(replay):  # noqa: F811
    items = ["{casse", trade(0), trade(299_999), trade(300_000)]
    found = [status(s)["trades_5m"] for s in replay(items)[1]]
    assert found == [N, N, Q]
    undated = trade(0)
    undated.timestamp_ms = None
    rows = lmi([undated, trade(0), trade(10_000), trade(10_001)])[1]
    assert [status(r)["flow"] for r in rows] == [N, N, Q]


def test_coupure_non_datee_carnet_descriptif(replay):  # noqa: F811
    """Sans reception, rien ne dit que ce carnet etait connu a cette coupure."""
    for items, want in (
        ([book(5, WALL), trade(10), trade(20, received_ms=None)], [Q, D, Q]),
        ([book(5, WALL), trade(10, received_ms=None), trade(20)], [D, Q, Q]),
    ):
        snaps = replay([*items, trade(30)], **OPTIONS)[1]
        for family in ("book", "walls"):
            assert [status(s)[family] for s in snaps] == want
        assert {status(s)["trades_1m"] for s in snaps[1:]} == {D}


def test_r3a_vieux_mur_garde_la_ligne_perdue(replay):  # noqa: F811
    items = [trade(0), book(5, WALL), trade(10), "{casse"]
    for ts in range(10_000, 400_001, 10_000):
        items += [book(ts, WALL), trade(ts + 1)]
    last = replay(items, **OPTIONS)[1][-1]
    assert status(last)["trades_5m"] == status(last)["book"] == Q
    assert reasons(last, "walls") == ["UNREADABLE_LINES"]


def test_fenetre_publiee_tard_garde_son_doute(replay):  # noqa: F811
    """Une cadence de plus de cinq minutes ne blanchit pas ce qu'elle rend."""
    items = [trade(0), trade(1_000, **DEGRADED), trade(10_000), trade(400_000)]
    last = replay(items, snapshot_interval_ms=400_000)[1][-1]
    assert any(w["doubts"] for w in last["windows"])
    assert status(last)["trades_5m"] == Q and status(last)["windows"] == N


def test_lmi_defaut_de_collecte_touche_la_liquidite():
    items = [trade(0), fact(10, "DISCONNECTED", "trade"), trade(6_000)]
    items += [book(6_005, WALL), book(6_010, WALL), trade(6_020)]
    assert reasons(lmi(items)[1][-1], "liquidity") == ["TRADE_DISCONNECTED"]


def test_lmi_doute_d_une_autre_session_oublie():
    items = [trade(0, session_id="A", **UNSAID), trade(10, session_id="B")]
    assert [status(r)["flow"] for r in lmi(items)[1]] == [D, Q]


def test_r3c_lmi_garde_le_doute_toute_la_fenetre():
    """R2 l'oubliait des la transaction suivante."""
    items = [trade(0), trade(1_000, received_ms=None)]
    items += [trade(ts) for ts in (1_100, 11_000, 11_001, 11_002)]
    found = [status(r) for r in lmi(items)[1]]
    assert [f["flow"] for f in found] == [Q, D, D, D, Q, Q]
    # L'acceleration s'appuie encore sur le debit du champ precedent.
    assert [f["acceleration"] for f in found] == [Q, D, D, D, D, Q]


def test_r3b_lmi_transaction_sans_taille_signalee():
    items = [trade(0), trade(10, **dict(REFUSED, size=None)), trade(20)]
    engine, rows = lmi(items)
    assert engine.skipped_trades == 1
    assert rows[-1]["assessment"]["reasons"] == ["UNCONVERTED_TRADES"]
    assert rows[-1]["assessment"]["scientific"] == N


def test_lmi_transaction_sans_heure_signalee():
    undated = trade(10)
    undated.timestamp_ms = None
    for items in ([undated, trade(20)], [trade(0), undated, trade(20)]):
        rows = lmi(items)[1]
        assert rows[-1]["assessment"]["reasons"] == ["UNTIMED_TRADES"]


def test_lmi_liquidite_oublie_avec_les_carnets_compares():
    items = [trade(0), book(5, WALL, **UNSAID), book(10, WALL), trade(11)]
    items += [book(20, WALL), trade(21)]
    rows = lmi(items)[1]
    assert [status(r).get("liquidity") for r in rows] == [OFF, N, Q]


def test_lmi_execution_posterieure_au_carnet_hors_de_cause():
    items = [trade(0), book(5, WALL), trade(20, **UNSAID)]
    items += [book(10, WALL, received_ms=H + 20), trade(21)]
    assert status(lmi(items)[1][-1])["liquidity"] == Q


def test_lmi_doublon_ignore_et_conflit_signale():
    items = [trade(0, trade_id="a"), trade(0, trade_id="a"), trade(10, trade_id="b")]
    rows = lmi(items)[1]
    assert rows[-1]["flow"]["buy_volume_usd"] == 4_000.0
    assert rows[-1]["assessment"]["scientific"] == Q
    items[1] = trade(0, trade_id="a", size=7.0)
    rows = lmi(items)[1]
    assert rows[-1]["flow"]["buy_volume_usd"] == 4_000.0
    assert rows[-1]["assessment"]["reasons"] == ["CONFLICTING_TRADES"]


# --------------------------------------------------------------------------
# R3-d : le multiplicateur change
# --------------------------------------------------------------------------

TENFOLD = dict(contract_size="0.001")


def test_r3d_autre_multiplicateur_rupture_des_murs(replay):  # noqa: F811
    items = [trade(0), book(5, WALL), trade(10), book(20, WALL, **TENFOLD), trade(30)]
    last = replay(items, **OPTIONS)[1][-1]
    assert [(w["fate"], w["reason"]) for w in last["wall_closures"]] == [
        ("undetermined", "CONTRACT_SIZE_CHANGED")
    ]
    assert last["active_wall_count"] == 1  # suivi neuf, dans la nouvelle unite


def test_r3d_un_carnet_sans_multiplicateur_ne_cache_pas_le_changement(
    replay,  # noqa: F811
):
    middle = book(12, WALL, **UNSAID)
    items = [trade(0), book(5, WALL), middle, book(20, WALL, **TENFOLD), trade(30)]
    last = replay(items, **OPTIONS)[1][-1]
    assert last["wall_closures"][0]["reason"] == "CONTRACT_SIZE_CHANGED"


def test_r3d_meme_multiplicateur_ecrit_autrement(replay):  # noqa: F811
    same = dict(contract_size="0.00010")
    items = [trade(0), book(5, WALL), book(20, WALL, **same), trade(30)]
    assert replay(items, **OPTIONS)[1][-1]["wall_closures"] == []
    assert lmi(items)[1][-1]["liquidity"] is not None


def test_r3d_lmi_aucune_liquidite_inventee():
    grown = [(p, s * 10) for p, s in WALL]
    items = [trade(0, size=300.0), book(5, WALL), book(8, WALL), trade(10)]
    engine, rows = lmi(items)
    assert rows[-1]["state"] is not None
    broken = []
    engine.on_break(broken.append)
    engine.process_event(event(book(20, grown, **TENFOLD)))
    # R4 (GPT-10) : a sa reception, rien ne change ; l'effet attend l'admission.
    assert broken == [] and engine.last_state.value == rows[-1]["state"]
    row = engine.process_event(event(trade(19))).as_dict()
    assert row["liquidity"] == rows[-1]["liquidity"] and row["state"] is not None
    row = engine.process_event(event(trade(30))).as_dict()
    assert row["liquidity"] is None and row["state"] is None
    assert row["liquidity_reason"] == "ONLY_ONE_BOOK" and engine.last_state is None
    engine.process_event(event(book(40, grown, **TENFOLD)))
    row = engine.process_event(event(trade(50))).as_dict()
    assert row["liquidity"]["bid_added_usd"] == 0.0
    assert row["state"] is not None


# --------------------------------------------------------------------------
# R3-GPT-B : portee
# --------------------------------------------------------------------------


def test_portee_vide_jamais_qualifiee():
    families = {"a": quality.unavailable("NO_BOOK"), "b": quality.unavailable("X")}
    for found in (quality.overall({}), quality.overall(families)):
        assert found["scope"] == []
        assert found["scientific"] == found["causality"] == OFF
    assert FlowSnapshot(H, "BTCUSDT", *[None] * 9).qualified is False


def test_portee_contient_chaque_famille_publiee(replay):  # noqa: F811
    for snap in replay(stream(1_000), **OPTIONS)[1]:
        assessment = snap["assessment"]
        published = {"trades_1m", "trades_5m", "detectors"}
        if snap["spread_bps"] is not None:
            published.add("book")
        if snap["active_wall_count"] is not None:
            published.add("walls")
        published.update(k for k in ("windows", "wall_closures") if snap[k])
        assert published <= set(assessment["scope"])
        found = {assessment["families"][k]["status"] for k in assessment["scope"]}
        assert (snap["qualified"] is True) is (found == {Q})


def test_portee_la_moins_sure_l_emporte():
    good, weak, bad = (
        quality.family(r) for r in ([], ["TRADE_RECEPTION_UNKNOWN"], ["X"])
    )
    assert quality.overall(dict(a=good))["scientific"] == Q
    assert quality.overall(dict(a=good, b=weak))["scientific"] == D
    assert quality.overall(dict(a=good, b=weak, c=bad))["scientific"] == N


def test_portee_apres_une_rupture_en_direct(tmp_path):
    """Le champ deja publie est requalifie sur ce qui lui reste."""
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=0)
    store = LiveStateStore(path=tmp_path / "live.json")
    items = [trade(0, size=1.0), book(5, WALL, **UNSAID), book(8, WALL)]
    for item in [*items, trade(10, size=1.0)]:
        field = engine.process_event(event(item))
        if field:
            store.update(field)
    before = store._states["BTCUSDT"]
    assert before["state"] == "quiet"
    assert before["assessment"]["scientific"] == N
    store.invalidate("BTCUSDT", "BOOK_BROKEN")
    after = store._states["BTCUSDT"]["assessment"]
    assert after["scope"] == ["flow", "acceleration", "state"]
    assert after["families"]["liquidity"] == quality.unavailable("BOOK_BROKEN")
    assert (after["scientific"], after["reasons"]) == (Q, [])


# --------------------------------------------------------------------------
# R3-GPT-C : anciennes entrees des tests, sans provenance, gardees telles quelles
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "items, want, reason",
    [
        ([trade(100, **UNSAID)], D, "TRADE_CONVERSION_UNKNOWN"),
        ([trade(100, **UNPROVEN)], D, "TRADE_CONVERSION_UNPROVEN"),
        (
            [book(50, WALL, last_version=4, **UNPROVEN), trade(100, **UNSAID)],
            N,
            "BOOK_CONVERSION_UNPROVEN",
        ),
        (
            [book(50, **UNPROVEN), trade(100, **UNPROVEN)],
            N,
            "BOOK_CONVERSION_UNPROVEN",
        ),
        (
            [book(50, WALL, **UNPROVEN), trade(60_000, **UNPROVEN)],
            D,
            "TRADE_CONVERSION_UNPROVEN",
        ),
        (
            [trade(i * 1_000, **UNSAID) for i in range(11)],
            D,
            "TRADE_CONVERSION_UNKNOWN",
        ),
    ],
)
def test_anciennes_entrees_dequalifiees(replay, items, want, reason):  # noqa: F811
    snaps = replay(items, **OPTIONS)[1]
    assert all(s["qualified"] is False for s in snaps)
    assert snaps[-1]["assessment"]["scientific"] == want
    found = snaps[-1]["assessment"]["families"].values()
    assert reason in {r for f in found for r in f["reasons"]}


def test_ancien_temoin_lmi_dequalifie():
    items = [trade(i * 100, **UNPROVEN) for i in range(27)]
    items += [book(2_700, **UNPROVEN), book(2_800, **UNPROVEN)]
    row = lmi([*items, trade(2_900, **UNPROVEN)])[1][-1]
    assert row["state"] == "absorption_buy"  # lisible
    assert row["assessment"]["scientific"] == N  # jamais qualifie


# --------------------------------------------------------------------------
# Rien de tout cela ne touche un flux sain
# --------------------------------------------------------------------------


def test_temoin_sain_qualifie_partout(replay):  # noqa: F811
    items = stream(2_000)
    snaps, rows = replay(items, **OPTIONS)[1], lmi(items)[1]
    assert all(s["qualified"] for s in snaps)
    assert all(r["assessment"]["scientific"] == Q for r in rows)
    assert set(status(rows[-1]).values()) == {Q}


def test_rupture_connue_invalide_aussitot(replay):  # noqa: F811
    items = [trade(0), book(5, WALL), trade(10), fact(20, "BOOK_BROKEN"), trade(30)]
    last = replay(items, **OPTIONS)[1][-1]
    assert status(last)["book"] == status(last)["walls"] == OFF
    assert reasons(last, "book") == ["BLOCKED:VERSION_GAP"]
    row = lmi(items)[1][-1]
    assert status(row)["liquidity"] == OFF
