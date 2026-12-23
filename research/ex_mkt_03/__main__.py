"""Commandes manuelles, hors service.

    python -m research.ex_mkt_03 lire-mexc --debut 2026-12-09T00:00 --fin 2026-12-23T00:00 --sortie /chemin/hors/depot
    python -m research.ex_mkt_03 calculer --coupure 2026-12-23T00:00 --mexc a.json b.json --kraken c.json --sortie /chemin
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from research.decision_lab.canonical import encode
from research.ex_mkt_03 import laboratoire, lecture_mexc, page, resume, structure
from research.ex_mkt_03.mouvements import Parametres
from research.ex_mkt_03.series import lire_lot_kraken, lire_lot_mexc

DEPOT = Path(__file__).resolve().parents[2]


def _utc(texte: str) -> int:
    return int(datetime.fromisoformat(texte).replace(tzinfo=timezone.utc).timestamp())


def _hors_depot(texte: str) -> Path:
    chemin = Path(texte).resolve()
    if chemin == DEPOT or DEPOT in chemin.parents:
        raise argparse.ArgumentTypeError("la sortie doit être hors du dépôt")
    return chemin


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="research.ex_mkt_03")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("lire-mexc")
    a.add_argument("--debut", type=_utc, required=True)
    a.add_argument("--fin", type=_utc, required=True)
    a.add_argument("--actifs", nargs="+", default=list(lecture_mexc.ACTIFS))
    a.add_argument("--sortie", type=_hors_depot, required=True)
    b = sub.add_parser("calculer")
    b.add_argument("--coupure", type=_utc, required=True)
    b.add_argument("--mexc", nargs="*", default=[])
    b.add_argument("--kraken", nargs="*", default=[])
    b.add_argument("--sortie", type=_hors_depot, required=True)
    x = ap.parse_args(argv)
    if x.cmd == "lire-mexc":
        for f in lecture_mexc.ecrire(x.actifs, x.debut, x.fin, x.sortie):
            print(f)
        return 0
    lots = [lire_lot_mexc(f) for f in x.mexc] + [lire_lot_kraken(f) for f in x.kraken]
    d = x.coupure * 1000
    doc = laboratoire.calculer(lots, d)
    niveaux = structure.calculer(lots, d)
    series = laboratoire.series_a(lots, d, Parametres(), laboratoire.FENETRES_H)
    x.sortie.mkdir(parents=True, exist_ok=True)
    (x.sortie / "historique.json").write_bytes(encode(doc))
    (x.sortie / "historique.md").write_text(resume.resumer(doc), encoding="utf-8")
    (x.sortie / "structure.json").write_bytes(encode(niveaux))
    (x.sortie / "page.html").write_text(
        page.rendre(doc, niveaux, series), encoding="utf-8"
    )
    print(doc["empreinte"], niveaux["empreinte"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
