"""Laboratoire de mesure : graphe, pannes, rejeu, comparaison, registre."""

import json

import pytest

from research.qualification.labo import __main__ as commande
from research.qualification.labo import comparer, mesures, pannes, registre, rejeu
from research.qualification.labo.graphe import GRAPHE, PARTIELS, ordre, suites
from research.qualification.labo.persistance import same


def test_every_dependency_exists_and_none_turns_in_a_circle():
    assert len(GRAPHE) == 62 and {cause for causes in [*GRAPHE.values(), *PARTIELS.values()] for cause in causes} <= GRAPHE.keys()
    rank = {name: n for n, name in enumerate(ordre())}
    assert all(rank[cause] < rank[name] for name, causes in GRAPHE.items() for cause in causes)
    assert "F05-M04" in suites("F01-M01") and suites("F08-M08") == []


@pytest.mark.parametrize("cas", [cas for cas in pannes.CAS if cas.essai], ids=lambda cas: cas.id)
def test_a_failure_gives_what_was_written_before_the_try(cas):
    found = pannes.lance(cas)
    assert found["obtenu"] == found["attendu"]


def test_failures_have_one_name_and_a_silent_one_says_what_would_see_it():
    assert len({cas.id for cas in pannes.CAS}) == len(pannes.CAS)
    assert all(cas.limite for cas in pannes.CAS if not cas.couvert) and all((cas.essai or cas.test or not cas.couvert) for cas in pannes.CAS)
    assert all(cas.racine is None or cas.racine in GRAPHE for cas in pannes.CAS)
    assert pannes.lance(next(cas for cas in pannes.CAS if cas.id == "C08"))["statut"] == "NON COUVERT"


def test_replay_keeps_only_what_was_known_then(tmp_path):
    whole = pannes.ecrit(tmp_path / "tout", pannes.sain())
    rejeu.jusqua(whole, tmp_path / "alors", "BTC_USDT", pannes.H + 90_000)
    known = [rejeu.appris(row) for path in rejeu.heures(tmp_path / "alors", "BTC_USDT") for _, row in rejeu.lignes(path) if isinstance(row, list)]
    assert max(known) <= pannes.H + 90_000 < max(rejeu.appris(row) for path in rejeu.heures(whole, "BTC_USDT") for _, row in rejeu.lignes(path) if isinstance(row, list))


def test_replay_finds_a_value_taken_from_the_future_and_clears_the_real_ones(tmp_path):
    whole, end = pannes.ecrit(tmp_path / "tout", pannes.sain()), pannes.H + 300_000
    cuts = rejeu.pas(pannes.H, end, 3)

    def cheats(folder, at):
        return {"volume total": sum(row["bought_usdt"] or 0 for row in pannes.lit(folder))}

    assert len(rejeu.fuites(cheats, whole, tmp_path / "triche", "BTC_USDT", cuts)) == 3
    for name in mesures.FAMILLES:
        honest = mesures.finies(name, "BTC_USDT", pannes.H, end, 0)
        assert rejeu.fuites(honest, whole, tmp_path / name, "BTC_USDT", cuts) == []


def test_comparison_names_what_cannot_be_compared():
    found = comparer.compare({"a": 1.0, "b": None, "c": 2.0, "d": True, "e": None}, {"a": 1.1, "b": 3.0, "d": True, "e": None, "f": 0.0}, absolute=0.05)
    assert (found["egaux"], found["divergences"], found["compares"]) == (1, 1, 2) and found["couverture"] == 2 / 6
    assert found["non_comparables"] == {"inconnu du premier seulement": 1, "absent du second": 1, "inconnu des deux": 1, "absent du premier": 1}
    assert found["calcul_independant"] is False


def test_experiments_are_complete_and_no_data_is_called_new_twice():
    docs = registre.charge()
    registre.reserve(docs)
    assert {"RÉFUTÉE", "NON CONCLUANTE", "EN ATTENTE"} <= {doc["verdict"] for doc in docs}
    assert {name for doc in docs for name in doc["mesures"]} <= GRAPHE.keys()
    assert len(registre.tableau(docs).splitlines()) == len(docs) + 1


def test_a_verdict_without_proof_or_an_old_sample_called_new_is_refused(tmp_path):
    good = next(doc for doc in registre.charge() if doc["id"] == "F08-E02")
    (tmp_path / "F08-E02.json").write_text(json.dumps(good | {"resultats": None}), encoding="utf-8")
    with pytest.raises(ValueError, match="sans preuve"):
        registre.charge(tmp_path)
    again = good | {"id": "X", "verdict": "EN ATTENTE", "entrees": [good["entrees"][0] | {"usage": "jamais consultée"}]}
    with pytest.raises(ValueError, match="déjà lues"):
        registre.reserve([good, again])


def test_persistence_counts_only_agreed_states():
    import numpy as np

    names = ["A"] * 8 + ["B"] * 8
    assert same(names, np.ones(16), 4) == (2, 3) and same(names, np.full(16, 0.8), 4) == (0, 0)


def test_one_command_reads_a_measure_a_family_and_a_failure(tmp_path):
    assert commande.run(["mesure", "F01-M04"])[0]["qualification"] == "NON ACQUISE"
    period = [str(pannes.ecrit(tmp_path, pannes.sain())), "BTC_USDT", str(pannes.H), str(pannes.H + 300_000)]
    assert commande.run(["famille", "F02", *period])[0]["rapport"]["inconnues"] == 0
    assert commande.run(["panne", "B07"])[1] == 0
    assert commande.run(["diagnostic", *period[:3]])[0].keys() == {"OKX"}
    with pytest.raises(SystemExit):
        commande.run(["installer"])
