"""RADAR-DATA-02 : le défaut et le remède dans la durée, sans réseau : un Bitget simulé qui ne rend jamais plus de 1 000 bougies.

    python tools/radar_data02_replay.py CODE REPONSES.json.gz SORTIE.json

Le vrai code du Radar lit, minute après minute ; seules les réponses sont fabriquées, pour un actif imaginaire. Puis le coût de calcul
d'une lecture complète est mesuré sur les vraies réponses gardées.
"""

import gzip
import json
import statistics
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path

CODE, ANSWERS, OUTPUT = sys.argv[1:4]
sys.path[:0] = [str(Path(__file__).parent)]
sys.argv[1:] = [CODE]
import radar_data02_scenarios as live  # noqa: E402

from observability.scanner_radar import bars_collect, collect  # noqa: E402

T0 = 1_798_675_200  # minuit UTC


class Fake:
    """``since`` : mise en vente du contrat. ``cut`` : la page ancienne tombe en panne."""

    def __init__(self, venue, since=0):
        self.venue, self.since, self.now, self.calls, self.cut = venue, since, 0, Counter(), False

    def data(self, path):
        ask = dict(x.split("=") for x in path.split("?")[1].split("&"))
        step = {"1m": 60, "15m": 900}[ask["granularity"]]
        start, end = int(ask["startTime"]) // 1000, int(ask["endTime"]) // 1000
        first = max(start // step * step + step, self.since)  # début exclu, fin comprise : constaté sur la vraie API
        times = range(first, min(end, self.now) // step * step + 1, step)[-int(ask["limit"]) :]
        self.calls[ask["granularity"]] += 1
        if self.cut and ask["granularity"] == "1m" and end < self.now - 30_000:
            raise OSError("panne de la deuxième page")
        return [[str(at * 1000), *self.bar(at, step)] for at in times]

    def bar(self, at, step):
        minutes = [Decimal(100) + Decimal((t // 60 * 7919) % 101) / 100 for t in range(at, min(at + step, self.now // 60 * 60 + 60), 60)]
        return [Decimal(str(v)) for v in (minutes[0], max(minutes), min(minutes), minutes[-1], 10 * len(minutes), 1000 * len(minutes))]


def follow(venue, minutes, since=0, restart=(), cut=()):
    fake, doc, rows = Fake(venue, since), None, []
    market = bars_collect.Market("X_USDT", "BITGET", "XUSDT", 1)
    for k in range(minutes):
        fake.now = T0 + 120 + k * 60 + 20
        fake.cut = k in cut
        if k in restart:
            doc = None
        before = sum(fake.calls.values())
        try:
            doc = json.loads(collect.encode(bars_collect.read_at(fake, market, doc, fake.now * 1000)))
            said = ""
        except (OSError, ValueError, ArithmeticError) as exc:
            said = type(exc).__name__
        seen = live.coverage.cover(doc)["series"] if doc else None
        rows.append({"minute": k, "calls": sum(fake.calls.values()) - before, "error": said, "missing": {n: s["missing"] for n, s in seen.items()} if seen else None,
                     "day": doc and doc["change_24h_pct"] is not None})  # fmt: skip
    return rows


def tell(rows):
    good = [r for r in rows if r["missing"]]
    return {"passes": len(rows), "calls": sum(r["calls"] for r in rows), "calls_by_pass": dict(Counter(r["calls"] for r in rows)), "errors": sum(bool(r["error"]) for r in rows),
            "missing_first": good[0]["missing"], "missing_last": good[-1]["missing"], "most_missing": {n: max(r["missing"][n] for r in good) for n in good[0]["missing"]},
            "with_24h": sum(bool(r["day"]) for r in rows)}  # fmt: skip


def cost():
    kept = {u: v for u, v in json.load(gzip.open(ANSWERS), parse_float=Decimal).items()}
    out = {}
    for url in kept:
        live.ANSWERS[url] = json.dumps(kept[url], default=str).encode()
    spent = {"actuel": [], "A_B": []}
    first = next(u for u in kept if "granularity=1m" in u and len(kept[u]["data"]) == 1000)
    contract = first.split("symbol=")[1].split("&")[0]
    now = (int(first.split("endTime=")[1]) - 60_000) + 20_000
    market = bars_collect.Market(contract.replace("USDT", "_USDT"), "BITGET", contract, 1)
    for _ in range(40):
        for name, venue in (("actuel", live.Bitget()), ("A_B", live.Paged())):
            began = time.process_time()
            doc = bars_collect.read_at(live.Client(venue), market, None, now)
            raw = collect.encode(doc)
            spent[name].append(1000 * (time.process_time() - began))
            out[name + "_octets"] = len(raw)
    assert not live.LOG, "une demande est partie"
    return {**out, **{k + "_ms": round(statistics.median(v), 1) for k, v in spent.items()}}


def main() -> None:
    hours = 4 * 60
    found = {}
    for name, venue in (("actuel", live.Bitget()), ("A_B", live.Paged())):
        found[name] = {
            "quatre heures": tell(follow(venue, hours)),
            "redémarrage à la minute 100": tell(follow(venue, hours, restart=(100,))),
            "contrat de cinq heures": tell(follow(venue, hours, since=T0 - 5 * 3600)),
            "deuxième page en panne trois passes": tell(follow(venue, 40, cut=(0, 1, 2))),
        }
    found["cout"] = cost()
    Path(OUTPUT).write_text(json.dumps(found, ensure_ascii=False, indent=1))
    print(json.dumps(found, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
