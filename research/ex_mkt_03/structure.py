"""Niveaux de prix P2 : sommets et creux, extrêmes, veille UTC, visites et zones de réaction.

Un niveau ne sert qu'à partir de sa confirmation. Sa zone est fixée à cet instant avec les amplitudes qui précèdent,
puis ne bouge plus : rien de ce qui suit ne réécrit un niveau. Les bougies disent où le prix est allé et reparti ;
elles ne disent pas qui a agressé ni absorbé.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from statistics import median

from research.decision_lab.canonical import encode, sha256
from research.ex_mkt_03.dynamique import mesurer
from research.ex_mkt_03.laboratoire import (
    DYNAMIQUE,
    FENETRES_H,
    arrondir,
    disponibilite,
    series_a,
)
from research.ex_mkt_03.mouvements import Parametres, Reference, fenetre, suffisante
from research.ex_mkt_03.series import ECHELLES, HEURE, Grille, Serie

SCHEMA = "marche-structure/1"
JOUR = 24 * HEURE
SOMMET, CREUX = "SOMMET", "CREUX"
DESSOUS, DESSUS = "DESSOUS", "DESSUS"
REJET, FRANCHISSEMENT = "REJET", "FRANCHISSEMENT"
EN_COURS, INTERROMPUE = "EN_COURS", "INTERROMPUE_PAR_UN_TROU"


@dataclass(frozen=True)
class ParametresStructure:
    bougies_chaque_cote: int = 2
    echelles: tuple = ("15m", "1h", "4h")
    echelle_extremes: str = "1h"  # confirme et dimensionne extrêmes et veille
    sortie_en_bandes: float = 1.5  # distance de clôture qui termine une visite
    pivots_par_zone_min: int = 2
    zones_publiees: int = 10


@dataclass(frozen=True)
class Pivot:
    genre: str
    prix: float
    debut_ms: int  # bougie qui forme le niveau
    formation_ms: int  # clôture de cette bougie
    confirmation_ms: int | None  # None = provisoire
    suivantes: int  # bougies closes depuis, sans dépassement


def pivots(g: Grille, cote: int) -> tuple[list, int]:
    """Sommets et creux de la grille, et nombre de candidats arrêtés par un trou.

    Sommet : plus haut strictement supérieur aux `cote` bougies précédentes, puis `cote` bougies closes consécutives
    strictement plus basses. Une bougie qui égale le plus haut prolonge le plateau : la première date le niveau, la
    dernière lance le décompte. Il est confirmé à la clôture de la dernière bougie du décompte, jamais avant.
    """
    out, coupes = [], 0
    for genre, valeurs, signe in ((SOMMET, g.haut, 1), (CREUX, g.bas, -1)):
        for i in range(cote, len(g)):
            if not g.continu(i - cote, i):
                continue
            x = valeurs[i] * signe
            if any(valeurs[j] * signe >= x for j in range(i - cote, i)):
                continue
            n, j = 0, i + 1
            while n < cote and j < len(g) and valeurs[j] is not None:
                y = valeurs[j] * signe
                if y > x:
                    break
                n = 0 if y == x else n + 1
                j += 1
            confirme = n == cote
            if not confirme and j < len(g):
                coupes += valeurs[j] is None
                continue
            out.append(
                Pivot(
                    genre,
                    valeurs[i],
                    g.fin(i) - g.pas,
                    g.fin(i),
                    g.fin(j - 1) if confirme else None,
                    n,
                )
            )
    return sorted(out, key=lambda p: (p.formation_ms, p.genre)), coupes


def bande(g: Grille, instant: int, p: Parametres) -> float | None:
    """Amplitude médiane (haut - bas) / clôture des 168 h qui précèdent l'instant ; None si elles manquent."""
    debut = instant - p.reference_h * HEURE
    if not suffisante(g.couverture(debut, instant), p):
        return None
    a, b = g.bornes(debut, instant)
    valeurs = [
        (g.haut[i] - g.bas[i]) / g.clot[i]
        for i in range(max(a, 0), min(b, len(g)))
        if g.clot[i] is not None
    ]
    if len(valeurs) < p.durees_independantes_min:
        return None
    return median(valeurs) or None


def visites(g: Grille, prix: float, b: float, depuis: int, sortie: float) -> list:
    """Passages dans la zone prix × (1 ± b/2) après la confirmation, et leur issue.

    Une visite commence quand le prix, venu d'un côté connu, touche la zone. Elle finit à la première clôture située à
    plus de `sortie` bandes du niveau : du même côté c'est un rejet, de l'autre un franchissement.
    """
    bas, haut = prix * (1 - b / 2), prix * (1 + b / 2)
    sous, sur = prix * (1 - sortie * b), prix * (1 + sortie * b)
    out: list = []
    cote = ouverte = None
    for i in range(max(0, -((g.t0 - depuis) // g.pas)), len(g)):
        c = g.clot[i]
        if c is None:
            if ouverte:
                out.append({**ouverte, "fin_ms": g.fin(i - 1), "issue": INTERROMPUE})
            cote = ouverte = None
            continue
        if ouverte is None:
            if cote is None:
                cote = DESSOUS if c < bas else DESSUS if c > haut else None
                continue
            if g.haut[i] < bas if cote == DESSOUS else g.bas[i] > haut:
                continue
            ouverte = {
                "debut_ms": g.fin(i) - g.pas,
                "venu_de": cote,
                "depassement": 0.0,
            }
        extreme = g.haut[i] / prix - 1 if cote == DESSOUS else 1 - g.bas[i] / prix
        ouverte["depassement"] = max(ouverte["depassement"], extreme)
        cote_sortie = DESSOUS if c < sous else DESSUS if c > sur else None
        if cote_sortie:
            issue = REJET if cote_sortie == cote else FRANCHISSEMENT
            out.append({**ouverte, "fin_ms": g.fin(i), "issue": issue})
            cote, ouverte = cote_sortie, None
    if ouverte:
        out.append({**ouverte, "fin_ms": None, "issue": EN_COURS})
    return out


def etat_niveau(confirme: bool, b: float | None, vs: list) -> str:
    if not confirme:
        return "PROVISOIRE"
    if b is None:
        return "REFERENCE_INSUFFISANTE"
    if not vs:
        return "NON_TESTE"
    return {
        EN_COURS: "EN_VISITE",
        REJET: "TENU",
        FRANCHISSEMENT: "FRANCHI",
        INTERROMPUE: "INDETERMINE",
    }[vs[-1]["issue"]]


class Lecteur:
    """Niveaux d'une série à une coupure ; dernier prix = dernière clôture observée."""

    def __init__(self, s: Serie, p: Parametres, q: ParametresStructure):
        self.s, self.p, self.q = s, p, q
        i = max(k for k, c in enumerate(s.base.clot) if c is not None)
        self.prix, self.prix_ms = s.base.clot[i], s.base.fin(i)
        self._cache: dict = {}

    def niveau(self, genre, prix, formation_ms, confirmation_ms, echelle, **plus):
        cle = (genre, prix, formation_ms, confirmation_ms, echelle)
        if cle not in self._cache:
            g = self.s.grille(echelle)
            b = bande(g, confirmation_ms, self.p) if g and confirmation_ms else None
            vs = (
                visites(self.s.base, prix, b, confirmation_ms, self.q.sortie_en_bandes)
                if b
                else []
            )
            self._cache[cle] = {
                "id": sha256(encode([self.s.instrument.id, *cle]))[:16],
                "genre": genre,
                "echelle": echelle,
                "prix": prix,
                "zone": [prix * (1 - b / 2), prix * (1 + b / 2)] if b else None,
                "formation_ms": formation_ms,
                "confirmation_ms": confirmation_ms,
                "etat": etat_niveau(confirmation_ms is not None, b, vs),
                "distance": prix / self.prix - 1,
                "visites": len(vs) if b else None,
                "reactions": (
                    {
                        k: sum(v["issue"] == k for v in vs)
                        for k in (REJET, FRANCHISSEMENT, INTERROMPUE)
                    }
                    if b
                    else None
                ),
                "derniere_visite": vs[-1] if vs else None,
            }
        return {**self._cache[cle], **plus}

    def depuis_pivot(self, x: Pivot, echelle: str) -> dict:
        return self.niveau(
            x.genre,
            x.prix,
            x.formation_ms,
            x.confirmation_ms,
            echelle,
            bougies_suivantes=x.suivantes,
        )

    def derniers(self, ps: list, coupes: int, echelle: str) -> dict:
        out: dict = {"candidats_arretes_par_un_trou": coupes}
        for genre, nom in ((SOMMET, "sommets"), (CREUX, "creux")):
            du_genre = [x for x in ps if x.genre == genre]
            deux = [x for x in du_genre if x.confirmation_ms][-2:]
            out[nom] = [self.depuis_pivot(x, echelle) for x in deux]
            out[f"{nom}_provisoires"] = [
                self.depuis_pivot(x, echelle) for x in du_genre if not x.confirmation_ms
            ]
            if len(deux) < 2:
                out[f"{nom}_comparaison"] = None
            else:
                a, b = deux[0].prix, deux[1].prix
                out[f"{nom}_comparaison"] = (
                    "PLUS_HAUT" if b > a else "PLUS_BAS" if b < a else "EGAL"
                )
        return out

    def extremes(self, debut: int, fin: int, prefixe: str, connu_ms=None) -> dict:
        """Plus haut et plus bas observés. Sans date connue d'avance, deux heures closes de plus les confirment."""
        g = self.s.base
        couv = g.couverture(debut, fin)
        a, b = g.bornes(debut, fin)
        idx = [i for i in range(max(a, 0), min(b, len(g))) if g.clot[i] is not None]
        out: dict = {
            "couverture": couv,
            # une bougie manquante peut cacher un extrême plus éloigné
            "complet": couv["observe"] == couv["attendu"],
            "niveaux": [],
        }
        if not suffisante(couv, self.p) or not idx:
            return {**out, "statut": "ANALYSE_INSUFFISANTE"}
        h = ECHELLES[self.q.echelle_extremes]
        for genre, i in (
            (SOMMET, max(idx, key=lambda i: (g.haut[i], -i))),
            (CREUX, min(idx, key=lambda i: (g.bas[i], i))),
        ):
            confirme = connu_ms or (
                (g.fin(i) - 1) // h * h + (1 + self.q.bougies_chaque_cote) * h
            )
            prix = g.haut[i] if genre == SOMMET else g.bas[i]
            out["niveaux"].append(
                self.niveau(
                    f"{prefixe}_{genre}",
                    prix,
                    g.fin(i),
                    confirme if confirme <= g.fin(len(g) - 1) else None,
                    self.q.echelle_extremes,
                )
            )
        return {**out, "statut": "QUALIFIE"}

    def zones(self, ps: list, echelle: str, debut: int) -> dict:
        """Pivots confirmés, formés dans la fenêtre, qui tombent dans la zone d'un pivot confirmé avant eux."""
        zs: list = []
        for x in sorted(
            (x for x in ps if x.confirmation_ms and x.formation_ms > debut),
            key=lambda x: (x.confirmation_ms, x.genre),
        ):
            for z in zs:
                if z["bas"] <= x.prix <= z["haut"]:
                    z["pivots"].append(x)
                    break
            else:
                b = bande(self.s.grille(echelle), x.confirmation_ms, self.p)
                if b:
                    bas, haut = x.prix * (1 - b / 2), x.prix * (1 + b / 2)
                    zs.append({"bas": bas, "haut": haut, "pivots": [x]})
        zs = [z for z in zs if len(z["pivots"]) >= self.q.pivots_par_zone_min]
        zs.sort(key=lambda z: abs(z["pivots"][0].prix / self.prix - 1))
        return {
            "total": len(zs),
            "zones": [
                {
                    "ancre": self.depuis_pivot(z["pivots"][0], echelle),
                    "sommets": sum(x.genre == SOMMET for x in z["pivots"]),
                    "creux": sum(x.genre == CREUX for x in z["pivots"]),
                    "dernier_pivot_ms": max(x.formation_ms for x in z["pivots"]),
                }
                for z in zs[: self.q.zones_publiees]
            ],
        }


def lire(
    s: Serie, coupure_ms: int, fenetres, p: Parametres, q: ParametresStructure
) -> dict:
    x = Lecteur(s, p, q)
    echelles = [e for e in q.echelles if s.grille(e) is not None]
    trouves = {e: pivots(s.grille(e), q.bougies_chaque_cote) for e in echelles}
    minuit = coupure_ms // JOUR * JOUR
    ref = Reference(s, fenetre(coupure_ms, 24, p), p)
    dynamique = {}
    for e in DYNAMIQUE:
        if ECHELLES[e] >= s.base.pas:
            n = ECHELLES[e] // s.base.pas
            r = ref.de(s.base, n)
            mediane = None if r["motif"] else r["mediane"]
            dynamique[e] = mesurer(s.base, len(s.base) - 1, n, mediane, p)
    return {
        "panel": s.instrument.panel,
        "base": s.instrument.base,
        "disponibilite": disponibilite(s, coupure_ms),
        "dernier_prix": x.prix,
        "dernier_prix_ms": x.prix_ms,
        "dynamique": dynamique,
        "pivots": {e: x.derniers(*trouves[e], e) for e in echelles},
        "veille": x.extremes(minuit - JOUR, minuit, "VEILLE", connu_ms=minuit),
        "extremes": {
            str(h): x.extremes(coupure_ms - h * HEURE, coupure_ms, f"EXTREME_{h}H")
            for h in fenetres
        },
        "zones": {
            str(h): {
                e: x.zones(trouves[e][0], e, coupure_ms - h * HEURE) for e in echelles
            }
            for h in fenetres
        },
        "absorption": "NON_DETERMINABLE_AVEC_DES_BOUGIES",
    }


def calculer(
    lots,
    coupure_ms: int,
    fenetres=FENETRES_H,
    p=Parametres(),
    q=ParametresStructure(),
) -> dict:
    corps = arrondir(
        {
            "schema": SCHEMA,
            "nature": "DESCRIPTIF_NON_PREDICTIF",
            "coupure_ms": coupure_ms,
            "parametres": {**asdict(p), **asdict(q)},
            "instruments": {
                s.instrument.id: lire(s, coupure_ms, fenetres, p, q)
                for s in series_a(lots, coupure_ms, p, fenetres)
            },
        }
    )
    return {**corps, "empreinte": sha256(encode(corps))}
