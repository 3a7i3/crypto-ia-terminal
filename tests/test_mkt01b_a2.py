"""MKT-01B-A2-R1 : qualification de l'archivage intégré au tick (A01 statuts, A02 archive précédente,
A03 causalité, A04 concurrence avec la minuterie historique de HH:07). Isolation : répertoires temporaires."""

from __future__ import annotations

import json
import multiprocessing as mp
import signal
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

import pytest

from research.decision_lab import inputs
from research.decision_lab.collect import mdl_collect

ROOT = Path(__file__).resolve().parents[1]
B = 300_000  # tranche MEO
T = 1_765_792_800_000  # 2025-12-15T10:00:00Z : as_of du tick de 10:02
COLLECT_LAG = 11_000  # réel : reçu 10,6 à 11,3 s après le début de tranche (62/62 états de l'extrait du 15/12)


def _seal(root: Path, bucket: int, received: int | None = None, level="CALME"):
    from observability.meo_spot_overview import seal_state

    root.mkdir(parents=True, exist_ok=True)
    return seal_state(root, {"received_ms": received if received is not None else bucket + COLLECT_LAG,
                             "catalogue": {}, "aligned": True, "source_errors": [], "coverage": {},
                             "receipt_skew_ms": 10, "state": {"level": level, "sentence": "x"}, "rows": []})


def _case_for(states_dir: Path):
    load = inputs.load_meo_states(states_dir)
    return inputs._meo_at(load.states, T), load


def _ledger(p: Path):
    return [json.loads(x) for x in (p / "ledger.jsonl").read_text().splitlines() if x.strip()]


# ---------------------------------------------------------------- A01 : statuts d'actualisation distincts


def test_a01_statuses_are_distinct(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    assert mdl_collect.cmd_archive(src, dst)["status"] == "SOURCE_ABSENT"
    _seal(src, T - 2 * B)
    assert mdl_collect.cmd_archive(src, dst)["status"] == "OK"
    assert mdl_collect.cmd_archive(src, dst)["status"] == "UP_TO_DATE"
    e = _seal(src, T - B)
    (src / e["file"]).write_text("{}")  # empreinte fausse
    st = mdl_collect.cmd_archive(src, dst)
    assert (st["status"], st["sha_mismatch"], st["copied"]) == ("INTEGRITY_ERROR", 1, 0)
    e2 = _seal(src, T)
    (src / e2["file"]).unlink()  # registre sans fichier
    st = mdl_collect.cmd_archive(src, dst)
    assert st["status"] == "INTEGRITY_ERROR" and st["missing"] == 1  # l'intégrité prime sur la copie partielle
    (src / e["file"]).unlink()
    assert mdl_collect.cmd_archive(src, dst)["status"] == "PARTIAL"


def test_a01_cli_strict_exit_codes_and_compatible_line(tmp_path):
    cli = [sys.executable, "-I", str(ROOT / "research/decision_lab/collect/mdl_collect.py"), "archive-states"]
    src, dst = tmp_path / "src", tmp_path / "dst"
    run = lambda *a: subprocess.run([*cli, "--src", str(src), "--dst", str(dst), *a], capture_output=True, text=True)
    r = run()  # sans --strict (minuterie HH:07 installée) : code 0 inchangé, mais le statut est écrit
    assert r.returncode == 0 and r.stdout.startswith("MDL-ARCHIVE-DEGRADED status=SOURCE_ABSENT")
    r = run("--strict")
    assert r.returncode == 3
    _seal(src, T - B)
    r = run("--strict")
    assert r.returncode == 0 and r.stdout.startswith("MDL-ARCHIVE-OK status=OK")
    assert "latest_bucket_start_ms" in r.stdout


# ---------------------------------------------------------------- A02 : l'archive précédente après un échec


def _fresh(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    for b in (T - 3 * B, T - 2 * B, T - B):
        _seal(src, b)
    assert mdl_collect.cmd_archive(src, dst)["status"] == "OK"
    return src, dst


def test_a02_empty_archive_gives_unknown(tmp_path):
    dst = tmp_path / "dst"
    dst.mkdir()
    st, load = _case_for(dst)
    assert st is None and not load.states


def test_a02_previous_valid_archive_is_used_when_refresh_fails(tmp_path):
    src, dst = _fresh(tmp_path)
    (src / "ledger.jsonl").unlink()  # actualisation suivante : SOURCE_ABSENT
    assert mdl_collect.cmd_archive(src, dst)["status"] == "SOURCE_ABSENT"
    st, _ = _case_for(dst)  # le contexte reste admissible : la tranche 09:55 est déjà dans l'archive
    assert st is not None and st.bucket_start_ms == T - B


def test_a02_previous_stale_archive_gives_unknown(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _seal(src, T - 4 * B)  # fin 09:45 : 900 s > 600 s
    mdl_collect.cmd_archive(src, dst)
    st, load = _case_for(dst)
    assert st is None and len(load.states) == 1  # échec de rafraîchissement ≠ contexte : ici UNKNOWN par l'âge


def test_a02_partially_corrupted_archive_falls_back(tmp_path):
    _, dst = _fresh(tmp_path)
    last = max(dst.glob("*/meo-market-state-*.json"))
    last.write_text(last.read_text().replace("CALME", "AGITE"))
    st, load = _case_for(dst)
    assert list(load.rejected.values()) == ["SHA_MISMATCH"] and st.bucket_start_ms == T - 2 * B


def test_a02_interrupted_copy_is_repaired_and_torn_ledger_line_is_visible(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _seal(src, T - 2 * B)
    mdl_collect.cmd_archive(src, dst)
    e = _seal(src, T - B)
    (dst / e["file"]).parent.mkdir(parents=True, exist_ok=True)
    (dst / e["file"]).write_text('{"tronqu')  # fichier copié à moitié, ligne de ledger jamais écrite
    with (dst / "ledger.jsonl").open("a") as fh:
        fh.write('{"bucket_start_ms": 1')  # ligne tronquée par l'interruption
    st, load = _case_for(dst)  # avant réparation : la tranche 09:55 n'est pas dans le ledger → repli sur 09:50
    assert st.bucket_start_ms == T - 2 * B and "LEDGER_LINE_INVALID" in load.rejected.values()
    r = mdl_collect.cmd_archive(src, dst)
    assert (r["status"], r["repaired"], r["copied"], r["ledger_invalid_lines"]) == ("INTEGRITY_ERROR", 1, 1, 1)
    assert list((dst / ".quarantine").iterdir())  # la copie fautive est gardée, jamais effacée
    st, load = _case_for(dst)
    assert st.bucket_start_ms == T - B
    assert list(load.rejected.values()) == ["LEDGER_LINE_INVALID"]  # la ligne tronquée reste visible


def test_a02_wrong_source_fingerprint_never_reaches_archive(tmp_path):
    src, dst = _fresh(tmp_path)
    e = _seal(src, T)
    (src / e["file"]).write_text("{}")
    assert mdl_collect.cmd_archive(src, dst)["sha_mismatch"] == 1
    assert e["file"] not in {x["file"] for x in _ledger(dst)}


def _dup(dst: Path, bucket: int):
    lines = (dst / "ledger.jsonl").read_text().splitlines()
    e = next(json.loads(x) for x in lines if json.loads(x)["bucket_start_ms"] == bucket)
    orig = dst / e["file"]
    doc = json.loads(orig.read_text())
    doc["state"]["level"] = "AGITE"
    data = json.dumps(doc).encode()
    twin = orig.with_name(orig.stem + "-v2.json")
    twin.write_bytes(data)
    v2 = dict(e, file=str(Path(e["file"]).with_name(twin.name)), sha256=sha256(data).hexdigest())
    (dst / "ledger.jsonl").write_text("\n".join([*lines, json.dumps(v2)]) + "\n")


def test_a02_duplicate_with_admissible_fallback(tmp_path):
    _, dst = _fresh(tmp_path)
    _dup(dst, T - B)
    st, load = _case_for(dst)
    assert st.bucket_start_ms == T - 2 * B and sorted(set(load.rejected.values())) == ["DUPLICATE_BUCKET"]


def test_a02_duplicate_without_admissible_fallback(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _seal(src, T - 4 * B)  # trop vieille
    _seal(src, T - B)
    mdl_collect.cmd_archive(src, dst)
    _dup(dst, T - B)
    st, load = _case_for(dst)
    assert st is None and list(load.rejected.values()).count("DUPLICATE_BUCKET") == 2


# ---------------------------------------------------------------- A03 : causalité


def test_a03_tick_at_1002_uses_bucket_received_before_as_of(tmp_path):
    """Tranche 10:00 publiée à 10:00:12 et copiée à 10:02 : jamais utilisée pour as_of=10:00.
    L'état retenu est la tranche 09:55, reçue à 09:55:11, publiée avant T et copiée avant le calcul (D=10:02)."""
    src, dst = tmp_path / "src", tmp_path / "dst"
    for b in (T - 2 * B, T - B, T):  # 09:50, 09:55, 10:00 (cette dernière scellée à 10:00:11)
        _seal(src, b)
    copy_ms = T + 120_000  # A2 : copie dans le tick de 10:02
    mdl_collect.cmd_archive(src, dst, now_ms=copy_ms)
    st, _ = _case_for(dst)
    assert st.bucket_start_ms == T - B
    received = st.doc["received_ms"]
    archived = next(x["archived_ms"] for x in _ledger(dst) if x["bucket_start_ms"] == st.bucket_start_ms)
    assert received == T - B + COLLECT_LAG < T  # information antérieure à as_of
    assert archived == copy_ms  # disponible dans l'archive avant le calcul de 10:02
    assert all(x["archived_ms"] == copy_ms for x in _ledger(dst))  # la tranche 10:00 copiée, jamais admise


def test_a03_state_received_after_as_of_is_never_admitted(tmp_path):
    src = tmp_path / "src"
    # état anormal : reçu après T alors que sa tranche finit avant T (horloge, rejeu mal construit)
    e = _seal(src, T - B, received=T - B + COLLECT_LAG)
    doc = json.loads((src / e["file"]).read_text())
    doc["received_ms"] = T + 1
    from research.decision_lab.inputs import SealedState

    assert inputs._meo_at([SealedState(T - B, e["file"], e["sha256"], doc)], T) is None


# ---------------------------------------------------------------- A04 : concurrence tick / minuterie HH:07


def _worker(src, dst, q):
    q.put(mdl_collect.cmd_archive(Path(src), Path(dst)))


def test_a04_concurrent_archives_write_each_line_once(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    for i in range(60):
        _seal(src, T - (60 - i) * B)
    ctx = mp.get_context("fork")
    q = ctx.Queue()
    ps = [ctx.Process(target=_worker, args=(str(src), str(dst), q)) for _ in range(4)]
    for p in ps:
        p.start()
    for p in ps:
        p.join(60)
    res = [q.get(timeout=5) for _ in ps]
    assert sum(r["copied"] for r in res) == 60  # chaque état copié une seule fois au total
    led = _ledger(dst)
    assert len(led) == len({x["file"] for x in led}) == 60
    load = inputs.load_meo_states(dst)
    assert len(load.states) == 60 and not load.rejected


def test_a04_lock_held_gives_locked_status(tmp_path):
    import fcntl

    src, dst = tmp_path / "src", tmp_path / "dst"
    _seal(src, T - B)
    dst.mkdir()
    with (dst / ".archive.lock").open("a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        st = mdl_collect.cmd_archive(src, dst, lock_timeout_s=0.3)
    assert st["status"] == "LOCKED" and not (dst / "ledger.jsonl").exists()
    assert mdl_collect.cmd_archive(src, dst)["status"] == "OK"  # reprise idempotente


def test_a04_killed_archive_then_rerun_is_consistent(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    for i in range(300):
        _seal(src, T - (300 - i) * B)
    cli = [sys.executable, "-I", str(ROOT / "research/decision_lab/collect/mdl_collect.py"), "archive-states",
           "--src", str(src), "--dst", str(dst)]
    for delay in (0.05, 0.1, 0.15):
        p = subprocess.Popen(cli, stdout=subprocess.DEVNULL)
        time.sleep(delay)
        p.send_signal(signal.SIGKILL)
        p.wait()
    r = subprocess.run([*cli, "--strict"], capture_output=True, text=True)
    assert r.returncode in (0, 4, 5), r.stdout  # 4/5 seulement si l'interruption a laissé une trace
    again = mdl_collect.cmd_archive(src, dst)
    assert again["copied"] == 0 and again["already"] == 300
    led = _ledger(dst)
    assert len({x["file"] for x in led}) == 300 == len(led)
    load = inputs.load_meo_states(dst)
    assert len(load.states) == 300
    assert set(load.rejected.values()) <= {"LEDGER_LINE_INVALID"}
