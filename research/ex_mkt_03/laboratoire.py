"""Assemble les mesures P1 à une coupure D pour les fenêtres demandées, dans un document reproductible."""

from __future__ import annotations

from dataclasses import asdict
from statistics import median

from research.decision_lab.canonical import encode, sha256
from research.ex_mkt_03 import SCHEMA
from research.ex_mkt_03 import dynamique as dyn
from research.ex_mkt_03 import mouvements as mvt
from research.ex_mkt_03.collectif import Panel
from research.ex_mkt_03.series import ECHELLES, HEURE, Lot, Serie, assembler

FENETRES_H = (24, 48, 72, 168)
DYNAMIQUE = ("5m", "15m", "1h", "4h")
TRIS_NOMS = tuple(mvt.TRIS)


def series_a(lots: list, coupure_ms: int, p: mvt.Parametres, fenetres) -> list:
    """Une série par instrument, limitée à l'historique utile (fenêtre + référence + un jour UTC)."""
    depuis = coupure_ms - (max(fenetres) + p.reference_h + 24) * HEURE
    par_instrument: dict = {}
    for lot in lots:
        par_instrument.setdefault(lot.instrument, []).append(lot)
    return [
        assembler(par_instrument[i], coupure_ms, depuis)
        for i in sorted(par_instrument, key=lambda i: i.id)
    ]


def _fenetre(series: list, coupure_ms: int, heures: int, p: mvt.Parametres) -> dict:
    f = mvt.fenetre(coupure_ms, heures, p)
    tous: list = []
    qualite: dict = {}
    vitesses: dict = {}
    retenues = []
    refs: dict = {}
    for s in series:
        couv = s.base.couverture(f.debut, f.fin)
        ref = refs[s.instrument.id] = mvt.Reference(s, f, p)
        ok = mvt.suffisante(couv, p)
        qualite[s.instrument.id] = {
            "analyse": {
                "statut": mvt.QUALIFIE if ok else mvt.ANALYSE_INSUFFISANTE,
                **couv,
            },
            "reference": {
                "statut": mvt.QUALIFIE if ref.ok else mvt.REFERENCE_INSUFFISANTE,
                **ref.couverture,
            },
        }
        if not ok:
            continue
        retenues.append(s)
        tous += mvt.horizons_fixes(s, f, ref, p) + mvt.suites(s, f, ref)
        vitesses[s.instrument.id] = {}
        for e in DYNAMIQUE:
            if ECHELLES[e] % s.base.pas == 0 and ECHELLES[e] >= s.base.pas:
                n = ECHELLES[e] // s.base.pas
                r = ref.de(s.base, n)
                vitesses[s.instrument.id][e] = {
                    "a_la_coupure": dyn.mesurer(
                        s.base,
                        len(s.base) - 1,
                        n,
                        None if r["motif"] else r["mediane"],
                        p,
                    ),
                    **dyn.changements(s.base, n, f.debut, f.fin, ref, p),
                }
    panels: dict = {}
    for s in series:
        panels.setdefault(s.instrument.panel, []).append(s)
    ids_retenus = {s.instrument.id for s in retenues}
    sortie = {}
    for nom, membres in sorted(panels.items()):
        ids = {s.instrument.id for s in membres}
        ms = [m for m in tous if m["instrument"] in ids]
        classes = mvt.classer(ms, p)
        eps = mvt.episodes(ms, p)
        panel = Panel(membres, p)
        sortie[nom] = {
            "classes": sorted(ids & ids_retenus),
            "non_classes": sorted(ids - ids_retenus),
            "classements": classes,
            "comparaison_scores": mvt.comparer_scores(ms, p),
            "episodes": eps,
            "frequences_notables": mvt.frequences(
                [s for s in retenues if s.instrument.id in ids],
                [m for m in ms if m["methode"] == mvt.SUITE],
                f,
                refs,
                p,
            ),
            "collectif": {
                "impulsions": panel.impulsions(f),
                "trajectoire": panel.trajectoire(f),
            },
        }
        cites = {
            i
            for x in classes.values()
            for y in x.values()
            for z in TRIS_NOMS
            for i in y[z]
        } | {e["ancre"] for z in TRIS_NOMS for e in eps[z]}
        sortie[nom]["mouvements"] = {m["id"]: m for m in ms if m["id"] in cites}
    return {**asdict(f), "qualite": qualite, "panels": sortie, "dynamique": vitesses}


def comparer_places(series: list, f: mvt.Fenetre) -> list:
    """Variations 1 h du même actif sur deux panels, aux heures observées des deux côtés ; jamais mélangées."""
    out = []
    for i, a in enumerate(series):
        for b in series[i + 1 :]:
            ia, ib = a.instrument, b.instrument
            if ia.base != ib.base or ia.panel == ib.panel:
                continue
            ga, gb = a.grille("1h"), b.grille("1h")
            paires, attendu = [], 0
            for t in range(-(-f.debut // HEURE) * HEURE + 2 * HEURE, f.fin + 1, HEURE):
                attendu += 1
                va = ga.variation((t - ga.t0) // HEURE - 1, 1)
                vb = gb.variation((t - gb.t0) // HEURE - 1, 1)
                if va is not None and vb is not None:
                    paires.append((va, vb))
            out.append(
                {
                    "instruments": [ia.id, ib.id],
                    "heures_communes": len(paires),
                    "heures_attendues": attendu,
                    "ecart_absolu_median": (
                        median(abs(x - y) for x, y in paires) if paires else None
                    ),
                    "part_meme_sens": (
                        sum(x * y > 0 for x, y in paires) / len(paires)
                        if paires
                        else None
                    ),
                }
            )
    return out


def arrondir(x):
    """Dix chiffres après la virgule : au-delà, le bruit binaire ferait varier l'empreinte sans rien dire du marché."""
    if isinstance(x, float):
        return round(x, 10)
    if isinstance(x, dict):
        return {k: arrondir(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [arrondir(v) for v in x]
    return x


def disponibilite(s: Serie, coupure_ms: int) -> str:
    """PROSPECTIVE seulement si chaque lot était déjà lu à la coupure ; sinon la reconstruction est rétrospective."""
    return (
        "PROSPECTIVE"
        if all(x["lu_ms"] <= coupure_ms for x in s.lots)
        else "RETROSPECTIVE"
    )


def calculer(
    lots: list[Lot], coupure_ms: int, fenetres=FENETRES_H, p=mvt.Parametres()
) -> dict:
    if coupure_ms % 60_000 or any(not 24 <= h <= 168 for h in fenetres):
        raise ValueError("coupure à la minute UTC et fenêtres de 24 à 168 h exigées")
    series = series_a(lots, coupure_ms, p, fenetres)
    corps = arrondir(
        {
            "schema": SCHEMA,
            "nature": "DESCRIPTIF_NON_PREDICTIF",
            "coupure_ms": coupure_ms,
            "parametres": asdict(p),
            "instruments": {
                s.instrument.id: {
                    **asdict(s.instrument),
                    "panel": s.instrument.panel,
                    "pas_ms": s.base.pas,
                    "premier_ms": s.base.t0,
                    "dernier_prix": next(
                        (c for c in reversed(s.base.clot) if c is not None), None
                    ),
                    "compteurs": s.compteurs,
                    "disponibilite": disponibilite(s, coupure_ms),
                    "lots": s.lots,
                }
                for s in series
            },
            "fenetres": {
                str(h): {
                    **_fenetre(series, coupure_ms, h, p),
                    "comparaison_places": comparer_places(
                        series, mvt.fenetre(coupure_ms, h, p)
                    ),
                }
                for h in fenetres
            },
        }
    )
    return {**corps, "empreinte": sha256(encode(corps))}
