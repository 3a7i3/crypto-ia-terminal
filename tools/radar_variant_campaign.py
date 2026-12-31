"""RADAR-OPT-01 : comparaison appariée de versions du Radar, tirée au sort. Aucun exchange n'est appelé.

    python tools/radar_variant_campaign.py CACHE CAS TRAVAIL SORTIE.jsonl --code R0=DOSSIER --code R1=DOSSIER --probe none

Un bloc = la même entrée, une fois par version, l'une après l'autre sur le même processeur, chaque fois dans un processus
neuf. Chaque ordre des versions revient aussi souvent ; les blocs sont mélangés. Tous les essais sont gardés.
"""

import argparse
import itertools
import json
import os
import random
import subprocess
import sys
import threading
from pathlib import Path

BENCH = Path(__file__).with_name("radar_variant_bench.py")
QUARTERS, START, REPEAT = (4, 18), 0, {"none": (1, 6, 4, 2), "phases": (1, 3, 2, 1), "counts": (1, 1, 1, 1)}


def jobs(cache: Path, cases: Path, probe: str, orders: list) -> list:
    """(scénario, dossier, passe, choix, ordre). ``REPEAT`` : fois où chaque ordre revient, selon le cas."""
    ordinary, quarter, start, other = REPEAT[probe]
    orders = orders if probe != "counts" else orders[:1]  # des comptes, pas des durées
    passes = [int(p.stem[5:]) for p in sorted(cache.glob("passe*.pkl"))]
    todo = [("ordinaire", cache, n, None, ordinary) for n in passes if n not in (*QUARTERS, START)]
    todo += [("quart_heure", cache, n, None, quarter) for n in QUARTERS]
    todo += [("premier_demarrage", cache, START, None, start)]
    todo += [(f"activite_{name}", cache, 9, pick, start) for name, pick in (("forte", "high"), ("faible", "low"))]
    todo += [(folder.name, folder, 0, None, other) for folder in sorted(cases.iterdir())]
    return [(*job[:4], order) for job in todo for order in orders for _ in range(job[4])]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("cache", "cases", "work", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--code", action="append", required=True, help="NOM=DOSSIER")
    parser.add_argument("--probe", choices=tuple(REPEAT), default="none")
    parser.add_argument("--cores", default="1,2,3")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    code = dict(item.split("=", 1) for item in args.code)
    todo = jobs(args.cache, args.cases, args.probe, list(itertools.permutations(code)))
    random.Random(args.seed).shuffle(todo)
    todo, lock = list(enumerate(todo)), threading.Lock()

    def trial(core: str, job: tuple, variant: str, output: Path) -> None:
        scenario, cache, number, pick, _ = job
        command = ["taskset", "-c", core, sys.executable, "-B", str(BENCH), "run", str(cache), str(args.work / f"t{core}"), str(output),
                   "--code", code[variant], "--variant", variant, "--scenario", scenario, "--passes", str(number), "--probe", args.probe]  # fmt: skip
        subprocess.run(command + (["--pick", pick] if pick else []), check=True, env={**os.environ, "PYTHONHASHSEED": "0"})

    def worker(core: str) -> None:
        single = args.work / f"essai{core}.jsonl"
        if args.probe != "counts":
            for variant in code:  # échauffement : fichiers en cache ; jamais gardé
                trial(core, todo[0][1], variant, single)
        while True:
            with lock:
                if not todo:
                    return
                block, job = todo.pop(0)
            for place, variant in enumerate(job[4]):
                single.unlink(missing_ok=True)
                trial(core, job, variant, single)
                row = {"block": block, "place": place, "core": core, "seed": args.seed, **json.loads(single.read_text())}
                with lock, args.output.open("a") as stream:
                    stream.write(json.dumps(row) + "\n")

    args.work.mkdir(parents=True)
    failed = []

    def guarded(core: str) -> None:
        try:
            worker(core)
        except Exception as error:  # un essai perdu ne doit pas passer inaperçu
            failed.append((core, repr(error)))

    threads = [threading.Thread(target=guarded, args=(core,)) for core in args.cores.split(",")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    if failed:
        raise SystemExit(f"campagne incomplète : {failed}")


if __name__ == "__main__":
    main()
