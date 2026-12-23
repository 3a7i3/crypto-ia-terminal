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

SCHEMA = "marche-structure/2"
JOUR = 24 * HEURE
SOMMET, CREUX = "SOMMET", "CREUX"
DESSOUS, DESSUS = "DESSOUS", "DESSUS"
REJET, FRANCHISSEMENT = "REJET", "FRANCHISSEMENT"
EN_COURS, INTERROMPUE = "EN_COURS", "INTERROMPUE_PAR_UN_TROU"
SAUT_SANS_CONTACT, INDETERMINE = "SAUT_SANS_CONTACT", "INDETERMINE"
ARRONDI = 1e-12  # un prix posé exactement sur la frontière la touche malgré le binaire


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


def passages(g: Grille, prix: float, b: float, depuis: int, sortie: float) -> list:
    """Ce qui arrive à la zone prix × (1 ± b/2) après la confirmation, dans l'ordre.

    Visite : une bougie touche la zone, frontière comprise, et le prix venait d'un côté connu. Elle finit à la première
    clôture à plus de `sortie` bandes du niveau : du même côté c'est un rejet, de l'autre un franchissement.
    Saut : le prix rouvre de l'autre côté de la bougie précédente sans qu'aucune bougie touche la zone.
    Indéterminé : un trou cache le contact, ou le côté d'où venait le prix. Aucun des deux derniers n'est une visite.
    """
    bas = prix * (1 - b / 2) * (1 - ARRONDI)
    haut = prix * (1 + b / 2) * (1 + ARRONDI)
    sous, sur = prix * (1 - sortie * b), prix * (1 + sortie * b)

    def cote_de(x):
        return DESSOUS if x < bas else DESSUS if x > haut else None

    out: list = []
    cote = ouverte = avant_trou = None
    trou_ms = 0

    def sans_visite(issue, venu_de, contact, debut_ms, fin_ms):
        out.append(
            {
                "debut_ms": debut_ms,
                "venu_de": venu_de,
                "depassement": None,
                "contact": contact,
                "fin_ms": fin_ms,
                "issue": issue,
            }
        )

    for i in range(max(0, -((g.t0 - depuis) // g.pas)), len(g)):
        c = g.clot[i]
        if c is None:
            if ouverte:
                out.append({**ouverte, "fin_ms": g.fin(i - 1), "issue": INTERROMPUE})
            elif cote:
                avant_trou, trou_ms = cote, g.fin(i - 1)
            cote = ouverte = None
            continue
        if ouverte is None:
            debut_ms, ouvre = g.fin(i) - g.pas, cote_de(g.ouv[i])
            if cote is None:
                if avant_trou and ouvre is None:
                    sans_visite(INDETERMINE, None, True, trou_ms, g.fin(i))
                elif avant_trou and ouvre != avant_trou:
                    sans_visite(INDETERMINE, avant_trou, None, trou_ms, g.fin(i))
                cote, avant_trou = ouvre, None
                if cote is None:  # déjà dans la zone : on attend que le prix en sorte
                    cote = cote_de(c)
                    continue
            elif ouvre and ouvre != cote:
                sans_visite(SAUT_SANS_CONTACT, cote, False, debut_ms, g.fin(i))
                cote = ouvre
            if g.haut[i] < bas or g.bas[i] > haut:
                continue
            ouverte = {
                "debut_ms": debut_ms,
                "venu_de": cote,
                "depassement": 0.0,
                "contact": True,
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


def ouvertures(g: Grille) -> dict:
    """Une place qui recopie la clôture précédente comme ouverture rend tout saut invisible : la bougie le recouvre."""
    paires = [i for i in range(1, len(g)) if g.continu(i - 1, i)]
    reportees = sum(g.ouv[i] == g.clot[i - 1] for i in paires)
    return {
        "paires": len(paires),
        "egales_a_la_cloture_precedente": reportees,
        "sauts_observables": reportees < len(paires),
    }


def bilan(ps: list) -> dict:
    """Visites observées d'un côté, sauts et cas indéterminés de l'autre : les seconds ne comptent jamais avec elles."""
    n = {
        k: sum(p["issue"] == k for p in ps)
        for k in (
            REJET,
            FRANCHISSEMENT,
            INTERROMPUE,
            EN_COURS,
            SAUT_SANS_CONTACT,
            INDETERMINE,
        )
    }
    sauts, indetermines = n.pop(SAUT_SANS_CONTACT), n.pop(INDETERMINE)
    visites = sum(n.values())
    del n[EN_COURS]
    return {
        "visites": visites,
        "reactions": n,
        "sauts_sans_contact": sauts,
        "indetermines": indetermines,
    }


SANS_BILAN = dict.fromkeys(
    ("visites", "reactions", "sauts_sans_contact", "indetermines")
)


def etat_niveau(confirme: bool, b: float | None, ps: list) -> str:
    if not confirme:
        return "PROVISOIRE"
    if b is None:
        return "REFERENCE_INSUFFISANTE"
    if not ps:
        return "NON_TESTE"
    return {
        EN_COURS: "EN_VISITE",
        REJET: "TENU",
        FRANCHISSEMENT: "FRANCHI",
        SAUT_SANS_CONTACT: "DEPASSE_SANS_CONTACT",
        INTERROMPUE: "INDETERMINE",
        INDETERMINE: "INDETERMINE",
    }[ps[-1]["issue"]]


class Lecteur:
    """Niveaux d'une série à une coupure ; dernier prix = dernière clôture observée."""

    def __init__(self, s: Serie, p: Parametres, q: ParametresStructure):
        self.s, self.p, self.q = s, p, q
        i = max(k for k, c in enumerate(s.base.clot) if c is not None)
        self.prix, self.prix_ms = s.base.clot[i], s.base.fin(i)
        self._cache: dict = {}

    def extreme(self, prix: float, debut_ms: int, cloture_ms: int) -> dict | None:
        """Première bougie élémentaire qui atteint le prix ; l'instant exact à l'intérieur reste inconnu."""
        g = self.s.base
        a, b = g.bornes(debut_ms, cloture_ms)
        for i in range(max(a, 0), min(b, len(g))):
            if prix in (g.haut[i], g.bas[i]):
                return {"debut_ms": g.fin(i) - g.pas, "fin_ms": g.fin(i)}
        return None

    def niveau(
        self, genre, prix, debut_ms, formation_ms, confirmation_ms, echelle, **plus
    ):
        cle = (genre, prix, formation_ms, confirmation_ms, echelle)
        if cle not in self._cache:
            g = self.s.grille(echelle)
            b = bande(g, confirmation_ms, self.p) if g and confirmation_ms else None
            ps = (
                passages(self.s.base, prix, b, confirmation_ms, self.q.sortie_en_bandes)
                if b
                else []
            )
            self._cache[cle] = {
                "id": sha256(encode([self.s.instrument.id, *cle]))[:16],
                "genre": genre,
                "echelle": echelle,
                "prix": prix,
                "zone": [prix * (1 - b / 2), prix * (1 + b / 2)] if b else None,
                "extreme": self.extreme(prix, debut_ms, formation_ms),
                "formation_ms": formation_ms,  # clôture de la bougie qui forme le niveau
                "confirmation_ms": confirmation_ms,
                "etat": etat_niveau(confirmation_ms is not None, b, ps),
                "distance": prix / self.prix - 1,
                **(bilan(ps) if b else SANS_BILAN),
                "bougies_manquantes": self.manquantes(confirmation_ms),
                "dernier_passage": ps[-1] if ps else None,
            }
        return {**self._cache[cle], **plus}

    def manquantes(self, depuis_ms: int | None) -> int | None:
        """Bougies inutilisables depuis la confirmation : un contact a pu y passer inaperçu."""
        if depuis_ms is None:
            return None
        g = self.s.base
        couv = g.couverture(depuis_ms, g.fin(len(g) - 1))
        return couv["attendu"] - couv["observe"]

    def depuis_pivot(self, x: Pivot, echelle: str) -> dict:
        return self.niveau(
            x.genre,
            x.prix,
            x.debut_ms,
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
                    g.fin(i) - g.pas,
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
        "ouvertures": ouvertures(s.base),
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
