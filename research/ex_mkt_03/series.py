"""Bougies qualifiées d'un instrument, vues à une coupure D, et leur consolidation sans franchir de trou.

Règles : une bougie appartient à [ts, ts + pas) ; elle est utilisable si elle était close à la coupure ET au moment
de sa lecture, si ses prix sont cohérents et si son volume est strictement positif. Une bougie à volume nul porte un
prix reporté : elle est comptée, jamais mesurée. Une bougie consolidée exige toutes ses bougies élémentaires.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from research.decision_lab.canonical import sha256
from research.decision_lab.inputs import load_candles

MINUTE = 60_000
HEURE = 60 * MINUTE
ECHELLES = {
    "1m": MINUTE,
    "5m": 5 * MINUTE,
    "10m": 10 * MINUTE,
    "15m": 15 * MINUTE,
    "1h": HEURE,
    "4h": 4 * HEURE,
    "1d": 24 * HEURE,
}


class LotInvalide(ValueError):
    pass


@dataclass(frozen=True)
class Instrument:
    """Identité complète : deux instruments ne partagent jamais une série, une référence ni un classement."""

    place: str
    nature: str  # PERP | SPOT
    base: str
    cotation: str
    taille_contrat: float | None = None  # quantité de base par contrat ; None en spot

    @property
    def panel(self) -> str:
        return f"{self.place}:{self.nature}:{self.cotation}"

    @property
    def id(self) -> str:
        return f"{self.place}:{self.nature}:{self.base}/{self.cotation}"


@dataclass(frozen=True)
class Lot:
    """Un fichier lu une fois. lignes = (ts_ms, open, high, low, close, volume de base, montant coté ou None)."""

    instrument: Instrument
    pas_ms: int
    lu_ms: int
    sha256: str
    source: str
    lignes: tuple


@dataclass
class Grille:
    """Série régulière : la case i couvre [t0 + i·pas, t0 + (i+1)·pas) ; None = non utilisable."""

    pas: int
    t0: int
    ouv: list
    haut: list
    bas: list
    clot: list
    montant: list
    prefixe: list = field(default_factory=list)  # nombre de cases utilisables avant i

    def __post_init__(self):
        total, self.prefixe = 0, [0]
        for c in self.clot:
            total += c is not None
            self.prefixe.append(total)

    def __len__(self):
        return len(self.clot)

    def fin(self, i: int) -> int:
        return self.t0 + (i + 1) * self.pas

    def continu(self, i: int, j: int) -> bool:
        """Toutes les cases i..j incluses existent et sont utilisables."""
        return (
            0 <= i <= j < len(self.clot)
            and self.prefixe[j + 1] - self.prefixe[i] == j - i + 1
        )

    def variation(self, i: int, n: int) -> float | None:
        """Clôture de i rapportée à celle de i - n ; None dès qu'une case manque entre les deux."""
        return self.clot[i] / self.clot[i - n] - 1 if self.continu(i - n, i) else None

    def bornes(self, debut: int, fin: int) -> tuple[int, int]:
        """Indices [a, b) des cases entièrement contenues dans [debut, fin) ; a peut être négatif."""
        return -((self.t0 - debut) // self.pas), (fin - self.t0) // self.pas

    def couverture(self, debut: int, fin: int) -> dict:
        a, b = self.bornes(debut, fin)
        attendu = max(0, b - a)
        ia, ib = max(0, min(a, len(self))), max(0, min(b, len(self)))
        observe = self.prefixe[ib] - self.prefixe[ia] if ib > ia else 0
        return {
            "attendu": attendu,
            "observe": observe,
            "part": observe / attendu if attendu else None,
        }


@dataclass
class Serie:
    instrument: Instrument
    base: Grille
    compteurs: dict
    lots: list
    grilles: dict = field(default_factory=dict)

    def grille(self, echelle: str) -> Grille | None:
        """Consolidation UTC ; None si l'échelle est plus fine que la source ou n'en est pas un multiple."""
        pas = ECHELLES[echelle]
        if pas < self.base.pas or pas % self.base.pas:
            return None
        if echelle not in self.grilles:
            self.grilles[echelle] = consolider(self.base, pas)
        return self.grilles[echelle]


def consolider(g: Grille, pas: int) -> Grille:
    if pas == g.pas:
        return g
    k = pas // g.pas
    t0 = -(-g.t0 // pas) * pas
    i0 = (t0 - g.t0) // g.pas
    cols: tuple = ([], [], [], [], [])
    for i in range(i0, len(g) - k + 1, k):
        if g.continu(i, i + k - 1):
            s = slice(i, i + k)
            m = g.montant[s]
            ligne = (
                g.ouv[i],
                max(g.haut[s]),
                min(g.bas[s]),
                g.clot[i + k - 1],
                None if None in m else math.fsum(m),
            )
        else:
            ligne = (None,) * 5
        for col, v in zip(cols, ligne):
            col.append(v)
    return Grille(pas, t0, *cols)


def _motif_rejet(ligne, pas: int) -> str | None:
    ts, o, h, b, c, v, _ = ligne
    if type(ts) is not int or ts % pas:
        return "HORS_FRONTIERE_UTC"
    if any(
        type(x) not in (int, float) or not math.isfinite(x) for x in (o, h, b, c, v)
    ):
        return "VALEUR_ABSENTE"
    if min(o, h, b, c) <= 0 or v < 0 or b > min(o, c) or h < max(o, c):
        return "INCOHERENTE"
    return None


def assembler(lots: list, coupure_ms: int, depuis_ms: int | None = None) -> Serie:
    """Réunit les lots d'UN instrument tels que visibles à la coupure ; ne garde aucune bougie future."""
    if not lots:
        raise LotInvalide("aucun lot")
    if len({(x.instrument, x.pas_ms) for x in lots}) != 1:
        raise LotInvalide("lots d'instruments, de contrats ou de pas différents")
    inst, pas = lots[0].instrument, lots[0].pas_ms
    n: Counter = Counter()
    vues: dict = {}
    conflits = set()
    for lot in sorted(lots, key=lambda x: (x.lu_ms, x.sha256)):
        for ligne in lot.lignes:
            motif = _motif_rejet(ligne, pas)
            if motif:
                n[motif] += 1
                continue
            ts = ligne[0]
            if ts + pas > lot.lu_ms:
                n["OUVERTE_A_LA_LECTURE"] += 1
            elif ts + pas > coupure_ms:
                n["APRES_COUPURE"] += 1
            elif depuis_ms is not None and ts < depuis_ms:
                n["AVANT_HISTORIQUE_UTILE"] += 1
            elif ts in vues:
                n["DOUBLON_IDENTIQUE" if vues[ts] == ligne else "CONFLIT"] += 1
                if vues[ts] != ligne:
                    conflits.add(ts)
            else:
                vues[ts] = ligne
    for ts in conflits:  # deux valeurs closes différentes : la vraie est inconnue
        del vues[ts]
    if not vues:
        raise LotInvalide(f"{inst.id} : aucune bougie close avant la coupure")
    t0 = min(vues)
    taille = (coupure_ms - t0) // pas
    cols: tuple = ([], [], [], [], [])
    for i in range(taille):
        x = vues.get(t0 + i * pas)
        if x is None:
            n["ABSENTE"] += 1
        elif x[5] == 0:
            n["VOLUME_NUL"] += 1
            x = None
        for col, v in zip(cols, (None,) * 5 if x is None else (*x[1:5], x[6])):
            col.append(v)
    g = Grille(pas, t0, *cols)
    n["UTILISABLE"] = g.prefixe[-1]
    empreintes = [
        {"sha256": x.sha256, "source": x.source, "lu_ms": x.lu_ms}
        for x in sorted(lots, key=lambda x: (x.lu_ms, x.sha256))
    ]
    return Serie(inst, g, dict(sorted(n.items())), empreintes)


def lire_lot_mexc(chemin) -> Lot:
    """Lot 1 min produit par lecture_mexc.py : lignes [ts_s, open, high, low, close, contrats, montant USDT]."""
    octets = Path(chemin).read_bytes()
    d = json.loads(octets)
    base, _, cotation = d["symbol"].partition("_")
    if cotation != d["quote"] or d["settle"] != d["quote"]:
        raise LotInvalide(f"{d['symbol']} : seuls les contrats linéaires sont traités")
    taille = float(d["contractSize"])
    if not taille > 0:
        raise LotInvalide(f"{d['symbol']} : taille de contrat invalide")
    lignes = tuple(
        (
            r[0] * 1000,
            r[1],
            r[2],
            r[3],
            r[4],
            None if r[5] is None else r[5] * taille,
            r[6],
        )
        for r in d["rows"]
    )
    return Lot(
        Instrument("MEXC", "PERP", base, cotation, taille),
        MINUTE,
        int(d["fetched_at"] * 1000),
        sha256(octets),
        "MEXC_PUBLIC_KLINE_MIN1",
        lignes,
    )


def lire_lot_kraken(chemin) -> Lot:
    """Série 1 h d'un fichier decision-lab-candles/1, par le lecteur strict existant (Kraken spot)."""
    f = load_candles(chemin)
    if f.source != "KRAKEN_PUBLIC_OHLC":
        raise LotInvalide(f"source inattendue : {f.source}")
    base, _, cotation = f.symbol.partition("/")
    lu = json.loads(Path(chemin).read_bytes())["fetched_at_s"]
    lignes = tuple(
        (
            r["ts_ms"],
            r["open"],
            r["high"],
            r["low"],
            r["close"],
            r["volume"],
            r["volume"] * r["vwap"] if r.get("vwap") else None,
        )
        for r in f.timeframes["1h"]
    )
    return Lot(
        Instrument("KRAKEN", "SPOT", base, cotation),
        HEURE,
        int(lu * 1000),
        f.sha256,
        f.source,
        lignes,
    )
