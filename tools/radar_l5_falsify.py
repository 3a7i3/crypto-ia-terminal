"""Campagne de falsification de la capture L5 : chaque essai jugé par l'ancien vérificateur et par le nouveau.

    python tools/radar_l5_falsify.py TRAVAIL SORTIE.tsv --old DOSSIER      DOSSIER : radar_l5_watch.py et radar_l5_capture.py d'avant la correction

Les essais 18 à 21 sont de vraies pannes : l'outil de capture est lancé à l'heure réelle, un processus par essai, sur un faux Radar.
L'essai 18 monte un disque de 128 Ko en mémoire vive ; il demande les droits d'administrateur.
"""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

JUDGE = """
import json,sys
sys.path.insert(0,sys.argv[1])
import radar_l5_watch as w
from pathlib import Path
more={"published":int(sys.argv[3])} if "published" in w.check.__code__.co_varnames else {}
try:
    found=w.check(Path(sys.argv[2]),None,**more)
except Exception as exc:
    found={"verdict":"PLANTAGE "+type(exc).__name__}
print(json.dumps(found,ensure_ascii=False))
"""
REAL = """
import sys
sys.path.insert(0,sys.argv[1])
import radar_l5_watch as w
from pathlib import Path
live,out,ranking=map(Path,sys.argv[2:5])
if sys.argv[5]!="disque plein": w.FREE_BYTES=0
for item in sys.argv[6:]:
    name,value=item.split("=");setattr(w,name,float(value))
more={"ranking":ranking} if "ranking" in w.Watch.__init__.__code__.co_varnames else {}
print(w.Watch(live,out,26,.05,**more).run())
"""
REALS = {
    "disque plein, vraie erreur d'écriture": (18, ["FREE_BYTES=0"], "sans fin"),
    "disque presque plein, arrêt automatique": (18, ["FREE_BYTES=1e18"], "arrêt avant la durée"),
    "mémoire dépassée, arrêt automatique": (19, ["MEMORY_KB=10"], "arrêt avant la durée"),
    "processeur dépassé, arrêt automatique": (20, ["CPU_WINDOW_S=1", "CPU_SHARE=0.0001"], "arrêt avant la durée"),
    "STOP manuel": (21, [], "arrêt avant la durée"),
}


def run(code: str, *args) -> str:
    done = subprocess.run([sys.executable, "-B", "-c", code, *map(str, args)], capture_output=True, text=True, timeout=60)
    return done.stdout.strip() or done.stderr.strip().split("\n")[-1]


def prints(folder: Path) -> str:
    """Empreinte de l'ensemble des fichiers de la capture, dans l'ordre des noms."""
    return hashlib.sha256(b"".join(hashlib.sha256(p.read_bytes()).digest() for p in sorted(folder.glob("capture-*")))).hexdigest()


def main() -> int:
    import radar_l5_cases as cases
    import radar_l5_world as world

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--old", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    new = ROOT / "tools"
    lines, good = [], True

    def judge(number, name, expected, why, folder, published, old_folder=None):
        nonlocal good
        old = json.loads(run(JUDGE, args.old, old_folder or folder, published))
        found = json.loads(run(JUDGE, new, folder, published))
        told = {**found.get("surveillance_doubts", {}), **found.get("matter_doubts", {})}
        fine = found["verdict"] == expected and (not why or why in told)
        good &= fine
        lines.append([
            number, name, expected, old["verdict"], "; ".join(map(str, old.get("doubts", [*old.get("surveillance_doubts", {}), *old.get("matter_doubts", {})])[:3])), found["verdict"], found.get("surveillance", ""), why, "; ".join(told),
            "oui" if fine else "NON", found.get("longest_gap_s"), found.get("longest_asset_observation_gap_s"), found.get("asset_observation_gaps_over_120s"),
            " ".join(found.get("assets_affected", [])), len(found.get("unresolved_gaps_at_end", [])), prints(folder), sum(p.stat().st_size for p in folder.glob("capture-*")),
        ])  # fmt: skip
        print(*lines[-1][:7], *lines[-1][9:12], sep=" | ", flush=True)

    published = world.record(args.work / "complete")
    rows = world.read(args.work / "complete" / "capture")
    for name, (number, expected, why) in cases.CASES.items():
        judge(number, name, expected, why, cases.build(name, rows, args.work / f"essai-{len(lines):02}"), published * (2 if name == "publications manquantes" else 1))

    for name, (number, expected, why, settings) in cases.WORLDS.items():
        base = args.work / f"outil-{len(lines):02}"
        count = cases.world(base, settings, rows)
        judge(number, name, expected, why, base / "capture", count)

    for name, (number, limits, why) in REALS.items():
        folders = []
        for label, tool in (("avant", args.old), ("après", new)):
            base = args.work / f"reel-{len(lines):02}-{label}"
            radar, out = world.Radar(base), base / "capture"
            out.mkdir()
            small = name.startswith("disque plein")
            if small:
                subprocess.run(["mount", "-t", "tmpfs", "-o", "size=128k", "tmpfs", out], check=True)
            if name == "STOP manuel":
                (out / "STOP").touch()
            print("   ", label, run(REAL, tool, radar.live, out, radar.ranking, name, *limits))
            if small:  # garder les preuves, rendre le montage
                kept = base / "preuve"
                subprocess.run(["cp", "-r", out, kept], check=True)
                subprocess.run(["umount", out], check=True)
                out = kept
            folders.append(out)
        judge(number, name, "NON_CONCLUANT", why, folders[1], 1, folders[0])

    still = world.record(args.work / "immobile", still=True)
    judge(23, "marché entièrement immobile, surveillance active", "NON_CONCLUANT", "aucune version publiée pendant la capture", args.work / "immobile" / "capture", still)
    judge(23, "un actif immobile pendant 26 h, les autres actifs", "OK", "", args.work / "complete" / "capture", published)
    lines.sort(key=lambda line: line[0])
    with args.output.open("w", newline="") as stream:
        table = csv.writer(stream, delimiter="\t", lineterminator="\n")
        table.writerow(["essai", "situation", "attendu", "avant", "raisons avant", "après", "surveillance", "défaut à nommer", "raisons après", "conforme", "plus long intervalle entre tours, s", "plus long intervalle d'un actif, s", "intervalles d'actif au-delà de 120 s", "actifs touchés", "intervalles ouverts à la fin", "sha256 de la capture", "octets"])
        table.writerows(lines)
    print("TOUT CONFORME" if good else "ÉCART")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
