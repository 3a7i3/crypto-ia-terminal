"""Mouvements d'un instrument : horizons fixes glissants et suites de même signe, comparés à une référence antérieure.

La référence [D - W - R, D - W) précède toujours la fenêtre analysée [D - W, D) et ne la recouvre jamais.
Deux scores descriptifs sont publiés côte à côte :
  racine     = |variation| / (médiane |variation d'un pas| × racine(nombre de pas))
  empirique  = |variation| / médiane |variations de même durée|, avec son rang parmi elles.
Le rang compare un mouvement choisi à toutes les variations glissantes de même durée : ce n'est pas une probabilité.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from statistics import median

from research.decision_lab.canonical import encode, sha256
from research.ex_mkt_03.series import ECHELLES, Grille, Serie

QUALIFIE = "QUALIFIE"
REFERENCE_INSUFFISANTE = "REFERENCE_INSUFFISANTE"
ANALYSE_INSUFFISANTE = "ANALYSE_INSUFFISANTE"
NON_CALCULABLE = "NON_CALCULABLE"
HORIZON = "HORIZON_FIXE"
SUITE = "SUITE_MEME_SIGNE"


@dataclass(frozen=True)
class Parametres:
    """Valeurs expérimentales, fixées avant lecture des cas de contrôle ; toute sortie les recopie."""

    couverture_min: float = 0.95
    reference_h: int = 168
    durees_independantes_min: int = 20
    rang_notable: float = 0.95
    taille_classement: int = 10
    recouvrement_episode: float = 0.5
    echelle_episode_min: str = "5m"
    seuil_dynamique: float = 0.5


@dataclass(frozen=True)
class Fenetre:
    debut: int
    fin: int
    ref_debut: int
    ref_fin: int


def fenetre(coupure_ms: int, heures: int, p: Parametres) -> Fenetre:
    debut = coupure_ms - heures * 3_600_000
    return Fenetre(debut, coupure_ms, debut - p.reference_h * 3_600_000, debut)


def suffisante(couv: dict, p: Parametres) -> bool:
    return couv["part"] is not None and couv["part"] >= p.couverture_min


def variations(g: Grille, n: int, debut: int, fin: int):
    """(i, variation) pour toutes les durées de n pas dont la bougie de départ et d'arrivée sont dans [debut, fin)."""
    a, b = g.bornes(debut, fin)
    for i in range(max(a, 0) + n, min(b, len(g))):
        v = g.variation(i, n)
        if v is not None:
            yield i, v


class Reference:
    """Distribution antérieure d'une série, par échelle et par durée ; calculée une fois par durée demandée."""

    def __init__(self, serie: Serie, f: Fenetre, p: Parametres):
        self.serie, self.f, self.p = serie, f, p
        self.couverture = serie.base.couverture(f.ref_debut, f.ref_fin)
        self.ok = suffisante(self.couverture, p)
        self._cache: dict = {}

    def de(self, g: Grille, n: int) -> dict:
        cle = (g.pas, n)
        if cle not in self._cache:
            valeurs = (
                sorted(
                    abs(v)
                    for _, v in variations(g, n, self.f.ref_debut, self.f.ref_fin)
                )
                if self.ok
                else []
            )
            independantes = len(valeurs) // n
            if not self.ok:
                motif = "COUVERTURE"
            elif independantes < self.p.durees_independantes_min:
                motif = "TROP_PEU_DE_DUREES_INDEPENDANTES"
            else:
                motif = None
            self._cache[cle] = {
                "motif": motif,
                "independantes": independantes,
                "valeurs": valeurs,
                "mediane": median(valeurs) if valeurs else None,
            }
        return self._cache[cle]

    def scores(self, g: Grille, n: int, variation: float) -> dict:
        r, pas = self.de(g, n), self.de(g, 1)
        out = {
            "statut": QUALIFIE,
            "motif": r["motif"],
            "racine": None,
            "empirique": None,
            "rang": None,
            "durees_independantes": r["independantes"],
            "reference_effectif": len(r["valeurs"]),
            "reference_au_moins_egales": None,
        }
        if pas["motif"] is None and pas["mediane"]:
            out["racine"] = abs(variation) / (pas["mediane"] * math.sqrt(n))
        if r["motif"]:
            out["statut"] = REFERENCE_INSUFFISANTE
        elif not r["mediane"]:
            out["statut"], out["motif"] = NON_CALCULABLE, "MEDIANE_NULLE"
        else:
            out["empirique"] = abs(variation) / r["mediane"]
            out["rang"] = bisect_right(r["valeurs"], abs(variation)) / len(r["valeurs"])
            out["reference_au_moins_egales"] = len(r["valeurs"]) - bisect_left(
                r["valeurs"], abs(variation)
            )
        return out


def _mouvement(serie, g, methode, echelle, i, n, v, ref, **etat) -> dict:
    m = g.montant[i - n + 1 : i + 1]
    d = {
        "instrument": serie.instrument.id,
        "methode": methode,
        "echelle": echelle,
        "debut_ms": g.fin(i - n),
        "fin_ms": g.fin(i),
        "prix_debut": g.clot[i - n],
        "prix_fin": g.clot[i],
        "variation": v,
        "montant": None if None in m else math.fsum(m),
        "scores": ref.scores(g, n, v),
        **etat,
    }
    cle = [d[k] for k in ("instrument", "methode", "echelle", "debut_ms", "fin_ms")]
    return {"id": sha256(encode(cle))[:16], **d}


def disjoints(candidats, n: int, assez) -> list:
    """Garde les candidats (i, valeur) les plus forts sans durée commune ; assez(gardes, valeur) arrête la recherche.

    À égalité, le plus ancien l'emporte. Deux mouvements qui se touchent par un instant ne se recouvrent pas.
    """
    gardes, pris = [], set()
    for i, v in sorted(candidats, key=lambda x: (-abs(x[1]), x[0])):
        if v == 0 or assez(gardes, v):
            break
        if i in pris or i - n + 1 in pris:  # durées égales : une extrémité suffit
            continue
        pris.update(range(i - n + 1, i + 1))
        gardes.append((i, v))
    return gardes


def horizons_fixes(serie: Serie, f: Fenetre, ref: Reference, p: Parametres) -> list:
    """Pour chaque horizon, mouvements glissants disjoints : au moins les plus amples, et tous les notables."""
    g, out = serie.base, []
    for echelle, duree in ECHELLES.items():
        if duree < g.pas or duree % g.pas:
            continue
        n = duree // g.pas
        r = ref.de(g, n)

        def assez(gardes, v, r=r):
            notable = (
                r["motif"] is None
                and bisect_right(r["valeurs"], abs(v)) / len(r["valeurs"])
                >= p.rang_notable
            )
            return len(gardes) >= p.taille_classement and not notable

        for i, v in disjoints(variations(g, n, f.debut, f.fin), n, assez):
            out.append(
                _mouvement(
                    serie,
                    g,
                    HORIZON,
                    echelle,
                    i,
                    n,
                    v,
                    ref,
                    en_cours=g.fin(i) + g.pas > f.fin,
                    debut_tronque=False,
                )
            )
    return out


def suites(serie: Serie, f: Fenetre, ref: Reference) -> list:
    """Suites maximales de variations de même signe entre clôtures. Un trou ou une variation nulle les termine."""
    out = []
    for echelle in ECHELLES:
        g = serie.grille(echelle)
        if g is None or (
            echelle == "1m"
        ):  # en 1 min, le rebond acheteur/vendeur domine
            continue
        a, b = g.bornes(f.debut, f.fin)
        a, b = max(a, 0), min(b, len(g))
        depart, sens = None, 0
        for i in range(a + 1, b + 1):
            v = g.variation(i, 1) if i < b else None
            s = 0 if not v else (1 if v > 0 else -1)
            if s != sens or s == 0:
                if sens:
                    fin = i - 1
                    out.append(
                        _mouvement(
                            serie,
                            g,
                            SUITE,
                            echelle,
                            fin,
                            fin - depart,
                            g.clot[fin] / g.clot[depart] - 1,
                            ref,
                            en_cours=i == b,
                            debut_tronque=depart == a and _meme_sens(g, a, sens),
                        )
                    )
                depart, sens = i - 1, s
    return out


def _meme_sens(g: Grille, i: int, sens: int) -> bool:
    """La suite existait déjà avant la fenêtre : son départ affiché n'est que le bord de la fenêtre."""
    v = g.variation(i, 1)
    return v is not None and v * sens > 0


def episodes(mouvements: list, p: Parametres) -> dict:
    """Réunit, par instrument et par sens, les mesures notables d'un même événement vu à plusieurs échelles.

    Le mouvement le plus inhabituel ancre l'épisode et absorbe ceux qui partagent au moins la moitié de la durée la
    plus courte des deux. Les bornes restent celles de l'ancre : aucun enchaînement ne peut étirer un épisode.
    Le total est publié ; la part des mesures qui passent le filtre se lit dans `frequences`, elle ne se suppose pas.
    """
    notables = [
        m
        for m in mouvements
        if (m["scores"]["rang"] or 0) >= p.rang_notable
        and ECHELLES[m["echelle"]] >= ECHELLES[p.echelle_episode_min]
    ]
    notables.sort(key=lambda m: (-m["scores"]["empirique"], m["fin_ms"], m["id"]))
    out: list = []
    for m in notables:
        for e in out:
            a = e["_ancre"]
            commun = min(a["fin_ms"], m["fin_ms"]) - max(a["debut_ms"], m["debut_ms"])
            court = min(a["fin_ms"] - a["debut_ms"], m["fin_ms"] - m["debut_ms"])
            if (
                a["instrument"] == m["instrument"]
                and a["variation"] * m["variation"] > 0
                and commun >= p.recouvrement_episode * court
            ):
                e["mesures"].append(m["id"])
                e["echelles"].add((m["methode"], m["echelle"]))
                break
        else:
            out.append(
                {
                    "ancre": m["id"],
                    "mesures": [m["id"]],
                    "echelles": {(m["methode"], m["echelle"])},
                    "_ancre": m,
                }
            )
    for e in out:
        a = e.pop("_ancre")
        e.update({k: a[k] for k in ("instrument", "debut_ms", "fin_ms", "variation")})
        e["empirique"] = a["scores"]["empirique"]
        e["mesures"] = len(e["mesures"])
        e["echelles"] = [list(x) for x in sorted(e["echelles"])]
    tris = {
        "recents": lambda e: (-e["fin_ms"], -e["empirique"], e["ancre"]),
        "amples": lambda e: (-abs(e["variation"]), e["ancre"]),
        "inhabituels": lambda e: (-e["empirique"], e["ancre"]),
    }
    return {
        "total": len(out),
        **{n: sorted(out, key=t)[: p.taille_classement] for n, t in tris.items()},
    }


def frequences(series: list, suites_: list, f: Fenetre, refs: dict, p: Parametres):
    """Part observée des mesures de la fenêtre qui atteignent le rang notable, par méthode et par échelle.

    Horizons : toutes les variations glissantes, pas seulement les plus fortes. Suites : toutes les suites. Les actifs
    sans référence sont exclus et comptés à part. `part` vaut None quand rien n'est mesurable.
    """
    out: dict = {HORIZON: {}, SUITE: {}}

    def ajouter(methode, echelle, rangs, sans_reference):
        x = out[methode].setdefault(
            echelle, {"mesurees": 0, "notables": 0, "sans_reference": 0}
        )
        x["mesurees"] += len(rangs)
        x["notables"] += sum(r >= p.rang_notable for r in rangs)
        x["sans_reference"] += sans_reference

    for s in series:
        for echelle, duree in ECHELLES.items():
            if duree < s.base.pas or duree % s.base.pas:
                continue
            n = duree // s.base.pas
            r = refs[s.instrument.id].de(s.base, n)
            vs = [abs(v) for _, v in variations(s.base, n, f.debut, f.fin)]
            if r["motif"] or not r["mediane"]:
                ajouter(HORIZON, echelle, [], len(vs))
            else:
                total = len(r["valeurs"])
                rangs = [bisect_right(r["valeurs"], v) / total for v in vs]
                ajouter(HORIZON, echelle, rangs, 0)
    for m in suites_:
        rang = m["scores"]["rang"]
        ajouter(SUITE, m["echelle"], [] if rang is None else [rang], rang is None)
    for bloc in out.values():
        for x in bloc.values():
            x["part"] = x["notables"] / x["mesurees"] if x["mesurees"] else None
    return out


TRIS = {
    "recents": lambda m: (-m["fin_ms"], -abs(m["variation"]), m["instrument"]),
    "amples": lambda m: (-abs(m["variation"]), m["fin_ms"], m["instrument"]),
    "inhabituels": lambda m: (
        -m["scores"]["empirique"],
        m["fin_ms"],
        m["instrument"],
    ),
}


def classer(mouvements: list, p: Parametres) -> dict:
    """Trois tris par méthode et par échelle. « Récents » ne retient que les mesures notables de leur référence."""
    groupes: dict = {}
    for m in mouvements:
        groupes.setdefault((m["methode"], m["echelle"]), []).append(m)
    out: dict = {}
    for (methode, echelle), ms in sorted(groupes.items()):
        notes = [m for m in ms if m["scores"]["empirique"] is not None]
        listes = {
            "recents": [m for m in notes if m["scores"]["rang"] >= p.rang_notable],
            "amples": ms,
            "inhabituels": notes,
        }
        out.setdefault(methode, {})[echelle] = {
            "reference": QUALIFIE if notes else REFERENCE_INSUFFISANTE,
            **{
                nom: [
                    m["id"] for m in sorted(liste, key=TRIS[nom])[: p.taille_classement]
                ]
                for nom, liste in listes.items()
            },
        }
    return out


def comparer_scores(mouvements: list, p: Parametres) -> dict:
    """Écart entre le score en racine de la durée et la référence empirique de même durée, par méthode et échelle.

    Un rapport de 1 veut dire que la règle de la racine convient ; au-dessus, elle exagère le caractère inhabituel.
    """
    groupes: dict = {}
    for m in mouvements:
        s = m["scores"]
        if s["racine"] is not None and s["empirique"]:
            groupes.setdefault((m["methode"], m["echelle"]), []).append(s)
    out: dict = {}
    for (methode, echelle), ss in sorted(groupes.items()):
        rapports = [s["racine"] / s["empirique"] for s in ss]
        tetes = [
            {id(s) for s in sorted(ss, key=lambda s: -s[c])[: p.taille_classement]}
            for c in ("racine", "empirique")
        ]
        out.setdefault(methode, {})[echelle] = {
            "mesures": len(ss),
            "rapport_median": median(rapports),
            "rapport_min": min(rapports),
            "rapport_max": max(rapports),
            "communs_en_tete": len(tetes[0] & tetes[1]),
            "tete": min(p.taille_classement, len(ss)),
        }
    return out
