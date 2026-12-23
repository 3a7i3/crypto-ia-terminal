"""Page de démonstration autonome (téléphone d'abord) : un seul fichier, aucune requête réseau.

La page trie, choisit et formate des valeurs déjà calculées ; elle ne recalcule ni variation, ni score, ni état.
"""

from __future__ import annotations

import json
from pathlib import Path

GABARIT = Path(__file__).with_name("page.html")
# échelle des bougies dessinées selon la fenêtre : 168 bougies au plus
DESSIN = {24: "15m", 48: "1h", 72: "1h", 168: "1h"}


def bougies(series: list, coupure_ms: int, heures: int) -> dict:
    """Bougies closes à dessiner, absentes si inutilisables ; mêmes consolidations que le moteur."""
    out = {}
    for s in series:
        echelle = DESSIN[heures] if s.grille(DESSIN[heures]) else "1h"
        g = s.grille(echelle)
        a, b = g.bornes(coupure_ms - heures * 3_600_000, coupure_ms)
        out[s.instrument.id] = {
            "echelle": echelle,
            "pas": g.pas,
            "t0": g.t0 + a * g.pas,
            "v": [
                (
                    [g.ouv[i], g.haut[i], g.bas[i], g.clot[i]]
                    if 0 <= i < len(g) and g.clot[i] is not None
                    else None
                )
                for i in range(a, b)
            ],
        }
    return out


def donnees(historique: dict, structure: dict, series: list) -> dict:
    d = historique["coupure_ms"]
    if d != structure["coupure_ms"]:
        raise ValueError("historique et structure n'ont pas la même coupure")
    fenetres = {}
    for h, w in historique["fenetres"].items():
        panels = {}
        for nom, p in w["panels"].items():
            ancres = {
                e["ancre"]
                for t in ("recents", "amples", "inhabituels")
                for e in p["episodes"][t]
            }
            panels[nom] = {
                "episodes": p["episodes"],
                "frequences": p["frequences_notables"],
                "ancres": {i: p["mouvements"][i] for i in sorted(ancres)},
                "impulsions": {
                    e: {**b, "hausses": b["hausses"][:5], "baisses": b["baisses"][:5]}
                    for e, b in p["collectif"]["impulsions"].items()
                },
                "trajectoire": p["collectif"]["trajectoire"],
                "non_classes": p["non_classes"],
            }
        fenetres[h] = {
            "qualite": w["qualite"],
            "panels": panels,
            "dynamique": w["dynamique"],
            "places": w["comparaison_places"],
            "bougies": bougies(series, d, int(h)),
        }
    return {
        "coupure": d,
        "empreintes": [historique["empreinte"], structure["empreinte"]],
        "instruments": {
            k: {c: v[c] for c in ("base", "place", "nature", "panel", "disponibilite")}
            for k, v in historique["instruments"].items()
        },
        "fenetres": fenetres,
        "structure": structure["instruments"],
    }


def rendre(historique: dict, structure: dict, series: list) -> str:
    texte = json.dumps(
        donnees(historique, structure, series),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )
    # « < » échappé : aucune donnée ne peut fermer la balise script
    return GABARIT.read_text(encoding="utf-8").replace(
        "__DONNEES__", texte.replace("<", "\\u003c")
    )
