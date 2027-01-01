"""RADAR-OPT-01 : équivalence de plusieurs versions du Radar. Aucun exchange n'est appelé.

    python tools/radar_opt_equivalence.py chain CACHE TRAVAIL SORTIE.jsonl --code DOSSIER --variant R2 --incremental --check 4 --keep ETATS
    python tools/radar_opt_equivalence.py cases CAS TRAVAIL SORTIE.jsonl --code DOSSIER --variant R2 --incremental
    python tools/radar_opt_equivalence.py faults CACHE TRAVAIL SORTIE.jsonl --code DOSSIER --variant R2 --incremental
    python tools/radar_opt_equivalence.py compare SORTIE_R0.jsonl AUTRE.jsonl…

``chain`` enchaîne les passes enregistrées sur l'état de la version elle-même, comme en production. ``--keep`` garde, avant chaque
passe, les fichiers internes (index, curseur) pour les mesures de temps. ``compare`` : fichiers, résumé, erreurs, code de sortie, appels.
"""

import argparse
import hashlib
import importlib.util
import json
import pickle
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMPARED = ("prints", "stdout", "stderr", "rc", "urls")


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load("radar_profile_bench")


class Listened(bench.Replay):
    """Rejeu qui note chaque demande."""

    seen: list = []

    def answer(self, url: str) -> bytes:
        type(self).seen.append(url)
        return super().answer(url)


def setup(code: str, incremental: Path | None, check: int):
    collect, frozen = bench.load_code(code)
    bench.Replay = Listened
    if incremental is not None:
        incremental.mkdir(parents=True, exist_ok=True)
        sys.modules["observability.scanner_radar.bars_index"].CHECKED = check
        plain = bench.options
        bench.options = lambda root: [*plain(root), "--incremental", str(incremental)]
    return collect, frozen


def ends(notes: Path) -> list:
    """Lignes de fin de passe : un seul journal pour R2 et R3, un par jour et trois sortes de lignes pour R3.1."""
    rows = [json.loads(line) for path in sorted(notes.glob("incremental*.jsonl")) for line in path.read_text().splitlines() if line]
    return [row for row in rows if row.get("kind", "end") == "end"]


def one(collect, frozen, root: Path, doc: dict, notes: Path | None, case: str = "normal") -> dict:
    Listened.seen = []
    before = len(ends(notes)) if notes else 0
    done = bench.once(collect, frozen, root, doc, case, None, None)
    note = ends(notes)[before] if notes else None
    urls = hashlib.sha256("\n".join(sorted(Listened.seen)).encode()).hexdigest()
    keep = ("rc", "stdout", "stderr", "calls", "unknown")
    return {**{k: done[k] for k in keep}, "prints": bench.prints(root), "urls": urls, "note": note}


def hidden(root: Path) -> list:
    return [p for p in (root / "live").glob(".*") if p.name != ".lock"]


def write(output: Path, args, name: str, number: int, found: dict, doc: dict) -> None:
    row = {"variant": args.variant, "case": name, "passe": number, "check": args.check, "reference": found["prints"] == doc["prints"], **found}
    with output.open("a") as stream:
        stream.write(json.dumps(row) + "\n")


def chain(args) -> None:
    notes = args.work / "notes" if args.incremental else None
    args.work.mkdir(parents=True)
    collect, frozen = setup(args.code, notes, args.check)
    root = args.work / "etat"
    shutil.copytree(args.cache / "avant000", root)
    for number in range(args.passes):
        if args.keep:
            folder = args.keep / f"{number:03}"
            folder.mkdir(parents=True)
            for path in hidden(root):
                shutil.copy2(path, folder / path.name)
        doc = pickle.loads((args.cache / f"passe{number:03}.pkl").read_bytes())
        write(args.output, args, "suite", number, one(collect, frozen, root, doc, notes), doc)


def cases(args) -> None:
    args.work.mkdir(parents=True)
    notes = args.work / "notes" if args.incremental else None
    collect, frozen = setup(args.code, notes, args.check)
    for folder in sorted(args.cache.iterdir()):
        root = args.work / folder.name
        shutil.copytree(folder / "avant000", root)
        if args.incremental:
            index_all(sys.modules["observability.scanner_radar.bars_index"], root / "live", args.cache.parent / "cache" / "avant009" / "live" if folder.name == "correction_ancienne" and not args.reindex else None)
        doc = pickle.loads((folder / "passe000.pkl").read_bytes())
        write(args.output, args, folder.name, 0, one(collect, frozen, root, doc, notes), doc)
        shutil.rmtree(root)


def faults(args) -> None:
    """Pannes d'exchange simulées, sur les passes 9 (ordinaire) et 18 (quart d'heure)."""
    args.work.mkdir(parents=True)
    notes = args.work / "notes" if args.incremental else None
    collect, frozen = setup(args.code, notes, args.check)
    for number in (9, 18):
        for case in ("all_down", "venue_down", "http_429", "bad_json", "empty_data"):
            root = args.work / f"{case}{number}"
            shutil.copytree(args.cache / f"avant{number:03}", root)
            if args.incremental:
                index_all(sys.modules["observability.scanner_radar.bars_index"], root / "live")
            doc = pickle.loads((args.cache / f"passe{number:03}.pkl").read_bytes())
            write(args.output, args, case, number, one(collect, frozen, root, doc, notes, case), doc)
            shutil.rmtree(root)


def index_all(bars_index, live: Path, before: Path | None = None) -> int:
    """Index des fichiers présents, comme si la passe d'avant les avait écrits. Un fichier refusé par le contrat n'en a pas.

    ``before`` : dossier d'avant l'altération, quand elle rend le fichier incohérent (minute changée, pas son quart d'heure). La
    passe d'avant n'a jamais pu écrire un index pour un tel fichier : son index est donc celui du fichier intact.
    """
    version, made = bars_index.rules(), 0
    for path in sorted(live.glob("*_USDT.json")):
        try:
            raw = ((before or live) / path.name).read_bytes()
            doc = bars_index.bars.validate(json.loads(raw))
            bars_index.index_path(path).write_bytes(bars_index.seal(bars_index.describe(raw, doc, version)))
            made += 1
        except Exception:  # fichier abîmé exprès
            continue
    return made


def compare(paths: list) -> int:
    base, bad = {(r["case"], r["passe"]): r for r in map(json.loads, open(paths[0]))}, 0
    for path in paths[1:]:
        found = [json.loads(line) for line in open(path)]
        for row in found:
            other = base[row["case"], row["passe"]]
            gaps = [k for k in COMPARED if row[k] != other[k]]
            bad += bool(gaps) or bool(row["note"] and row["note"]["divergent"])
            if gaps:
                print("DIFFÉRENT", path, row["case"], row["passe"], gaps, [p for p in other["prints"] if row["prints"].get(p) != other["prints"][p]][:5])
        notes = [r["note"] for r in found if r["note"]]
        total = {k: sum(n["counts"].get(k, 0) for n in notes) for k in sorted({k for n in notes for k in n["counts"]})}
        why = {k: sum(n["why"].get(k, 0) for n in notes) for k in sorted({k for n in notes for k in n["why"]})}
        print(path, len(found), "passes,", bad, "différence(s)", total, why)
    return bad


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("chain", "cases", "faults"):
        sub = commands.add_parser(name)
        for field in ("cache", "work", "output"):
            sub.add_argument(field, type=Path)
        sub.add_argument("--code", required=True)
        sub.add_argument("--variant", required=True)
        sub.add_argument("--incremental", action="store_true")
        sub.add_argument("--check", type=int, default=4)
        sub.add_argument("--passes", type=int, default=32)
        sub.add_argument("--keep", type=Path)
        sub.add_argument("--reindex", action="store_true", help="refait le premier FAIL : index neuf sur un fichier rendu incohérent")
    last = commands.add_parser("compare")
    last.add_argument("paths", nargs="+")
    args = parser.parse_args()
    if args.command == "compare":
        raise SystemExit(1 if compare(args.paths) else 0)
    {"chain": chain, "cases": cases, "faults": faults}[args.command](args)


if __name__ == "__main__":
    main()
