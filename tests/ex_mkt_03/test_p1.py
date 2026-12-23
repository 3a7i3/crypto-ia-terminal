import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from statistics import median

import pytest

from research.ex_mkt_03 import __main__ as cli
from research.ex_mkt_03 import dynamique as dyn
from research.ex_mkt_03 import laboratoire as labo
from research.ex_mkt_03 import lecture_mexc
from research.ex_mkt_03 import mouvements as mvt
from research.ex_mkt_03 import resume
from research.ex_mkt_03.collectif import Panel, coupe
from research.ex_mkt_03.series import (
    HEURE,
    MINUTE,
    Instrument,
    LotInvalide,
    assembler,
    lire_lot_kraken,
    lire_lot_mexc,
)

from .outils import ACTIFS, T0, fichier_mexc, lignes, lot, marche, panel, perp

P = mvt.Parametres()
RACINE = Path(__file__).resolve().parents[2]


# --- qualité des bougies -------------------------------------------------------------------------------------------


def test_bougie_ouverte_et_bougie_future_ne_sont_jamais_mesurees():
    rows = lignes([1.0, 2.0, 3.0, 4.0], T0)
    # lue 30 s avant la fin de la quatrième bougie
    s = assembler([lot(rows, lu=T0 + 4 * MINUTE - 30_000)], T0 + 10 * MINUTE)
    assert s.compteurs["OUVERTE_A_LA_LECTURE"] == 1 and s.base.clot[:3] == [1, 2, 3]
    assert s.base.clot[3:] == [None] * 7  # jamais observées : absentes, pas nulles
    s = assembler([lot(rows)], T0 + 2 * MINUTE)
    assert s.base.clot == [1.0, 2.0] and s.compteurs["APRES_COUPURE"] == 2


def test_la_fin_de_bougie_egale_a_la_coupure_est_close():
    s = assembler([lot(lignes([1.0, 2.0], T0))], T0 + 2 * MINUTE)
    assert len(s.base) == 2
    s = assembler([lot(lignes([1.0, 2.0], T0))], T0 + 2 * MINUTE - 1)
    assert len(s.base) == 1 and s.compteurs["APRES_COUPURE"] == 1


def test_doublon_identique_compte_une_fois_et_conflit_devient_inconnu():
    rows = lignes([1.0, 2.0, 3.0], T0)
    autre = list(rows[1])
    autre[2] = 9.0
    s = assembler([lot(rows), lot([rows[0], tuple(autre)], nom="y")], T0 + 3 * MINUTE)
    assert s.compteurs["DOUBLON_IDENTIQUE"] == 1 and s.compteurs["CONFLIT"] == 1
    assert s.base.clot == [1.0, None, 3.0] and s.base.variation(2, 2) is None


def test_volume_nul_et_trou_ne_sont_jamais_franchis():
    rows = lignes([1.0, 1.0, 1.1, 1.2, 1.3], T0)
    rows[1] = (*rows[1][:5], 0.0, 0.0)
    del rows[3]
    g = assembler([lot(rows)], T0 + 5 * MINUTE)
    assert g.compteurs["VOLUME_NUL"] == 1 and g.compteurs["ABSENTE"] == 1
    g = g.base
    assert [g.variation(i, 1) for i in range(1, 5)] == [None] * 4
    assert g.variation(2, 2) is None and g.variation(4, 2) is None
    c = g.couverture(T0, T0 + 5 * MINUTE)
    assert (c["attendu"], c["observe"]) == (5, 3)


@pytest.mark.parametrize(
    "champ,valeur,motif",
    [
        (0, T0 + 1, "HORS_FRONTIERE_UTC"),
        (4, None, "VALEUR_ABSENTE"),
        (4, float("nan"), "VALEUR_ABSENTE"),
        (5, None, "VALEUR_ABSENTE"),
        (3, 5.0, "INCOHERENTE"),
        (1, 0.0, "INCOHERENTE"),
        (5, -1.0, "INCOHERENTE"),
    ],
)
def test_ligne_invalide_est_rejetee_avec_son_motif(champ, valeur, motif):
    rows = lignes([1.0, 2.0], T0)
    r = list(rows[1])
    r[champ] = valeur
    s = assembler([lot([rows[0], tuple(r)], lu=T0 + HEURE)], T0 + 2 * MINUTE)
    assert s.compteurs[motif] == 1 and s.base.clot == [1.0, None]


def test_instruments_contrats_et_pas_ne_se_melangent_pas():
    rows = lignes([1.0, 2.0], T0)
    for autre in (
        perp("ETH"),
        Instrument("KRAKEN", "SPOT", "BTC", "USDT"),
        Instrument("MEXC", "PERP", "BTC", "USDT", 2.0),
        Instrument("MEXC", "PERP", "BTC", "USD", 1.0),
    ):
        with pytest.raises(LotInvalide):
            assembler([lot(rows), lot(rows, autre)], T0 + HEURE)
    s = [assembler([lot(rows, i)], T0 + HEURE) for i in (perp(), autre)]
    with pytest.raises(ValueError):
        Panel(s, P)


# --- consolidation -------------------------------------------------------------------------------------------------


def test_consolidation_utc_exige_toutes_les_bougies_elementaires():
    c = marche(180)
    rows = lignes(c, T0 + 7 * MINUTE)
    del rows[60]  # minute 67 : dans l'heure 1
    s = assembler([lot(rows)], T0 + 187 * MINUTE)
    g = s.grille("1h")
    assert g.t0 == T0 + HEURE and len(g) == 2  # heure 0 et heure 3 incomplètes
    assert g.clot == [None, c[172]]
    assert g.ouv[1] == rows[112][1]
    bloc = [r for r in rows if T0 + 2 * HEURE <= r[0] < T0 + 3 * HEURE]
    assert (g.haut[1], g.bas[1]) == (max(r[2] for r in bloc), min(r[3] for r in bloc))
    assert g.montant[1] == pytest.approx(sum(r[6] for r in bloc))
    assert s.grille("5m").pas == 5 * MINUTE


def test_une_source_horaire_ne_fabrique_pas_de_minutes():
    s = assembler([lot(lignes([1.0] * 30, T0, HEURE), pas=HEURE)], T0 + 30 * HEURE)
    assert s.grille("15m") is None and len(s.grille("1d")) == 1


# --- fenêtre, référence et scores ----------------------------------------------------------------------------------


def test_reference_et_analyse_sont_disjointes():
    for h in labo.FENETRES_H:
        f = mvt.fenetre(T0, h, P)
        assert f.ref_fin == f.debut and f.fin - f.debut == h * HEURE
        assert f.ref_fin - f.ref_debut == 168 * HEURE


def test_reference_insuffisante_reste_visible_sans_score():
    doc = labo.calculer(panel(7 * 24), T0, (168,))
    w = doc["fenetres"]["168"]
    assert {q["reference"]["statut"] for q in w["qualite"].values()} == {
        mvt.REFERENCE_INSUFFISANTE
    }
    b = w["panels"]["MEXC:PERP:USDT"]
    assert b["episodes"]["total"] == 0
    assert all(
        m["scores"]["empirique"] is None
        and m["scores"]["racine"] is None
        and m["scores"]["statut"] == mvt.REFERENCE_INSUFFISANTE
        for m in b["mouvements"].values()
    )
    c = b["classements"][mvt.HORIZON]["1h"]
    assert c["amples"] and c["recents"] == c["inhabituels"] == []
    assert w["dynamique"]["MEXC:PERP:BTC/USDT"]["1h"]["a_la_coupure"]["etat"] == (
        dyn.DONNEES_INSUFFISANTES
    )


def test_trop_peu_de_durees_independantes_en_un_jour():
    s = assembler(panel(14 * 24)[:1], T0)
    ref = mvt.Reference(s, mvt.fenetre(T0, 168, P), P)
    assert ref.de(s.base, 12)["motif"] is None
    assert ref.de(s.base, 288)["motif"] == "TROP_PEU_DE_DUREES_INDEPENDANTES"


def test_couverture_partielle_exclut_l_actif_sans_le_mettre_a_zero():
    lots = panel(14 * 24)
    x = lots[3]
    lots[3] = lot([r for i, r in enumerate(x.lignes) if i % 10], x.instrument, x.pas_ms)
    w = labo.calculer(lots, T0, (24,))["fenetres"]["24"]
    b = w["panels"]["MEXC:PERP:USDT"]
    nom = x.instrument.id
    assert w["qualite"][nom]["analyse"]["statut"] == mvt.ANALYSE_INSUFFISANTE
    assert b["non_classes"] == [nom]
    assert nom not in {m["instrument"] for m in b["mouvements"].values()}
    assert b["collectif"]["impulsions"]["5m"]["instants_ecartes"] > 0


def test_scores_contre_calcul_direct():
    s = assembler(panel(9 * 24)[:1], T0)
    f, g = mvt.fenetre(T0, 24, P), s.base
    ref = mvt.Reference(s, f, P)
    c = [x for i, x in enumerate(g.clot) if f.ref_debut <= g.t0 + i * g.pas < f.ref_fin]
    for n in (1, 3, 12):
        brut = [abs(c[i] / c[i - n] - 1) for i in range(n, len(c))]
        x = ref.scores(g, n, -0.004)
        assert x["empirique"] == pytest.approx(0.004 / median(brut))
        assert x["rang"] == sum(v <= 0.004 for v in brut) / len(brut)
        assert x["reference_effectif"] == len(brut)
        assert x["reference_au_moins_egales"] == sum(v >= 0.004 for v in brut)
        pas = median(abs(c[i] / c[i - 1] - 1) for i in range(1, len(c)))
        assert x["racine"] == pytest.approx(0.004 / pas / n**0.5)


def test_frequence_du_filtre_mesuree_sur_toute_la_population():
    lots = panel(9 * 24)[:2]
    court = lots[1]  # second actif sans référence : exclu et compté, jamais mis à zéro
    lots[1] = lot([r for r in court.lignes if r[0] >= T0 - 24 * HEURE], court.instrument, court.pas_ms)  # fmt: skip
    w = labo.calculer(lots, T0, (24,))["fenetres"]["24"]
    x = w["panels"]["MEXC:PERP:USDT"]["frequences_notables"]
    s = assembler(lots[:1], T0)
    f = mvt.fenetre(T0, 24, P)
    ref = mvt.Reference(s, f, P)
    n = 3  # 15 min
    vus = [abs(v) for _, v in mvt.variations(s.base, n, f.debut, f.fin)]
    avant = [abs(v) for _, v in mvt.variations(s.base, n, f.ref_debut, f.ref_fin)]
    k = sum(sum(a <= v for a in avant) / len(avant) >= 0.95 for v in vus)
    y = x[mvt.HORIZON]["15m"]
    assert (y["mesurees"], y["notables"]) == (len(vus), k) and len(vus) == 285
    assert y["part"] == pytest.approx(k / len(vus)) and y["sans_reference"] == 285
    rangs = [m["scores"]["rang"] for m in mvt.suites(s, f, ref) if m["echelle"] == "15m"]  # fmt: skip
    y = x[mvt.SUITE]["15m"]
    assert (y["mesurees"], y["notables"]) == (len(rangs), sum(r >= 0.95 for r in rangs))
    jour = x[mvt.HORIZON]["1d"]  # aucune durée d'un jour ne tient dans 24 h
    assert jour == {"mesurees": 0, "notables": 0, "sans_reference": 0, "part": None}


def test_prix_immobile_donne_non_calculable_et_pas_zero():
    n = 9 * 24
    s = assembler([lot(lignes([5.0] * n, T0 - n * HEURE, HEURE), pas=HEURE)], T0)
    x = mvt.Reference(s, mvt.fenetre(T0, 24, P), P).scores(s.base, 1, 0.01)
    assert x["statut"] == mvt.NON_CALCULABLE and x["empirique"] is x["racine"] is None


def test_comparaison_des_scores():
    def m(racine, empirique):
        s = {"racine": racine, "empirique": empirique}
        return {"methode": mvt.HORIZON, "echelle": "1h", "scores": s}

    x = mvt.comparer_scores([m(2, 1), m(3, 2), m(None, 1), m(1, None), m(4, 4)], P)
    x = x[mvt.HORIZON]["1h"]
    assert (x["mesures"], x["rapport_median"], x["communs_en_tete"]) == (3, 1.5, 3)


# --- mouvements ----------------------------------------------------------------------------------------------------


def _suites(clotures, avant=None, ouverture=None):
    debut = T0 - 24 * HEURE
    c = (avant or []) + clotures
    s = assembler(
        [lot(lignes(c, debut - len(avant or []) * HEURE, HEURE), pas=HEURE)], T0
    )
    f = mvt.fenetre(T0, 24, P)
    return [m for m in mvt.suites(s, f, mvt.Reference(s, f, P)) if m["echelle"] == "1h"]


def test_suites_retournement_variation_nulle_et_bords():
    c = [10, 11, 12, 11, 10, 10, 11] + [11] * 16 + [12]
    m = _suites([float(x) for x in c], avant=[8.0, 9.0])
    assert [(x["prix_debut"], x["prix_fin"]) for x in m] == [
        (10, 12),
        (12, 10),
        (10, 11),
        (11, 12),
    ]
    assert [x["debut_tronque"] for x in m] == [True, False, False, False]
    assert [x["en_cours"] for x in m] == [False, False, False, True]
    assert m[0]["fin_ms"] == m[1]["debut_ms"]  # le retournement partage un instant


def test_mouvements_chevauchants_sont_reduits_au_plus_fort():
    assert mvt.disjoints(
        [(5, 0.02), (6, 0.03), (7, 0.01), (9, -0.025), (12, 0.0)], 3, lambda g, v: False
    ) == [(6, 0.03), (9, -0.025)]
    assert mvt.disjoints([(5, 0.02), (6, 0.02)], 3, lambda g, v: False) == [(5, 0.02)]


def test_episode_reunit_les_echelles_sans_melanger_les_sens():
    def m(i, d, f, v, emp, e="1h", inst="A"):
        return {
            "id": i, "instrument": inst, "methode": mvt.HORIZON, "echelle": e,
            "debut_ms": d, "fin_ms": f, "variation": v,
            "scores": {"rang": 0.99, "empirique": emp},
        }  # fmt: skip

    e = mvt.episodes(
        [
            m("a", 0, 60, 0.05, 9),
            m("b", 30, 90, 0.04, 8),
            m("c", 80, 140, 0.03, 7),  # touche b, pas l'ancre a : épisode séparé
            m("d", 0, 60, -0.05, 6),
            m("e", 0, 60, 0.05, 5, inst="B"),
            m("f", 0, 60, 0.05, 99, e="1m"),
        ],
        P,
    )
    assert e["total"] == 4
    assert [(x["ancre"], x["mesures"]) for x in e["inhabituels"]] == [
        ("a", 2), ("c", 1), ("d", 1), ("e", 1),
    ]  # fmt: skip


@pytest.mark.parametrize(
    "z0,z1,attendu",
    [
        (1, 2, dyn.ACCELERATION),
        (0.1, -1, dyn.ACCELERATION),
        (2, 1, dyn.DECELERATION),
        (2, 0.2, dyn.STABILISATION),
        (2, -1, dyn.RETOURNEMENT),
        (1, 1.2, dyn.VITESSE_COMPARABLE),
        (None, 1, dyn.DONNEES_INSUFFISANTES),
        (1, None, dyn.DONNEES_INSUFFISANTES),
    ],
)
def test_etats_de_dynamique(z0, z1, attendu):
    assert dyn.etat(z0, z1, 0.5) == attendu


# --- collectif -----------------------------------------------------------------------------------------------------


def test_coupe_collective():
    x = coupe({"A": 0.03, "B": 0.01, "C": -0.02, "D": 0.0}, 5)
    assert x["mediane"] == 0.005 and (x["observes"], x["attendus"]) == (4, 5)
    assert (x["part_hausse"], x["part_baisse"], x["part_stable"]) == (0.5, 0.25, 0.25)
    assert [(y["instrument"], y["rang"]) for y in x["classement"]] == [
        ("A", 1), ("B", 2), ("D", 3), ("C", 4),
    ]  # fmt: skip
    assert sum(abs(y["contribution"]) for y in x["classement"]) == pytest.approx(1)
    assert coupe({"A": 0.0}, 1)["classement"][0]["contribution"] is None
    assert coupe({}, 3)["mediane"] is None


def test_impulsions_retrouvees_dans_l_ordre_sans_connaitre_leur_date():
    lots = panel(14 * 24, chocs=((500, 1.03), (90, 1.02), (1400, 1.05), (300, 0.96)))
    w = labo.calculer(lots, T0, (168,))["fenetres"]["168"]
    x = w["panels"]["MEXC:PERP:USDT"]["collectif"]["impulsions"]["5m"]
    fins = [T0 - (k - 1) * 5 * MINUTE for k in (1400, 500, 90)]
    assert [e["fin_ms"] for e in x["hausses"][:3]] == fins
    assert [e["rang_brut"] for e in x["hausses"][:3]] == [1, 2, 3]
    assert x["baisses"][0]["fin_ms"] == T0 - 299 * 5 * MINUTE
    assert x["instants"] == 2015  # 2 016 bougies donnent 2 015 variations


# --- causalité et reproductibilité ---------------------------------------------------------------------------------


def _mesures(doc):
    return {k: v for k, v in doc["fenetres"].items()}


def test_ajouter_le_futur_ne_change_aucune_mesure():
    lots = panel(10 * 24, chocs=((100, 1.04),))
    coupure = T0 - 24 * HEURE
    passe = [
        lot([r for r in x.lignes if r[0] + x.pas_ms <= coupure], x.instrument, x.pas_ms)
        for x in lots
    ]
    a, b = (labo.calculer(x, coupure, (24, 48)) for x in (passe, lots))
    assert _mesures(a) == _mesures(b)
    assert {i["disponibilite"] for i in a["instruments"].values()} == {"PROSPECTIVE"}
    assert {i["disponibilite"] for i in b["instruments"].values()} == {"RETROSPECTIVE"}
    faux = [
        lot(
            [
                r if r[0] < coupure else (r[0], *(9 * v for v in r[1:]))
                for r in x.lignes
            ],
            x.instrument,
            x.pas_ms,
        )
        for x in lots
    ]
    assert _mesures(labo.calculer(faux, coupure, (24, 48))) == _mesures(a)


def _lots_sur_disque(dossier, heures=9 * 24):
    n = heures * 60
    return [
        fichier_mexc(
            dossier / f"{a}.json", a, marche(n, k, sigma=0.0003), T0 - n * MINUTE
        )
        for k, a in enumerate(ACTIFS[:2])
    ]


def test_identique_apres_restauration_a_neuf(tmp_path):
    fichiers = _lots_sur_disque(tmp_path)
    neuf = tmp_path / "neuf"
    for m in ("ex_mkt_03", "decision_lab"):
        shutil.copytree(
            RACINE / "research" / m,
            neuf / "research" / m,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    sorties = []
    for racine, graine, ordre in ((RACINE, "1", 1), (neuf, "2", -1)):
        out = tmp_path / f"out{graine}"
        subprocess.run(
            [sys.executable, "-m", "research.ex_mkt_03", "calculer"]
            + ["--coupure", "2026-12-22T00:00", "--sortie", str(out), "--mexc"]
            + [str(f) for f in fichiers[::ordre]],
            cwd=racine,
            env={**os.environ, "PYTHONHASHSEED": graine, "PYTHONPATH": str(racine)},
            check=True,
        )
        sorties.append(
            [
                (out / n).read_bytes()
                for n in ("historique.json", "historique.md", "structure.json")
                + ("page.html",)
            ]
        )
    assert sorties[0] == sorties[1]


# --- lecteurs et commandes -----------------------------------------------------------------------------------------


def test_lecteur_mexc_convertit_les_contrats_et_refuse_l_inverse(tmp_path):
    f = fichier_mexc(tmp_path / "a.json", "DOGE", [2.0, 3.0], T0, taille=100)
    x = lire_lot_mexc(f)
    assert x.lignes[1][5] == 1000.0 and x.instrument.id == "MEXC:PERP:DOGE/USDT"
    d = json.loads(f.read_text())
    for faux in ({"settle": "DOGE"}, {"contractSize": 0}):
        f.write_text(json.dumps({**d, **faux}))
        with pytest.raises(LotInvalide):
            lire_lot_mexc(f)


def test_lecteur_kraken_reutilise_le_lecteur_strict(tmp_path):
    ligne = dict(ts_ms=T0, open=1.0, high=1.0, low=1.0, close=1.0, volume=2.0, vwap=1.5)
    d = {
        "schema": "decision-lab-candles/1", "symbol": "BTC/USDT",
        "source": "KRAKEN_PUBLIC_OHLC", "fetched_at_s": T0 // 1000 + 7200,
        "timeframes": {"1h": [ligne]},
    }  # fmt: skip
    f = tmp_path / "k.json"
    f.write_text(json.dumps(d))
    x = lire_lot_kraken(f)
    assert x.instrument.id == "KRAKEN:SPOT:BTC/USDT" and x.lignes[0][6] == 3.0
    f.write_text(json.dumps({**d, "source": "AUTRE"}))
    with pytest.raises(LotInvalide):
        lire_lot_kraken(f)


def test_lecture_mexc_pagine_et_ne_reecrit_jamais(tmp_path):
    appels = []

    def get(chemin):
        appels.append(chemin)
        if chemin.startswith("detail"):
            fiche = {"contractSize": 1, "quoteCoin": "USDT", "settleCoin": "USDT"}
            return {"success": True, "data": fiche}
        q = dict(x.split("=") for x in chemin.split("?")[1].split("&"))
        t = list(range(int(q["start"]), int(q["end"]) + 1, 60))
        return {
            "success": True,
            "data": {
                "time": t,
                **{c: [1.0] * len(t) for c in lecture_mexc.CHAMPS[1:]},
            },
        }

    a, b = T0 // 1000 - 5000 * 60, T0 // 1000
    kw = dict(get=get, pause_s=0, heure=lambda: b + 5)
    (f,) = lecture_mexc.ecrire(["BTC"], a, b, tmp_path, **kw)
    assert len(appels) == 4
    assert [r[0] for r in lire_lot_mexc(f).lignes] == list(
        range(a * 1000, b * 1000, MINUTE)
    )
    with pytest.raises(lecture_mexc.LectureInvalide):
        lecture_mexc.ecrire(["BTC"], a, b, tmp_path, **kw)
    with pytest.raises(lecture_mexc.LectureInvalide):
        lecture_mexc.lire("BTC", a, a + 40 * 86400, **kw)
    with pytest.raises(lecture_mexc.LectureInvalide):
        lecture_mexc.lire("BTC", a, b, get=lambda c: {"success": False}, pause_s=0)


def test_sortie_dans_le_depot_refusee(capsys):
    with pytest.raises(SystemExit):
        cli.main(
            ["calculer", "--coupure", "2026-12-22T00:00", "--sortie", str(RACINE / "x")]
        )
    assert "hors du dépôt" in capsys.readouterr().err


def test_resume_lisible_meme_sans_reference():
    texte = resume.resumer(labo.calculer(panel(26), T0, (24,)))
    assert "REFERENCE_INSUFFISANTE" in texte and "sans valeur prédictive" in texte


@pytest.mark.skipif(
    "EX_MKT_03_LOTS" not in os.environ,
    reason="lots MEXC réels hors dépôt : EX_MKT_03_LOTS=/dossier",
)
def test_trois_impulsions_reelles_du_controle_gpt():
    """Les dates vivent ici, jamais dans le moteur."""
    lots = [
        lire_lot_mexc(f)
        for f in sorted(glob.glob(os.environ["EX_MKT_03_LOTS"] + "/*.json"))
    ]
    w = labo.calculer(lots, 1_797_989_520_000, (168,))["fenetres"]["168"]
    x = w["panels"]["MEXC:PERP:USDT"]["collectif"]["impulsions"]["1m"]
    assert x["instants"] == 10_079
    assert [
        (resume.heure(e["debut_ms"]), round(e["mediane"] * 100, 4))
        for e in x["hausses"][:3]
    ] == [("20/12 13:09", 1.6673), ("18/12 14:44", 1.1433), ("22/12 20:25", 0.8882)]
