"""
EX-MKT-03 R4 : ce qui arrive trop tard, ce qui arrive trop tot, et la coupure.

References GPT-09 (transaction en retard dans un volume LMI qualifie), GPT-10
(carnet futur refuse qui efface une liquidite valable), GPT-11 (verdict de la
coupure confondu avec celui du lot) et GPT-12 (memoire des transactions rejetees).
"""

from __future__ import annotations

import pytest

from market_data import quality
from tests.test_ex_mkt_03_flux_r2_lecture import (  # noqa: F401 (replay : fixture)
    H,
    book,
    event,
    fact,
    replay,
    trade,
)
from tests.test_ex_mkt_03_flux_r3 import REFUSED, lmi, reasons, status

Q, N = quality.QUALIFIED, quality.NOT_QUALIFIED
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
    items = [tr(0), tr(20_000), late(ts, 20_005, 700.0), book(20_010), book(20_020)]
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
    items += [tr(25_000), book(25_010), book(25_020)]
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
    """Deux autres sessions : le prochain marche ouvert le dit, a tort ou non."""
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
