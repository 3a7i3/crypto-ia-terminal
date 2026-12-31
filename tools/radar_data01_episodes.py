"""RADAR-DATA-01 : épisodes des 321 passes, comparés aux bougies natives relues et aux transactions du collecteur indépendant. Calcul seul.

    python tools/radar_data01_episodes.py DOSSIER RADAR_DATA01_EPISODES.tsv
"""

import bisect
import gzip
import json
import sys
import time
from collections import Counter
from pathlib import Path

WINDOW = 1_798_655_295_000, 1_798_748_837_000  # celle des 321 passes
MIN = 60_000


def clock(ms) -> str:
    return "" if ms is None else time.strftime("%d/%m %H:%M:%S", time.gmtime(ms / 1000))


def load(folder: Path) -> tuple:
    journal = [json.loads(x) for x in gzip.open(folder / "journal.jsonl.gz", "rt")]
    begun, passes = None, []
    for row in journal:
        if row[1] == "M" and row[2].startswith("Starting"):
            begun = row[0]
        elif row[1] == "R":
            passes.append({"start": begun, "end": row[0], "window": row[2], "failed": {s[:-5] for s in row[4]}})
    quarters = {int(k): v for k, v in json.load(gzip.open(folder / "quarts.json.gz")).items()}
    native: dict = {}
    for line in open(folder / "bougies.jsonl"):
        row = json.loads(line)
        native.setdefault(row["contract"], {}).update({bar[0]: bar for bar in json.loads(row["raw"])["data"] or []})
    return passes, quarters, native, json.load(gzip.open(folder / "heures.json.gz"))


def tape(hours: dict, symbol: str, since: int, until: int) -> tuple:
    """(part du temps lue sans trou, minutes avec transactions, dernière transaction connue avant la fin)."""
    covered, traded, last = 0, [], None
    for hour, venues in sorted(hours.get(symbol, {}).items(), key=lambda x: int(x[0])):
        found = venues.get("KUCOIN")
        if not found:
            continue
        for lo, hi in found["cover"]:
            covered += max(0, min(hi, until) - max(lo, since))
        for minute, row in found["min"].items():
            at = int(hour) + int(minute) * MIN
            biggest = max(t[0] for t in row[1]) if row[1] else at
            if at <= until:
                last = max(last or 0, biggest)
            if since <= at < until:
                traded.append(at)
    return covered / (until - since), sorted(traded), last


def book(rows: list, since: int, until: int) -> tuple:
    """Relevés du carnet KuCoin dans la période : nombre, et nombre de changements du meilleur prix."""
    seen = [row for row in rows if since <= row[1] < until]
    moves = sum(a[2:] != b[2:] for a, b in zip(seen, seen[1:]))
    return len(seen), moves


def demand(bars: list, read: int) -> int:
    """Début de la demande suivante après une lecture réussie à ``read`` : cinq minutes avant la dernière minute close gardée."""
    minute = read // MIN * MIN
    i = bisect.bisect_right(bars, minute - MIN) - 1
    return max(minute - 2 * MIN, bars[i] if i >= 0 else 0) - 5 * MIN


def empty(bars: list, since: int, read: int) -> bool:
    """La demande ``[since, minute de lecture]`` ne contient-elle aucune bougie native ?"""
    i = bisect.bisect_left(bars, since)
    return i == len(bars) or bars[i] > read


def predict(passes: list, inside: list, quarters: dict, native: dict) -> tuple:
    """Règle testée sur toutes les passes : « échec » si et seulement si la demande ne contient aucune bougie native.

    L'heure de lecture de l'actif n'est connue qu'entre le début et la fin de la passe : si les deux bornes ne
    donnent pas la même réponse, le cas est compté « indécidable »."""
    table, wrong, ends = Counter(), [], sorted(quarters)
    names = {s for i in inside for s in passes[i]["failed"]}
    for symbol in sorted(names):
        good = None
        for i in range(inside[0] - 20, inside[-1] + 1):
            now, failed = passes[i], symbol in passes[i]["failed"]
            j = bisect.bisect_right(ends, now["window"]) - 1
            venue, contract = quarters[ends[j]].get(symbol, ("?", "?")) if j >= 0 else ("?", "?")
            if good and i in inside and venue == "KUCOIN":
                bars = native[contract]
                guesses = {empty(bars, demand(bars, a), b) for a in (good["start"], good["end"]) for b in (now["start"], now["end"])}
                guess = "indécidable" if len(guesses) > 1 else "vide" if True in guesses else "avec bougie"
                table[guess, "échec" if failed else "réussite"] += 1
                if (guess, failed) in (("vide", False), ("avec bougie", True)):
                    wrong.append((symbol, clock(now["start"]), guess, "échec" if failed else "réussite"))
            if not failed:
                good = now
    return table, wrong


def main() -> None:
    folder = Path(sys.argv[1])
    passes, quarters, native, hours = load(folder)
    inside = [i for i, p in enumerate(passes) if WINDOW[0] <= p["end"] <= WINDOW[1]]
    ends, rows, held = sorted(quarters), [], {}
    for i in [*inside, inside[-1] + 1]:
        failed = passes[i]["failed"] if i in inside else set()
        for symbol in [s for s in held if s not in failed]:
            rows.append((symbol, held.pop(symbol)))
        for symbol in failed:
            held.setdefault(symbol, []).append(i)
    lines, books = [], json.load(gzip.open(folder / "carnets.json.gz"))
    for symbol, numbers in sorted(rows, key=lambda r: (r[1][0], r[0])):
        first, last = numbers[0], numbers[-1]
        i = bisect.bisect_right(ends, passes[first]["window"]) - 1
        venue, contract = next((quarters[ends[j]][symbol] for j in (i, i - 1, i + 1) if 0 <= j < len(ends) and symbol in quarters[ends[j]]), ("?", "?"))
        good = first - 1
        while good >= 0 and symbol in passes[good]["failed"]:
            good -= 1
        good_read = passes[good]["start"]
        bars = sorted(native.get(contract, {}))
        early, since = demand(bars, good_read), demand(bars, passes[good]["end"])
        stop = passes[last]["start"] - MIN  # la minute en cours et celle d'avant peuvent encore être publiées
        inside_bars = [t for t in bars if since <= t < stop // MIN * MIN]
        edge = [t for t in bars if early <= t < since]
        before = [t for t in bars if t < passes[first]["start"]]
        back = passes[last + 1]["start"] if last + 1 < len(passes) else None
        resumed = next((t for t in bars if t >= since), None)
        part, traded, trade = tape(hours, symbol, since, stop // MIN * MIN)
        seen, moves = book(books.get(symbol, []), since, passes[last]["end"])
        ranked = {s for s, (v, _) in quarters[ends[i]].items() if v == "KUCOIN"}
        others = [len(ranked - passes[n]["failed"]) for n in numbers]
        if part >= 0.999 and not traded:
            state, cause = "SILENT_CONFIRMED", "prouvée : transactions lues sans trou, aucune"
        elif traded and inside_bars:
            state, cause = "INCONSISTENT", "à examiner : transactions présentes"
        elif inside_bars:
            state, cause = "INCONSISTENT", "à examiner : bougies présentes aujourd'hui"
        else:
            state, cause = "EMPTY_UNVERIFIED", "probable : aucune bougie native, transactions non lues en entier"
        lines.append({
            "actif": symbol, "exchange": venue, "contrat": contract, "première passe en échec": clock(passes[first]["start"]), "dernière passe en échec": clock(passes[last]["start"]),
            "passes en échec": len(numbers), "dernière lecture réussie (début de passe)": clock(good_read), "début de la demande (déduit)": clock(since),
            "dernière bougie native avant": clock(before[-1] if before else None), "bougies natives dans la période": len(inside_bars),
            "première bougie native de reprise": clock(resumed), "première passe réussie ensuite": clock(back),
            "âge du fichier à la dernière passe en échec (s)": round((passes[last]["end"] - good_read) / 1000), "durée sans mise à jour (s)": round((back - good_read) / 1000) if back else "",
            "part lue par le collecteur indépendant (%)": f"{100 * part:.0f}", "minutes avec transactions indépendantes": len(traded), "relevés du carnet dans la période": seen, "changements du meilleur prix": moves if seen > 1 else "", "dernière transaction connue (collecteur)": clock(trade),
            "autres actifs KuCoin lus dans les mêmes passes": f"{min(others)} à {max(others)} sur {len(ranked) - 1}",
            "réponse HTTP et contenu": "non conservés en production", "heure de l'exchange": "non conservée", "classe proposée": state, "cause": cause, "bougie dans la minute de bord (heure de lecture incertaine)": len(edge),
            "détail": ",".join(clock(t)[6:11] for t in inside_bars[:8]),
        })  # fmt: skip
    names = list(lines[0])
    Path(sys.argv[2]).write_text("\n".join(["\t".join(names), *("\t".join(str(r[k]) for k in names) for r in lines)]) + "\n")
    print("épisodes", len(lines), "; couples passe-actif", sum(r["passes en échec"] for r in lines), "; actifs", len({r["actif"] for r in lines}))
    print(Counter(r["exchange"] for r in lines), Counter(r["classe proposée"] for r in lines))
    table, wrong = predict(passes, inside, quarters, {k: sorted(v) for k, v in native.items()})
    print("règle testée :", dict(table), "; contraires :", len(wrong), wrong[:20])
    for r in lines:
        if r["classe proposée"] in ("INCONSISTENT", "SILENT_CONFIRMED"):
            print({k: r[k] for k in ("actif", "première passe en échec", "dernière passe en échec", "passes en échec", "dernière lecture réussie (début de passe)", "début de la demande (déduit)", "bougies natives dans la période", "part lue par le collecteur indépendant (%)", "minutes avec transactions indépendantes", "classe proposée", "détail")})


if __name__ == "__main__":
    main()
