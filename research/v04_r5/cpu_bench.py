"""Banc CPU hors ligne du traitement d'une mise à jour de carnet par `observability/perp_depth.py`.

DESCRIPTIF UNIQUEMENT (révision A-R1) : ce banc ne mesure pas la chaîne réelle (transport, décodage, TLS,
ordonnancement) et n'exclut aucune cause historique. Une moyenne CPU ne borne ni les pointes ni les attentes
d'E/S. R5.1C a mesuré sur le VPS un temps mural de measure() p95 1 578 µs / p99 3 071 µs, 50 à 100 fois
au-dessus de ce banc synthétique : utiliser ces mesures réelles, pas ce banc, pour tout budget.

Deux mesures, sur carnets synthétiques (aucun réseau) :
  1. `measure()` du collecteur de main (importé tel quel) : il parcourt TOUS les niveaux des deux côtés à
     chaque mise à jour, alors que la bande ±5 pb n'en concerne que quelques-uns.
  2. si ccxt est importable : application d'un delta par `OrderBook` de ccxt.pro (le coût réel dominant).
Puis un modèle de file d'attente (récurrence de Lindley, arrivées de Poisson) donne la part de messages
traités avec un retard > seuil pour un débit donné. Le modèle de file est une illustration, pas une
estimation de R5.
"""
from __future__ import annotations

import argparse
import json
import random
import time

from observability.perp_depth import measure


def synthetic_book(depth: int, mid: float = 100_000.0, tick: float = 5.0) -> dict:
    """tick 5 sur 100 000 : la bande ±5 pb (±50) couvre 10 niveaux par côté, donc dès 20 niveaux
    measure() calcule les sommes (sous la bande, il s'arrête au test de couverture)."""
    bids = [[mid - tick * (i + 1), 0.5 + (i % 7) * 0.1] for i in range(depth)]
    asks = [[mid + tick * (i + 1), 0.5 + (i % 5) * 0.1] for i in range(depth)]
    return {"bids": bids, "asks": asks, "timestamp": None}


def time_per_call(fn, repeat: int) -> float:
    start = time.perf_counter()
    for _ in range(repeat):
        fn()
    return (time.perf_counter() - start) / repeat


def bench_measure(depths=(20, 100, 400, 1000), repeat=2000) -> dict:
    """Inclut un carnet de 5 niveaux (bande non couverte : retour rapide, None) comme témoin."""
    out = {}
    for depth in (5, *depths):
        book = synthetic_book(depth)
        out[depth] = time_per_call(lambda book=book: measure(book, 0.001), repeat)
    return out


def bench_ccxt_delta(depths=(100, 400, 1000), deltas_per_message=10, repeat=2000, seed=7) -> dict | None:
    try:
        from ccxt.async_support.base.ws.order_book import OrderBook
    except ImportError:
        return None
    rng = random.Random(seed)
    out = {}
    for depth in depths:
        snap = synthetic_book(depth)
        book = OrderBook({"bids": snap["bids"], "asks": snap["asks"]})
        msgs = []
        for _ in range(repeat):
            msgs.append([(rng.random() < .5, 100_000.0 + (rng.randint(1, depth) * (1 if rng.random() < .5 else -1)) * 5.0,
                          rng.choice([0.0, 0.3, 1.2])) for _ in range(deltas_per_message)])
        it = iter(msgs)

        def apply(book=book, it=it):
            for _is_bid, price, size in next(it):
                side = book["bids"] if price < 100_000.0 else book["asks"]
                side.storeArray([price, size])
            book.limit()
        out[depth] = time_per_call(apply, repeat)
    return out


def lindley_late_fraction(service_s: float, rate_hz: float, late_s: float, n: int = 200_000, seed=11) -> dict:
    """File M/D/1 simulée : part des messages traités avec un retard d'attente > late_s."""
    rng = random.Random(seed)
    wait, late, worst = 0.0, 0, 0.0
    for _ in range(n):
        gap = rng.expovariate(rate_hz)
        wait = max(0.0, wait + service_s - gap)
        late += wait > late_s
        worst = max(worst, wait)
    return {"utilisation": round(service_s * rate_hz, 3), "late_fraction": late / n, "worst_wait_s": round(worst, 3)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=2000)
    args = parser.parse_args(argv)
    m = bench_measure(repeat=args.repeat)
    c = bench_ccxt_delta(repeat=args.repeat)
    per_update = {d: m.get(d, 0) + (c or {}).get(d, 0) for d in (100, 400, 1000)}
    curves = {}
    for depth, service in per_update.items():
        capacity = 1 / service
        curves[depth] = {"capacity_updates_per_s": round(capacity),
                         "model": [lindley_late_fraction(service, capacity * u, late_s=1.0)
                                   for u in (0.5, 0.8, 0.88, 0.95, 0.99)]}
    print(json.dumps({"measure_s_per_call": m, "ccxt_delta_s_per_message": c,
                      "per_update_s": per_update, "queue_model_late_gt_1s": curves}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
