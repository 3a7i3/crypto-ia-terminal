"""RADAR-OPT-01 R3.1.1 : FAIL > NON_CONCLUANT > OK, quoi qu'il arrive aux journaux. Vrais fichiers, vraies pannes d'accès."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from observability.scanner_radar import bars_proofs

ROOT = Path(bars_proofs.__file__).resolve().parents[2]
DAY = 86_400_000
LINE = {"selected": ["A"], "compared": ["A"], "full_rebuild": [], "skipped": [], "divergent": [], "shortcut": 1, "max_unproven": 1}


def write(folder: Path, days=3, passes=2, bad=None) -> None:
    """Journal écrit par le vrai code, un fichier par jour. ``bad`` : numéro de la passe qui diverge, sans fichier de preuve."""
    journal, number = bars_proofs.Journal(folder / "notes"), 0
    for day in range(days):
        for _ in range(passes):
            number += 1
            assert journal.open(day * DAY + number, folder / "live" / ".journal", {"rules": "R"})
            line = {**LINE, "divergent": ["A"]} if number == bad else LINE
            if number == bad:
                journal.add({"kind": "divergence", "symbol": "A"})
            journal.add({"kind": "end", **line, "verdict": bars_proofs.pass_verdict(line)})


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "live").mkdir()
    return tmp_path


def judge(folder, passes=6) -> dict:
    return bars_proofs.judge(folder / "notes", folder / "live", passes, "R")


def files(folder) -> list:
    return sorted((folder / "notes").glob("incremental-*"))


def spoil(path: Path) -> None:
    path.unlink()
    path.mkdir()  # lecture refusée même à l'administrateur


def test_the_witness_is_ok(folder):
    write(folder)
    assert len(files(folder)) == 3 and judge(folder)["verdict"] == "OK"


def test_the_case_found_by_the_review(folder):
    (folder / "notes" / "divergence-x.avant").write_bytes(b"")
    (folder / "notes" / "incremental-2.jsonl").mkdir()
    found = judge(folder, 1)
    assert found["verdict"] == "FAIL" and found["fail"] and "incremental-2.jsonl (IsADirectoryError)" in found["doubt"][0]


@pytest.mark.parametrize("place", [0, 1, 2])
def test_one_unreadable_journal_is_a_doubt_and_hides_nothing(folder, place):
    write(folder)
    spoil(files(folder)[place])
    found = judge(folder)
    assert found["verdict"] == "NON_CONCLUANT" and found["fail"] == [] and found["passes"] == 4
    (folder / "notes" / "divergence-A-1.avant").write_bytes(b"")
    assert judge(folder)["verdict"] == "FAIL"


@pytest.mark.parametrize("place", [0, 1, 2])
@pytest.mark.parametrize("bad", [1, 3, 6])
def test_a_divergence_in_another_journal_survives(folder, place, bad):
    write(folder, bad=bad)
    lost = (bad - 1) // 2 == place
    spoil(files(folder)[place])
    found = judge(folder)
    assert found["verdict"] == ("NON_CONCLUANT" if lost else "FAIL") and any("illisible" in d for d in found["doubt"])


@pytest.mark.parametrize("junk", [b"{", b"\xff\xfe", b"null", b"[1]", b"{}", b"[" * 100_000, b'{"kind":"end","n":1}', b"\x00" * 50])
def test_a_divergence_followed_by_a_corrupt_line(folder, junk):
    write(folder, bad=2)
    path = files(folder)[0]
    rows = [r for r in path.read_bytes().split(b"\n") if r]
    place = next(i for i, r in enumerate(rows) if b'"kind":"divergence"' in r)
    path.write_bytes(b"\n".join([*rows[: place + 1], junk]) + b"\n")
    found = judge(folder)
    assert found["verdict"] == "FAIL" and any("illisible" in d for d in found["doubt"])


@pytest.mark.parametrize("harm", ["n", "schema", "prev"])
def test_a_divergence_line_without_a_field_is_still_a_divergence(folder, harm):
    write(folder, bad=2)
    path = files(folder)[0]
    rows = [json.loads(r) for r in path.read_bytes().split(b"\n") if r]
    told = next(r for r in rows if r["kind"] == "divergence")
    del told[harm]
    path.write_bytes(json.dumps(told).encode() + b"\n")
    assert judge(folder)["verdict"] == "FAIL"


@pytest.mark.parametrize("kind", ["divergence", "end"])
def test_a_torn_line_that_still_tells_a_divergence(folder, kind):
    write(folder, bad=2)
    path = files(folder)[0]
    row = next(r for r in path.read_bytes().split(b"\n") if b'"kind":"%s"' % kind.encode() in r and (b'"divergent":["' in r or kind == "divergence"))
    path.write_bytes(row[: row.index(b'"divergent":["') + 16] if kind == "end" else row[:-10])
    assert judge(folder)["verdict"] == "FAIL"


def test_a_torn_healthy_line_is_only_a_doubt(folder):
    write(folder)
    path = files(folder)[2]
    path.write_bytes(path.read_bytes()[:-30])
    assert judge(folder)["verdict"] == "NON_CONCLUANT"


def test_a_lonely_proof_without_any_journal(folder):
    assert judge(folder, 0)["verdict"] == "NON_CONCLUANT"
    (folder / "notes" / "divergence-A-1.avant").write_bytes(b"")
    assert judge(folder, 0)["verdict"] == "FAIL"


@pytest.mark.parametrize("which", ["notes", "live"])
@pytest.mark.parametrize("how", ["fichier", "absent"])
def test_a_folder_replaced_by_a_file_or_gone(folder, which, how):
    write(folder)
    shutil.rmtree(folder / which)
    if how == "fichier":
        (folder / which).write_bytes(b"")
    assert judge(folder)["verdict"] == "NON_CONCLUANT"
    if which == "notes":
        (folder / "live" / bars_proofs.LOST).write_bytes(b"")
    else:
        (folder / "notes" / "divergence-A-1.avant").write_bytes(b"")
    assert judge(folder)["verdict"] == "FAIL"


@pytest.mark.parametrize("target", ["notes", "live", "journal"])
@pytest.mark.parametrize("known", [False, True])
def test_permissions_removed(folder, target, known):
    """Jugé par un compte ordinaire : l'administrateur lirait quand même."""
    write(folder)
    if known:
        (folder / ("live" if target == "notes" else "notes") / (bars_proofs.LOST if target == "notes" else "divergence-A-1.avant")).write_bytes(b"")
    path = files(folder)[1] if target == "journal" else folder / target
    path.chmod(0)
    child = os.fork()
    if child == 0:
        try:
            if os.geteuid() == 0:
                for up in folder.parents:  # le dossier d'essai n'est ouvert qu'à l'administrateur
                    if up != Path("/") and not up.stat().st_mode & 1:
                        up.chmod(0o711)
                folder.chmod(0o755)
                os.setgid(65534)
                os.setuid(65534)
            os._exit({"OK": 10, "FAIL": 11, "NON_CONCLUANT": 13}[judge(folder)["verdict"]])
        except BaseException:
            os._exit(99)
    code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    path.chmod(0o700)
    assert code == (11 if known else 13)


def test_everything_at_once(folder):
    write(folder, bad=5)
    spoil(files(folder)[0])
    path = files(folder)[1]
    path.write_bytes(path.read_bytes()[:-30] + b"\n{}\n")
    shutil.rmtree(folder / "live")
    found = judge(folder, 99)
    assert found["verdict"] == "FAIL" and len(found["doubt"]) >= 5
    command = [sys.executable, "-m", "observability.scanner_radar.bars_proofs", str(folder / "notes"), "--candles", str(folder / "live"), "--passes", "99"]
    assert subprocess.run(command, cwd=ROOT, capture_output=True).returncode == 1


def test_a_strange_time_does_not_stop_the_verdict(folder):
    write(folder, bad=5)
    path = files(folder)[0]
    path.write_bytes(path.read_bytes().replace(b'"at_ms":1,', b'"at_ms":"x",'))
    assert judge(folder)["verdict"] == "FAIL"
