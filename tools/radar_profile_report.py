"""Tous les tableaux de RADAR-PROFILE-01 et de la comparaison R0 / R1, depuis les résultats bruts, en une commande.

    python tools/radar_profile_report.py RESULTATS TABLEAUX

``RESULTATS`` contient ``profil/*.jsonl`` (radar_profile_bench), ``surcout/*.jsonl`` (radar_profile_overhead) et
``variantes/*.jsonl`` (radar_variant_campaign). Un dossier absent est signalé, jamais remplacé par un zéro. Aucun autre
chemin n'est lu. Le tirage de l'intervalle de confiance est fixé : deux exécutions donnent les mêmes octets.
"""

import argparse
import json
import math
import random
import statistics as st
from pathlib import Path

ORDINARY = ("normal1", "normal2", "normal3")
QUARTER = ("quart", "calme_a", "calme_b", "quart_a", "quart_b")
MB = 1_000_000


def rows(folder: Path, names=None) -> list:
    files = sorted(folder.glob("*.jsonl")) if names is None else [folder / f"{n}.jsonl" for n in names]
    return [json.loads(line) for path in files if path.exists() for line in path.read_text().splitlines()]


def rank(values: list, share: float) -> float:
    """Percentile au rang le plus proche : toujours une valeur mesurée."""
    values = sorted(values)
    return values[max(0, math.ceil(share * len(values)) - 1)]


def interval(groups: list, draws: int = 10_000) -> tuple:
    """Moyenne des moyennes de groupe, et intervalle à 95 % par rééchantillonnage dans chaque groupe."""
    rng, found = random.Random(1), []
    for _ in range(draws):
        found.append(st.mean(st.fmean(rng.choices(g, k=len(g))) for g in groups))
    found.sort()
    return st.mean(st.fmean(g) for g in groups), found[int(draws * 0.025)], found[int(draws * 0.975) - 1]


def tsv(path: Path, head: list, lines: list) -> None:
    def show(value) -> str:
        return "NON_DISPONIBLE" if value is None else f"{value:.3f}" if isinstance(value, float) else str(value)

    path.write_text("".join("\t".join(map(show, line)) + "\n" for line in [head, *lines]))
    print(f"{path.name} : {len(lines)} lignes")


# ── RADAR-PROFILE-01 ────────────────────────────────────────────────────────


def phases(title: str, runs: list) -> list:
    """Temps exclusif de chaque opération : la somme des lignes ne compte rien deux fois."""
    runs = [d for d in runs if d.get("profile")]
    if not runs:
        return [f"## {title}", "", "NON DISPONIBLE : aucun résultat brut.", ""]
    total = st.mean(d["profile"]["process_cpu_time_ns"] for d in runs) / 1e6
    out = [f"## {title} ({len(runs)} rejeux)", "", f"CPU moyen par passe : {total:.0f} ms", ""]
    for level in ("stages", "operations"):
        sums: dict = {}
        for d in runs:
            table = d["profile"][level]
            items = table if level == "stages" else [dict(zip(table["columns"], r)) for r in table["rows"]]
            clock = "process_cpu_time_ns" if level == "stages" else "thread_cpu_time_ns"
            for item in items:
                if item["call_count"]:
                    name = item["phase_name"] if level == "stages" else f"{item['stage'] or '-'} / {item['phase_name']}"
                    at = sums.setdefault(name, [0, 0, 0])
                    at[0] += item[clock] / 1e6
                    at[1] += item["call_count"]
                    at[2] += item["items_processed"]
        out += ["| Phase | CPU moyen (ms) | Part | Appels | Éléments |", "|---|---:|---:|---:|---:|"]
        for name, (cpu, calls, items) in sorted(sums.items(), key=lambda x: (-x[1][0], x[0])):
            n = len(runs)
            out.append(f"| {name} | {cpu / n:.1f} | {cpu / n / total * 100:.1f} % | {calls / n:.0f} | {items / n:.0f} |")
        out.append("")
    return out


def ratios(done: list, arm: str) -> dict:
    out: dict = {}
    for row in done:
        out.setdefault(row["passe"], []).append(math.log(row[arm]["cpu_s"] / row["off"]["cpu_s"]) * 100)
    return dict(sorted(out.items()))


def overhead(folder: Path, out: Path) -> list:
    lines, text = [], ["## Surcoût au quart d'heure", ""]
    for study in ("pilote", "directe", "amplifiee"):
        done = rows(folder, [study])
        for row in done:  # le pilote notait l'ordre par lettres
            row["order"] = {"AB": ["off", "on"], "BA": ["on", "off"]}.get(str(row["order"]), row["order"])
        for arm in [a for a in ("on", "x10", "x20") if done and a in done[0]]:
            dose, groups = int(arm[1:]) if arm != "on" else 1, ratios(done, arm)
            cells = [(str(p), [g]) for p, g in groups.items()] + [("moyenne", list(groups.values()))]
            for name, found in cells:
                mean, low, high = interval(found)
                every = [v for g in found for v in g]
                orders = [
                    st.fmean(math.log(r[arm]["cpu_s"] / r["off"]["cpu_s"]) * 100 for r in done if keep(r["order"], arm))
                    for keep in (lambda o, a: o.index("off") < o.index(a), lambda o, a: o.index("off") > o.index(a))
                ]
                lines.append([study, "exclue" if study == "pilote" else "retenue", name, arm, len(every), mean, st.stdev(every), low, high,
                              mean / dose, low / dose, high / dose, *(orders if name == "moyenne" else (None, None))])  # fmt: skip
                if name == "moyenne":
                    text.append(f"- {study}, {arm}, {len(every)} blocs : {mean:+.2f} % [{low:+.2f} ; {high:+.2f}] ; "
                                f"par repère fait une fois : {mean / dose:+.3f} % [{low / dose:+.3f} ; {high / dose:+.3f}]")  # fmt: skip
        trials = [row[arm] for row in done for arm in row["order"]]
        text.append(f"- {study} : {sum(t['same'] for t in trials)} sorties identiques sur {len(trials)}")
    head = ["etude", "statut", "passe", "bras", "blocs", "ecart_moyen_pct", "ecart_type_pct", "ic95_bas", "ic95_haut",
            "unitaire_pct", "unitaire_bas", "unitaire_haut", "moyenne_si_off_avant", "moyenne_si_off_apres"]  # fmt: skip
    tsv(out / "RADAR_PROFILE_SURCOUT.tsv", head, lines)
    return text + [""]


# ── Comparaison des versions ────────────────────────────────────────────────


def written(row: dict) -> int:
    return json.loads(row["stdout"])["candles_written"]


MEASURES = {
    "cpu_total_ms": lambda r: r["cpu_s"] * 1000,
    "temps_reel_ms": lambda r: r["wall_s"] * 1000,
    "cpu_avant_publication_ms": lambda r: r["publish_cpu_s"] * 1000,
    "duree_avant_publication_ms": lambda r: r["publish_wall_s"] * 1000,
    "cpu_par_instrument_ms": lambda r: r["cpu_s"] * 1000 / written(r),
    "memoire_ajoutee_pic_Mo": lambda r: r["peak_added"] / MB,
    "octets_lus_Mo": lambda r: r["bytes_read"] / MB,
    "octets_ecrits_Mo": lambda r: r["bytes_written"] / MB,
    "appels_reseau": lambda r: float(r["calls"]),
}
COUNTS = ("reconverties", "recalculees", "mises_en_texte", "controlees", "minutes_lues")


def compare(done: list, measure, base: str, name: str) -> tuple:
    """Écart apparié en %, une valeur par entrée (passe) ; l'intervalle porte sur les entrées, ou sur les blocs s'il y en a peu."""
    pairs: dict = {}
    for row in done:
        pairs.setdefault((row["passe"], row["block"]), {})[row["variant"]] = measure(row)
    by_pass: dict = {}
    for (number, _), found in sorted(pairs.items()):
        if len(found) > 1 and found[base]:
            by_pass.setdefault(number, []).append(math.log(found[name] / found[base]))
    groups = [[st.fmean(g) for g in by_pass.values()]] if len(by_pass) > 5 else list(by_pass.values())
    if not groups:
        return None, None, None
    return tuple((math.exp(v) - 1) * 100 for v in interval(groups))


def variants(folder: Path, out: Path) -> list:
    timed, probed, counted = (rows(folder, [n]) for n in ("temps", "phases", "comptes"))
    names = sorted({r["variant"] for r in timed})
    if not names:
        return ["## Comparaison des versions", "", "NON DISPONIBLE : aucun essai chronométré.", ""]
    base, lines, text = names[0], [], ["## Comparaison des versions", ""]
    scenarios = list(dict.fromkeys(sorted((r["scenario"] for r in timed), key=lambda s: (s not in ("ordinaire", "quart_heure"), s))))
    for scenario in scenarios:
        done = [r for r in timed if r["scenario"] == scenario]
        for label, measure in MEASURES.items():
            for name in names:
                values = [measure(r) for r in done if r["variant"] == name]
                gap = compare(done, measure, base, name) if name != base else (None, None, None)
                lines.append([scenario, label, name, len({r["passe"] for r in done}), len(values), st.fmean(values), rank(values, 0.5),
                              rank(values, 0.95), rank(values, 0.99), max(values), *gap])  # fmt: skip
        for key in COUNTS:
            for name in names:
                values = [float(r["counts"].get(key, 0)) for r in counted if (r["scenario"], r["variant"]) == (scenario, name)]
                if values:
                    lines.append([scenario, f"bougies_{key}", name, len(values), len(values), st.fmean(values), rank(values, 0.5),
                                  rank(values, 0.95), rank(values, 0.99), max(values), None, None, None])  # fmt: skip
    head = ["scenario", "mesure", "version", "entrees", "essais", "moyenne", "p50", "p95", "p99", "max",
            f"ecart_vs_{base}_pct", "ic95_bas", "ic95_haut"]  # fmt: skip
    tsv(out / "RADAR_A3_COMPARAISON.tsv", head, lines)

    lines = []
    for scenario in scenarios:
        for level in ("phases", "inner"):
            found = {n: [r[level] for r in probed if (r["scenario"], r["variant"]) == (scenario, n)] for n in names}
            for phase in sorted({p for runs in found.values() for r in runs for p in r}):
                means = {n: st.fmean(r.get(phase, 0.0) for r in runs) for n, runs in found.items() if runs}
                kind = "etape" if level == "phases" else "operation_bougies"
                gaps = [(means[n] / means[base] - 1) * 100 if n != base and means[base] else None for n in names]
                lines += [[scenario, kind, phase, n, len(found[n]), means[n], gap] for n, gap in zip(names, gaps)]
    tsv(out / "RADAR_A3_PHASES.tsv", ["scenario", "niveau", "phase", "version", "essais", "cpu_moyen_ms", f"ecart_vs_{base}_pct"], lines)

    text += ["| Scénario | Essais | Sorties = référence | Mêmes octets d'une version à l'autre | Mêmes appels |", "|---|---:|---:|---|---|"]
    everything = timed + probed + counted
    for scenario in scenarios:
        done = [r for r in everything if r["scenario"] == scenario]
        inputs: dict = {}
        for r in done:
            inputs.setdefault((r["passe"], r["pick"]), []).append(r)
        same = all(len({(r["digest"], r["stdout"], r["stderr"], r["rc"]) for r in g}) == 1 for g in inputs.values())
        calls = all(len({(r["calls"], r["unknown"]) for r in g}) == 1 for g in inputs.values())
        against = "sans objet (liste réduite)" if done[0]["pick"] else f"{sum(r['same'] for r in done)} / {len(done)}"
        text.append(f"| {scenario} | {len(done)} | {against} | {'oui' if same else 'NON'} | {'oui' if calls else 'NON'} |")
    return text + [""]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    profile = args.results / "profil"
    text = ["# Tableaux refaits depuis les résultats bruts", ""]
    text += phases("Passe ordinaire", rows(profile, ORDINARY))
    text += phases("Quart d'heure", [d for d in rows(profile, QUARTER) if d["passe"] != 0])
    text += phases("Passe ordinaire, HTTPS local", rows(profile, ["tls"])) + phases("Quart d'heure, HTTPS local", rows(profile, ["tlsq"]))
    for name, make in (("surcout", overhead), ("variantes", variants)):
        folder = args.results / name
        text += make(folder, args.output) if folder.is_dir() else [f"## {name}", "", "NON DISPONIBLE : dossier absent.", ""]
    (args.output / "TABLEAUX.md").write_text("\n".join(text))


if __name__ == "__main__":
    main()
