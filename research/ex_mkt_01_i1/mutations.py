"""EX-MKT-01 I1 mutation bench (outside CI). Each mutation must make tests/meo_observatory fail.

    python research/ex_mkt_01_i1/mutations.py [--out FILE]

Every mutated file is restored byte for byte in a finally block, and its SHA-256 is checked afterwards.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG = "observability/meo_observatory/"
MUTATIONS = [
    ("M01", "deduplication removed", "timing.py", "if identity != p.last_identity:", "if True:"),
    ("M02", "unknown source time counted as 0", "timing.py", "p.without_source += 1", "p.offset.add(0)"),
    ("M03", "2 s bound made exclusive", "timing.py", "if age > MAX_AGE_MS:", "if age >= MAX_AGE_MS:"),
    ("M04", "excluded venue counted in asset coverage", "timing.py",
     "if vpol != pol.ACTIVE and table is by_asset:", "if False:"),
    ("M05", "B-03 document accepted as historical", "source.py",
     "        if b03:\n            return Reading(\"FORMAT_MISMATCH\")", "        if False:\n            pass"),
    ("M06", "B-03 producer lock not checked", "source.py", "or _locked(stream)", "or True"),
    ("M07", "clock regression ignored", "timing.py", "wall_ms < self.last_wall", "False"),
    ("M08", "archive data budget ignored", "archive.py",
     'while self.data_bytes() + len(line) > self.budget["data"]:', "while False:"),
    ("M09", "mixed natures accepted in a report", "report.py", "if len(natures) > 1:", "if False:"),
    ("M10", "missing minutes hidden", "report.py",
     "missing = sorted(set(range(start, start + 86_400_000, 60_000)) - seen)", "missing = []"),
    ("M11", "quantile below 20 values", "timing.py", "if n < 20:", "if n < 1:"),
    ("M12", "session change not counted", "timing.py", "p.session_changes += 1", "pass"),
    ("M13", "duplicate minute archived", "archive.py", "minute <= self.last_minute", "minute < self.last_minute"),
    ("M14", "stale publication observed", "timing.py", "wall_ms - reading.published_ms > MAX_AGE_MS", "False"),
    ("M15", "B-03 book_ref not checked", "source.py",
     "\n                or not _reference_ok(row[\"book_ref\"], asset, venue)):", "):"),
    ("M16", "versions claimed complete after the first version", "timing.py",
     "p.versions_complete = False          # first version", "pass  # first version"),
    ("M17", "zero versions claimed complete for a pair never seen", "timing.py",
     '"complete": p.versions_complete and p.last_ref is not None,', '"complete": p.versions_complete,'),
    ("M18", "versions after a gap placed in the return minute (GPT-I1-02)", "timing.py",
     "if not p.broken and p.last_seen_ms // 60_000 * 60_000 == self.minute:", "if True:"),
    ("M19", "unobservable minute left complete (GPT-I1-02)", "timing.py",
     "                p.broken = True\n                p.versions_complete = False\n            return closed",
     "                p.broken = True\n            return closed"),
    ("M20", "report budget ignored (GPT-I1-04)", "archive.py", "if dir_bytes(reports) + new > budget:", "if False:"),
    ("M21", "seal budget ignored (GPT-I1-04)", "archive.py", "if _Out.written > room:", "if False:"),
    ("M22", "ledger budget ignored (GPT-I1-04)", "archive.py",
     'if used + len(line) > self.budget["ledger"]:', "if False:"),
]


def run_tests(python):
    r = subprocess.run([python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/meo_observatory"],
                       cwd=ROOT, capture_output=True, text=True)
    return r.returncode, (r.stdout.strip().splitlines() or [""])[-1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    base_rc, base_line = run_tests(sys.executable)
    if base_rc != 0:
        raise SystemExit("la suite de référence échoue : " + base_line)
    results = []
    for mid, label, name, old, new in MUTATIONS:
        path = ROOT / PKG / name
        original = path.read_bytes()
        text = original.decode()
        if text.count(old) != 1:
            raise SystemExit(f"{mid} : motif introuvable ou ambigu dans {name}")
        try:
            path.write_text(text.replace(old, new))
            rc, line = run_tests(sys.executable)
        finally:
            path.write_bytes(original)
        assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(original).digest()
        results.append({"id": mid, "mutation": label, "file": name, "detected": rc != 0, "last_line": line})
        print(mid, "DÉTECTÉE" if rc != 0 else "NON DÉTECTÉE", label)
    summary = {"reference": base_line, "detected": sum(r["detected"] for r in results), "total": len(results),
               "results": results}
    if a.out:
        a.out.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")
    return 0 if summary["detected"] == summary["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
