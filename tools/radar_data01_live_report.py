"""RADAR-DATA-01 : ce que dit le relevé en direct. ``python tools/radar_data01_live_report.py RELEVÉ.jsonl [ÉPISODES.tsv]``

Une réponse de bougies est comparée aux transactions publiées par KuCoin pour le même contrat, demandées juste après."""

import json
import sys
from collections import Counter, defaultdict

rows = [json.loads(line) for line in open(sys.argv[1])]
total, empty, delays, skew, trades, appear, odd = Counter(), [], [], [], defaultdict(set), {}, []
since: dict = {}
for row in rows:
    bars, name = row["bars"], row["contract"]
    if row.get("trades"):
        trades[name].update(row["trades"]["times"])
        since.setdefault(name, min(row["trades"]["times"], default=None))
    if row.get("server"):
        skew.append(row["server"] - row["server_asked"])
    if "data" not in bars:
        total["erreur HTTP ou réseau"] += 1
        continue
    found = {bar[0] for bar in bars["data"].get("data") or []}
    total["réponses " + str(bars["status"]) + (" avec bougies" if found else " vides")] += 1
    for at in found:
        appear.setdefault((name, at), bars["got_ms"])
    if not found:
        times = (row.get("trades") or {}).get("times") or []
        within = [t for t in times if row["from"] * 1000 <= t <= bars["asked_ms"]]
        last = max((t for t in times if t <= bars["asked_ms"]), default=None)
        kind = "transactions non lues" if not times else "transaction présente" if within else "aucune transaction depuis le début de la demande"
        total["vide : " + kind] += 1
        ticker = ((row.get("ticker") or {}).get("data") or {}).get("data") or {}
        empty.append((name, bars["asked_ms"], bars["bytes"], kind, last and round((bars["asked_ms"] - last) / 1000), ticker.get("bestBidPrice"), ticker.get("bestAskPrice")))
# Chaque minute close, au moins 60 s avant la lecture : bougie si et seulement si transaction ?
for row in rows:
    if "data" not in row["bars"] or not row.get("trades"):
        continue
    name, found, times = row["contract"], {bar[0] for bar in row["bars"]["data"].get("data") or []}, row["trades"]["times"]
    asked = row["bars"]["asked_ms"]
    for at in range(row["from"] * 1000, asked - 60_000, 60_000):
        closed = asked - at - 60_000
        if at + 60_000 > asked or not times or min(times) > at:
            continue
        seen = any(at <= t < at + 60_000 for t in times)
        group = "close depuis moins de 60 s" if closed < 60_000 else "close depuis 60 s ou plus"
        total[f"minute {group} : {'bougie' if at in found else 'pas de bougie'}, {'transaction' if seen else 'aucune transaction'}"] += 1
        if (at in found) != seen:
            odd.append((name, at, group, at in found, seen, closed))
print("lignes", len(rows), "; contrats", len({r["contract"] for r in rows}))
for key, n in sorted(total.items()):
    print(" ", key, ":", n)
print("octets des réponses vides :", Counter(e[2] for e in empty))
print("vides par contrat :", Counter(e[0] for e in empty))
print("âge de la dernière transaction pendant une réponse vide (s) : min", min((e[4] for e in empty if e[4]), default=None), "max", max((e[4] for e in empty if e[4]), default=None))
print("meilleur achat et vente présents pendant une réponse vide :", sum(bool(e[5] and e[6]) for e in empty), "sur", len(empty))
print("heure KuCoin moins heure locale (ms) : min", min(skew), "max", max(skew))
print("minutes contraires :", len(odd), odd[:10])
