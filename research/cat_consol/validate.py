"""Run from a full checkout. No live service, no deployment and no network."""

from pathlib import Path
import sys
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
PINS = {
    "six": "8aea51713e5b26d0146bb34b3b085d59e28b654c",
    "nine": "32b3f57ea051df4a4755634e103527fae0854b31",
    "books": "45797b5f2db49fe649cae255940faf4a306f635d",
}


def stage(dest):
    for kind, rev in PINS.items():
        packages = ["market_tape", "scanner_radar"]
        if kind == "books":
            packages += ["market_books", "radar_composite"]
        for pkg in packages:
            folder = "observability/" + pkg
            names = subprocess.check_output(
                ["git", "ls-tree", "--name-only", rev, folder + "/"],
                cwd=ROOT.parents[1],
                text=True,
            ).splitlines()
            if not names:
                raise ValueError(folder)
            for name in names:
                if not name.endswith(".py") or name.endswith("/__init__.py"):
                    continue
                if pkg == "radar_composite" and not name.endswith("/bbo_wire.py"):
                    continue
                path = dest / kind / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(
                    subprocess.check_output(
                        ["git", "show", rev + ":" + name], cwd=ROOT.parents[1]
                    )
                )


def run(cwd, *args):
    subprocess.run([sys.executable, "-B", *args], cwd=cwd, check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("history", "f03"):
            shutil.copytree(ROOT / name, work / name)
        shutil.copytree(ROOT.parent / "hist08", work / "hist08")
        lab = work / "f03"
        for cwd in (work / "history", work / "hist08", lab / "baseline"):
            run(cwd, "-m", "unittest", "-q")
        stage(lab)
        run(lab, "campaign.py", "results")
        run(lab, "-m", "unittest", "-q")
