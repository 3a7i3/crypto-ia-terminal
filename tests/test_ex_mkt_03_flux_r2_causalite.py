"""
EX-MKT-03 R2, lot 2 : rejeu causal, deux modes, murs.

Reference GPT-02 : aucune mesure du carnet ne vient d'un carnet posterieur, pas
encore recu, perime ou rompu.
"""

from __future__ import annotations

import json
import random

import pytest

from market_data import replay_engine
from tests.test_ex_mkt_03_flux_r2_lecture import (  # noqa: F401 (replay : fixture)
    H,
    book,
    event,
    fact,
    replay,
    trade,
)

WALL = [(99.0, 1000.0), (98.0, 1.0), (97.0, 1.0)]
FLAT = [(99.0, 1.0), (98.0, 1.0), (97.0, 1.0)]
OPTIONS = dict(wall_min_usd=5_000.0)


def _walls(snap):
    return snap["wall_status"], snap["active_wall_count"], snap["pending_wall_count"]


# --------------------------------------------------------------------------
# GPT-02 : cas de la contre-expertise
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "items, status",
    [
        ([trade(100)], "NO_BOOK"),
        ([book(200, WALL), trade(100)], "NOT_YET_KNOWN"),
        ([book(50, WALL, received_ms=H + 300), trade(100)], "NOT_YET_KNOWN"),
        ([book(50, WALL), trade(60_000)], "STALE"),
        ([book(50, WALL), fact(60, "BOOK_BROKEN"), trade(100)], "BLOCKED:VERSION_GAP"),
        ([book(50, WALL), fact(60, "DISCONNECTED"), trade(100)], "BLOCKED:VERSION_GAP"),
    ],
)
def test_gpt02_sans_carnet_admissible_aucune_mesure(
    replay, items, status  # noqa: F811
):
    _, snaps = replay(items, **OPTIONS)
    last = snaps[-1]
    assert last["book_status"] == status
    assert _walls(last) == (status, None, None)
    for name in ("book_imbalance", "book_pressure_imbalance", "spread_bps"):
        assert last[name] is None
    assert last["book_version"] is last["book_timestamp_ms"] is None


def test_gpt02_temoin_mur_admissible(replay):  # noqa: F811
    _, snaps = replay([book(50, WALL, last_version=4), trade(100)], **OPTIONS)
    assert _walls(snaps[0]) == ("OBSERVED", 1, 0)
    assert snaps[0]["qualified"] is True
    assert (snaps[0]["book_version"], snaps[0]["book_age_ms"]) == (4, 50)


@pytest.mark.parametrize("later", [dict(), dict(received_ms=H + 90_000)])
def test_gpt02_deux_carnets_seul_le_premier_est_admissible(replay, later):  # noqa: F811
    """Le second efface le mur, mais il n'est pas encore connu."""
    ts = 60 if later else 5_000
    items = [book(50, WALL, last_version=1), book(ts, FLAT, last_version=2, **later)]
    _, snaps = replay([*items, trade(100), trade(5_100)], **OPTIONS)
    assert _walls(snaps[0]) == ("OBSERVED", 1, 0)
    assert snaps[0]["book_version"] == 1
    if not later:  # une fois anterieur et recu, il compte
        assert _walls(snaps[1]) == ("OBSERVED", 0, 1)
        assert snaps[1]["book_version"] == 2


def test_gpt02_aucune_fermeture_anticipee(replay):  # noqa: F811
    items = [book(0, WALL), book(1_000, FLAT), book(40_000, FLAT)]
    _, snaps = replay([*items, trade(1_100), trade(40_500)], **OPTIONS)
    assert snaps[0]["wall_closures"] == []
    (closed,) = snaps[1]["wall_closures"]
    assert closed["detected_at_ms"] == H + 40_000


def test_gpt02_fermeture_par_rupture_datee_plus_tard(replay):  # noqa: F811
    items = [book(0, WALL), trade(10), fact(500, "BOOK_BROKEN")]
    _, snaps = replay([*items, trade(100), trade(600)], **OPTIONS)
    assert _walls(snaps[1]) == ("BLOCKED:VERSION_GAP", None, None)
    assert [len(s["wall_closures"]) for s in snaps] == [0, 0, 1]
    assert snaps[2]["wall_closures"][0]["reason"] == "SEQUENCE_LOSS"


def test_aucune_resurrection_apres_rupture(replay):  # noqa: F811
    """Un carnet de l'epoque rompue reste refuse ; la suivante repart de zero."""
    items = [
        book(0, WALL, last_version=1),
        trade(10),
        fact(20, "BOOK_BROKEN"),
        book(30, WALL, last_version=2),
        trade(40),
        book(50, WALL, last_version=9, epoch=2),
        trade(60),
        book(70, WALL, last_version=3),
        trade(80),
    ]
    engine, snaps = replay(items, **OPTIONS)
    assert engine.stats.fates["BROKEN_EPOCH"] == 2
    assert [s["book_epoch"] for s in snaps] == [1, None, 2, 2]
    assert [s["book_version"] for s in snaps] == [1, None, 9, 9]


def test_file_d_attente_bornee_et_dite(replay, monkeypatch):  # noqa: F811
    monkeypatch.setattr(replay_engine, "_PENDING_BOOKS", 3)
    books = [book(10 + i, WALL, last_version=i + 1) for i in range(6)]
    engine, snaps = replay([book(0, WALL), trade(5), *books, trade(100)], **OPTIONS)
    assert "PENDING_BOOKS_DROPPED" in snaps[-1]["quality_flags"]
    assert snaps[-1]["qualified"] is False
    assert snaps[-1]["book_version"] == 6  # le plus recent reste utilisable
    assert snaps[-1]["wall_closures"][0]["reason"] == "PENDING_BOOKS_DROPPED"


def test_quantite_arrondie_aucun_mur(replay):  # noqa: F811
    _, snaps = replay([book(50, WALL, precision="LOSSY"), trade(100)], **OPTIONS)
    assert _walls(snaps[0]) == ("BOOK_PRECISION_LOSS", None, None)
    assert snaps[0]["spread_bps"] is not None


# --------------------------------------------------------------------------
# Quatre questions separees
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change, expected",
    [
        (dict(), ("VALID", "OK", "ATTESTED", "QUALIFIED_WITH_RESERVATIONS")),
        (
            dict(conversion="DEGRADED"),
            ("VALID", "DEGRADED", "ATTESTED", "NOT_QUALIFIED"),
        ),
        (
            dict(received_ms=None),
            ("VALID", "OK", "NOT_ATTESTED", "DESCRIPTIVE_ONLY"),
        ),
        (dict(status="UNATTESTED"), ("UNATTESTED", "OK", "ATTESTED", None)),
    ],
)
def test_validite_conversion_causalite_qualification(
    replay, change, expected  # noqa: F811
):
    _, snaps = replay([book(50, **change), trade(100, conversion="OK")])
    found = snaps[0]["assessment"]
    assert found["structure"] == expected[0]
    assert found["conversion"] == {"trades": "OK", "book": expected[1]}
    assert found["causality"] == expected[2]
    if expected[3]:
        assert found["scientific"] == expected[3]
    qualified = found["scientific"] == "QUALIFIED_WITH_RESERVATIONS"
    assert snaps[0]["qualified"] is qualified


def test_reception_qui_recule_signalee(replay):  # noqa: F811
    items = [trade(100, received_ms=H + 900), trade(200, received_ms=H + 300)]
    _, snaps = replay(items)
    assert [s["assessment"]["causality"] for s in snaps] == ["ATTESTED", "NOT_ATTESTED"]
    assert snaps[1]["assessment"]["causality_reasons"] == ["RECEPTION_ORDER_BROKEN"]
    assert snaps[1]["qualified"] is False


# --------------------------------------------------------------------------
# Deux modes
# --------------------------------------------------------------------------


def test_deux_modes_deux_reponses(replay):  # noqa: F811
    """Le carnet precede la transaction chez la source, mais arrive apres elle."""
    items = [
        trade(100, received_ms=H + 110),
        book(50, WALL, received_ms=H + 300, last_version=7),
        trade(400),
    ]
    _, causal = replay(items, **OPTIONS)
    _, after = replay(items, mode="RETROSPECTIVE", **OPTIONS)
    assert [s["book_version"] for s in causal] == [None, 7]
    assert [s["book_version"] for s in after] == [7, 7]
    assert {s["replay_mode"] for s in causal} == {"CAUSAL"}
    assert {s["assessment"]["causality"] for s in after} == {"RETROSPECTIVE"}
    assert not any(s["qualified"] for s in after)


def test_mode_inconnu_refuse(tmp_path):
    with pytest.raises(ValueError):
        replay_engine.ReplayEngine(tmp_path / "x", mode="FUTUR")


# --------------------------------------------------------------------------
# Juges
# --------------------------------------------------------------------------


def _skewed_flow(seed: int, n: int = 160) -> list:
    """Horloges source et reception decalees, ruptures et silences compris."""
    rng = random.Random(seed)
    now, version, epoch, items, book_ts = 1_000, 0, 1, [], 0
    for i in range(n):
        now += rng.choice((1, 20, 90, 400, 6_000, 31_000))
        delay = rng.choice((0, 5, 80, 300))
        kind = rng.random()
        if kind < 0.45:
            version += 1
            book_ts = max(book_ts, now - delay)
            levels = rng.choice((WALL, FLAT, [(98.9, 900.0), *FLAT[1:]]))
            items.append(
                book(
                    book_ts,
                    levels,
                    received_ms=H + now,
                    last_version=version,
                    epoch=epoch,
                )
            )
        elif kind < 0.5:
            items.append(fact(now, "BOOK_BROKEN"))
            epoch += 1
        else:
            price = rng.choice((99.0, 98.9, 100.0))
            items.append(trade(now - delay, price, 5.0, "sell", received_ms=H + now))
    return items


def _admissible(items, last):
    """Juge direct : ce qui etait anterieur a la transaction et deja recu."""
    keep = []
    for item in items:
        row = event(item).as_dict()
        if row["event_type"] == "orderbook" and (
            row["timestamp_ms"] > last.timestamp_ms
            or row["data"]["received_ms"] > last.received_ms
        ):
            continue
        keep.append(item)
    return keep


@pytest.mark.parametrize("seed", range(6))
def test_retirer_les_carnets_non_admissibles_ne_change_rien(replay, seed):  # noqa: F811
    items = _skewed_flow(seed)
    _, snaps = replay(items, **OPTIONS)
    accepted = {s["timestamp_ms"]: s for s in snaps}
    checked = 0
    clock = 0
    for i, item in enumerate(items):
        if type(item).__name__ != "NormalizedTrade" or item.timestamp_ms < clock:
            continue
        clock = item.timestamp_ms
        _, alone = replay(_admissible(items[: i + 1], item), **OPTIONS)
        found, expected = dict(accepted[clock]), dict(alone[-1])
        for snap in (found, expected):
            if snap["book_status"] in ("NOT_YET_KNOWN", "NO_BOOK"):
                snap["book_status"] = snap["wall_status"] = "NONE"
                snap["assessment"] = {**snap["assessment"], "structure": "NONE"}
        if sum(s["timestamp_ms"] == clock for s in snaps) == 1:
            assert found == expected
            checked += 1
    assert checked > 20


@pytest.mark.parametrize("seed", range(4))
def test_ajouter_la_suite_ne_change_aucune_sortie_passee(replay, seed):  # noqa: F811
    items = _skewed_flow(seed)
    _, whole = replay(items, **OPTIONS)
    for cut in range(10, len(items), 25):
        _, part = replay(items[:cut], **OPTIONS)
        assert json.dumps(part) == json.dumps(whole[: len(part)])


# --------------------------------------------------------------------------
# Rupture et precision : ce qui precede ne sert plus
# --------------------------------------------------------------------------


def test_resynchronisation_annoncee_sans_carnet_ne_ressuscite_rien(
    replay,  # noqa: F811
):
    items = [book(50, WALL), trade(60), fact(70, "BOOK_BROKEN")]
    items += [fact(80, "BOOK_SYNCED"), trade(100)]
    _, snaps = replay(items, **OPTIONS)
    assert _walls(snaps[0]) == ("OBSERVED", 1, 0)
    assert snaps[-1]["book_status"] == "NO_BOOK"
    assert snaps[-1]["book_imbalance"] is None
    assert _walls(snaps[-1]) == ("NO_BOOK", None, None)


def test_un_carnet_arrondi_ferme_les_murs_sans_conclure(replay):  # noqa: F811
    items = [book(50, WALL), trade(60), book(70, WALL, precision="LOSSY"), trade(100)]
    _, snaps = replay(items, **OPTIONS)
    assert _walls(snaps[-1]) == ("BOOK_PRECISION_LOSS", None, None)
    closed = snaps[-1]["wall_closures"]
    assert [(w["fate"], w["reason"]) for w in closed] == [
        ("undetermined", "BOOK_PRECISION_LOSS")
    ]


@pytest.mark.parametrize(
    "items, status",
    [([trade(100, conversion="OK")], "NO_BOOK")]
    + [([book(50, WALL), trade(60_000, conversion="OK")], "STALE")],
)
def test_sans_carnet_seules_les_transactions_sont_qualifiees(
    replay, items, status  # noqa: F811
):
    snap = replay(items, **OPTIONS)[1][-1]
    assert snap["qualified"] is True and snap["volume_1m"]["total"] == "20.0"
    assert snap["assessment"]["structure"] == snap["book_status"] == status
    assert _walls(snap) == (status, None, None)
    for name in ("book_imbalance", "book_pressure_imbalance", "spread_bps"):
        assert snap[name] is None
    assert snap["book_version"] is None
    assert snap["assessment"]["conversion"]["book"] is None
