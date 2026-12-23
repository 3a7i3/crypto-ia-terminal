"""Lecture ponctuelle et bornée des bougies 1 min MEXC (contrats perpétuels) ; aucune clé, aucune boucle permanente.

Écrit un fichier par instrument, jamais réécrit, hors du dépôt. Une bougie encore ouverte à la lecture reste dans le
fichier brut ; series.assembler l'écarte grâce à fetched_at.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

BASE = "https://contract.mexc.com/api/v1/contract/"
ACTIFS = ("BTC", "ETH", "SOL", "DOGE", "SUI", "ATOM")
POINTS_PAR_APPEL = 2000  # limite documentée
JOURS_MAX = 31
CHAMPS = ("time", "open", "high", "low", "close", "vol", "amount")


class LectureInvalide(RuntimeError):
    pass


def _get(chemin: str) -> dict:
    req = urllib.request.Request(BASE + chemin, headers={"User-Agent": "research"})
    with urllib.request.urlopen(req, timeout=20) as r:  # nosec B310 (URL https fixe)
        return json.load(r)


def _donnees(get, chemin: str):
    rep = get(chemin)
    if rep.get("success") is not True or not rep.get("data"):
        raise LectureInvalide(f"{chemin} : réponse refusée ou vide")
    return rep["data"]


def lire(actif: str, debut_s: int, fin_s: int, get=_get, pause_s=0.25, heure=time.time):
    if debut_s % 60 or fin_s % 60 or not 0 < fin_s - debut_s <= JOURS_MAX * 86400:
        raise LectureInvalide("fenêtre non alignée ou hors bornes")
    symbole = f"{actif}_USDT"
    fiche = _donnees(get, f"detail?symbol={symbole}")
    lignes, t = [], debut_s
    while t < fin_s:
        dernier = min(t + (POINTS_PAR_APPEL - 1) * 60, fin_s - 60)
        time.sleep(pause_s)
        k = _donnees(get, f"kline/{symbole}?interval=Min1&start={t}&end={dernier}")
        if len({len(k[c]) for c in CHAMPS}) != 1:
            raise LectureInvalide(f"{symbole} : colonnes de longueurs différentes")
        lignes += [list(x) for x in zip(*(k[c] for c in CHAMPS))]
        t = dernier + 60
    return {
        "symbol": symbole,
        "contractSize": fiche["contractSize"],
        "quote": fiche["quoteCoin"],
        "settle": fiche["settleCoin"],
        "D": fin_s,
        "fetched_at": heure(),
        "rows": lignes,
    }


def ecrire(actifs, debut_s: int, fin_s: int, sortie, **kw) -> list:
    sortie = Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    out = []
    for a in actifs:
        cible = sortie / f"{a}_USDT-{debut_s}-{fin_s}.json"
        if cible.exists():
            raise LectureInvalide(f"{cible.name} existe déjà : jamais réécrit")
        octets = json.dumps(lire(a, debut_s, fin_s, **kw)).encode()
        tmp = cible.with_suffix(".tmp")
        tmp.write_bytes(octets)
        os.replace(tmp, cible)
        out.append(cible)
    return out
