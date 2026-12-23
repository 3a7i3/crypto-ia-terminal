"""Marché synthétique déterministe : aucune donnée réelle dans le dépôt."""

import json
import math
import random

from research.ex_mkt_03.series import HEURE, MINUTE, Instrument, Lot

T0 = 1_797_897_600_000  # 2026-12-22 00:00 UTC
ACTIFS = ("BTC", "ETH", "SOL", "DOGE", "SUI", "ATOM")


def perp(base="BTC"):
    return Instrument("MEXC", "PERP", base, "USDT", 1.0)


def lignes(clotures, debut, pas=MINUTE, volume=10.0):
    out, avant = [], clotures[0]
    for i, c in enumerate(clotures):
        o = avant
        out.append((debut + i * pas, o, max(o, c), min(o, c), c, volume, volume * c))
        avant = c
    return out


def lot(rows, inst=None, pas=MINUTE, lu=None, nom="x"):
    lu = rows[-1][0] + pas if lu is None else lu
    return Lot(inst or perp(), pas, lu, nom, "TEST", tuple(rows))


def marche(n, graine=1, prix=100.0, sigma=0.0005):
    r, out = random.Random(graine), []
    for _ in range(n):
        prix *= math.exp(r.gauss(0, sigma))
        out.append(prix)
    return out


def panel(heures, fin=T0, pas=5 * MINUTE, chocs=()):
    """Six actifs au pas donné ; chocs = [(numéro de case avant la fin, facteur)] appliqués à tous."""
    n = heures * HEURE // pas
    lots = []
    for k, a in enumerate(ACTIFS):
        c = marche(n, graine=k + 1, prix=10.0 * (k + 1))
        for avant_fin, facteur in chocs:
            c = [x * (facteur if i >= n - avant_fin else 1) for i, x in enumerate(c)]
        lots.append(lot(lignes(c, fin - n * pas, pas), perp(a), pas, nom=a))
    return lots


def fichier_mexc(chemin, base, clotures, debut_ms, lu_s=None, taille=0.1):
    rows = [
        [r[0] // 1000, r[1], r[2], r[3], r[4], r[5], r[6]]
        for r in lignes(clotures, debut_ms)
    ]
    fin = rows[-1][0] + 60
    doc = {
        "symbol": f"{base}_USDT",
        "contractSize": taille,
        "quote": "USDT",
        "settle": "USDT",
        "D": fin,
        "fetched_at": fin if lu_s is None else lu_s,
        "rows": rows,
    }
    chemin.write_text(json.dumps(doc))
    return chemin
