"""python -m research.execution_receipts replay --capture DIR [--orders FICHIER | --grid-every-s N ...]

Hors ligne, lecture seule sur DIR. Écrit seulement --out (s'il est donné) et le résumé sur la sortie."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import replay as rp


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="research.execution_receipts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay", help="rejouer une capture scellée du carnet Kraken BTC/USDT")
    r.add_argument("--capture", required=True, help="dossier contenant manifest.json, events.jsonl, frames.bin")
    r.add_argument("--orders", help="JSON : liste d'ordres {id, t_ns, side BUY|SELL, qty|quote}")
    r.add_argument("--grid-every-s", type=int, help="ordres de test réguliers toutes les N secondes")
    size = r.add_mutually_exclusive_group()
    size.add_argument("--qty", help="taille en base (ex. 0.05 BTC) pour la grille")
    size.add_argument("--quote", help="taille en quote (ex. 1000 USDT) pour la grille")
    r.add_argument("--twins", action="store_true", help="doubler chaque ordre de la grille (enveloppe partagée)")
    r.add_argument("--latency-ms", type=int, default=250)
    r.add_argument("--fee-rate", required=True, help="taux de frais taker, ex. 0.004 (à vérifier sur le barème)")
    r.add_argument("--out", help="fichier JSON des reçus (créé, jamais écrasé)")
    a = ap.parse_args(argv)

    members = rp.read_members(a.capture)
    if a.orders:
        with open(a.orders, "rb") as fh:
            orders = json.load(fh)
    elif a.grid_every_s:
        if not (a.qty or a.quote):
            ap.error("--qty ou --quote requis avec --grid-every-s")
        from observability.radar_composite import kraken_book_replay as kbr
        try:
            _m, events = kbr.read_capture(members)
        except kbr.JournalRefusal:
            events = []
        orders = rp.grid(events, every_s=a.grid_every_s, size={"qty": a.qty} if a.qty else {"quote": a.quote},
                         twins=a.twins, latency_ns=a.latency_ms * 1_000_000)
    else:
        ap.error("--orders ou --grid-every-s requis")
    report = rp.replay(members, orders, latency_ms=a.latency_ms, fee_rate=a.fee_rate)
    if a.out:
        fd = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "wb") as fh:
            fh.write(rp.dumps(report))
    print(rp.text(report))
    return 0 if report["verdict"] == rp.VERDICT_REPLAYED else 2


if __name__ == "__main__":
    sys.exit(main())
