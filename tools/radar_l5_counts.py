"""Étude, lecture seule : publications attendues et vues, par actif et par passe. Ne change ni le verdict ni le critère M1 de la capture.

    python tools/radar_l5_counts.py CAPTURE PASSES.json

PASSES : ``[[début_ms, fin_ms, [actifs en échec]], …]``, une ligne par passe, d'après le journal systemd du Radar (heures de début et de fin,
``candles_failed``). Une passe publie chaque actif classé avant ou après elle, sauf ses échecs. Une version appartient à la passe qui contient
son ``read_ms``. Un actif entré ou sorti pendant la passe est incertain : ni manquant, ni en trop.
"""

import json
import re
import sys
from bisect import bisect_right
from collections import Counter
from pathlib import Path

import radar_l5_watch as watch

SLACK_MS = 2000  # les heures du journal sont celles de sa propre écriture


def versions(folder: Path) -> tuple[list, list]:
    """``(actif, read_ms)`` de chaque version nouvelle, et les classements datés."""
    truth, found, ranks = {}, [], []
    for _, row in watch._rows(folder, lambda *a, **k: None):
        if row is None:
            continue
        for symbol, item in row["files"].items():
            whole = watch.rebuild(truth.get(symbol), item)
            if truth.get(symbol) != whole and not row.get("first"):
                found.append((symbol, int(re.search(rb'"read_ms":(\d+)', whole[:300])[1])))
            truth[symbol] = whole
        for symbol in row["gone"]:
            truth.pop(symbol, None)
        if "ranking" in row:
            ranks.append((row["at"] * 1000, set(row["ranking"])))
    return found, ranks


def compare(folder: Path, passes: list) -> dict:
    found, ranks = versions(folder)
    passes = sorted(p for p in passes if p[0] >= ranks[0][0])
    starts, when = [p[0] - SLACK_MS for p in passes], [at for at, _ in ranks]
    seen, outside = Counter(), Counter()
    for symbol, read in found:
        place = bisect_right(starts, read) - 1
        if place >= 0 and read <= passes[place][1] + SLACK_MS:
            seen[symbol, place] += 1
        else:
            outside[symbol] += 1
    here = {}
    for symbol, place in seen:
        here.setdefault(place, []).append(symbol)
    wanted, missing, extra = Counter(), Counter(), Counter(outside)
    hours = {}
    for place, (start, end, failed) in enumerate(passes):
        before = ranks[max(bisect_right(when, start) - 1, 0)][1]
        after = ranks[max(bisect_right(when, end + 60_000) - 1, 0)][1]  # le classement est vu au tour suivant
        for symbol in (before & after) - set(failed):
            wanted[symbol] += 1
            if not seen[symbol, place]:
                missing[symbol] += 1
                hours.setdefault(symbol, Counter())[int((start - passes[0][0]) // 3_600_000)] += 1
        for symbol in here.get(place, ()):
            allowed = symbol in before | after and symbol not in failed
            extra[symbol] += seen[symbol, place] - allowed
    lost, more = sum(missing.values()), sum(extra.values())
    return {
        "passes": len(passes), "attendues": sum(wanted.values()), "vues": len(found), "manquantes": lost, "en trop": more, "compensées dans M1": min(lost, more),
        "manquantes par actif": dict(+missing), "en trop par actif": dict(+extra), "heures des manques": {s: dict(h) for s, h in hours.items()},
    }  # fmt: skip


if __name__ == "__main__":
    print(json.dumps(compare(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())), ensure_ascii=False, indent=1))
