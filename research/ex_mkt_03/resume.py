"""Résumé français d'un document marche-historique/2. Il met en forme ; il ne recalcule rien."""

from __future__ import annotations

from datetime import datetime, timezone

NOMS_TRIS = {
    "recents": "Mouvements notables les plus récents",
    "amples": "Mouvements notables les plus amples",
    "inhabituels": "Mouvements les plus inhabituels",
}


def heure(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%d/%m %H:%M")


def pourcent(x, decimales=2, signe=True) -> str:
    if x is None:
        return "inconnu"
    texte = f"{x * 100:{'+' if signe else ''}.{decimales}f} %"
    return texte.replace(".", ",").replace("-", "−")


def nombre(x, decimales=1) -> str:
    return "inconnu" if x is None else f"{x:.{decimales}f}".replace(".", ",")


def _tableau(entetes, lignes) -> list:
    return [
        "| " + " | ".join(entetes) + " |",
        "|" + " --- |" * len(entetes),
        *("| " + " | ".join(x) + " |" for x in lignes),
        "",
    ]


def resumer(doc: dict) -> str:
    out = [
        "# Lecture historique du marché",
        "",
        f"Coupure : {heure(doc['coupure_ms'])} UTC. Mesures descriptives, sans valeur prédictive.",
        "",
    ]
    noms = {k: v["base"] for k, v in doc["instruments"].items()}
    for h, w in doc["fenetres"].items():
        out += [f"## Fenêtre de {h} h", ""]
        out += _tableau(
            ("Instrument", "Analyse", "Référence 7 j"),
            [
                (
                    i,
                    f"{q['analyse']['observe']}/{q['analyse']['attendu']} {q['analyse']['statut']}",
                    f"{q['reference']['observe']}/{q['reference']['attendu']} {q['reference']['statut']}",
                )
                for i, q in w["qualite"].items()
            ],
        )
        for nom, panel in w["panels"].items():
            out += [f"### {nom}", ""]
            for tri, titre in NOMS_TRIS.items():
                lignes = [
                    (
                        noms[e["instrument"]],
                        pourcent(e["variation"]),
                        f"{heure(e['debut_ms'])} → {heure(e['fin_ms'])}",
                        "× " + nombre(e["empirique"]),
                    )
                    for e in panel["episodes"][tri][:5]
                ]
                out += [f"**{titre}**", ""]
                out += (
                    _tableau(
                        (
                            "Actif",
                            "Variation",
                            "Début → fin (UTC)",
                            "Médiane habituelle",
                        ),
                        lignes,
                    )
                    if lignes
                    else [
                        "Aucun : référence insuffisante ou aucune mesure notable.",
                        "",
                    ]
                )
            fin = min(panel["collectif"]["impulsions"].values(), key=_duree)
            out += ["**Impulsions collectives à l'échelle la plus fine**", ""]
            out += _tableau(
                ("Début (UTC)", "Médiane", "En hausse", "Observés"),
                [
                    (
                        heure(x["debut_ms"]),
                        pourcent(x["mediane"], 4),
                        pourcent(x["part_hausse"], 0, False),
                        f"{x['observes']}/{x['attendus']}",
                    )
                    for x in fin["hausses"][:3] + fin["baisses"][:3]
                ],
            )
    out += [f"Empreinte : `{doc['empreinte']}`", ""]
    return "\n".join(out)


def _duree(bloc: dict) -> int:
    x = (bloc["hausses"] or bloc["baisses"] or [None])[0]
    return x["fin_ms"] - x["debut_ms"] if x else 1 << 62
