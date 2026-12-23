import json
import random

import pytest

from research.ex_mkt_03 import laboratoire
from research.ex_mkt_03 import mouvements as mvt
from research.ex_mkt_03 import page
from research.ex_mkt_03 import structure as st
from research.ex_mkt_03.series import HEURE, MINUTE, Grille, assembler

from .outils import T0, lignes, lot, marche, panel

P, Q = mvt.Parametres(), st.ParametresStructure()


def grille(hauts, bas=None, pas=HEURE, t0=T0):
    """Grille horaire dont seuls les hauts et les bas comptent ; None = bougie inutilisable."""
    bas = bas or [None if h is None else 1.0 for h in hauts]
    clot = [None if h is None else (h + b) / 2 for h, b in zip(hauts, bas)]
    return Grille(pas, t0, clot, hauts, bas, clot, clot)


def sommets(hauts):
    return [x for x in st.pivots(grille(hauts), 2)[0] if x.genre == st.SOMMET]


def test_sommet_de_10h_connu_a_13h_jamais_avant():
    hauts = [float(x) for x in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 20, 9, 8, 7)]
    (x,) = sommets(hauts)
    assert x.debut_ms == T0 + 10 * HEURE and x.formation_ms == T0 + 11 * HEURE
    assert x.confirmation_ms == T0 + 13 * HEURE
    for n, suivantes in ((11, 0), (12, 1)):
        (y,) = [z for z in sommets(hauts[:n]) if z.prix == 20]
        assert y.confirmation_ms is None and y.suivantes == suivantes


@pytest.mark.parametrize(
    "hauts,formation,confirmation",
    [
        ([1, 2, 5, 5, 3, 2], 3, 6),  # plateau : daté au début, confirmé après la fin
        ([1, 2, 5, 3, 5, 3, 2], 3, 7),  # double sommet serré : un seul niveau
        ([1, 2, 5, 3, 6, 3, 2], 5, 7),  # dépassé avant confirmation : annulé
        ([5, 2, 5, 3, 2], None, None),  # pas strictement plus haut que la gauche
        ([1, 2, 5, None, 3, 2, 1], None, None),  # trou à droite
        ([1, None, 5, 3, 2], None, None),  # trou à gauche
    ],
)
def test_plateaux_depassements_et_trous(hauts, formation, confirmation):
    trouves = [(x.formation_ms, x.confirmation_ms) for x in sommets(hauts)]
    attendu = [(T0 + formation * HEURE, T0 + confirmation * HEURE)] if formation else []
    assert trouves == attendu
    if None in hauts[3:]:
        assert st.pivots(grille(hauts), 2)[1] >= 1


def test_creux_symetriques():
    bas = [9.0, 8.0, 3.0, 5.0, 6.0]
    creux = [x for x in st.pivots(grille([10.0] * 5, bas), 2)[0] if x.genre == st.CREUX]
    assert [(x.prix, x.confirmation_ms) for x in creux] == [(3.0, T0 + 5 * HEURE)]


def test_pivots_connus_a_une_coupure_ne_changent_jamais_ensuite():
    r = random.Random(4)
    hauts = [float(r.randint(5, 12)) for _ in range(300)]
    bas = [h - r.randint(1, 4) for h in hauts]
    for i in r.sample(range(300), 12):
        hauts[i] = bas[i] = None
    complet = st.pivots(grille(hauts, bas), 2)[0]
    for n in range(1, 301):
        fin = T0 + n * HEURE
        vus = [
            x
            for x in st.pivots(grille(hauts[:n], bas[:n]), 2)[0]
            if x.confirmation_ms is not None
        ]
        assert vus == [
            x for x in complet if x.confirmation_ms and x.confirmation_ms <= fin
        ]
        assert all(x.confirmation_ms >= x.formation_ms + 2 * HEURE for x in vus)


# --- visites : niveau 100, bande 2 % -> zone [99, 101], sortie au-delà de 97 ou 103 --------------------------------


def _visites(clotures):
    g = grille([None if c is None else c + 0.1 for c in clotures],
               [None if c is None else c - 0.1 for c in clotures], MINUTE)  # fmt: skip
    return [(v["venu_de"], v["issue"]) for v in st.visites(g, 100.0, 0.02, T0, 1.5)]


@pytest.mark.parametrize(
    "clotures,attendu",
    [
        ([95, 96, 98, 95], []),  # jamais touché
        ([95, 99.5, 98, 100, 96], [(st.DESSOUS, st.REJET)]),  # une hésitation = 1 visite
        ([95, 100, 104], [(st.DESSOUS, st.FRANCHISSEMENT)]),
        ([95, 110], [(st.DESSOUS, st.FRANCHISSEMENT)]),  # saut par-dessus la zone
        ([105, 100, 104], [(st.DESSUS, st.REJET)]),
        ([95, 100, 104, 100, 96],
         [(st.DESSOUS, st.FRANCHISSEMENT), (st.DESSUS, st.FRANCHISSEMENT)]),
        ([95, 100, None, 100, 96], [(st.DESSOUS, st.INTERROMPUE)]),
        ([100, 100, 95, 100], [(st.DESSOUS, st.EN_COURS)]),  # départ dans la zone
    ],
)  # fmt: skip
def test_visites_et_reactions(clotures, attendu):
    assert _visites(clotures) == attendu


def test_une_visite_ne_commence_qu_apres_la_confirmation():
    g = grille([95.1, 100.1, 95.1, 95.1], [94.9, 99.9, 94.9, 94.9], MINUTE)
    assert len(st.visites(g, 100.0, 0.02, T0, 1.5)) == 1
    assert st.visites(g, 100.0, 0.02, T0 + 2 * MINUTE, 1.5) == []


# --- document complet ----------------------------------------------------------------------------------------------


def test_extremes_veille_et_frontiere_utc():
    n = 15 * 24 * 60
    c = marche(n, 3, sigma=0.0002)
    c[n - 90] *= 1.2  # 90 minutes avant la coupure de 00:30 : la veille, à 23:00
    c[n - 10] *= 0.8  # aujourd'hui, 00:20
    coupure = T0 + 30 * MINUTE
    doc = st.calculer([lot(lignes(c, coupure - n * MINUTE))], coupure)
    x = doc["instruments"]["MEXC:PERP:BTC/USDT"]
    haut, bas = x["extremes"]["24"]["niveaux"]
    assert haut["prix"] == round(c[n - 90], 10) and bas["prix"] == round(c[n - 10], 10)
    assert haut["confirmation_ms"] is None and haut["etat"] == "PROVISOIRE"
    vh, vb = x["veille"]["niveaux"]
    assert vh["prix"] == haut["prix"] and vb["prix"] > bas["prix"]
    assert vh["confirmation_ms"] == T0 and x["veille"]["couverture"]["attendu"] == 1440
    assert x["absorption"] == "NON_DETERMINABLE_AVEC_DES_BOUGIES"


def test_extreme_confirme_apres_deux_heures_closes():
    n = 15 * 24 * 60
    c = marche(n, 3, sigma=0.0002)
    c[n - 150] *= 1.2  # 21:30, bougie de 21 h ; closes suivantes : 22 h et 23 h
    x = st.calculer([lot(lignes(c, T0 - n * MINUTE))], T0)["instruments"]
    haut = x["MEXC:PERP:BTC/USDT"]["extremes"]["24"]["niveaux"][0]
    assert haut["formation_ms"] == T0 - 149 * MINUTE and haut["confirmation_ms"] == T0


def test_reference_insuffisante_ne_donne_ni_zone_ni_visites():
    doc = st.calculer(panel(48), T0, (24,))
    for x in doc["instruments"].values():
        assert x["zones"]["24"]["1h"]["total"] == 0
        for n in x["veille"]["niveaux"]:
            assert n["etat"] == "REFERENCE_INSUFFISANTE"
            assert n["zone"] is n["visites"] is n["reactions"] is None
        assert {d["etat"] for d in x["dynamique"].values()} == {"DONNEES_INSUFFISANTES"}


def test_couverture_partielle_des_extremes():
    x = panel(15 * 24)[0]
    un = lot([r for i, r in enumerate(x.lignes) if i != 4300], x.instrument, x.pas_ms)
    dix = lot([r for i, r in enumerate(x.lignes) if i % 10], x.instrument, x.pas_ms)
    e = [
        st.calculer([y], T0, (24,))["instruments"][x.instrument.id]["extremes"]["24"]
        for y in (un, dix)
    ]
    assert (e[0]["statut"], e[0]["complet"]) == ("QUALIFIE", False)
    assert (e[1]["statut"], e[1]["niveaux"]) == ("ANALYSE_INSUFFISANTE", [])


def test_zones_de_reaction_ancrees_au_premier_pivot_confirme():
    n = 15 * 24
    c = [100 + (3 if i % 12 < 6 else 0) + 0.01 * (i % 5) for i in range(n)]
    s = assembler([lot(lignes(c, T0 - n * HEURE, HEURE), pas=HEURE)], T0)
    y = st.Lecteur(s, P, Q)
    ps, _ = st.pivots(s.grille("1h"), 2)
    z = y.zones(ps, "1h", T0 - 72 * HEURE)
    assert z["total"] >= 1
    for v in z["zones"]:
        assert v["sommets"] + v["creux"] >= 2
        assert v["ancre"]["confirmation_ms"] <= v["dernier_pivot_ms"] + 2 * HEURE
        assert v["ancre"]["formation_ms"] > T0 - 72 * HEURE


def test_ajouter_ou_falsifier_le_futur_ne_change_aucun_niveau():
    coupure = T0 - 25 * HEURE - 15 * MINUTE
    lots = panel(16 * 24)[:2]
    passe = [
        lot([r for r in x.lignes if r[0] + x.pas_ms <= coupure], x.instrument, x.pas_ms)
        for x in lots
    ]
    faux = [
        lot([r if r[0] < coupure else (r[0], *(9 * v for v in r[1:])) for r in x.lignes],
            x.instrument, x.pas_ms)
        for x in lots
    ]  # fmt: skip

    def mesures(ls):
        doc = st.calculer(ls, coupure)
        for x in doc["instruments"].values():
            x.pop("disponibilite")
        return json.dumps(doc["instruments"])

    assert mesures(passe) == mesures(lots) == mesures(faux)


def test_page_autonome_et_donnees_echappees():
    lots = panel(15 * 24)[:2]
    h, s = laboratoire.calculer(lots, T0), st.calculer(lots, T0)
    series = laboratoire.series_a(lots, T0, P, laboratoire.FENETRES_H)
    h["instruments"]["MEXC:PERP:BTC/USDT"]["base"] = "</script><b>"
    texte = page.rendre(h, s, series)
    assert "</script><b>" not in texte and "__DONNEES__" not in texte
    assert not any(x in texte for x in ("https://", "fetch(", "innerHTML", "src="))
    d = json.loads(texte.split('type="application/json">')[1].split("</script>")[0])
    assert set(d["fenetres"]) == {"24", "48", "72", "168"}
    for f in d["fenetres"].values():
        for p in f["panels"].values():
            for tri in ("recents", "amples", "inhabituels"):
                assert all(e["ancre"] in p["ancres"] for e in p["episodes"][tri])
        for b in f["bougies"].values():
            assert len(b["v"]) <= 168 and b["t0"] % b["pas"] == 0
    with pytest.raises(ValueError):
        page.rendre({**h, "coupure_ms": 0}, s, series)


def test_la_zone_d_un_niveau_ne_bouge_plus_entre_deux_coupures():
    calme, agite = 12 * 24 * 60, 2 * 24 * 60
    c = marche(calme, 1, sigma=0.0002)
    c += marche(agite, 2, prix=c[-1], sigma=0.003)  # volatilité × 15 après coup
    x = lot(lignes(c, T0 - len(c) * MINUTE))
    vus = []
    for coupure in (T0 - agite * MINUTE, T0):
        s = assembler([x], coupure)
        y = st.Lecteur(s, P, Q)
        vus.append(
            {
                n["id"]: (n["prix"], n["zone"], n["confirmation_ms"])
                for p in st.pivots(s.grille("1h"), 2)[0]
                if p.confirmation_ms
                for n in [y.depuis_pivot(p, "1h")]
            }
        )
    assert sum(z is not None for _, z, _ in vus[0].values()) >= 10
    assert all(vus[1][i] == n for i, n in vus[0].items())
