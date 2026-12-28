"""Commande unique du laboratoire. Tout est lu, rien n'est envoyé ni installé ; le résultat sort en JSON.

    python -m research.qualification.labo mesure F05-M03                 ce dont elle dépend, ce qu'elle entraîne, ses expériences
    python -m research.qualification.labo famille F03 [CARNETS SYMBOLE DÉBUT FIN]
    python -m research.qualification.labo tout CARNETS SYMBOLE DÉBUT FIN
    python -m research.qualification.labo diagnostic CARNETS SYMBOLE MINUTE
    python -m research.qualification.labo panne A08-30
    python -m research.qualification.labo pannes [GROUPE]
    python -m research.qualification.labo versions CARNETS SYMBOLE DÉBUT FIN ANCIENNE NOUVELLE
    python -m research.qualification.labo rejeu CARNETS SYMBOLE DÉBUT FIN
    python -m research.qualification.labo experiences [tsv]
    python -m research.qualification.labo rapport [CARNETS SYMBOLE DÉBUT FIN]

Code de sortie 1 si une panne n'est pas conforme ou si une valeur déjà donnée a changé.
"""

from __future__ import annotations

import json
import sys
import tempfile
from collections import Counter
from importlib import import_module
from pathlib import Path

from . import comparer, diagnostic, mesures, pannes, registre, rejeu
from .graphe import GRAPHE, PARTIELS, critiques, suites

DEPOT = Path(__file__).parents[3]
RAPPORTS = {"F03": "f03_microstructure", "F04": "f04_desequilibres", "F05": "f05_liquidite", "F07": "f07_relations"}


def mesure(name: str) -> dict:
    if name not in GRAPHE:
        raise SystemExit(f"mesure inconnue : {name}")
    cases = [cas.id for cas in pannes.CAS if cas.racine and (name == cas.racine or name in suites(cas.racine))]
    return {
        "mesure": name, "depend_de": GRAPHE[name], "depend_en_partie_de": PARTIELS.get(name, ()), "entraine": suites(name), "pannes": cases,
        "experiences": {doc["id"]: doc["verdict"] for doc in registre.charge() if name in doc["mesures"]}, "qualification": "NON ACQUISE",
    }  # fmt: skip


def famille(name: str, period: list[str]) -> dict:
    out: dict = {"famille": name, "mesures": [mesure(one) for one in GRAPHE if one.startswith(name)]}
    if not out["mesures"]:
        raise SystemExit(f"famille inconnue : {name}")
    if period:
        root, symbol, start, end = Path(period[0]), period[1], int(period[2]), int(period[3])
        if name in RAPPORTS:
            out["rapport"] = import_module(f"..{RAPPORTS[name]}", __package__).report(root, symbol, start, end)
        elif name in mesures.FAMILLES:
            values = mesures.FAMILLES[name](root, symbol, start, end)
            out["rapport"] = {"valeurs": len(values), "inconnues": sum(v is None for v in values.values()), "empreinte": rejeu.canonique([[str(k), v] for k, v in values.items()])}
        else:
            out["rapport"] = "relevés des dérivés demandés : voir research.qualification.f06_derives"
    return out


def toutes(group: str = "") -> dict:
    found = [pannes.lance(cas, DEPOT) for cas in pannes.CAS if cas.id.startswith(group)]
    return {"bilan": dict(Counter(one["statut"] for one in found)), "limites_connues": [one["id"] for one in found if one["limite"]], "cas": found}


def rejoue(root: str, symbol: str, start: str, end: str) -> dict:
    out, cuts = {}, rejeu.pas(int(start), int(end), 6)
    for name in mesures.FAMILLES:
        with tempfile.TemporaryDirectory() as folder:
            found = rejeu.fuites(mesures.finies(name, symbol, int(start), int(end), 60_000), Path(root), Path(folder), symbol, cuts)
        # « incomplète » qui devient « complète » : un doute levé, pas une valeur qui change.
        lifted = [one for one in found if one["cle"][-1] == "trades_known" and one["alors"] is False]
        out[name] = {"doutes_leves": len(lifted), "changees": [one for one in found if one not in lifted]}
    return {"instants": cuts, "familles": out, "changees": sum(len(one["changees"]) for one in out.values())}


def rapport(period: list[str]) -> dict:
    docs = registre.charge()
    registre.reserve(docs)
    out = {
        "mesures": len(GRAPHE), "qualifiees": 0, "critiques": critiques()[:8], "experiences": dict(Counter(doc["verdict"] for doc in docs)),
        "pannes": {k: v for k, v in toutes().items() if k != "cas"},
    }  # fmt: skip
    if period:
        out |= {"historique": rejeu.controle(Path(period[0]), period[1]), "rejeu": rejoue(*period)}
    return out


def run(args: list[str]) -> tuple[object, int]:
    match args:
        case ["mesure", name]:
            return mesure(name), 0
        case ["famille", name, *period] if len(period) in (0, 4):
            return famille(name, period), 0
        case ["tout", *period] if len(period) == 4:
            return [famille(f"F0{n}", period) for n in range(1, 9)], 0
        case ["diagnostic", root, symbol, start]:
            found = diagnostic.minute(Path(root), symbol, int(start))
            return {venue: diagnostic.explique(one) for venue, one in found.items()}, 0
        case ["panne", name] if name in {cas.id for cas in pannes.CAS}:
            one = next(pannes.lance(cas, DEPOT) for cas in pannes.CAS if cas.id == name)
            return one, int(one["statut"] == "NON CONFORME")
        case ["pannes", *group] if len(group) <= 1:
            found = toutes(*group)
            return found, int("NON CONFORME" in found["bilan"])
        case ["versions", root, symbol, start, end, old, new]:
            return comparer.versions(DEPOT, old, new, "observability.market_books.minutes", [str(Path(root).resolve()), symbol, start, end], ("minute", "venue")), 0
        case ["rejeu", root, symbol, start, end]:
            found = rejoue(root, symbol, start, end)
            return found, int(found["changees"] > 0)
        case ["experiences"]:
            return registre.charge(), 0
        case ["experiences", "tsv"]:
            return registre.tableau(registre.charge()), 0
        case ["rapport", *period] if len(period) in (0, 4):
            found = rapport(period)
            return found, int("NON CONFORME" in found["pannes"]["bilan"] or found.get("rejeu", {}).get("changees", 0) > 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    result, code = run(sys.argv[1:])
    print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=1, default=str))
    sys.exit(code)
