"""RADAR-DATA-01 : minute par minute, bougie native KuCoin et transactions vues par le collecteur indépendant. Calcul seul.

    python tools/radar_data01_independent.py DOSSIER

Une minute compte seulement si le collecteur l'a lue en entier, sans trou."""

import json
import sys
from collections import Counter
from pathlib import Path

from radar_data01_episodes import MIN, clock, load

passes, quarters, native, hours = load(Path(sys.argv[1]))
contract = {s: c for q in quarters.values() for s, (v, c) in q.items() if v == "KUCOIN"}
total, per, odd = Counter(), {}, []
for symbol, found in hours.items():
    bars = native.get(contract.get(symbol), {})
    if not bars:
        continue
    lo, hi = min(bars), max(bars)
    for hour, venues in found.items():
        row = venues.get("KUCOIN")
        if not row:
            continue
        for k in range(60):
            at = int(hour) + k * MIN
            if not lo <= at <= hi or not any(a <= at and at + MIN <= b for a, b in row["cover"]):
                continue
            seen = row["min"].get(str(k))
            key = ("bougie" if at in bars else "pas de bougie", "transactions" if seen and seen[0] else "aucune transaction")
            total[key] += 1
            per.setdefault(symbol, Counter())[key] += 1
            if key in (("bougie", "aucune transaction"), ("pas de bougie", "transactions")):
                odd.append((symbol, clock(at), key, bars.get(at), seen))
print("minutes lues en entier :", sum(total.values()))
for key, n in total.items():
    print(" ", " + ".join(key), n)
print("par actif :", {s: sum(c.values()) for s, c in per.items()})
print("minutes contraires :", len(odd))
for row in odd[:40]:
    print(" ", json.dumps(row, ensure_ascii=False)[:300])
