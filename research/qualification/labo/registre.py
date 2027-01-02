"""Registre des expériences : une fiche JSON par expérience, écrite avant le résultat. Les échecs restent, comme les réussites."""

from __future__ import annotations

import json
from pathlib import Path

DOSSIER = Path(__file__).with_name("experiences")
AVANT = ("id", "famille", "mesures", "hypothese", "protocole", "parametres", "marche", "commande", "enregistree_le", "avant_lecture")
APRES = ("version", "entrees", "periode", "resultats", "limites", "verdict")
VERDICTS = ("NON RÉFUTÉE SUR CET ÉCHANTILLON", "RÉFUTÉE", "NON CONCLUANTE", "EN ATTENTE")
USAGES = ("calibration", "validation", "jamais consultée")


def charge(folder: Path = DOSSIER) -> list[dict]:
    """Toutes les fiches, contrôlées. Une fiche incomplète est une erreur, pas une ligne en moins."""
    out = [json.loads(path.read_text(encoding="utf-8")) | {"_nom": path.stem} for path in sorted(folder.glob("*.json"))]
    for doc in out:
        name = doc.pop("_nom")
        if doc.get("id") != name:
            raise ValueError(f"identifiant et nom de fichier différents : {name}")
        missing = [field for field in AVANT + APRES if field not in doc]
        if missing or doc["verdict"] not in VERDICTS or not isinstance(doc["avant_lecture"], bool):
            raise ValueError(f"fiche incomplète : {name} {missing}")
        done = doc["verdict"] != "EN ATTENTE"
        if done and not (doc["version"] and doc["entrees"] and doc["resultats"] and doc["limites"]):
            raise ValueError(f"verdict sans preuve : {name}")
        if any(entry.get("usage") not in USAGES for entry in doc["entrees"]):
            raise ValueError(f"usage des données non dit : {name}")
        if done and not doc["avant_lecture"] and doc["verdict"] == VERDICTS[0] and "exploratoire" not in doc["limites"]:
            raise ValueError(f"une hypothèse écrite après lecture est exploratoire : {name}")
    return out


def reserve(docs: list[dict]) -> set[str]:
    """Empreintes déjà lues : aucune ne peut redevenir une réserve « jamais consultée »."""
    read = {entry["sha256"] for doc in docs if doc["verdict"] != "EN ATTENTE" for entry in doc["entrees"] if entry.get("sha256")}
    again = [entry["sha256"] for doc in docs for entry in doc["entrees"] if entry["usage"] == USAGES[2] and entry.get("sha256") in read]
    if again:
        raise ValueError(f"données déjà lues présentées comme neuves : {again}")
    return read


def tableau(docs: list[dict]) -> str:
    """Une ligne par expérience, séparée par des tabulations."""
    fields = ("id", "famille", "mesures", "hypothese", "avant_lecture", "marche", "periode", "version", "resultats", "limites", "verdict", "commande")
    cell = lambda v: " ".join(str(", ".join(v) if isinstance(v, list) else json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v).split())  # noqa: E731
    return "\n".join(["\t".join(fields), *("\t".join(cell(doc[field]) for field in fields) for doc in docs)]) + "\n"
