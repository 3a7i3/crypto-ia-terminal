"""RADAR-PROFILE-01 : surcoût de la mesure, essais appariés. Aucun exchange n'est appelé.

    python tools/radar_profile_overhead.py CACHE TRAVAIL SORTIE.jsonl --arms off,on --blocks 60 --cores 1,2,3 --seed 1

Un bloc = la même passe enregistrée, une fois par bras, l'un après l'autre sur le même processeur. Bras : ``off`` (sans
mesure), ``on`` (avec), ``x20`` (avec, et chaque repère refait vingt fois : l'effet cherché grandit, le bruit non). Chaque essai est un processus neuf, comme en production, avec la même horloge simulée, le même état de départ et
la même graine de hachage. Chaque ordre possible des bras revient aussi souvent, et leur
suite est tirée au sort. Tous les essais sont gardés.
"""

import argparse
import itertools
import json
import os
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

BENCH = Path(__file__).with_name("radar_profile_bench.py")


def plan(passes: list, arms: list, blocks: int, seed: int) -> list:
    """Par passe : autant de blocs dans chaque ordre, passes et ordres mélangés."""
    draw, orders = random.Random(seed), list(itertools.permutations(arms))
    if blocks % len(orders):
        raise SystemExit(f"nombre de blocs à prendre multiple de {len(orders)}")
    out = [(number, order) for number in passes for order in orders for _ in range(blocks // len(orders))]
    draw.shuffle(out)
    return [(i, *item) for i, item in enumerate(out)]


def trial(args, core: str, folder: Path, number: int, arm: str) -> dict:
    mode, dose = ("on", arm[1:]) if arm.startswith("x") else (arm, "1")
    result = folder / "essai.jsonl"
    result.unlink(missing_ok=True)
    command = ["taskset", "-c", core, sys.executable, "-B", str(args.bench), "run", args.cache,
               str(folder / f"t{time.time_ns()}"), str(result), "--passes", str(number), "--mode", mode, "--dose", dose]  # fmt: skip
    subprocess.run(command, check=True, env={**os.environ, "PYTHONHASHSEED": "0"})
    done = json.loads(result.read_text())
    subprocess.run(["rm", "-r", command[8]], check=True)
    return {k: done[k] for k in ("cpu_s", "wall_s", "rc", "same", "digest", "calls", "python")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cache")
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--passes", default="4,18")
    parser.add_argument("--arms", default="off,on")
    parser.add_argument("--blocks", type=int, default=2, help="blocs par passe")
    parser.add_argument("--cores", default="1,2,3")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--bench", type=Path, default=BENCH)
    args = parser.parse_args()
    todo = plan([int(n) for n in args.passes.split(",")], args.arms.split(","), args.blocks, args.seed)
    lock = threading.Lock()

    def worker(core: str) -> None:
        folder = args.work / f"coeur{core}"
        folder.mkdir(parents=True)
        for mode in args.arms.split(","):  # échauffement : fichiers en cache ; jamais enregistré
            trial(args, core, folder, int(args.passes.split(",")[0]), mode)
        while True:
            with lock:
                if not todo:
                    return
                index, number, order = todo.pop(0)
            row = {"block": index, "passe": number, "order": list(order), "core": core, "seed": args.seed, "at": time.time()}
            for arm in order:
                row[arm] = trial(args, core, folder, number, arm)
            with lock, args.output.open("a") as stream:
                stream.write(json.dumps(row) + "\n")

    threads = [threading.Thread(target=worker, args=(core,)) for core in args.cores.split(",")]
    [t.start() for t in threads]
    [t.join() for t in threads]


if __name__ == "__main__":
    main()
