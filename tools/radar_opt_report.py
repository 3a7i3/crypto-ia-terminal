"""RADAR-OPT-01 V2 : tableau et critères figés, à partir des campagnes. Règles : protocole V2, § 3 et 4.

    python tools/radar_opt_report.py DOSSIER_DES_CAMPAGNES RADAR_OPT01_BENCHMARK.tsv
"""

import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path

DRAWS = 10_000
MO = 1_000_000


def rows(path: Path) -> list:
    return [json.loads(line) for line in path.open()]


def paired(found: list, a: str, b: str, value) -> dict:
    """``{entrée: [valeur appariée de chaque bloc]}``."""
    blocks: dict = defaultdict(dict)
    for row in found:
        blocks[row["block"]][row["variant"]] = row
    out = defaultdict(list)
    for block in blocks.values():
        if a in block and b in block:
            out[block[a]["input"]].append(value(block[a], block[b]))
    return out


def interval(values: dict) -> tuple:
    """Moyenne des moyennes par entrée, et bornes à 95 %."""
    means = {k: sum(v) / len(v) for k, v in values.items()}
    rng, keys, draws = random.Random(1), sorted(values), []
    for _ in range(DRAWS):
        if len(keys) > 5:
            draws.append(sum(means[k] for k in rng.choices(keys, k=len(keys))) / len(keys))
        else:
            draws.append(sum(sum(rng.choices(values[k], k=len(values[k]))) / len(values[k]) for k in keys) / len(keys))
    draws.sort()
    return sum(means.values()) / len(means), draws[int(0.025 * DRAWS)], draws[int(0.975 * DRAWS) - 1]


def change(found: list, a: str, b: str, name: str = "cpu_s") -> tuple:
    """Écart de ``b`` face à ``a``, en %."""
    return tuple(100 * (math.exp(x) - 1) for x in interval(paired(found, a, b, lambda x, y: math.log(y[name] / x[name]))))


def show(found: tuple, unit: str = " %") -> str:
    return "%+.1f%s [%+.1f ; %+.1f]" % (found[0], unit, found[1], found[2])


def mean(found: list, variant: str, value) -> float:
    kept = [value(r) for r in found if r["variant"] == variant and value(r) is not None]
    return sum(kept) / len(kept) if kept else float("nan")


COLUMNS = {
    "cpu_s": ("CPU (s)", lambda r: r["cpu_s"], "%.3f"), "wall_s": ("durée (s)", lambda r: r["wall_s"], "%.3f"),
    "publish": ("radar.json publié après (s)", lambda r: r["publish_wall_s"], "%.3f"),
    "peak": ("pic mémoire (Mo)", lambda r: (r["rss_before"] + r["peak_added"]) / MO, "%.1f"),
    "internal": ("fichiers internes en mémoire vive (Mo)", lambda r: r["internal_bytes"] / MO, "%.3f"),
    "read": ("octets lus (Mo)", lambda r: r["bytes_read"] / MO, "%.1f"), "written": ("octets écrits (Mo)", lambda r: r["bytes_written"] / MO, "%.1f"),
    "files": ("fichiers publiés", lambda r: r["files"], "%.0f"), "inside": ("fichiers internes", lambda r: r["internal_files"], "%.0f"),
    "calls": ("appels", lambda r: r["calls"], "%.0f"),
    "fallback": ("part en calcul complet (%)", lambda r: 100 * r["quick"].get("complet", 0) / max(1, r["quick"].get("complet", 0) + r["quick"].get("raccourci", 0)) if r["quick"] else None, "%.1f"),
}  # fmt: skip


def main() -> None:
    folder, output = Path(sys.argv[1]), Path(sys.argv[2])
    found = {p.stem: rows(p) for p in sorted(folder.glob("*.jsonl"))}
    lines = ["\t".join(["situation", "version", "essais", "blocs", *(c[0] for c in COLUMNS.values()), "CPU face à R0", "CPU face à R1", "durée face à R0"])]
    for name, kept in found.items():
        for variant in sorted({r["variant"] for r in kept}):
            mine = [r for r in kept if r["variant"] == variant]
            cells = [fmt % mean(kept, variant, value) for _, value, fmt in COLUMNS.values()]
            against = [show(change(kept, base, variant, what)) if base in {r["variant"] for r in kept} and base != variant else "" for base, what in (("R0", "cpu_s"), ("R1", "cpu_s"), ("R0", "wall_s"))]
            lines.append("\t".join([name, variant, str(len(mine)), str(len({r["block"] for r in mine})), *cells, *against]))
    output.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("\nIDENTITÉ : essais", sum(map(len, found.values())), "; fichiers différents de la référence", sum(not r["same"] for k in found.values() for r in k),
          "; codes de sortie par bloc différents", sum(len({(r["rc"], r["stdout"], r["stderr"], r["calls"]) for r in k if r["block"] == b}) > 1 for k in found.values() for b in {r["block"] for r in k}),
          "; demandes inconnues", sum(r["unknown"] for k in found.values() for r in k), "; verdicts FAIL", sum(r["verdict"] == "FAIL" for k in found.values() for r in k))  # fmt: skip
    ordinary, quarter = found["ordinaire"], found["quart_heure"]
    held: dict = defaultdict(dict)

    def rule(code: str, variant: str, ok: bool, text: str) -> None:
        held[variant][code] = held[variant].get(code, True) and ok
        print(f"{code}\t{variant}\t{'TENU' if ok else 'NON TENU'}\t{text}")

    last = "R31" if any(r["variant"] == "R31" for r in ordinary) else "R3"
    for v in ("R2", last):
        for name in ("ordinaire", "quart_heure", "froid", "repli"):
            high = interval(paired(found[name], "R0", v, lambda x, y: (y["rss_before"] + y["peak_added"] - x["rss_before"] - x["peak_added"]) / MO))
            inside = max(r["internal_bytes"] for r in found[name] if r["variant"] == v) / MO
            rule("C5", v, high[2] + inside <= 10, f"{name} : pic {show(high, ' Mo')} ; fichiers internes {inside:.2f} Mo ; total retenu {high[2] + inside:+.1f} Mo")
        for code, name in (("C6", "froid"), ("C7", "repli")):
            seen = change(found[name], "R0", v)
            rule(code, v, seen[2] <= 5, f"{name} : {show(seen)}")
        base = {"R2": "R0", last: "R1"}[v]
        seen = change(quarter, base, v)
        rule("C9", v, seen[2] <= 5, f"quart d'heure face à {base} : {show(seen)}")
        seen = change(ordinary, "R1", v)
        rule("C8", v, -seen[2] >= 30, f"ordinaire face à R1 : {show(seen)}")
    better = change(ordinary, "R2", last)
    close = -better[1] <= 5
    print(f"{last} face à R2, ordinaire : {show(better)} ; avantage de {last} au plus 5 % (borne haute) : {'oui' if close else 'non'}")
    print("R2 face à R0, ordinaire :", show(change(ordinary, "R0", "R2")), f"; {last} face à R0 :", show(change(ordinary, "R0", last)))
    choice = "R2" if all(held["R2"].values()) and close else last if all(held[last].values()) else "R1"
    print("CHOIX SELON LA RÈGLE FIGÉE (si C1 à C4 tenus) :", choice)


if __name__ == "__main__":
    main()
