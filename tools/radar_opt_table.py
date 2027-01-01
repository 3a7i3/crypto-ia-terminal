"""RADAR-OPT-01 V2 : tableau d'équivalence, recompté ligne à ligne depuis les sorties brutes.

    python tools/radar_opt_table.py SORTIE.tsv « campagne »=R0.jsonl=AUTRE.jsonl[=note] …
"""

import json
import sys
from collections import Counter
from pathlib import Path

HEAD = ("campagne", "version", "passes", "fichiers comparés", "fichiers différents", "résumés ou erreurs différents", "codes différents",
        "appels différents", "raccourcis", "calculs complets", "contrôlés", "divergences déclarées", "raisons du calcul complet", "note")  # fmt: skip


def rows(path: str) -> dict:
    found = {}
    for line in open(path):
        row = json.loads(line)
        if "minute" in row:  # simulation
            row = {**row, "prints": row["files"], "stdout": row["out"], "stderr": "", "rc": 0}
        found[row.get("case", ""), row.get("passe", row.get("minute"))] = row
    return found


def main() -> None:
    lines = ["\t".join(HEAD)]
    for item in sys.argv[2:]:
        name, base, other, *note = item.split("=")
        a, b = rows(base), rows(other)
        assert a.keys() == b.keys(), (name, len(a), len(b))
        gaps, counts, why, files, divergent = Counter(), Counter(), Counter(), 0, 0
        for key, x in a.items():
            y = b[key]
            files += len(x["prints"])
            gaps["f"] += sum(x["prints"].get(k) != y["prints"].get(k) for k in x["prints"].keys() | y["prints"].keys())
            gaps["s"] += (x["stdout"], x["stderr"]) != (y["stdout"], y["stderr"])
            gaps["rc"] += x["rc"] != y["rc"]
            gaps["u"] += x["urls"] != y["urls"]
            if y["note"]:
                counts.update(y["note"]["counts"])
                why.update(y["note"]["why"])
                divergent += len(y["note"]["divergent"])
        version = Path(other).name.replace(".jsonl", "")
        version = next((v for v in ("R1", "R2", "R31", "R3") if v in version.upper()), "0924a1be" if "P" in version.replace("-", " ").split() else "?")
        lines.append("\t".join(map(str, (name, version, len(a), files, gaps["f"], gaps["s"], gaps["rc"], gaps["u"], counts["raccourci"],
                     counts["complet"], counts["contrôlé"], divergent, ", ".join(f"{k} {n}" for k, n in why.most_common()), *(note or [""])))))  # fmt: skip
    Path(sys.argv[1]).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
