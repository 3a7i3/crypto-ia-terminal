"""Indice descriptif collectif d'un panel : même place, même nature, même cotation, mêmes instants.

Chaque instrument pèse autant qu'un autre ; ce n'est ni un portefeuille ni une moyenne pondérée par le volume.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from statistics import median

from research.ex_mkt_03.mouvements import (
    REFERENCE_INSUFFISANTE,
    Fenetre,
    Parametres,
    disjoints,
)
from research.ex_mkt_03.series import ECHELLES


def coupe(valeurs: dict, attendus: int) -> dict:
    """Mesures d'un instant : valeurs = {instrument: variation observée} ; les absents ne valent jamais zéro."""
    if not valeurs:
        return {"observes": 0, "attendus": attendus, "mediane": None}
    vs = list(valeurs.values())
    med, total = median(vs), math.fsum(abs(v) for v in vs)
    ordre = sorted(valeurs, key=lambda k: (-valeurs[k], k))
    return {
        "observes": len(vs),
        "attendus": attendus,
        "mediane": med,
        "dispersion_mad": median(abs(v - med) for v in vs),
        "etendue": max(vs) - min(vs),
        "part_hausse": sum(v > 0 for v in vs) / len(vs),
        "part_baisse": sum(v < 0 for v in vs) / len(vs),
        "part_stable": sum(v == 0 for v in vs) / len(vs),
        "classement": [
            {
                "instrument": k,
                "rang": 1 + sum(v > valeurs[k] for v in vs),
                "variation": valeurs[k],
                "contribution": valeurs[k] / total if total else None,
            }
            for k in ordre
        ],
    }


class Panel:
    def __init__(self, series: list, p: Parametres):
        if len({(s.instrument.panel, s.base.pas) for s in series}) != 1:
            raise ValueError(
                "un panel ne mélange ni place, ni nature, ni cotation, ni pas"
            )
        self.series = sorted(series, key=lambda s: s.instrument.id)
        self.pas, self.p = series[0].base.pas, p

    def valeurs(self, instant: int, n: int) -> dict:
        """Variation de chaque instrument sur les n pas qui se terminent à l'instant donné."""
        out = {}
        for s in self.series:
            v = s.base.variation((instant - s.base.t0) // self.pas - 1, n)
            if v is not None:
                out[s.instrument.id] = v
        return out

    def medianes(self, n: int, debut: int, fin: int) -> tuple[list, int]:
        """[(numéro de pas UTC, médiane)] des instants assez couverts, et nombre d'instants écartés."""
        premier = -(-debut // self.pas) + n + 1
        out, ecartes = [], 0
        for k in range(premier, fin // self.pas + 1):
            vs = self.valeurs(k * self.pas, n)
            if len(vs) / len(self.series) >= self.p.couverture_min:
                out.append((k, median(vs.values())))
            else:
                ecartes += 1
        return out, ecartes

    def impulsions(self, f: Fenetre) -> dict:
        """Plus fortes hausses et baisses médianes par horizon, sans recouvrement, avec leur rang brut."""
        out = {}
        for echelle, duree in ECHELLES.items():
            if duree < self.pas or duree % self.pas:
                continue
            n = duree // self.pas
            obs, ecartes = self.medianes(n, f.debut, f.fin)
            ref, ref_ecartes = self.medianes(n, f.ref_debut, f.ref_fin)
            tot = len(ref) + ref_ecartes
            ref_ok = (
                tot > 0
                and len(ref) / tot >= self.p.couverture_min
                and len(ref) // n >= self.p.durees_independantes_min
            )
            grandeurs = sorted(abs(v) for _, v in ref) if ref_ok else []
            bloc = {
                "instants": len(obs),
                "instants_ecartes": ecartes,
                "reference": None if ref_ok else REFERENCE_INSUFFISANTE,
            }
            for nom, signe in (("hausses", 1), ("baisses", -1)):
                rangs = sorted(-signe * v for _, v in obs)
                bloc[nom] = [
                    {
                        "debut_ms": (k - n) * self.pas,
                        "fin_ms": k * self.pas,
                        "rang_brut": 1 + bisect_left(rangs, -signe * v),
                        "rang_reference": (
                            bisect_right(grandeurs, abs(v)) / len(grandeurs)
                            if grandeurs
                            else None
                        ),
                        **coupe(self.valeurs(k * self.pas, n), len(self.series)),
                    }
                    for k, v in disjoints(
                        [x for x in obs if x[1] * signe > 0],
                        n,
                        lambda gardes, _: len(gardes) >= self.p.taille_classement,
                    )
                ]
            out[echelle] = bloc
        return out

    def trajectoire(self, f: Fenetre) -> dict:
        """Médiane des variations cumulées depuis la première clôture de la fenêtre ; None dès qu'un trou intervient."""
        premier = -(-f.debut // self.pas) + 1
        dernier = f.fin // self.pas
        saut = next(
            d // self.pas
            for d in ECHELLES.values()
            if d % self.pas == 0
            and d >= self.pas
            and (d >= ECHELLES["4h"] or (dernier - premier) * self.pas / d <= 200)
        )
        points = []
        for k in range(premier + saut, dernier + 1, saut):
            vs = self.valeurs(k * self.pas, k - premier)
            assez = len(vs) / len(self.series) >= self.p.couverture_min
            points.append(
                {
                    "instant_ms": k * self.pas,
                    "mediane": median(vs.values()) if assez else None,
                    "part_hausse": (
                        sum(v > 0 for v in vs.values()) / len(vs) if assez else None
                    ),
                    "variations": vs,
                }
            )
        return {"origine_ms": premier * self.pas, "points": points}
