"""RADAR-OPT-01 : règle de tour de R3 rejouée sur les vraies passes de production (listes, échecs et heures réels). Calcul seul.

    python tools/radar_opt_rotation.py journal.jsonl.gz quarts.json.gz [contrôles par passe]
"""

import bisect
import gzip
import json
import sys
import time
from collections import defaultdict


LIMIT = 64  # proposé : au-delà, l'actif est refait en entier


def play(passes: list, quarters: dict, each: int, fixed: bool = False) -> dict:
    """``fixed`` : règle proposée, l'actif le plus longtemps publié sans preuve d'abord ; preuve obligatoire à ``LIMIT``."""
    ends = sorted(quarters)
    after, proven, seen_at, gaps, missed, streak, worst = "", {}, {}, [], 0, defaultdict(int), []
    chosen = done = forced = entered = 0
    short, longest = {}, (0, "")
    for number, (at, _, window, written, failed, *_rest) in enumerate(passes):
        i = bisect.bisect_right(ends, window) - 1
        if i < 1:
            continue
        # Au quart d'heure, R3 suit d'abord la liste d'avant, comme le Radar.
        first = i > 0 and passes[number - 1][2] != window
        names = sorted(f"{s}_USDT" for s in quarters[ends[i - 1 if first else i]])
        for s in names:
            seen_at.setdefault(s, (number, at))
        for s in [s for s in seen_at if s not in names]:
            del seen_at[s]
            proven.pop(s, None)  # sorti du classement : délai repris à son retour, compté à part
        if fixed:
            # Compte tenu dans l'index de chaque actif : publications par raccourci depuis la dernière preuve.
            for s in [s for s in short if s not in names]:
                del short[s]  # prudence : à son retour, calcul complet
            fresh = [s for s in names if s not in short and s not in failed]
            order = sorted((s for s in names if s in short), key=lambda s: (-short[s], s))
            turn = order[:each]
            due = [s for s in order[each:] if short[s] >= LIMIT and s not in failed]
            forced += len(due)
            entered += len(fresh)
            for s in names:
                if s not in failed and s not in turn and s not in due and s in short:
                    short[s] += 1
                    longest = max(longest, (short[s], s))
            for s in [*fresh, *due, *(s for s in turn if s not in failed)]:
                short[s] = 0
            for s in [*fresh, *due]:
                proven[s] = (number, at)
        else:
            turn = ([s for s in names if s > after] + [s for s in names if s <= after])[:each]
            after = turn[-1]
        for s in turn:
            chosen += 1
            if s in failed:
                missed += 1
                streak[s] += 1
                worst.append((streak[s], s))
                continue
            done += 1
            streak[s] = 0
            old = proven.get(s, seen_at[s])
            gaps.append((number - old[0], (at - old[1]) / 60_000, s, s in proven, at))
            proven[s] = (number, at)
    last = len(passes) - 1
    waiting = [(last - proven.get(s, seen_at[s])[0], (passes[-1][0] - proven.get(s, seen_at[s])[1]) / 60_000, s) for s in seen_at]
    between = [g for g in gaps if g[3]]
    more = {"refaits en entier parce que dus": forced, "refaits à l'entrée": entered, "plus long sans preuve, publications": longest} if fixed else {}
    return {
        **more, "passes": len(passes), "choisis": chosen, "comparés": done, "sautés": missed, "pire série de tours manqués": max(worst, default=(0, "")),
        "délai entre deux contrôles, passes": sorted(g[0] for g in between), "max passes": max(between), "max minutes": max(between, key=lambda g: g[1]),
        "premier contrôle après l'entrée, max": max((g for g in gaps if not g[3]), default=None), "en attente à la fin, max": max(waiting),
    }  # fmt: skip


def main() -> None:
    rows = [json.loads(x) for x in gzip.open(sys.argv[1], "rt")]
    passes = [r for r in rows if r[1] == "R"]
    quarters = {int(k): v for k, v in json.load(gzip.open(sys.argv[2])).items()}
    each = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    print("de", time.strftime("%d/%m %H:%M:%S", time.gmtime(passes[0][0] / 1000)), "à", time.strftime("%d/%m %H:%M:%S", time.gmtime(passes[-1][0] / 1000)))
    sizes = [len(v) for v in quarters.values()]
    print("actifs classés, min et max", min(sizes), max(sizes), "; actifs différents vus", len({s for v in quarters.values() for s in v}))
    for fixed in (False, True):
        found = play(passes, quarters, each, fixed)
        gaps = found.pop("délai entre deux contrôles, passes")
        found["médiane, 99 %"] = gaps[len(gaps) // 2], gaps[int(len(gaps) * 0.99)]
        found["plus de 52 passes"] = f"{sum(g > 52 for g in gaps)} sur {len(gaps)}"
        found["plus de 60 passes"] = sum(g > 60 for g in gaps)
        print("\nRÈGLE PROPOSÉE" if fixed else "\nRÈGLE ACTUELLE DE R3")
        for k, v in found.items():
            print(" ", k, ":", v)


if __name__ == "__main__":
    main()
