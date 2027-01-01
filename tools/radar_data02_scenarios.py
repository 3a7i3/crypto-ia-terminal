"""RADAR-DATA-02 : trois scénarios essayés hors production, sur les vraies réponses publiques de Bitget. Aucun code du Radar n'est modifié.

    python tools/radar_data02_scenarios.py CODE COUVERTURE_PROD.json.gz SORTIE.json

Chaque demande est gardée avec son nombre de réponses. Lecture publique seule, quatre demandes par seconde au plus.
"""

import gzip
import json
import resource
import sys
import time
import tracemalloc
import urllib.request
from decimal import Decimal
from pathlib import Path

sys.path[:0] = [sys.argv[1], str(Path(__file__).parent)]
import radar_data02_coverage as coverage  # noqa: E402

from observability.scanner_radar import bars, bars_collect, collect  # noqa: E402

LOG, ANSWERS = [], {}


class Client:
    def __init__(self, venue):
        self.venue = venue

    def data(self, path: str):
        url = self.venue.base + path
        if url not in ANSWERS:
            time.sleep(0.25)
            request = urllib.request.Request(url, headers={"User-Agent": "python"})
            began = time.monotonic()
            with urllib.request.urlopen(request, timeout=10) as answer:
                ANSWERS[url] = answer.read()
            LOG.append({"url": url, "s": round(time.monotonic() - began, 3), "rows": len(json.loads(ANSWERS[url])["data"] or [])})
        return self.venue.unwrap(json.loads(ANSWERS[url], parse_float=Decimal))


Bitget = type(collect.VENUES["BITGET"])


class Paged(Bitget):
    """Scénario A et B : tant que la page la plus ancienne n'atteint pas le début demandé, la suivante finit où elle commence."""

    def bars(self, client, contract, step, start, end):
        out, until = {}, end
        while until >= start:
            page = super().bars(client, contract, step, start, until)
            fresh = {at: bar for at, bar in page.items() if at not in out}
            if any(out[at] != page[at] for at in page.keys() & out.keys()):
                raise ValueError("deux pages en désaccord")
            if not fresh:
                break
            out.update(fresh)
            if min(fresh) <= start:
                break
            until = min(fresh) - step
        return out


def read(client, market, previous, at):
    calls, cpu = len(LOG), time.process_time()
    doc = bars_collect.read_at(client, market, previous, at)
    spent = time.process_time() - cpu
    seen = coverage.cover(json.loads(collect.encode(doc)))
    return doc, {"calls": len(LOG) - calls, "cpu_ms": round(1000 * spent, 1), "day": doc["change_24h_pct"],
                 **{k: {x: v[x] for x in ("expected", "present", "old_edge", "inner")} for k, v in seen["series"].items()}}  # fmt: skip


def main() -> None:
    found = [d for d in json.load(gzip.open(sys.argv[2])) if d["venue"] == "BITGET"]
    now, out = time.time_ns() // 1_000_000, []
    for item in found:
        market = bars_collect.Market(item["symbol"], "BITGET", item["contract"], 1)
        row, docs = {"symbol": item["symbol"]}, {}
        for name, venue in (("actuel", Bitget()), ("A_B", Paged())):
            docs[name], row[name] = read(Client(venue), market, None, now)
        one, two = docs["actuel"], docs["A_B"]
        last = {name: {r[0]: r[1:] for r in one["series"][name]} for name in bars.STEP_S}
        full = {name: {r[0]: r[1:] for r in two["series"][name]} for name in bars.STEP_S}
        row["memes_bougies"] = {n: sum(full[n].get(t) == v for t, v in last[n].items()) for n in last}
        row["bougies_differentes"] = {n: sum(full[n].get(t) != v for t, v in last[n].items()) for n in last}
        # Scénario C : les quarts d'heure natifs déjà reçus bouchent le trou ; heures refaites ; minutes toujours absentes.
        client = Client(Bitget())
        first = now // 1000 // 900 * 900 - bars.KEEP["15m"] * 900
        native = {at: b for at, b in client.venue.minutes(client, item["contract"], 1, 900, first, now // 1000).items() if bars.closed(at, 900, now)}
        derived = {r[0] // 1000: tuple(map(Decimal, r[1:6])) for r in two["series"]["15m"]}
        hole = [at for at in native if at * 1000 not in last["15m"] and at in derived and at * 1000 >= min(last["15m"])]
        row["C"] = {"calls": 0, "filled_15m": len(hole), "equal_to_minutes": sum(tuple(native[at]) == derived[at] for at in hole),
                    "max_gap_pct": max((float(abs(a - b) / b * 100) for at in hole for a, b in zip(native[at][:4], derived[at][:4])), default=0),
                    "max_volume_gap_pct": max((float(abs(native[at][4] - derived[at][4]) / derived[at][4] * 100) for at in hole if derived[at][4]), default=0)}  # fmt: skip
        row["_docs"] = docs
        out.append(row)
    # Passe suivante, puis quart d'heure suivant : réponses réelles, heure réelle.
    while time.time_ns() // 1_000_000 < now + 61_000:
        time.sleep(1)
    later = time.time_ns() // 1_000_000
    for row, item in zip(out, found):
        market = bars_collect.Market(item["symbol"], "BITGET", item["contract"], 1)
        docs = row.pop("_docs")
        for name, venue in (("actuel", Bitget()), ("A_B", Paged())):
            previous = json.loads(collect.encode(docs[name]))
            _, row[name + "_passe_suivante"] = read(Client(venue), market, previous, later)
    tracemalloc.start()
    read(Client(Bitget()), market, None, now)
    small = tracemalloc.get_traced_memory()[1]
    tracemalloc.reset_peak()
    read(Client(Paged()), market, None, now)
    memory = {"actuel_pic_octets": small, "A_B_pic_octets": tracemalloc.get_traced_memory()[1], "rss_ko": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    Path(sys.argv[3]).write_text(json.dumps({"read_ms": now, "later_ms": later, "assets": out, "memory": memory, "requests": LOG}, ensure_ascii=False, indent=1))
    for row in out:
        print(json.dumps(row, ensure_ascii=False)[:1500])
    print(memory, len(LOG))


if __name__ == "__main__":
    main()
