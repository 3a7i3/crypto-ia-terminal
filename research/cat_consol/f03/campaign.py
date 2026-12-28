"""From the integration root: python3 -B campaign.py fresh_results"""

from pathlib import Path
from collections import Counter
import csv
import gzip
import json
import sys
import subprocess
import tempfile
from bridge import verify
from legacy import live


def execute(branch, mode, on, path):
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-B",
                "run_native.py",
                branch,
                mode,
                "on" if on else "off",
                str(path),
            ]
        )
    )


def check(root, b, mode):
    native = verify(root)
    assert native == json.loads((root / "result.json").read_bytes())
    assert len(native) == (
        dict(six=1092, nine=1638)[b]
        if mode == "stall"
        else dict(six=336, nine=504, books=144)[b]
    )
    if b == "books":
        assert Counter(r["reason"] for r in native) == {"OK": 120, "DIAGNOSTIC": 24}
        assert sum(r["change"] == 0 for r in native) == 90
        for r in native:
            idx = (r["cycle"] - 1798415100000) // 1000
            assert r["epoch"][2] == 1 + int(idx >= 4)
            if idx in (0, 4):
                assert r["change"] is None
        return []
    okx = [r for r in native if r["series"][1] == "OKX"]
    project = [
        (r["series"][2], r["cycle"], r["at_cycle_ms"], r["visible"]) for r in okx
    ]
    if mode == "synthetic56":
        expected = [
            (a, int(w), int(w) - int(e), int(e))
            for a, w, e, f, p in (
                line.split()
                for line in Path("fixtures/synthetic56.txt").read_text().splitlines()
            )
        ]
        assert project == expected
    if mode == "capture":
        counts = Counter()
        for p in sorted((root / "native" / "1798415100000").glob("*.json")):
            doc = json.loads(p.read_bytes())
            val = live(doc, p.stem.split("_")[0], doc["written_ms"] + 1800)
            counts[val["state"]] += 1
        assert counts == {"old": 6, "recent": 1}
    if mode == "stall":
        last = okx[-7:]
        assert sum(x["event_ms"] == 125150 and not x["polled"] for x in last) == 6
        assert sum(x["reason"] == "RECENT_EVENT" for x in last) == 1
    if mode == "slow":
        assert (
            sum(r["http_ns"] >= 19000000 for r in okx if r["series"][2] == "ETH") >= 2
        )
    if mode == "restart":
        assert any(r["not_published"] for r in okx)
    return project


def main(out):
    out.mkdir()
    allrows = []
    for mode in (
        "synthetic56",
        "capture",
        "cold",
        "slow",
        "restart",
        "steady",
        "stall",
        "snapshots",
    ):
        prior = None
        for b in ["books"] if mode == "snapshots" else ["six", "nine"]:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                ref = execute(b, mode, False, root / "a")
                row = execute(b, mode, True, root / "b")
                assert ref["hash"] == row["hash"]
                project = check(root / "b", b, mode)
                if prior is not None:
                    assert project == prior
                prior = project
                rows = json.loads((root / "b" / "result.json").read_bytes())
                row["off_median_ms"] = ref["median_ms"]
                row["off_cpu_ms"] = ref["cpu_ms"]
                row["off_peak_KiB"] = ref["peak_KiB"]
                row["compressed_bytes"] = len(
                    gzip.compress((root / "b" / "proof.ndjson").read_bytes(), mtime=0)
                )
                row["not_published"] = sum(r.get("not_published", False) for r in rows)
                row["old"] = sum(r["reason"] == "OLD_EVENT" for r in rows)
                row["p95_observation_ms"] = round(
                    sorted(r["visibility_ns"] for r in rows)[int(len(rows) * 0.95)]
                    / 1e6,
                    3,
                )
                row["raw_equal"] = True
                allrows.append(row)
                print(b, mode, row["n"], row["not_published"], flush=True)
                if mode in ("stall", "slow"):
                    with (out / (mode + "-" + b + ".json")).open("w") as f:
                        json.dump([x for x in rows if x["series"][1] == "OKX"], f)
                if (b, mode) in [
                    ("books", "snapshots"),
                    ("nine", "restart"),
                    ("nine", "capture"),
                ]:
                    import shutil

                    shutil.copytree(
                        root / "b",
                        out / mode,
                        ignore=shutil.ignore_patterns(
                            "live", "state", "ready", "hours"
                        ),
                    )
    with (out / "measurements.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(allrows[0]))
        w.writeheader()
        w.writerows(allrows)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
