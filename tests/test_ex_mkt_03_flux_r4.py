"""
EX-MKT-03 R4 : ce qui arrive trop tard, ce qui arrive trop tot, et la coupure.

References GPT-09 (transaction en retard dans un volume LMI qualifie), GPT-10
(carnet futur refuse qui efface une liquidite valable), GPT-11 (verdict de la
coupure confondu avec celui du lot), GPT-12 (memoire des transactions rejetees),
GPT-13 (refus d'une autre session) et GPT-14 (executions d'un autre marche ou
perimees).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from market_data import quality
from market_data.models import market_identity
from tests.test_ex_mkt_03_flux_r2_lecture import (  # noqa: F401 (replay : fixture)
    H,
    book,
    event,
    fact,
    replay,
    trade,
)
from tests.test_ex_mkt_03_flux_r3 import (
    CADENCES,
    DEGRADED,
    HIDDEN,
    OPTIONS,
    REFUSED,
    WALL,
    _hidden,
    lmi,
    reasons,
    status,
)
from trade_analysis.liquidity_tracker import LiquidityTracker
from trade_analysis.lmi_engine import LMIEngine
from trade_analysis.observatory import LiveStateStore

Q, D, N = quality.QUALIFIED, quality.DESCRIPTIVE, quality.NOT_QUALIFIED
OFF = quality.UNAVAILABLE
MASS = 20_000


def tr(ts, usd=100.0, **extra):
    """Une transaction de ``usd`` a 100, identifiee par son heure."""
    extra.setdefault("trade_id", f"i{ts}")
    return trade(ts, extra.pop("price", 100.0), usd / 100.0, **extra)


def late(ts, at, usd=100.0, **extra):
    """La meme, recue a ``at``."""
    return tr(ts, usd, received_ms=H + at, **extra)


def bought(row):
    return row["flow"]["buy_volume_usd"]


def feed(engine, items):
    fields = [f for f in map(engine.process_event, map(event, items)) if f]
    return [f.as_dict() for f in fields]


# --------------------------------------------------------------------------
# GPT-09 : une transaction en retard n'entre dans aucune mesure
# --------------------------------------------------------------------------

OLD = {
    "doublon oublie": late(0, 20_200),
    "ancienne distincte": late(1, 20_200),
    "conflit apres oubli": late(0, 20_200, 900.0),
}


@pytest.mark.parametrize("name", OLD)
def test_gpt09_trop_ancienne_ne_change_rien(name):
    base = [tr(0), tr(20_000), tr(20_100)]
    row = lmi([*base, OLD[name], tr(20_300)])[1][-1]
    assert row == lmi([*base, tr(20_300)])[1][-1]
    assert bought(row) == 300.0 and row["assessment"]["scientific"] == Q


def test_gpt09_un_retard_encore_en_memoire_ne_reste_pas_trop_longtemps():
    """4 000 arrive apres 9 000 : a 16 000, la fenetre commence a 6 000."""
    row = lmi([tr(0), tr(9_000), late(4_000, 9_100, 500.0), tr(16_000)])[1][-1]
    assert bought(row) == row["resistance"]["volume_applied_usd"] == 200.0
    assert status(row)["flow"] == Q
    # L'acceleration compare a 9 000, ou la transaction manquait.
    assert reasons(row, "acceleration") == ["LATE_TRADES"]


@pytest.mark.parametrize("delay, counted", [(0, True), (1, False), (9_999, False)])
@pytest.mark.parametrize("cadence", [0, 2_000])
def test_gpt09_borne_du_retard(delay, counted, cadence):
    engine, _ = lmi([tr(0), tr(20_000)], cadence)
    feed(engine, [late(20_000 - delay, 20_010, 700.0, trade_id="x")])
    row = feed(engine, [tr(22_000)])[-1]
    assert bought(row) == (900.0 if counted else 200.0)
    assert engine.skipped_trades == (0 if counted else 1)


@pytest.mark.parametrize(
    "delay, missing", [(9_999, True), (10_000, True), (10_001, False)]
)
def test_gpt09_le_doute_suit_la_fenetre_bornes_comprises(delay, missing):
    """La fenetre est fermee des deux cotes : 10 000 ms y est encore."""
    engine, _ = lmi([tr(0), tr(20_000)])
    feed(engine, [late(20_000 - delay, 20_010)])
    row = feed(engine, [late(20_000, 20_020, trade_id="x")])[-1]
    assert status(row)["flow"] == (N if missing else Q)


def test_gpt09_le_doute_expire_avec_la_fenetre():
    items = [tr(0), tr(9_000), late(8_000, 9_010)]
    rows = lmi([*items, tr(18_000), tr(18_001), tr(28_002)])[1]
    assert [status(r)["flow"] for r in rows[-3:]] == [N, Q, Q]
    assert rows[-3]["state"] is None and reasons(rows[-3], "flow") == ["LATE_TRADES"]
    assert status(rows[-1])["acceleration"] == Q and rows[-1]["state"] is not None


def test_gpt09_deux_identifiants_de_la_meme_milliseconde_comptent():
    row = lmi([tr(0), tr(100), tr(100, 300.0, trade_id="autre"), tr(200)])[1][-1]
    assert bought(row) == 600.0 and status(row)["flow"] == Q


def test_gpt09_ni_prix_ni_resistance_ni_champ():
    engine, before = lmi([tr(0), tr(9_000), tr(9_500)])
    assert feed(engine, [late(4_000, 9_600, price=50.0)]) == []
    row = feed(engine, [tr(9_700)])[-1]
    assert row["price_change_bps"] == 0.0
    assert row["resistance"]["price_displacement_bps"] == 0.0
    assert row["price"] == before[-1]["price"] == 100.0


def test_gpt09_prix_courant_intact_dans_last_state():
    calm = [tr(i * 10, 8_000.0) for i in range(80)] + [book(800), book(810), tr(900)]
    engine, rows = lmi(calm, 100)
    known = engine.last_state
    assert known is not None and rows[-1]["state"] == known.value
    feed(engine, [tr(890, price=50.0, trade_id="z", received_ms=H + 910)])
    assert engine._current_price == 100.0
    assert engine.last_state is None  # il manque une transaction


@pytest.mark.parametrize(
    "ts, taint", [(1, False), (14_999, False), (15_000, True), (19_999, True)]
)
def test_gpt09_executions_retranchees_du_carnet(ts, taint):
    """Seules les cinq dernieres secondes d'executions expliquent une baisse."""
    items = [tr(0), tr(20_000), late(ts, 20_005, 700.0), book(19_990), book(20_000)]
    engine, _ = lmi([*items])
    assert engine._measures[-1].ask_consumed_usd == 100.0
    assert engine._measures[-1].doubts == (("LATE_TRADES",) if taint else ())


def test_gpt09_un_doute_d_execution_expire_entre_deux_purges():
    """15 500 sort des cinq secondes a 22 000, avant toute purge."""
    items = [tr(20_000), late(15_500, 20_010), tr(22_000), book(22_010), book(22_020)]
    assert lmi(items)[0]._measures[-1].doubts == ()


def test_gpt09_la_purge_garde_la_borne():
    """A 25 000, la duree d'execution commence a 20 000 compris."""
    items = [tr(15_000), tr(20_000), tr(20_001), late(20_000, 20_010, trade_id="x")]
    items += [tr(25_000), book(24_990), book(25_000)]
    assert lmi(items)[0]._measures[-1].doubts == ("LATE_TRADES",)


def test_gpt09_reprise_apres_retard():
    items = [tr(0), tr(9_000), late(4_000, 9_100), tr(9_200), tr(30_000), tr(45_000)]
    row = lmi(items)[1][-1]
    assert bought(row) == 100.0 and row["assessment"]["scientific"] == Q


# --------------------------------------------------------------------------
# GPT-12 : une transaction rejetee ne laisse que son doute
# --------------------------------------------------------------------------

FLOODS = {
    "anciennes": lambda i: late(-20_000 - i, 20_010),
    "en retard dans la fenetre": lambda i: late(
        19_999 - i % 9_000, 20_010, trade_id=f"w{i}"
    ),
    "conflits": lambda i: late(19_000 - i % 9_000, 20_010, 200.0 + i, trade_id="X"),
    "doublons": lambda i: late(19_000, 20_010, trade_id="X"),
}


@pytest.mark.parametrize("name", FLOODS)
def test_gpt12_une_injection_massive_ne_s_accumule_pas(name):
    engine, _ = lmi([tr(0), tr(10_000), tr(19_000, trade_id="X"), tr(20_000)])
    known = dict(engine._seen)
    fields = feed(engine, [FLOODS[name](i) for i in range(MASS)])
    assert fields == [] and engine._seen == known
    # Au plus un doute par milliseconde encore utile.
    assert len(engine._liquidity._recent_doubts) <= 5_001
    row = feed(engine, [tr(20_100)])[-1]
    assert bought(row) == 300.0
    feed(engine, [tr(30_000), tr(45_000), tr(60_000)])
    assert len(engine._seen) == 1 and not engine._liquidity._recent_doubts


def test_gpt12_les_transactions_comptees_expirent_aussi():
    engine, _ = lmi([tr(i * 10) for i in range(3_000)], 1_000)
    assert len(engine._seen) == 1_001  # 10 000 ms, bornes comprises


def test_gpt12_l_identifiant_d_une_rejetee_reste_libre():
    base = [tr(0), tr(20_000)]
    clean = lmi([*base, tr(20_100, trade_id="R"), tr(20_200)])[1][-1]
    seen = [*base, late(1, 20_010, trade_id="R"), tr(20_100, trade_id="R")]
    assert lmi([*seen, tr(20_200)])[1][-1] == clean
    assert bought(clean) == 300.0 and clean["assessment"]["scientific"] == Q


def test_gpt12_une_rejetee_repetee_ne_devient_pas_un_doublon_tu():
    engine, _ = lmi([tr(0), tr(9_000)])
    feed(engine, [late(5_000, 9_010), late(5_000, 9_020)])
    assert engine.skipped_trades == 2
    assert reasons(feed(engine, [tr(9_100)])[-1], "flow") == ["LATE_TRADES"]


def test_gpt12_un_conflit_ne_chasse_aucun_identifiant():
    """Le conflit est date de 18 000 : A, a 0, reste connue a 9 000."""
    engine, _ = lmi([tr(0, trade_id="A"), tr(9_000, trade_id="B")])
    feed(engine, [tr(18_000, 900.0, trade_id="B")])
    assert list(engine._seen) == ["A", "B"]
    feed(engine, [late(0, 9_100, trade_id="A")])
    row = feed(engine, [tr(9_500)])[-1]
    assert bought(row) == 300.0
    assert reasons(row, "flow") == ["CONFLICTING_TRADES"]  # A est un doublon


def test_gpt12_le_conflit_garde_les_premiers_faits():
    engine, _ = lmi([tr(0), tr(9_000, trade_id="B")])
    feed(engine, [late(9_000, 9_010, 900.0, trade_id="B")])
    feed(engine, [late(9_000, 9_020, trade_id="B")])  # doublon de la premiere
    row = feed(engine, [tr(9_500)])[-1]
    assert bought(row) == 300.0 and engine.skipped_trades == 0


@pytest.mark.parametrize("gap, again", [(10_000, False), (10_001, True)])
def test_gpt12_un_identifiant_expire_a_la_borne(gap, again):
    """A 10 000 ms, le premier fait est encore dans la fenetre : conflit."""
    row = lmi([tr(0, trade_id="A"), tr(1), tr(gap, trade_id="A"), tr(gap + 1)])[1][-1]
    assert bought(row) == 200.0
    want = [] if again else ["CONFLICTING_TRADES"]
    assert reasons(row, "flow") == want


def test_gpt12_un_identifiant_revenu_est_de_nouveau_retenu():
    items = [tr(0, trade_id="A"), tr(20_000, trade_id="A")]
    engine, _ = lmi(items)
    feed(engine, [late(20_000, 20_010, trade_id="A")])
    assert bought(feed(engine, [tr(20_100)])[-1]) == 200.0


@pytest.mark.parametrize("extra", [dict(REFUSED, size=None), dict(REFUSED)])
def test_gpt12_une_refusee_ne_retient_pas_son_identifiant(extra):
    size = extra.pop("size", 1.0)
    refused = trade(9_100, 100.0, size, trade_id="A", **extra)
    engine, _ = lmi([tr(0), tr(9_000), refused])
    assert "A" not in engine._seen and engine.skipped_trades == 1
    assert bought(feed(engine, [tr(9_200, trade_id="A")])[-1]) == 300.0


def test_gpt12_les_doutes_se_purgent_aussi_apres_une_horloge_plus_avancee():
    """Une session suivante, datee plus tot, repart avec sa propre horloge."""
    engine, _ = lmi([tr(1_000_000)])
    for ts in range(1_000, 100_000, 1_000):
        feed(engine, [tr(ts, session_id="s2"), late(ts - 1, ts, session_id="s2")])
        assert len(engine._liquidity._recent_doubts) <= 10


@pytest.mark.parametrize("other", [dict(session_id="s2"), dict(quote="USD")])
def test_gpt12_une_refusee_d_ailleurs_ne_ferme_pas_le_marche_en_cours(other):
    refused = dict(REFUSED, size=None, **other)
    base = [tr(0), tr(100), trade(150, trade_id="z", **refused), tr(200)]
    engine, rows = lmi([*base])
    assert bought(rows[-1]) == 300.0 and status(rows[-1])["flow"] == Q
    # Le doute n'est pas perdu : il attend l'ouverture de son marche.
    row = feed(engine, [tr(300, **other)])[-1]
    assert bought(row) == 100.0 and reasons(row, "flow") == ["UNCONVERTED_TRADES"]
    assert status(feed(engine, [tr(10_151, **other)])[-1])["flow"] == Q


def test_gpt12_le_doute_d_ailleurs_n_est_jamais_perdu():
    """Deux autres sessions : chacune garde le sien jusqu'a son ouverture."""
    refused = dict(REFUSED, size=None)
    items = [tr(0), trade(10, session_id="s2", **refused)]
    items += [trade(5, session_id="s3", **refused), tr(30, session_id="s2")]
    engine, rows = lmi(items)
    assert reasons(rows[-1], "flow") == ["UNCONVERTED_TRADES"]
    row = feed(engine, [tr(10_010, session_id="s2"), tr(10_011, session_id="s2")])
    assert [status(r)["flow"] for r in row] == [N, Q]  # date de 10, pas de 5


def test_gpt12_une_refusee_sans_heure_d_ailleurs_se_date_a_l_ouverture():
    lost = trade(10, session_id="s2")
    lost.timestamp_ms = None
    engine, _ = lmi([tr(0), lost, tr(30, session_id="s2")])
    later = [tr(ts, session_id="s2") for ts in (10_030, 10_031)]
    assert [status(r)["flow"] for r in feed(engine, later)] == [N, Q]


# --------------------------------------------------------------------------
# GPT-13 : un refus etranger ne touche que son propre marche, une seule fois
# --------------------------------------------------------------------------


def lost(ts, session, *, undated=False, **extra):
    """Transaction refusee d'une session, avec ou sans heure source."""
    item = trade(ts, session_id=session, **{**REFUSED, "size": None, **extra})
    if undated:
        item.timestamp_ms = None
    return item


def on(ts, session, **extra):
    return tr(ts, session_id=session, **extra)


def flows(items):
    return [reasons(row, "flow") for row in lmi(items)[1]]


NONE, LOST = [], ["UNCONVERTED_TRADES"]


@pytest.mark.parametrize("undated", [False, True])
def test_gpt13_un_refus_ne_touche_pas_une_autre_session(undated):
    items = [on(0, "A"), lost(50, "B", undated=undated), on(100, "C"), on(200, "B")]
    assert flows(items) == [NONE, NONE, LOST]


@pytest.mark.parametrize("undated", [False, True])
def test_gpt13_un_refus_ne_sert_qu_une_fois(undated):
    items = [on(0, "A"), lost(50, "B", undated=undated), on(100, "B")]
    items += [on(200, "C"), on(300, "B"), on(400, "A")]
    assert flows(items) == [NONE, LOST, NONE, NONE, NONE]


def test_gpt13_deux_refus_de_deux_sessions_ne_se_melangent_pas():
    bad = dict(contract_source="static", size=1.0, conversion="OK")
    items = [on(0, "A"), lost(10, "B"), lost(9_000, "C", **bad)]
    engine, rows = lmi([*items, on(9_500, "B"), on(10_011, "B"), on(10_020, "C")])
    got = [reasons(row, "flow") for row in rows]
    assert got == [NONE, LOST, NONE, ["CONVERSION_CONTRADICTION"]]
    assert engine.skipped_trades == 2 and not engine._elsewhere


@pytest.mark.parametrize("gap, want", [(9_999, LOST), (10_000, LOST), (10_001, NONE)])
def test_gpt13_un_refus_perime_avant_l_ouverture(gap, want):
    assert flows([on(0, "A"), lost(50, "B"), on(50 + gap, "B")]) == [NONE, want]


def test_gpt13_un_refus_perime_ne_dure_pas_apres_l_ouverture():
    items = [on(0, "A"), lost(50, "B"), on(100, "B"), on(10_050, "B"), on(10_051, "B")]
    assert flows(items) == [NONE, LOST, LOST, NONE]


def test_gpt13_une_heure_future_ne_sort_pas_de_sa_session():
    items = [on(0, "A"), lost(3_600_000, "B"), on(100, "C"), on(50_000, "C")]
    assert flows(items) == [NONE, NONE, NONE]


def test_gpt13_un_refus_avant_toute_transaction_attend_sa_session():
    assert flows([lost(50, "B"), on(100, "A"), on(200, "B")]) == [NONE, LOST]
    assert flows([lost(50, "B"), on(100, "B"), on(10_051, "B")]) == [LOST, NONE]


def test_gpt13_une_perte_avant_toute_transaction_se_perime():
    """Sans heure connue, elle date de la premiere transaction."""
    loss = fact(0, "LOSS", channel="trade")
    items = [loss, tr(100), tr(10_100), tr(10_101)]
    assert flows(items) == [["TRADE_LOSS"], ["TRADE_LOSS"], NONE]


def test_gpt13_le_dernier_refus_de_chaque_motif_compte():
    items = [on(0, "A"), lost(9_000, "B"), lost(50, "B"), on(10_100, "B")]
    assert flows(items) == [NONE, LOST]


@pytest.mark.parametrize("order", [(True, False), (False, True)])
def test_gpt13_un_refus_date_ne_cache_pas_un_refus_sans_heure(order):
    waiting = [lost(50, "B", undated=undated) for undated in order]
    assert flows([on(0, "A"), *waiting, on(60_000, "B")]) == [NONE, LOST]


def test_gpt13_la_memoire_reste_bornee():
    engine, _ = lmi([on(0, "A")])
    for i in range(2_000):
        feed(engine, [lost(i, f"S{i}"), lost(i, f"S{i}", undated=True)])
    assert len(engine._elsewhere) == 64 and len(engine._overflow) == 2
    assert len(engine._seen) == 1
    assert engine._log.since(0) == set() and not engine._liquidity._recent_doubts
    row = feed(engine, [on(2_100, "A")])[-1]
    assert bought(row) == 200.0 and status(row)["flow"] == Q


def test_gpt13_le_plus_ancien_en_attente_est_oublie_mais_pas_son_doute():
    items = [on(0, "A"), lost(1, "S0"), *(lost(2, f"S{i}") for i in range(1, 64))]
    items += [lost(3, "S0"), lost(4, "S64")]  # S0 revient : S1 est le plus ancien
    engine, _ = lmi(items)
    assert "S1" not in {key[-1] for key in engine._elsewhere}
    assert "S0" in {key[-1] for key in engine._elsewhere}
    # Sans nom, le doute touche toute ouverture, puis se perime.
    rows = feed(engine, [on(100, "S1"), on(200, "Z"), on(10_003, "Y"), on(10_004, "Z")])
    assert [reasons(row, "flow") for row in rows] == [LOST, LOST, NONE, NONE]


@pytest.mark.parametrize("last", [dict(), dict(undated=True)])
def test_gpt13_un_doute_sans_nom_se_perime_toujours(last):
    """Meme date d'une heure future, ou sans heure."""
    items = [on(0, "A"), lost(3_600_000, "S", **last)]
    items += [lost(1, f"S{i}") for i in range(64)]
    items += [on(100, "Y"), on(10_100, "Z"), on(10_101, "Y"), on(10_102, "Z")]
    assert flows(items) == [NONE, LOST, LOST, NONE, NONE]


@pytest.mark.parametrize(
    "refused, want",
    [
        (lost(250, "B"), LOST),
        (lost(400, "B"), NONE),  # posterieur aux carnets
        (lost(400, "B", undated=True), LOST),
        (lost(250, "C"), NONE),
    ],
)
def test_gpt13_le_carnet_deja_mesure_apprend_le_refus_de_sa_session(refused, want):
    books = [book(ts, last_version=v, session_id="B") for v, ts in ((1, 200), (2, 300))]
    rows = lmi([on(0, "A"), books[0], refused, books[1], on(500, "B")])[1]
    assert rows[-1]["liquidity"] is not None
    assert reasons(rows[-1], "liquidity") == want


def test_gpt13_un_doute_sans_nom_perime_ne_revient_pas():
    """Meme si un marche plus ancien s'ouvre ensuite."""
    items = [on(0, "A"), *(lost(1, f"S{i}") for i in range(65))]
    items += [on(20_000, "Y"), on(5_000, "Z", received_ms=H + 20_010)]
    assert flows(items) == [NONE, NONE, NONE]


def test_gpt13_le_refus_d_une_session_epargne_le_carnet_d_une_autre():
    books = [book(ts, last_version=ts, session_id="B") for ts in (200, 300)]
    items = [on(0, "C"), lost(250, "A"), *books, on(400, "A"), on(500, "B")]
    rows = lmi(items)[1]
    assert reasons(rows[1], "flow") == LOST
    assert reasons(rows[2], "liquidity") == NONE


def test_gpt13_le_carnet_deja_mesure_garde_ses_autres_doutes():
    extra = dict(session_id="B", received_ms=None)
    books = [book(ts, last_version=ts, **extra) for ts in (200, 300)]
    row = lmi([on(0, "A"), lost(250, "B"), *books, on(500, "B")])[1][-1]
    assert reasons(row, "liquidity") == ["BOOK_RECEPTION_UNKNOWN", *LOST]


@pytest.mark.parametrize("age, want", [(5_000, LOST), (5_001, NONE)])
def test_gpt13_le_carnet_deja_mesure_garde_sa_duree(age, want):
    books = [
        book(ts, last_version=v, session_id="B") for v, ts in ((1, 5_900), (2, 6_000))
    ]
    items = [on(0, "A"), lost(6_000 - age, "B"), *books, on(6_100, "B")]
    assert reasons(lmi(items)[1][-1], "liquidity") == want


# --------------------------------------------------------------------------
# GPT-10 : un carnet refuse pour lui-meme n'agit qu'une fois admis
# --------------------------------------------------------------------------

OWN = {  # defaut propre au carnet : motif a l'admission
    "secours": (DEGRADED, "BOOK_CONVERSION_DEGRADED"),
    "arrondi": (dict(precision="LOSSY"), "BOOK_PRECISION_LOSS"),
    "contradiction": (dict(contract_source="static"), "BOOK_CONVERSION_CONTRADICTION"),
    "refuse": (REFUSED, "BOOK_CONVERSION_REFUSED"),
    "un seul cote": (dict(one_sided=True), "ONE_SIDED"),
    "multiplicateur": (dict(contract_size="0.001"), "ONLY_ONE_BOOK"),
}
BROKEN = {  # continuite perdue : effet immediat, inchange
    "statut": (dict(status="SEQUENCE_GAP"), "BOOK_SEQUENCE_GAP"),
    "increment": (dict(is_snapshot=False), "NOT_A_FULL_BOOK"),
    "epoque": (dict(epoch=2), "ONLY_ONE_BOOK"),
    "sans heure": (dict(untimed=True), "UNTIMED"),
}


def bk(ts, version, **extra):
    one_sided, untimed = extra.pop("one_sided", False), extra.pop("untimed", False)
    found = book(ts, last_version=version, **{"precision": "EXACT", **extra})
    if one_sided:
        found.asks = []
    if untimed:
        found.timestamp_ms = None
    return found


def busy():
    """80 achats puis deux carnets : liquidite de version 2, etat d'absorption."""
    return [*[tr(i * 10) for i in range(80)], bk(800, 1), bk(810, 2)]


def ahead(extra, ts=1_000, at=840):
    return bk(ts, 3, received_ms=H + at, **extra)


def facts(row):
    """Ce que la liquidite et l'etat disent, sans le rang de la mesure."""
    return (
        row["liquidity"],
        row["state"],
        row["state_confidence"],
        row["liquidity_reason"],
        status(row),
    )


def tracked():
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=0)
    broken: list = []
    engine.on_break(broken.append)
    return engine, broken


@pytest.mark.parametrize("name", OWN)
def test_gpt10_avant_l_admission_rien_ne_change(name):
    plain = lmi([*busy(), tr(900)])[1][-1]
    assert plain["state"] == "absorption_buy" and status(plain)["liquidity"] == Q
    engine, broken = tracked()
    row = feed(engine, [*busy(), ahead(OWN[name][0]), tr(900)])[-1]
    assert facts(row) == facts(plain) and row["liquidity_status"] == "FALLBACK"
    assert engine.last_state.value == plain["state"] and broken == []


@pytest.mark.parametrize("name", OWN)
@pytest.mark.parametrize("ts, admitted", [(999, False), (1_000, True), (6_500, True)])
def test_gpt10_le_motif_agit_des_l_admission_et_y_reste(name, ts, admitted):
    extra, why = OWN[name]
    engine, broken = tracked()
    row = feed(engine, [*busy(), ahead(extra), tr(900), tr(ts)])[-1]
    if admitted:
        assert (row["liquidity"], row["state"]) == (None, None)
        assert row["liquidity_reason"] == why and engine.last_state is None
        assert status(row)["liquidity"] == status(row)["state"] == OFF
    else:
        assert row["liquidity"]["version"] == 2 and row["state"] == "absorption_buy"
    assert broken == [] and status(row)["flow"] == Q


@pytest.mark.parametrize("name", OWN)
def test_gpt10_un_carnet_recu_apres_la_transaction_attend(name):
    """Anterieur a la source, mais recu a 950 : inconnu de la transaction de 900."""
    items = [*busy(), tr(900), ahead(OWN[name][0], 850, 950)]
    engine, rows = lmi(items)
    assert engine.last_state.value == rows[-1]["state"] == "absorption_buy"
    row = feed(engine, [tr(960)])[-1]
    assert row["liquidity"] is None and row["liquidity_reason"] == OWN[name][1]


@pytest.mark.parametrize("name", BROKEN)
def test_gpt10_une_rupture_agit_a_la_reception(name):
    extra, why = BROKEN[name]
    engine, broken = tracked()
    feed(engine, [*busy(), tr(890)])
    assert engine.last_state is not None
    feed(engine, [ahead(extra)])
    assert engine.last_state is None and len(broken) == 1
    row = feed(engine, [tr(900)])[-1]
    assert row["liquidity"] is None and row["liquidity_reason"] == why


@pytest.mark.parametrize("name", OWN)
def test_gpt10_reprise_sur_deux_carnets_valables(name):
    engine, _ = tracked()
    feed(engine, [*busy(), ahead(OWN[name][0]), tr(900), bk(1_010, 4)])
    row = feed(engine, [tr(1_020)])[-1]
    assert (row["liquidity"], row["liquidity_reason"]) == (None, "ONLY_ONE_BOOK")
    row = feed(engine, [bk(1_030, 5), tr(1_040)])[-1]
    assert (row["liquidity"]["previous_version"], row["liquidity"]["version"]) == (4, 5)
    assert row["state"] == "absorption_buy" and row["assessment"]["scientific"] == Q


@pytest.mark.parametrize(
    "name", ["secours", "arrondi", "contradiction", "un seul cote"]
)
def test_gpt10_un_vieux_carnet_refuse_ne_touche_pas_le_courant(name):
    row = lmi([*busy(), bk(805, 1, received_ms=H + 840, **OWN[name][0]), tr(900)])[1]
    assert facts(row[-1]) == facts(lmi([*busy(), tr(900)])[1][-1])


def test_gpt10_l_etat_calme_ne_depend_pas_d_un_carnet_a_venir():
    first = bk(500, 1, received_ms=H + 50, **DEGRADED)
    row = lmi([tr(0), first, tr(100)])[1][-1]
    assert (row["state"], row["liquidity_reason"]) == ("quiet", "NOT_YET_KNOWN")
    row = lmi([tr(0), first, tr(100), tr(500)])[1][-1]
    assert row["state"] is None


def test_gpt10_l_epoque_d_un_carnet_refuse_ne_revient_pas_apres_rupture():
    items = [*busy(), bk(820, 3, **DEGRADED), fact(830, "BOOK_BROKEN")]
    row = lmi([*items, bk(840, 4), bk(850, 5), tr(900)])[1][-1]
    assert row["liquidity"] is None and row["state"] is None
    assert row["liquidity_reason"] == "BOOK_BROKEN:VERSION_GAP"
    row = lmi([*items, bk(840, 4, epoch=2), bk(850, 5, epoch=2), tr(900)])[1][-1]
    assert row["liquidity"]["version"] == 5


def test_gpt10_une_rupture_sans_mesure_n_annonce_rien():
    engine, broken = tracked()
    feed(engine, [tr(0), bk(10, 1), fact(20, "BOOK_BROKEN")])
    assert broken == []


def test_gpt10_le_motif_de_rupture_dure_jusqu_au_carnet_admis():
    """Reprise : premier carnet a 840, second en avance a 1 000."""
    start = [*busy(), fact(830, "BOOK_BROKEN"), bk(840, 1, epoch=2)]
    items = [*start, bk(1_000, 2, epoch=2, received_ms=H + 845)]
    rows = lmi([*items, tr(835), tr(900), tr(1_000)])[1][-3:]
    assert [r["liquidity_reason"] for r in rows] == [
        "BOOK_BROKEN:VERSION_GAP",
        "NOT_YET_KNOWN",
        "",
    ]


def test_gpt10_aucune_difference_ne_traverse_un_carnet_refuse():
    items = [*busy(), bk(820, 3, **DEGRADED), bk(830, 4), bk(840, 5), tr(900)]
    assert lmi(items)[1][-1]["liquidity"]["previous_version"] == 4


def test_gpt10_la_reception_d_un_carnet_refuse_compte_dans_l_ordre():
    row = lmi([*busy(), ahead(DEGRADED, 850, 950), tr(900)])[1][-1]
    assert reasons(row, "flow") == ["RECEPTION_ORDER_BROKEN"]


def test_gpt10_sortie_directe(tmp_path):
    """Le fichier d'etat garde la coupure de 900 jusqu'a la suivante."""
    store = LiveStateStore(path=tmp_path / "etat.json")
    engine, _ = tracked()
    engine.on_field(store.update)
    engine.on_break(lambda why: store.invalidate("BTCUSDT", why))

    def shown():
        state = store.snapshot()["symbols"]["BTCUSDT"]
        return state["state"], state["liquidity"] and state["liquidity"]["version"]

    feed(engine, [*busy(), tr(900), ahead(DEGRADED, 1_000, 905)])
    assert shown() == ("absorption_buy", 2)
    feed(engine, [tr(950)])
    assert shown() == ("absorption_buy", 2)
    feed(engine, [tr(1_000)])
    assert shown() == (None, None)
    feed(engine, [bk(1_010, 4), bk(1_020, 5), tr(1_030)])
    assert shown() == ("absorption_buy", 5)
    feed(engine, [fact(1_035, "BOOK_BROKEN")])
    assert shown() == (None, None)


# --------------------------------------------------------------------------
# Transaction sans reception : le rattachement n'est pas atteste
# --------------------------------------------------------------------------


def test_sans_reception_la_liquidite_n_est_descriptive_qu_a_cette_coupure():
    engine, _ = tracked()
    rows = feed(engine, [*busy(), tr(890), tr(900, received_ms=None), tr(910)])[-3:]
    assert [status(r)["liquidity"] for r in rows] == [Q, D, Q]
    assert [status(r)["flow"] for r in rows] == [Q, D, D]
    assert reasons(rows[1], "liquidity") == ["TRADE_RECEPTION_UNKNOWN"]
    assert rows[0]["liquidity"] == rows[1]["liquidity"] == rows[2]["liquidity"]


# --------------------------------------------------------------------------
# GPT-14 : une execution n'explique que les carnets de son marche, cinq secondes
# --------------------------------------------------------------------------

SIDES = {"buy": "ask_consumed_usd", "sell": "bid_consumed_usd"}
SIDES["unknown"] = "unknown_consumed_usd"
FOREIGN = [dict(session_id="A"), dict(session_id="B", quote="USD")]
FOREIGN += [dict(session_id="B", product_type="spot"), dict(session_id="B", settle="X")]


def pair(ts, session="B", first=1, **extra):
    """Deux carnets de la session, le second a ``ts``."""
    extra["session_id"] = session
    return [
        bk(ts - 100, first, asks=[(101.0, 10.0)], **extra),
        bk(ts, first + 1, asks=[(101.0, 2.0)], **extra),
    ]


def seen(items, ts, session="B"):
    """(mesure, statut) publies par une transaction de la session a ``ts``."""
    row = lmi([*items, on(ts, session)])[1][-1]
    measure = row["liquidity"]
    assert measure is not None and measure["timestamp_ms"] <= H + ts
    return measure, row["assessment"]["families"]["liquidity"]


@pytest.mark.parametrize("side", SIDES)
@pytest.mark.parametrize("other", FOREIGN)
@pytest.mark.parametrize("ts", [200, 4_999, 5_000, 5_001, 3_600_000])
def test_gpt14_un_autre_marche_n_explique_aucune_baisse(ts, other, side):
    books = pair(ts)
    alone = seen(books, ts + 100)
    foreign = tr(0, 700.0, side=side, **other)
    assert seen([foreign, *books], ts + 100) == alone
    between = tr(ts - 50, 700.0, side=side, **other)
    assert seen([books[0], between, books[1]], ts + 100) == alone
    assert alone[0]["ask_removed_usd"] == 808.0 and alone[1]["status"] == Q


@pytest.mark.parametrize("side", SIDES)
@pytest.mark.parametrize(
    "ts, used", [(200, 1), (4_999, 1), (5_000, 1), (5_001, 0), (3_600_000, 0)]
)
def test_gpt14_la_duree_se_compte_depuis_le_carnet(ts, used, side):
    """Temoin positif : la meme session, dans la duree, reste retranchee."""
    books = pair(ts)
    measure, found = seen([on(0, "B", side=side), *books], ts + 100)
    assert {name: measure[name] for name in SIDES.values()} == {
        **dict.fromkeys(SIDES.values(), 0.0),
        SIDES[side]: 100.0 * used,
    }
    assert found == {"status": Q, "reasons": []}
    if not used:
        assert (measure, found) == seen(books, ts + 100)


def test_gpt14_une_execution_perimee_ne_retarde_pas_la_mesure():
    """Sa reception ne compte plus dans la disponibilite de la mesure."""
    slow = on(0, "B", received_ms=H + 5_050)
    assert seen([slow, *pair(5_000)], 5_100)[0]["available_ms"] == H + 5_050
    assert seen([slow, *pair(5_001)], 5_101)[0]["available_ms"] == H + 5_001


def test_gpt14_un_carnet_en_retard_garde_ses_executions():
    """Le carnet de 5 000, recu apres la transaction de 9 000, explique depuis 0."""
    books = pair(5_000, received_ms=H + 9_010)
    items = [on(0, "B"), on(4_000, "B"), on(9_000, "B"), *books]
    measure, found = seen(items, 9_900)
    assert measure["ask_consumed_usd"] == 200.0 and found["status"] == Q


def test_gpt14_un_carnet_d_une_autre_session_n_efface_rien():
    items = [on(0, "A"), *pair(200), *pair(400, "A", 7)]
    measure, found = seen(items, 500, "A")
    assert measure["ask_consumed_usd"] == 100.0 and found["status"] == Q


@pytest.mark.parametrize("ts, status_", [(5_000, N), (5_001, Q)])
def test_gpt14_des_executions_oubliees_le_disent(ts, status_):
    """B a ferme les fenetres de A : ses executions ne sont plus la."""
    items = [on(0, "A"), on(50, "B"), *pair(ts, "A")]
    measure, found = seen(items, ts + 100, "A")
    assert measure["ask_consumed_usd"] == 0.0 and found["status"] == status_
    assert found["reasons"] == ([] if status_ == Q else ["EXECUTIONS_FORGOTTEN"])
    row = lmi([*items, on(ts + 100, "A")])[1][-1]
    assert (row["state"] is None) or status_ == Q


def test_gpt14_un_carnet_trop_en_retard_dit_ses_executions_oubliees():
    tracker = LiquidityTracker()
    for ts in (0, 4_000, 14_000):
        tracker.on_trade(on(ts, "B"))
    tracker.on_book(pair(5_000)[0])
    found = tracker.on_book(pair(5_000)[1])
    assert found.ask_consumed_usd == 100.0
    assert found.doubts == ("EXECUTIONS_FORGOTTEN",)
    tracker.reset()
    assert [tracker.on_book(b) for b in pair(9_000)][-1].doubts == ()


@pytest.mark.parametrize("ts, tainted", [(5_000, True), (5_001, False)])
def test_gpt14_les_doutes_suivent_leur_marche_et_leur_duree(ts, tainted):
    doubtful = [lost(0, "B"), on(100, "B"), late(0, 110, session_id="B")]
    found = seen([*doubtful, *pair(ts)], ts + 100)[1]
    want = ["LATE_TRADES", "UNCONVERTED_TRADES"] if tainted else []
    assert found["reasons"] == want
    foreign = [lost(0, "A"), on(100, "A"), late(0, 110, session_id="A")]
    assert seen([*foreign, *pair(ts)], ts + 100)[1]["reasons"] == []


def test_gpt14_les_doutes_d_un_marche_quitte_restent_dits():
    items = [lost(0, "A"), on(100, "A"), late(0, 110, session_id="A"), on(120, "B")]
    want = ["EXECUTIONS_FORGOTTEN", "LATE_TRADES", "UNCONVERTED_TRADES"]
    assert seen([*items, *pair(300, "A")], 400, "A")[1]["reasons"] == want


def test_gpt14_les_doutes_purges_restent_dits_a_un_carnet_en_retard():
    items = [on(0, "B"), on(100, "B"), late(50, 110, session_id="B"), on(5_200, "B")]
    books = pair(4_000, received_ms=H + 5_210)
    assert seen([*items, *books], 5_300)[1]["reasons"] == ["LATE_TRADES"]


def test_gpt14_un_doute_recent_garde_son_heure():
    """Fondu dans les anciens, il couvrirait aussi le trou qui les separe."""
    tracker = LiquidityTracker()
    tracker.on_trade(on(10_000, "B"))
    for ts in (-1_000, 5_000):
        tracker.on_doubt(H + ts, ["LATE_TRADES"], market_identity(on(0, "B")))
    assert [tracker.on_book(b) for b in pair(4_500)][-1].doubts == ()
    assert tracker.on_book(pair(5_000, first=2)[1]).doubts == ("LATE_TRADES",)


def test_gpt14_un_refus_sans_heure_attend_un_carnet_de_son_marche():
    items = [on(0, "A"), lost(50, "B", undated=True), *pair(200, "A")]
    engine, _ = lmi([*items, *pair(3_600_000)])
    assert engine._measures[-1].doubts == tuple(LOST)


def test_gpt14_la_perte_d_une_session_n_en_touche_pas_une_autre():
    engine, _ = lmi([on(0, "B"), _loss("B"), *pair(3_600_100, "A")])
    assert engine._measures[-1].doubts == ()


def test_gpt14_une_perte_couvre_jusqu_a_la_derniere_transaction():
    """Le premier carnet qui la suit peut etre plus ancien qu'elle."""
    items = [
        on(0, "B"),
        on(3_000, "B"),
        _loss("B"),
        pair(100, received_ms=H + 3_010)[1],
    ]
    engine, _ = lmi([*items, *pair(5_200, first=3)])
    assert engine._measures[-1].doubts == ("TRADE_LOSS",)


@pytest.mark.parametrize("opened", ["A", "B"])
@pytest.mark.parametrize(
    "refusal, tainted",
    [
        (lost(-4_800, "B", received_ms=H + 210), True),
        (lost(-4_801, "B", received_ms=H + 210), False),
        (lost(200, "B", received_ms=H + 210), True),
        (lost(201, "B", received_ms=H + 210), False),
        (lost(150, "B", undated=True, received_ms=H + 210), True),
        (lost(150, "A", received_ms=H + 210), False),
        (lost(150, "A", undated=True, received_ms=H + 210), False),
    ],
)
def test_gpt14_un_refus_appris_apres_la_mesure_la_marque(opened, refusal, tainted):
    """Que sa session soit ouverte ou non, elle n'est plus publiee sans doute."""
    engine, _ = lmi([on(0, opened), *pair(200), refusal])
    assert engine._measures[-1].doubts == (tuple(LOST) if tainted else ())


def test_gpt14_les_doutes_appris_apres_la_mesure_s_ajoutent():
    items = [on(0, "B"), on(250, "B"), lost(100, "B"), *pair(200)]
    engine, _ = lmi([*items, late(150, 260, session_id="B")])
    assert engine._measures[-1].doubts == ("LATE_TRADES", *LOST)
    feed(engine, [_loss("")])
    assert engine._measures[-1].doubts == ("LATE_TRADES", "TRADE_LOSS", *LOST)


def test_gpt14_un_defaut_de_collecte_touche_encore_la_liquidite():
    """Sans doute sur une execution, l'ordre de reception casse suffit."""
    items = [on(0, "B"), *pair(200), on(250, "B", received_ms=H + 100)]
    engine, _ = lmi(items)
    assert engine._measures[-1].doubts == ()
    found = seen(items, 300)[1]
    assert found["reasons"] == ["RECEPTION_ORDER_BROKEN"]


def test_gpt14_une_transaction_comptee_apres_la_mesure_n_y_met_pas_son_doute():
    """Elle n'est pas dans la mesure ; un carnet suivant, lui, la retranche."""
    items = [on(0, "B"), *pair(200), on(150, "B", **DEGRADED)]
    engine, _ = lmi(items)
    assert engine._measures[-1].doubts == ()
    feed(engine, pair(400, first=3))
    assert "TRADE_CONVERSION_DEGRADED" in engine._measures[-1].doubts


def test_gpt14_deux_refus_en_attente_restent_dits():
    """Le plus recent, posterieur au carnet, ne cache pas le premier."""
    items = [on(0, "A"), lost(100, "B"), lost(400, "B"), *pair(300)]
    assert seen(items, 500)[1]["reasons"] == LOST


def _loss(session):
    return replace(fact(3_600_000, "LOSS", channel="trade"), session_id=session)


@pytest.mark.parametrize("session, tainted", [("B", True), ("", True), ("A", False)])
def test_gpt14_une_perte_apres_un_long_silence(session, tainted):
    """Sans heure source, elle date du premier carnet qui la suit."""
    late_hour = 3_600_100
    items = [on(0, "B"), *pair(3_599_900), _loss(session), *pair(late_hour, first=3)]
    want = ["TRADE_LOSS"] if tainted else []
    assert seen(items, late_hour + 50)[1]["reasons"] == want
    for gap, still in ((4_900, want), (4_901, [])):
        after = [*items, *pair(late_hour + gap, first=5)]
        assert seen(after, late_hour + gap + 50)[1]["reasons"] == still


def test_gpt14_une_perte_sans_session_touche_tout_marche():
    items = [on(0, "A"), _loss(""), *pair(3_600_100)]
    assert seen(items, 3_600_200)[1]["reasons"] == ["TRADE_LOSS"]


def test_gpt14_la_memoire_des_doutes_reste_bornee():
    engine, _ = lmi([on(0, "A")])
    for i in range(1_000):
        feed(engine, [lost(i, f"S{i}"), lost(i, f"T{i}", undated=True)])
    tracker = engine._liquidity
    assert len(tracker._spans) == 65 and len(tracker._undated) == 65
    # Le nom oublie, le doute reste, pour tout marche, jusqu'a sa peremption.
    feed(engine, pair(5_900, "Z"))
    assert "UNCONVERTED_TRADES" in engine._measures[-1].doubts
    feed(engine, pair(20_000, "Z", 3))
    assert engine._measures[-1].doubts == ()


def test_gpt14_changer_souvent_de_session_reste_borne():
    engine, _ = lmi([on(ts, f"S{ts}") for ts in range(500)])
    assert len(engine._liquidity._spans) == 65
    assert len(engine._liquidity._recent_trades) == 1


# --------------------------------------------------------------------------
# GPT-15 : une execution connue a la publication manque dans la mesure
# --------------------------------------------------------------------------

AFTER = "EXECUTIONS_AFTER_MEASURE"


@pytest.mark.parametrize("side", SIDES)
@pytest.mark.parametrize(
    "ts, missed", [(-4_801, False), (-4_800, True), (150, True), (200, True), (201, 0)]
)
def test_gpt15_une_execution_apprise_apres_la_mesure_le_dit(ts, missed, side):
    """Les montants restent ceux du carnet ; seul le verdict change."""
    alone, _ = seen(pair(200), 300)
    items = [*pair(200), on(ts, "B", side=side, received_ms=H + 250)]
    measure, found = seen(items, 300)
    assert measure == alone and measure["ask_consumed_usd"] == 0.0
    assert found["reasons"] == ([AFTER] if missed else [])
    assert found["status"] == (N if missed else Q)


def test_gpt15_a_la_meme_milliseconde_le_rang_d_arrivee_decide():
    """Meme heure et meme reception : comptee avant le carnet, ou apres."""
    first, second = pair(200)
    same = on(200, "B")
    before, clean = seen([first, same, second], 300)
    after, missed = seen([first, second, same], 300)
    assert (before["ask_consumed_usd"], clean["reasons"]) == (100.0, [])
    assert (after["ask_consumed_usd"], missed["reasons"]) == (0.0, [AFTER])


def test_gpt15_la_transaction_publiee_compte_elle_meme():
    row = lmi([*pair(200), on(200, "B")])[1][-1]
    assert reasons(row, "liquidity") == [AFTER] and reasons(row, "flow") == []


@pytest.mark.parametrize("other", FOREIGN)
def test_gpt15_une_execution_d_un_autre_marche_n_y_manque_pas(other):
    items = [on(0, "B"), *pair(200), tr(150, side="buy", **other)]
    engine, _ = lmi(items)
    assert not engine._measures[-1].incomplete


def test_gpt15_la_mesure_suivante_l_integre():
    items = [*pair(200), on(150, "B", received_ms=H + 250)]
    measure, found = seen([*items, pair(400, first=2)[1]], 500)
    assert measure["ask_consumed_usd"] == 100.0 and found["reasons"] == []


def test_gpt15_toutes_les_mesures_en_avance_sont_marquees():
    """Une transaction plus ancienne que plusieurs carnets manque dans chacun."""
    books = [bk(ts, i + 1, session_id="B") for i, ts in enumerate((100, 200, 300))]
    engine, _ = lmi([*books, on(150, "B"), on(150, "B", trade_id="x")])
    assert [getattr(m, "incomplete", None) for m in engine._measures] == [
        None,
        True,
        True,
    ]
    feed(engine, [bk(400, 4, session_id="B"), on(350, "B")])
    assert [m.incomplete for m in list(engine._measures)[1:]] == [True, True, True]


@pytest.mark.parametrize("received, known", [(150, True), (250, False)])
def test_gpt15_aucun_etat_sur_une_mesure_incomplete(received, known):
    """Temoin : a temps, la meme transaction laisse un etat."""
    first, second = pair(200)
    big = tr(150, 500_000.0, session_id="B", received_ms=H + received)
    items = [first, big, second] if known else [first, second, big]
    row = lmi([*items, tr(300, 500_000.0, session_id="B")])[1][-1]
    assert (row["state"] is not None) == known
    assert row["assessment"]["families"]["flow"]["status"] == Q
    state = row["assessment"]["families"]["state"]
    assert known or state == {"status": OFF, "reasons": [AFTER]}


def test_gpt15_quiet_reste_possible_mais_pas_qualifie():
    row = lmi([*pair(200), on(150, "B"), on(300, "B")])[1][-1]
    assert row["state"] == "quiet"
    assert row["assessment"]["families"]["state"]["status"] == N


def test_gpt15_rien_n_est_refait():
    """Une sortie passee ne change pas ; un prefixe rejoue donne la meme."""
    items = [on(0, "B"), *pair(200), on(210, "B")]
    fields = []
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=0)
    engine.on_field(fields.append)
    feed(engine, items)
    before = [f.as_dict() for f in fields]
    # 210 vient apres le carnet de 200 ; celui de 400 precede une execution de 390.
    feed(
        engine, [pair(400, first=2)[1], on(390, "B", received_ms=H + 410), on(500, "B")]
    )
    assert [f.as_dict() for f in fields[: len(before)]] == before
    assert lmi(items)[1] == before
    assert reasons(before[-1], "liquidity") == []
    assert reasons(fields[-1].as_dict(), "liquidity") == [AFTER]


# --------------------------------------------------------------------------
# GPT-16 : une perte apres un silence touche le flux qui reprend
# --------------------------------------------------------------------------

HOUR = 3_600_000
KINDS = {"LOSS": ["TRADE_LOSS"], "DISCONNECTED": ["TRADE_DISCONNECTED"]}


def gone(session, kind="LOSS", ts=HOUR):
    return replace(fact(ts, kind, channel="trade"), session_id=session)


@pytest.mark.parametrize("books", [False, True])
@pytest.mark.parametrize("session", ["A", ""])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("silence", [100, 10_000, 10_001, HOUR])
def test_gpt16_une_perte_apres_un_silence_touche_le_flux(silence, kind, session, books):
    last = HOUR + 200
    quiet = pair(last, "A") if books else []
    items = [on(last - silence, "A"), gone(session, kind), *quiet]
    items += [on(ts, "A") for ts in (last, last + 10_000, last + 10_001)]
    assert flows(items) == [NONE, KINDS[kind], KINDS[kind], NONE]
    row = lmi(items)[1][1]
    assert row["assessment"]["families"]["flow"]["status"] == N
    assert row["assessment"]["families"]["state"]["status"] == N


def test_gpt16_sans_perte_le_silence_seul_ne_touche_rien():
    items = [on(0, "A"), *pair(HOUR, "A"), on(HOUR + 100, "A")]
    assert flows(items) == [NONE, NONE]


def test_gpt16_l_heure_locale_du_fait_ne_date_rien():
    """L'horloge de reception peut avancer ou retarder sur la source."""
    for ts in (0, 10 * HOUR):
        items = [on(0, "A"), gone("A", ts=ts), on(HOUR, "A"), on(HOUR + 10_001, "A")]
        assert flows(items) == [NONE, KINDS["LOSS"], NONE]


def test_gpt16_la_perte_d_une_session_attend_la_reprise_de_la_sienne():
    items = [on(0, "A"), gone("B"), on(HOUR, "A"), on(HOUR + 10, "B")]
    assert flows(items) == [NONE, NONE, KINDS["LOSS"]]
    # Une seule fois : ni une autre session, ni la sienne plus tard.
    items += [on(HOUR + 20, "C"), on(HOUR + 30, "B")]
    assert flows(items) == [NONE, NONE, KINDS["LOSS"], NONE, NONE]


def test_gpt16_une_deconnexion_ne_touche_pas_la_session_suivante():
    items = [on(0, "A"), gone("A", "DISCONNECTED"), *pair(HOUR + 100)]
    engine, rows = lmi([*items, on(HOUR + 200, "B")])
    assert [reasons(row, "flow") for row in rows] == [NONE, NONE]
    assert reasons(rows[-1], "liquidity") == []


def test_gpt16_un_carnet_d_une_autre_session_ne_cache_pas_la_perte():
    """Le carnet courant est a B, le flux courant a A."""
    items = [on(0, "A"), *pair(HOUR - 100), gone("A"), on(HOUR + 100, "A")]
    assert flows(items) == [NONE, KINDS["LOSS"]]


def test_gpt16_sans_session_la_perte_touche_aussi_un_marche_qui_ouvre():
    items = [on(0, "A"), gone(""), on(HOUR, "A"), on(HOUR + 10, "B")]
    items += [on(HOUR + 10_000, "C"), on(HOUR + 10_001, "D")]
    lost_ = KINDS["LOSS"]
    assert flows(items) == [NONE, lost_, lost_, lost_, NONE]


def test_gpt16_un_autre_symbole_ne_touche_rien():
    engine, _ = lmi([on(0, "A")])
    feed(engine, [replace(gone("A"), symbol="ETHUSDT")])
    engine.symbol = ""  # un moteur sans symbole recoit tout
    feed(engine, [replace(gone(""), symbol="ETHUSDT")])
    assert reasons(feed(engine, [on(HOUR, "A")])[-1], "flow") == []


@pytest.mark.parametrize("ts, tainted", [(5_000, True), (5_001, False)])
@pytest.mark.parametrize("known", [False, True])
def test_gpt16_la_liquidite_d_une_session_encore_inconnue(known, ts, tainted):
    """La perte date du premier carnet de sa session, meme avant son flux."""
    first = [on(HOUR - 5, "B"), on(HOUR - 4, "A")] if known else [on(HOUR, "A")]
    books = [pair(HOUR + 100)[0], *pair(HOUR + ts, first=2)]
    engine, _ = lmi([*first, gone("B"), *books])
    want = ("TRADE_LOSS",) if tainted else ()
    got = [d for d in engine._measures[-1].doubts if d == "TRADE_LOSS"]
    assert tuple(got) == want


@pytest.mark.parametrize("ts, tainted", [(5_000, True), (5_001, False)])
def test_gpt16_un_carnet_en_retard_n_avance_pas_la_borne(ts, tainted):
    """Session encore inconnue : son premier carnet precede sa transaction."""
    first = pair(HOUR - 2_900, received_ms=H + HOUR + 10)
    items = [on(HOUR - 10, "A"), gone("B"), on(HOUR, "B"), *first]
    engine, _ = lmi([*items, bk(HOUR + ts, 3, session_id="B")])
    assert ("TRADE_LOSS" in engine._measures[-1].doubts) == tainted


@pytest.mark.parametrize("ts, tainted", [(5_000, True), (5_001, False)])
def test_gpt16_un_refus_sans_heure_garde_la_date_du_dernier_flux(ts, tainted):
    """Le premier carnet suivant, en retard, ne raccourcit pas son doute."""
    items = [on(3_000, "B"), lost(3_010, "B", undated=True)]
    items += [bk(100, 1, session_id="B", received_ms=H + 3_020)]
    items += [bk(3_000 + ts, 2, session_id="B")]
    engine, _ = lmi(items)
    assert ("UNCONVERTED_TRADES" in engine._measures[-1].doubts) == tainted


@pytest.mark.parametrize("kind", ["CONNECTED", "HEARTBEAT"])
def test_gpt16_une_reprise_n_est_pas_une_perte(kind):
    items = [on(0, "A"), gone("A", kind), *pair(HOUR, "A"), on(HOUR + 100, "A")]
    engine, rows = lmi(items)
    assert [reasons(row, "flow") for row in rows] == [NONE, NONE]
    assert engine._measures[-1].doubts == () and not engine._lost


def test_gpt16_une_perte_sans_session_avant_tout_flux_touche_les_carnets():
    engine, _ = lmi([gone(""), *pair(HOUR)])
    assert engine._measures[-1].doubts == ("TRADE_LOSS",)


def test_gpt16_une_mesure_posterieure_a_la_perte_ne_la_porte_pas():
    """Le flux de 10 s la porte encore ; la mesure de 5 s, non."""
    items = [on(0, "B"), gone("B"), *pair(HOUR), on(HOUR + 10, "B")]
    row = lmi([*items, *pair(HOUR + 6_000, first=3), on(HOUR + 6_100, "B")])[1][-1]
    assert reasons(row, "flow") == KINDS["LOSS"]
    assert reasons(row, "liquidity") == []


def test_gpt16_la_memoire_des_pertes_reste_bornee():
    engine, _ = lmi([on(0, "A")])
    for i in range(500):
        feed(engine, [gone(f"S{i}")])
    assert len(engine._lost) == len(engine._unheard) == 65
    # Le nom oublie, le doute reste, pour la prochaine transaction comptee.
    assert reasons(feed(engine, [on(HOUR, "Z")])[-1], "flow") == KINDS["LOSS"]
    assert len(engine._lost) == 64
    assert reasons(feed(engine, [on(HOUR + 10_001, "Z")])[-1], "flow") == []


# --------------------------------------------------------------------------
# GPT-17 : un refus sans heure pendant un silence touche le flux qui reprend
# --------------------------------------------------------------------------

UNTIMED = ["UNTIMED_TRADES"]


def bare(at, session="A", **extra):
    """Convertie, mais sans heure source : refusee, recue a ``at``."""
    item = tr(0, 700.0, session_id=session, received_ms=H + at, trade_id=f"u{at}")
    item.timestamp_ms = None
    return replace(item, **extra)


def resumed(last, session="A"):
    """La reprise, la borne du doute, puis la premiere hors de lui."""
    return [on(ts, session) for ts in (last, last + 10_000, last + 10_001)]


def volumes(row):
    return (row["flow"], row["resistance"])


@pytest.mark.parametrize("books", [False, True])
@pytest.mark.parametrize("count", [1, 3])
@pytest.mark.parametrize("silence", [200, 10_000, 10_001, HOUR])
def test_gpt17_un_refus_sans_heure_touche_la_reprise(silence, count, books):
    last = silence + 100
    refused = [bare(silence - 50 + i) for i in range(count)]
    quiet = pair(last, "A") if books else []
    items = [on(0, "A"), *refused, *quiet, *resumed(last)]
    engine, rows = lmi(items)
    assert [reasons(row, "flow") for row in rows] == [NONE, UNTIMED, UNTIMED, NONE]
    assert engine.skipped_trades == count
    for row in rows[1:3]:
        families = row["assessment"]["families"]
        assert families["flow"]["status"] == N
        assert families["state"]["status"] in (N, OFF)
        assert row["assessment"]["scientific"] == N
    # Aucun volume, prix ni heure ne vient d'une refusee.
    witness = lmi([on(0, "A"), *quiet, *resumed(last)])[1]
    assert list(map(volumes, rows)) == list(map(volumes, witness))
    assert [r["timestamp_ms"] for r in rows] == [r["timestamp_ms"] for r in witness]
    assert rows[3]["assessment"]["families"]["flow"]["status"] == Q


def test_gpt17_la_refusee_reste_sans_heure():
    item = bare(HOUR)
    lmi([on(0, "A"), item, on(HOUR + 100, "A")])
    assert item.timestamp_ms is None


def test_gpt17_chaque_silence_a_son_doute():
    """Servi une fois ; un nouveau refus en ouvre un nouveau."""
    items = [on(0, "A"), bare(HOUR), *resumed(HOUR + 100)]
    items += [bare(2 * HOUR), *resumed(2 * HOUR + 100)]
    assert flows(items) == [NONE, UNTIMED, UNTIMED, NONE, UNTIMED, UNTIMED, NONE]


def test_gpt17_tous_les_motifs_sans_heure_attendent_la_reprise():
    wrong = bare(HOUR + 1, contract_source="static")
    items = [on(0, "A"), lost(HOUR, "A", undated=True), wrong, on(2 * HOUR, "A")]
    row = lmi(items)[1][-1]
    want = ["CONVERSION_CONTRADICTION", "UNCONVERTED_TRADES"]
    assert reasons(row, "flow") == want
    assert row["state"] is None  # montant manquant : aucun etat, meme quiet


def test_gpt17_un_refus_date_n_attend_pas():
    """Temoin : son heure source suffit."""
    items = [on(0, "A"), lost(1_000, "A"), *resumed(HOUR)]
    assert flows(items) == [NONE, NONE, NONE, NONE]


def test_gpt17_seule_une_transaction_comptee_reprend():
    """Ni un doublon, ni un retard, ni un autre refus ne consomme le doute."""
    first = on(0, "A")
    again = late(0, HOUR + 10, session_id="A", trade_id=first.trade_id)
    old = late(-5, HOUR + 20, session_id="A")
    items = [first, bare(HOUR), again, old, lost(1, "A"), on(HOUR + 100, "A")]
    assert flows(items) == [NONE, UNTIMED]


@pytest.mark.parametrize("silence", [200, HOUR])
def test_gpt17_une_autre_session_ne_porte_ni_ne_consomme_le_doute(silence):
    items = [on(0, "A"), bare(silence), on(silence + 10, "B"), on(silence + 20, "C")]
    items += resumed(silence + 30)
    assert flows(items) == [NONE, NONE, NONE, UNTIMED, UNTIMED, NONE]
    # Consomme : revenir encore ne le ranime pas.
    items += [on(silence + 10_040, "B"), on(silence + 10_050, "A")]
    assert flows(items)[-2:] == [NONE, NONE]


@pytest.mark.parametrize("session", ["A", "B"])
def test_gpt17_sans_transaction_anterieure(session):
    """Le refus ouvre l'histoire de sa session, ou precede tout flux."""
    before = [on(0, "A")] if session == "B" else []
    items = [*before, bare(100, session), *resumed(HOUR, session)]
    assert flows(items)[-3:] == [UNTIMED, UNTIMED, NONE]


def test_gpt17_le_doute_immediat_reste():
    """Avant la reprise, ``last_state`` et les carnets le disent deja."""
    engine, _ = lmi([*busy(), tr(820)])
    assert engine.last_state is not None
    feed(engine, [replace(bare(HOUR, ""), size=None)])
    assert engine.last_state is None
    row = feed(engine, [tr(HOUR + 100)])[-1]
    assert reasons(row, "flow") == ["UNCONVERTED_TRADES"]
    assert row["state"] is None and engine.last_state is None
    row = feed(engine, [tr(HOUR + 10_101)])[-1]
    # Le flux est propre ; l'acceleration se compare encore au flux douteux.
    assert reasons(row, "flow") == [] and engine.last_state is None
    assert reasons(row, "acceleration") == ["UNCONVERTED_TRADES"]
    feed(engine, [tr(HOUR + 10_102)])
    assert engine.last_state is not None


def test_gpt17_memoire_bornee():
    engine, _ = lmi([on(0, "A"), *[bare(i) for i in range(1, 5_000)]])
    assert engine._untimed == set(UNTIMED)
    feed(engine, [on(HOUR, "A")])
    assert not engine._untimed and not engine._elsewhere
    for i in range(200):  # une session quittee avec son doute ne grossit rien
        ts = HOUR + 100 * i
        feed(engine, [on(ts, f"S{i}"), bare(ts + 1, f"S{i}")])
    assert len(engine._elsewhere) <= 64


MINUTE, FIVE = 60_000, 300_000
GAPS = {  # ce qui manque pendant le silence, et son motif au rejeu
    "sans heure": (lambda at: bare(at), "UNTIMED_TRADES"),
    "contradictoire": (
        lambda at: bare(at, contract_source="static"),
        "CONVERSION_CONTRADICTION",
    ),
    "conflit": (lambda at: bare(at, trade_id="i0"), "CONFLICTING_TRADES"),
    "perte": (lambda at: gone("A", ts=at), "LOSS_DEMONSTRATED"),
    "deconnexion": (lambda at: gone("A", "DISCONNECTED", at), "CONNECTION_LOST"),
    "illisible": (lambda at: "{", "UNREADABLE_LINES"),
}


def spans(row):
    families = row["assessment"]["families"]
    return families["trades_1m"]["reasons"], families["trades_5m"]["reasons"]


@pytest.mark.parametrize("name", GAPS)
@pytest.mark.parametrize("silence", [200, MINUTE + 1, FIVE + 1, HOUR])
def test_gpt17_rejeu_un_manque_touche_la_reprise(replay, silence, name):  # noqa: F811
    gap, reason = GAPS[name]
    last, said = silence + 100, [reason]
    ends = [last, last + MINUTE - 1, last + MINUTE, last + FIVE - 1, last + FIVE]
    flow = [on(ts, "A") for ts in ends]
    rows = replay([on(0, "A"), gap(silence), *flow])[1]
    assert [spans(row) for row in rows[1:]] == [
        (said, said),
        (said, said),
        ([], said),
        ([], said),
        ([], []),
    ]
    for row in rows[1:5]:
        assert row["assessment"]["cut"]["scientific"] == N
        assert row["qualified"] is False
    witness = replay([on(0, "A"), *flow])[1]
    for row, clean in zip(rows, witness):
        for field in ("timestamp_ms", "volume_1m", "volume_5m", "delta_5m"):
            assert row[field] == clean[field]


def test_gpt17_rejeu_sans_manque_le_silence_ne_touche_rien(replay):  # noqa: F811
    row = replay([on(0, "A"), on(HOUR, "A")])[1][-1]
    assert spans(row) == ([], []) and row["assessment"]["cut"]["scientific"] == Q


def test_gpt17_rejeu_une_autre_session_ne_porte_ni_ne_consomme(replay):  # noqa: F811
    items = [on(0, "A"), on(1, "B"), bare(HOUR), on(HOUR + 10, "B"), on(HOUR + 20, "A")]
    rows = replay([*items, on(HOUR + 20 + FIVE, "A")])[1]
    assert [spans(row)[1] for row in rows] == [[], [], [], UNTIMED, []]


@pytest.mark.parametrize("name", GAPS)
def test_gpt17_rejeu_sans_reprise_la_fin_du_fichier_le_dit(replay, name):  # noqa: F811
    gap, reason = GAPS[name]
    engine, _ = replay([on(0, "A"), gap(HOUR)])
    assert engine.tail[0]["windows"][-1]["doubts"] == [reason]


def test_gpt17_rejeu_un_retard_ne_consomme_pas_le_doute(replay):  # noqa: F811
    old = late(-5, HOUR + 10, session_id="A")
    rows = replay([on(0, "A"), bare(HOUR), old, on(HOUR + 100, "A")])[1]
    assert spans(rows[-1])[0] == UNTIMED


# --------------------------------------------------------------------------
# GPT-11 : le verdict de la coupure et celui du lot
# --------------------------------------------------------------------------

MEASURED = {"trades_1m", "trades_5m", "detectors", "book", "walls"}


def at(rows, ts):
    return next(r for r in rows if r["timestamp_ms"] == H + ts)


@pytest.mark.parametrize("end", [309_999, 310_000, 310_001])
def test_gpt11_fenetre_livree_apres_un_silence(replay, end):  # noqa: F811
    """La fenetre douteuse est connue a 10 000 ; la cadence lente la rend a la fin."""
    items = [tr(0), tr(5_001, **DEGRADED), tr(10_000), tr(end)]
    runs = {c: at(replay(items, snapshot_interval_ms=c)[1], end) for c in CADENCES}
    for cadence, row in runs.items():
        slow = cadence == 5_000
        assert row["qualified"] is (end >= 310_000 and not slow)
        assert status(row)["windows"] == (Q if row["qualified"] else N)
        # Jamais supprimee ni blanchie : l'element porte son propre doute.
        doubts = [w["doubts"] for w in row["windows"]]
        assert doubts == ([["TRADE_CONVERSION_DEGRADED"]] if slow else []) + [[], []]
        assert row["assessment"]["cut"] == {
            "scope": ["trades_1m", "trades_5m"],
            "causality": "ATTESTED",
            "scientific": Q,
        }


@pytest.mark.parametrize("end", [309_989, 309_990, 309_991])
def test_gpt11_mur_ferme_livre_apres_un_silence(replay, end):  # noqa: F811
    """Pour un mur, les 300 s partent de sa detection, ici 9 990."""
    last = bk(9_990, 2, contract_size="0.001", bids=WALL)
    items = [tr(0), bk(100, 1, bids=WALL), tr(200), tr(5_001, **DEGRADED), last]
    items += [tr(10_000), tr(end)]
    options = dict(OPTIONS, absorption_min_vol_usd=None, sweep_min_vol_usd=None)
    runs = {
        c: at(replay(items, snapshot_interval_ms=c, **options)[1], end)
        for c in CADENCES
    }
    for cadence, row in runs.items():
        slow = cadence == 5_000
        assert len(row["wall_closures"]) == slow
        assert status(row)["wall_closures"] == (N if slow or end == 309_989 else OFF)
        assert row["assessment"]["cut"] == runs[0]["assessment"]["cut"]
        assert row["assessment"]["cut"]["scientific"] == Q


@pytest.mark.parametrize("kind, name", HIDDEN)
def test_gpt11_la_coupure_ne_depend_jamais_de_la_cadence(
    replay, kind, name  # noqa: F811
):
    items = _hidden(kind, name)
    runs = {}
    for cadence in CADENCES:
        ranks: list = []
        engine, _ = replay(items, snapshot_interval_ms=cadence, **OPTIONS)
        for snap in engine.replay(on_event=ranks.append):
            runs.setdefault(len(ranks), {})[cadence] = snap.as_dict()["assessment"]
    compared = [found for found in runs.values() if len(found) > 1]
    assert compared
    for found in compared:
        assert len({repr(a["cut"]) for a in found.values()}) == 1
    for found in runs.values():
        for a in found.values():
            assert a["cut"]["scope"] == [f for f in a["scope"] if f in MEASURED]


@pytest.mark.parametrize("kind, name", HIDDEN)
def test_gpt11_la_coupure_voit_les_doutes_des_mesures(replay, kind, name):  # noqa: F811
    """Une anomalie encore dans une mesure n'est jamais cachee par ``cut``."""
    for row in replay(_hidden(kind, name), **OPTIONS)[1]:
        found = [status(row)[f] for f in row["assessment"]["cut"]["scope"]]
        want = N if N in found else D if D in found else Q
        assert row["assessment"]["cut"]["scientific"] == want
        assert row["qualified"] is False or want == Q


def test_gpt11_retrospectif_jamais_qualifie_a_la_coupure(replay):  # noqa: F811
    row = replay([tr(0), tr(100)], mode="RETROSPECTIVE")[1][-1]
    assert row["assessment"]["cut"]["scientific"] == D
    assert row["assessment"]["cut"]["causality"] == "RETROSPECTIVE"
