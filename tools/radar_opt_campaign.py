"""RADAR-OPT-01 V2 : R0, R1, R2 et R3 sur les mêmes entrées, par blocs de quatre. Aucun exchange n'est appelé.

    python tools/radar_opt_campaign.py froid CACHE DOSSIER --code R0        entrées des démarrages à froid
    python tools/radar_opt_campaign.py campagne SITUATION PLAN.json TRAVAIL SORTIE.jsonl [--probe phases]
    python tools/radar_opt_campaign.py essai …                              un essai (appelé par ``campagne``)

``PLAN.json`` : ``{"code": {"R0": dossier…}, "cache": …, "cas": …, "froid": …, "index": {"R2": dossier de chain --keep…}}``.
Un bloc = la même entrée, une fois par version, l'une après l'autre, même processeur, processus neuf. Quatre ordres : chaque version
occupe chaque place une fois et suit chaque autre une fois. Nombres de blocs et graines : protocole V2, § 3. Tout essai est gardé.
"""

import argparse
import contextlib
import io
import json
import os
import pickle
import random
import shutil
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import radar_opt_equivalence as equivalence  # noqa: E402
import radar_variant_bench as variants  # noqa: E402

ALL = ("R0", "R1", "R2", "R3")
ORDERS = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))
QUARTERS, START, SOME, COLD = (4, 18), 0, (3, 10, 17, 25), (0, 8, 16, 24)
# situation : (répétitions de chaque ordre par entrée, graine)
PLAN = {
    "ordinaire": (1, 501), "quart_heure": (6, 502), "froid": (6, 503), "repli": (6, 504), "construction": (1, 505),
    "reprises": (2, 506), "sans_controle": (1, 507),
}  # fmt: skip


def spoil(bars_index, live: Path) -> None:
    """Index lisibles et bien scellés, faux au tout dernier contrôle : le repli paie d'abord toute la vérification."""
    for path in live.glob(".*_USDT.index"):
        body = bars_index.unseal(path.read_bytes())
        body["series"]["1h"]["rows"] -= 1
        path.write_bytes(bars_index.seal(body))


def cold(args) -> None:
    """Sans aucun fichier de bougies : réponses reconstruites, complétées une fois avec R0 puis figées."""
    collect, frozen = variants.bench.load_code(args.code)
    for number in COLD:
        target = args.folder / f"heure{number:03}"
        shutil.copytree(args.cache / f"avant{number:03}", target / "avant000")
        for path in (target / "avant000" / "live").glob("*_USDT.json"):
            path.unlink()
        doc = pickle.loads((args.cache / f"passe{number:03}.pkl").read_bytes())
        work = target / "travail"
        shutil.copytree(target / "avant000", work)
        frozen.time_ns, frozen.time = (lambda d=doc: d["at"] * 1_000_000), (lambda d=doc: d["at"] / 1000)
        collect._OPENER = replay = variants.Learning(doc["heard"], variants.Store(args.cache, number))
        clients = {n: collect.Client(collect.VENUES[n], sleep=lambda _: None) for n in collect.VENUE_NAMES}
        for client in clients.values():
            client._deadline = float("inf")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            rc = collect.main(variants.bench.options(work), clients)
        found = variants.bench.prints(work)
        (target / "passe000.pkl").write_bytes(pickle.dumps({**doc, "heard": replay.heard, "prints": found, "rc": rc}))
        shutil.rmtree(work)
        failed = json.loads(said.getvalue()).get("candles_failed")
        print(target.name, "rc", rc, "appels", replay.calls, "reconstruits", replay.made, "fichiers", len(found), "échecs", failed)


# ── Un essai ────────────────────────────────────────────────────────────────


def trial(args) -> None:
    plan = json.loads(args.plan.read_text())
    variant, _, check = args.variant.partition("-")
    check = int(check or 4)
    quick = variant in ("R2", "R3", "R31")
    name, number = args.input.split(":")
    number = int(number)
    cache = Path(plan["cache"] if name == "cache" else plan[name.split("/")[0]] + "/" + name.split("/")[1])
    root, notes = args.work / "etat", args.work / "notes"
    args.work.mkdir(parents=True)
    collect, frozen = equivalence.setup(plan["code"][variant], notes if quick else None, check)
    variants.bench = equivalence.bench  # même remplaçant d'exchange, mêmes options
    shutil.copytree(cache / f"avant{number:03}", root)
    if quick and args.situation not in ("froid", "construction"):
        bars_index = sys.modules["observability.scanner_radar.bars_index"]
        if name == "cache":
            for path in (Path(plan["index"][variant]) / f"{number:03}").iterdir():
                shutil.copy2(path, root / "live" / path.name)
        else:
            stale = Path(plan["cache"]) / "avant009" / "live" if name.endswith("correction_ancienne") else None
            equivalence.index_all(bars_index, root / "live", stale)
        if args.situation == "repli":
            spoil(bars_index, root / "live")
    given = argparse.Namespace(variant=args.variant, scenario=args.situation, probe=args.probe, pick=None, size=0, ready=True)
    done = variants.once(given, collect, frozen, cache, number, root)
    inside = [p for p in equivalence.hidden(root)]
    note = equivalence.ends(notes)[-1] if quick else {}
    done.update(input=args.input, internal_files=len(inside), internal_bytes=sum(p.stat().st_size for p in inside),
                notes_bytes=sum(p.stat().st_size for p in notes.iterdir()) if quick else 0, quick=note.get("counts"), why=note.get("why"),
                verdict=note.get("verdict"), load=os.getloadavg()[0])  # fmt: skip
    with args.output.open("a") as stream:
        stream.write(json.dumps(done) + "\n")
    shutil.rmtree(args.work)


# ── Campagne ────────────────────────────────────────────────────────────────


def inputs(situation: str, plan: dict) -> list:
    passes = sorted(int(p.stem[5:]) for p in Path(plan["cache"]).glob("passe*.pkl"))
    if situation == "froid":
        return [f"froid/{p.name}:0" for p in sorted(Path(plan["froid"]).iterdir())]
    if situation == "reprises":
        return [f"cas/{p.name}:0" for p in sorted(Path(plan["cas"]).iterdir())]
    if situation == "ordinaire":
        passes = [n for n in passes if n not in (*QUARTERS, START)]
    else:
        passes = QUARTERS if situation == "quart_heure" else SOME
    return [f"cache:{n}" for n in passes]


def campaign(args) -> None:
    plan = json.loads(args.plan.read_text())
    repeat, seed = PLAN[args.situation]
    four = tuple(plan.get("versions", ALL))  # campagne R3.1 : R31 à la place de R3
    versions = (*four[2:], *(f"{v}-0" for v in four[2:])) if args.situation == "sans_controle" else four
    if args.probe != "none":
        repeat, versions = 1, four
    todo = [(item, order) for item in inputs(args.situation, plan) for order in ORDERS for _ in range(repeat)]
    if args.first:
        todo = todo[:: max(1, len(todo) // args.first)][: args.first]
    random.Random(seed).shuffle(todo)
    print(args.situation, "blocs", len(todo), "graine", seed, flush=True)
    todo, lock, failed = list(enumerate(todo)), threading.Lock(), []
    args.work.mkdir(parents=True)

    def one(core: str, item: str, version: str, output: Path) -> None:
        command = ["taskset", "-c", core, sys.executable, "-B", __file__, "essai", str(args.plan), str(args.work / f"t{core}"), str(output),
                   "--variant", version, "--situation", args.situation, "--input", item, "--probe", args.probe]  # fmt: skip
        subprocess.run(command, check=True, env={**os.environ, "PYTHONHASHSEED": "0"})

    def worker(core: str) -> None:
        single = args.work / f"essai{core}.jsonl"
        for version in versions:  # échauffement, jamais gardé
            one(core, todo[0][1][0], version, single)
        while True:
            with lock:
                if not todo:
                    return
                block, (item, order) = todo.pop(0)
            for place, which in enumerate(order):
                single.unlink(missing_ok=True)
                one(core, item, versions[which], single)
                row = {"block": block, "place": place, "core": core, "seed": seed, **json.loads(single.read_text())}
                with lock, args.output.open("a") as stream:
                    stream.write(json.dumps(row) + "\n")

    def guarded(core: str) -> None:
        try:
            worker(core)
        except Exception as error:
            failed.append((core, repr(error)))

    threads = [threading.Thread(target=guarded, args=(core,)) for core in args.cores.split(",")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    if failed:
        raise SystemExit(f"campagne incomplète : {failed}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("froid")
    first.add_argument("cache", type=Path)
    first.add_argument("folder", type=Path)
    first.add_argument("--code", required=True)
    second, third = commands.add_parser("campagne"), commands.add_parser("essai")
    second.add_argument("situation", choices=tuple(PLAN))
    for command in (second, third):
        for name in ("plan", "work", "output"):
            command.add_argument(name, type=Path)
        command.add_argument("--probe", choices=("none", "phases", "counts"), default="none")
    second.add_argument("--cores", default="1,2,3")
    second.add_argument("--first", type=int, default=0, help="essai de l'outil seulement : quelques blocs")
    for name in ("--variant", "--situation", "--input"):
        third.add_argument(name, required=True)
    args = parser.parse_args()
    {"froid": cold, "campagne": campaign, "essai": trial}[args.command](args)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
