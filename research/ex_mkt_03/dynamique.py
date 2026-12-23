"""Vitesse d'un prix sur deux durées égales et consécutives, rapportée à la vitesse habituelle de même durée.

z0 = variation de la première durée / médiane |variations de même durée| ; z1 = même mesure pour la seconde.
Description de prix seulement : aucune conclusion sur l'agression, le flux ou l'absorption.
"""

from __future__ import annotations

from research.ex_mkt_03.mouvements import Parametres, Reference
from research.ex_mkt_03.series import Grille

ACCELERATION = "ACCELERATION"
DECELERATION = "DECELERATION"
STABILISATION = "STABILISATION"
RETOURNEMENT = "RETOURNEMENT"
VITESSE_COMPARABLE = "VITESSE_COMPARABLE"
DONNEES_INSUFFISANTES = "DONNEES_INSUFFISANTES"


def etat(z0: float | None, z1: float | None, seuil: float) -> str:
    """Un seul état ; l'ordre des règles est celui du contrat."""
    if z0 is None or z1 is None:
        return DONNEES_INSUFFISANTES
    if abs(z1) < seuil:
        return STABILISATION
    if z0 * z1 < 0 and abs(z0) >= seuil:
        return RETOURNEMENT
    ecart = abs(z1) - abs(z0)
    if ecart >= seuil:
        return ACCELERATION
    if ecart <= -seuil:
        return DECELERATION
    return VITESSE_COMPARABLE


def mesurer(g: Grille, i: int, n: int, mediane: float | None, p: Parametres) -> dict:
    """État à la clôture de la case i, pour deux durées de n cases ; n'utilise rien après i."""
    v0, v1 = g.variation(i - n, n), g.variation(i, n)
    ok = v0 is not None and v1 is not None and bool(mediane)
    z0, z1 = (v0 / mediane, v1 / mediane) if ok else (None, None)
    return {
        "instant_ms": g.fin(i),
        "variation_avant": v0,
        "variation_apres": v1,
        "z_avant": z0,
        "z_apres": z1,
        "etat": etat(z0, z1, p.seuil_dynamique),
    }


def changements(g: Grille, n: int, debut: int, fin: int, ref: Reference, p: Parametres):
    """Accélérations et ralentissements les plus nets, sur des paires de durées sans recouvrement."""
    r = ref.de(g, n)
    out: dict = {"motif": r["motif"], "accelerations": [], "ralentissements": []}
    if r["motif"] or not r["mediane"]:
        out["motif"] = r["motif"] or "MEDIANE_NULLE"
        return out
    a, b = g.bornes(debut, fin)
    mesures = [
        (i, mesurer(g, i, n, r["mediane"], p))
        for i in range(max(a, 0) + 2 * n, min(b, len(g)))
    ]
    for nom, etats in (
        ("accelerations", (ACCELERATION,)),
        # un arrêt après un vrai mouvement est le ralentissement le plus complet
        ("ralentissements", (DECELERATION, STABILISATION)),
    ):
        candidats = [
            (i, m, abs(abs(m["z_apres"]) - abs(m["z_avant"])))
            for i, m in mesures
            if m["etat"] in etats
        ]
        pris: list = []
        for i, m, force in sorted(candidats, key=lambda x: (-x[2], x[0])):
            if force < p.seuil_dynamique or len(out[nom]) == p.taille_classement:
                break
            if all(abs(i - j) >= 2 * n for j in pris):
                pris.append(i)
                out[nom].append({**m, "changement": force})
    return out
