"""RADAR-OPT-01 : ordre exact des demandes, lecteur unique, et sort de chaque actif contrôlé. Aucun exchange n'est appelé.

    python tools/radar_opt_order.py CACHE TRAVAIL SORTIE.jsonl.gz --code DOSSIER [--first 0] [--passes 32] [--incremental]
    python tools/radar_opt_order.py compare R0.jsonl.gz AUTRE.jsonl.gz…

Tous les groupes de fils sont remplacés par une exécution immédiate, dans l'ordre où le code soumet le travail : l'ordre global
devient déterministe. Les demandes sont gardées en clair, dans cet ordre, sans tri. ``--first`` part de l'état enregistré avant
cette passe ; en incrémental, la chaîne commence toujours à la passe 0.
"""

import argparse
import gzip
import importlib.util
import json
import pickle
import shutil
import sys
from concurrent.futures import Future
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Now:
    """Un seul lecteur : le travail se fait au moment où il est confié."""

    def __init__(self, *_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def submit(self, work, *args, **more):
        out = Future()
        try:
            out.set_result(work(*args, **more))
        except Exception as exc:
            out.set_exception(exc)
        return out

    def map(self, work, *items):
        return [work(*row) for row in zip(*items)]

    def shutdown(self, *_, **__):
        pass


def watch(bars_index, fate: list) -> None:
    """Note ce qui arrive à chaque actif, sans rien changer."""
    current = []
    refresh, full, count = bars_index.Incremental.refresh, bars_index.Incremental._full, bars_index.Incremental._count

    def refresh_(self, client, market, path, now_ms):
        row = {"symbol": market.symbol, "venue": market.venue, "selected": market.symbol in (self.turn or ()), "compared": False, "full_rebuild": False, "motif": "", "published": False}
        fate.append(row)
        current[:] = [row]
        refresh(self, client, market, path, now_ms)
        row["published"] = True

    def full_(self, client, market, path, raw, read_ms, fresh, ready):
        out = full(self, client, market, path, raw, read_ms, fresh, ready)
        current[0]["compared" if ready is not None else "full_rebuild"] = True
        return out

    def count_(self, name, why=""):
        if current and why:
            current[0]["motif"] = why
        count(self, name, why)

    bars_index.Incremental.refresh, bars_index.Incremental._full, bars_index.Incremental._count = refresh_, full_, count_


def record(args) -> None:
    spec = importlib.util.spec_from_file_location("radar_opt_equivalence", HERE / "radar_opt_equivalence.py")
    tool = sys.modules["radar_opt_equivalence"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    if args.incremental and args.first:
        raise SystemExit("la chaîne incrémentale part de la passe 0")
    args.work.mkdir(parents=True)
    notes, fate = args.work / "notes" if args.incremental else None, []
    collect, frozen = tool.setup(args.code, notes, 4)
    for name, module in list(sys.modules.items()):
        if name.startswith("observability.scanner_radar") and hasattr(module, "ThreadPoolExecutor"):
            module.ThreadPoolExecutor = Now
    if args.incremental:
        watch(sys.modules["observability.scanner_radar.bars_index"], fate)
    root = args.work / "etat"
    shutil.copytree(args.cache / f"avant{args.first:03}", root)
    with gzip.open(args.output, "wt") as stream:
        for number in range(args.first, args.first + args.passes):
            doc = pickle.loads((args.cache / f"passe{number:03}.pkl").read_bytes())
            fate.clear()
            found = tool.one(collect, frozen, root, doc, notes)
            row = {"passe": number, "reference": found["prints"] == doc["prints"], "rc": found["rc"], "stdout": found["stdout"], "demandes": tool.Listened.seen, "note": found["note"], "sort": [dict(r) for r in fate]}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(number, len(tool.Listened.seen), row["reference"], flush=True)


def compare(paths: list) -> int:
    rows = [{r["passe"]: r for r in map(json.loads, gzip.open(p, "rt"))} for p in paths]
    bad = 0
    for path, other in zip(paths[1:], rows[1:]):
        total = different = 0
        for number, row in other.items():
            a, b = rows[0][number]["demandes"], row["demandes"]
            total += len(b)
            if a != b:
                different += 1
                at = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                print("ORDRE DIFFÉRENT", path, "passe", number, "rang", at, "même ensemble" if sorted(a) == sorted(b) else "ensemble différent")
        gone = sum(not r["reference"] for r in other.values())
        print(path, len(other), "passes,", total, "demandes,", different, "passe(s) d'ordre différent,", gone, "fichiers publiés différents")
        bad += different + gone
    return bad


def main() -> None:
    if sys.argv[1:2] == ["compare"]:
        raise SystemExit(1 if compare(sys.argv[2:]) else 0)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("cache", "work", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--code", required=True)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--passes", type=int, default=32)
    parser.add_argument("--incremental", action="store_true")
    record(parser.parse_args())


if __name__ == "__main__":
    main()
