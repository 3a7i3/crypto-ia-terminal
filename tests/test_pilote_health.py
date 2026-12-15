"""STAB-1 : constat de santé du tick du Pilote, script de tick et santé de la chaîne MEO → Pilote."""
import re
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observability import pilote_health as ph
from observability.operator_api import app as api_app
from observability.operator_api import chain_health_reader as chain

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40


def run(started, status="OK", step="DONE", code=0, pairs=(32, 0)):
    return {"started_at": started, "ended_at": started[:-3] + "30Z", "status": status, "step": step,
            "exit_code": code, "code_sha": SHA, "pairs_ok": pairs[0], "pairs_failed": pairs[1]}


def test_record_tracks_last_ok_consecutive_failures_and_7_day_history():
    doc = ph.record(None, run("2026-12-01T10:02:00Z"))
    assert ph.valid(doc) and doc["last_ok_at"] == "2026-12-01T10:02:30Z" and doc["consecutive_failures"] == 0
    doc = ph.record(doc, run("2026-12-08T21:02:00Z", "FAIL", "TICK", 1))
    doc = ph.record(doc, run("2026-12-08T22:02:00Z", "FAIL", "VERIFY", 1))
    assert ph.valid(doc)
    assert doc["consecutive_failures"] == 2
    # Le passage du 1er décembre est sorti de la fenêtre de 7 jours, la dernière réussite reste connue.
    assert [r["started_at"] for r in doc["history"]] == ["2026-12-08T21:02:00Z", "2026-12-08T22:02:00Z"]
    assert doc["last_ok_at"] == "2026-12-01T10:02:30Z"
    doc = ph.record(doc, run("2026-12-08T23:02:00Z"))
    assert doc["consecutive_failures"] == 0 and doc["last_ok_at"] == "2026-12-08T23:02:30Z"


@pytest.mark.parametrize("bad", [
    {"status": "OK", "step": "TICK"},
    {"status": "OK", "exit_code": 1},
    {"status": "FAIL", "step": "DONE", "exit_code": 0},
    {"step": "DEPLOY"},
    {"code_sha": "main"},
    {"pairs_ok": -1},
    {"ended_at": "2026-12-08T22:01:00Z"},
])
def test_invalid_runs_are_refused(bad):
    with pytest.raises(ValueError):
        ph.record(None, {**run("2026-12-08T22:02:00Z"), **bad})


def test_cli_writes_atomically(tmp_path):
    out = subprocess.run([sys.executable, "-I", "observability/pilote_health.py", "record", "--pub", str(tmp_path),
                          "--status", "FAIL", "--step", "COLLECT", "--started", "2026-12-08T22:02:00Z",
                          "--exit-code", "3", "--code-sha", SHA, "--pairs-ok", "30", "--pairs-failed", "2"],
                         cwd=ROOT, capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    doc = json.loads((tmp_path / "pilote-health.json").read_text())
    assert ph.valid(doc) and doc["last_run"]["step"] == "COLLECT" and doc["last_run"]["pairs_failed"] == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == ["pilote-health.json"]


# --- script de tick (deploy/mdl_paper/mdl-paper-tick.sh) avec un faux moteur -------------------------------

FAKE_PY = """#!/bin/bash
# Faux interpréteur : imite mdl_collect universe (ligne MDL-UNIVERSE-OK au format réel, sans « / » final), paper tick et paper verify.
case "$*" in
  *mdl_collect\\ universe*) out=${@: -1}; d="$out/20261208T220201Z"; mkdir -p "$d"
     touch "$d/candles-kraken-xbtusdt-1.json" "$d/candles-kraken-ethusdt-1.json"
     echo "MDL-UNIVERSE-OK $d pairs=3 ok=2 failed=1"; exit ${FAIL_COLLECT:-0} ;;
  *paper\\ tick*) echo "TICK-OK"; [[ -n ${FAIL_TICK:-} ]] && { echo "KeyError: 'trade_id'" >&2; exit 1; }; exit 0 ;;
  *paper\\ verify*) echo "PAPER-VERIFY-OK"; exit ${FAIL_VERIFY:-0} ;;
  *paper\\ close-note*) while [[ $# -gt 0 ]]; do [[ $1 == --root ]] && r=$2; shift; done
     echo '{"schema":"paper-epoch-close/1"}' > "$r/epoch-close.json"; echo PAPER-CLOSE-NOTE-OK; exit 0 ;;
esac
exit 9
"""


@pytest.fixture
def machine(tmp_path):
    mdl, pub = tmp_path / "mdl", tmp_path / "pub"
    pub.mkdir()
    src = mdl / "src"
    src.mkdir(parents=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "clone", "-q", str(repo), str(src / sha[:12])], check=True)
    (mdl / "tick.env").write_text(f"TICK_SHA={sha}\nTICK_EPOCH=MDL-PAPER-03\n")
    fake = tmp_path / "python"
    fake.write_text(FAKE_PY)
    fake.chmod(0o755)
    env = {**os.environ, "CAT_MDL_HOME": str(mdl), "CAT_MDL_PY": str(fake), "CAT_PILOTE_PUB": str(pub),
           "CAT_PILOTE_HEALTH_PY": str(ROOT / "observability/pilote_health.py"), "CAT_MDL_MIN_FREE_MB": "1"}
    return env, pub, sha


def tick(env, **extra):
    return subprocess.run(["bash", str(ROOT / "deploy/mdl_paper/mdl-paper-tick.sh")], env={**env, **extra},
                          capture_output=True, text=True, check=False)


def health(pub):
    doc = json.loads((pub / "pilote-health.json").read_text())
    assert ph.valid(doc)
    return doc


def test_tick_success_records_ok_with_pairs(machine):
    env, pub, sha = machine
    out = tick(env)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "MDL-PAPER-TICK-OK" in out.stdout
    r = health(pub)["last_run"]
    assert (r["status"], r["step"], r["code_sha"], r["pairs_ok"], r["pairs_failed"]) == ("OK", "DONE", sha, 2, 1)


@pytest.mark.parametrize(("flag", "step"), [("FAIL_COLLECT", "COLLECT"), ("FAIL_TICK", "TICK"), ("FAIL_VERIFY", "VERIFY")])
def test_tick_failure_is_recorded_with_its_step_and_visible(machine, flag, step):
    env, pub, _ = machine
    tick(env)
    out = tick(env, **{flag: "1"})
    assert out.returncode != 0
    assert f"MDL-PAPER-TICK-FAIL étape={step}" in out.stdout
    doc = health(pub)
    assert (doc["last_run"]["status"], doc["last_run"]["step"], doc["consecutive_failures"]) == ("FAIL", step, 1)
    assert doc["last_ok_at"] is not None
    if flag == "FAIL_TICK":
        assert "KeyError" in out.stderr  # l'erreur n'est plus seulement dans console.log


def test_missing_tick_sha_fails_at_prepare(machine):
    env, pub, _ = machine
    (Path(env["CAT_MDL_HOME"]) / "tick.env").write_text("")
    assert tick(env).returncode != 0
    assert health(pub)["last_run"]["step"] == "PREPARE"


def test_epoch_comes_from_tick_env(machine):
    env, pub, sha = machine
    mdl = Path(env["CAT_MDL_HOME"])
    (mdl / "tick.env").write_text(f"TICK_SHA={sha}\nTICK_EPOCH=MDL-PAPER-04\n")
    assert tick(env).returncode == 0
    assert (mdl / "paper" / "MDL-PAPER-04").is_dir()
    assert not (mdl / "paper" / "MDL-PAPER-03").exists()
    (mdl / "tick.env").write_text(f"TICK_SHA={sha}\nTICK_EPOCH=../etc\n")
    assert tick(env).returncode != 0
    assert health(pub)["last_run"]["step"] == "PREPARE"


# --- audit sécurité des données 2026-12-10 : disque, vérification avant écriture, clôture, archive, purge ------

def test_tick_archives_the_candles_it_used_before_the_purge(machine):
    env, pub, _ = machine
    assert tick(env).returncode == 0
    arc = Path(env["CAT_MDL_HOME"]) / "archive/candles/20261208/20261208T220201Z.tar.gz"
    names = subprocess.run(["tar", "-tzf", str(arc)], capture_output=True, text=True, check=True).stdout
    assert "candles-kraken-xbtusdt-1.json" in names and "candles-kraken-ethusdt-1.json" in names
    raw = arc.read_bytes()
    assert tick(env).returncode == 0 and arc.read_bytes() == raw  # write-once


def test_disk_guard_stops_before_any_write(machine):
    env, pub, _ = machine
    out = tick(env, CAT_MDL_MIN_FREE_MB=str(10**12))
    assert out.returncode != 0 and "MDL-PAPER-TICK-FAIL étape=DISK" in out.stdout
    assert not (Path(env["CAT_MDL_HOME"]) / "paper").exists()


def test_inconsistent_epoch_is_never_written_over(machine):
    env, pub, _ = machine
    root = Path(env["CAT_MDL_HOME"]) / "paper/MDL-PAPER-03"
    root.mkdir(parents=True)
    (root / "ledger.jsonl").write_text("{}\n")
    out = tick(env, FAIL_VERIFY="1")
    assert "MDL-PAPER-TICK-FAIL étape=PRECHECK" in out.stdout
    assert "TICK-OK" not in out.stdout.replace("MDL-PAPER-TICK-OK", "")
    assert health(pub)["last_run"]["step"] == "PRECHECK"


def test_superseded_epochs_get_a_close_note_once(machine):
    env, pub, _ = machine
    paper = Path(env["CAT_MDL_HOME"]) / "paper"
    for name, book in (("MDL-PAPER-01", False), ("MDL-PAPER-02", True)):
        (paper / name).mkdir(parents=True)
        if book:
            (paper / name / "book.json").write_text("{}")
    assert tick(env).returncode == 0
    assert (paper / "MDL-PAPER-02/epoch-close.json").exists()
    assert not (paper / "MDL-PAPER-01/epoch-close.json").exists()
    assert not (paper / "MDL-PAPER-03/epoch-close.json").exists()
    (paper / "MDL-PAPER-02/epoch-close.json").write_text("garde")
    assert tick(env).returncode == 0
    assert (paper / "MDL-PAPER-02/epoch-close.json").read_text() == "garde"


def test_old_code_copies_are_purged_but_current_one_kept(machine):
    env, pub, sha = machine
    src = Path(env["CAT_MDL_HOME"]) / "src"
    cur = src / sha[:12]
    os.utime(cur, (1, 1))  # la copie courante est la plus ancienne : elle doit rester quand même
    for i, name in enumerate(("aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc", "dddddddddddd")):
        (src / name).mkdir()
        os.utime(src / name, (1000 + i, 1000 + i))
    assert tick(env).returncode == 0
    assert sorted(p.name for p in src.iterdir()) == sorted([sha[:12], "cccccccccccc", "dddddddddddd"])


def test_archive_states_runs_from_the_pinned_code_copy(machine, tmp_path):
    env, _, sha = machine
    script = ROOT / "deploy/mdl_paper/mdl-archive-states.sh"
    mdl = Path(env["CAT_MDL_HOME"])
    out = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, check=False)
    assert out.returncode != 0 and "mdl_collect.py" in out.stderr  # la copie de test n'a pas le collecteur
    (mdl / "tick.env").write_text(f"TICK_SHA={'0' * 40}\nTICK_EPOCH=MDL-PAPER-03\n")
    out = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, check=False)
    assert out.returncode != 0 and "ARRÊT" in out.stdout


# --- santé de la chaîne ---------------------------------------------------------------------------------------

class Res:
    def __init__(self, ok, snapshot=None, error_code=None):
        self.ok, self.snapshot, self.error_code = ok, snapshot, error_code


class Reader:
    def __init__(self, res):
        self.res = res

    def read(self):
        return self.res


NOW = 1796767200.0  # 2026-12-08T22:00:00Z


def iso(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


@pytest.fixture
def chain_files(tmp_path, monkeypatch):
    files = {"overview": tmp_path / "overview.json", "states": tmp_path / "index.json",
             "pilote_state": tmp_path / "pilote-state.json", "pilote_health": tmp_path / "pilote-health.json"}
    for key, env in (("overview", "CHAIN_MEO_OVERVIEW_PATH"), ("states", "CHAIN_MEO_STATES_INDEX"),
                     ("pilote_state", "CHAIN_PILOTE_STATE_PATH"), ("pilote_health", "CHAIN_PILOTE_HEALTH_PATH")):
        monkeypatch.setenv(env, str(files[key]))
    files["overview"].write_text(json.dumps({"schema": "meo-spot-overview/1", "received_ms": int((NOW - 30) * 1000)}))
    files["states"].write_text(json.dumps({"schema": "meo-market-states-index/1",
                                           "entries": [{"bucket_start_ms": int((NOW - 600) * 1000)}]}))
    files["pilote_state"].write_text(json.dumps({
        "schema": "pilote-state/1", "written_ms": int((NOW - 3600) * 1000), "paper_epoch_id": "MDL-PAPER-03",
        "meo_status": "VERIFIED", "capital": {"drawdown_pct": 0.4, "max_drawdown_pct": 1.2}}))
    doc = ph.record(None, run(iso(NOW - 2 * 3600 + 120)))
    doc = ph.record(doc, run(iso(NOW - 3600 + 120), "FAIL", "TICK", 1))
    ph.write(doc, tmp_path)
    return files


def readers(pub_ok=True, live_state="RECEIVING"):
    pub = Reader(Res(True, {"generated_at": iso(NOW - 300), "originals": [1, 2, 3]}) if pub_ok
                 else Res(False, error_code="MEO_PUBLICATIONS_MISSING"))
    live = Reader(Res(True, {"generated_at": iso(NOW - 1), "state": live_state,
                             "state_reason": None if live_state == "RECEIVING" else "SILENT"}))
    def hosts():
        return ({"hosts": [{"host": "agents", "status": "FRESH", "snapshot": {"filesystems": [
            {"mount": "/", "usage_alert": True}]}}]}, None)
    return pub, live, hosts


def test_each_link_has_its_own_state_and_no_global_verdict(chain_files):
    doc = chain.read_chain(*readers(), now_fn=lambda: NOW)
    links = {x["key"]: x for x in doc["links"]}
    assert [x["key"] for x in doc["links"]] == ["meo_btc", "meo_live", "meo_overview", "meo_states",
                                                "pilote_tick", "pilote_state", "disks"]
    assert links["meo_btc"]["status"] == "OK" and links["meo_btc"]["age_s"] == 300
    assert links["meo_live"]["status"] == "OK"
    assert links["meo_overview"]["status"] == "OK"
    assert links["meo_states"]["status"] == "OK"
    assert links["pilote_tick"]["status"] == "DOWN" and "TICK" in links["pilote_tick"]["detail"]
    assert links["pilote_state"]["status"] == "OK"
    assert links["disks"]["status"] == "LATE" and "agents /" in links["disks"]["detail"]
    assert "overall" not in doc and "status" not in doc
    s = doc["stability"]
    assert (s["drawdown_pct"], s["max_drawdown_pct"]) == (0.4, 1.2)
    assert s["ticks_24h"] == {"ok": 1, "failed": 1} and s["consecutive_failures"] == 1
    assert s["last_failure"]["step"] == "TICK"


def test_missing_and_late_sources_are_explicit(chain_files):
    chain_files["pilote_health"].unlink()
    chain_files["overview"].unlink()
    chain_files["pilote_state"].write_text(json.dumps({"schema": "pilote-state/1",
                                                       "written_ms": int((NOW - 2 * 3600) * 1000)}))
    doc = chain.read_chain(*readers(pub_ok=False, live_state="INTERRUPTED"), now_fn=lambda: NOW)
    links = {x["key"]: x["status"] for x in doc["links"]}
    assert links == {"meo_btc": "DOWN", "meo_live": "LATE", "meo_overview": "DOWN", "meo_states": "OK",
                     "pilote_tick": "UNKNOWN", "pilote_state": "LATE", "disks": "LATE"}
    assert doc["stability"]["ticks_24h"] is None and doc["stability"]["drawdown_pct"] is None


def test_route_is_get_only_and_never_writes(chain_files):
    before = {p: p.stat().st_mtime_ns for p in chain_files.values() if p.exists()}
    client = TestClient(api_app.app)
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/api/operator/v1/chain-health").status_code == 405
    res = client.get("/api/operator/v1/chain-health")
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert res.json()["schema"] == "cat.operator.chain-health/1"
    assert res.json()["boot_ms"] is None or res.json()["boot_ms"] > 0
    assert {p: p.stat().st_mtime_ns for p in chain_files.values() if p.exists()} == before


def test_installer_cron_filter_survives_an_empty_result(tmp_path):
    """Régression 2026-12-08 : grep -v sans ligne restante (code 1) arrêtait install.sh sous pipefail."""
    line = next(x for x in (ROOT / "deploy/mdl_paper/install.sh").read_text().splitlines()
                if x.startswith("{ grep -v") and "crontab -u $U -" in x)
    saved = tmp_path / "saved"
    saved.write_text("7 * * * * python3 /h/mdl/mdl_collect.py archive-states --dst x\n"
                     "2 * * * * bash /h/mdl/mdl-paper-tick.sh >> /h/paper.log 2>&1\n")
    out = tmp_path / "out"
    script = (f'set -euo pipefail\ncrontab() {{ cat > "{out}"; }}\nU=x; MDL={tmp_path}; STAMP=s\n'
              f'cp "{saved}" "$MDL/crontab.avant-timers-$STAMP"\n{line}\necho SUITE')
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert r.returncode == 0 and "SUITE" in r.stdout, r.stderr
    assert out.read_text() == ""


def _archive_py(tmp_path, code):
    p = tmp_path / "archive-python"
    p.write_text(f'#!/bin/bash\necho "$*" > "{tmp_path}/archive.args"\necho MDL-ARCHIVE-OK copied=1\nexit {code}\n')
    p.chmod(0o755)
    return p


def test_tick_copies_meo_states_just_before_compute(machine, tmp_path):
    """MKT-01B option A2 : la copie des états scellés précède le calcul, dans le même tick."""
    env, pub, _ = machine
    out = tick(env, CAT_MDL_ARCHIVE_PY=str(_archive_py(tmp_path, 0)))
    assert out.returncode == 0, out.stdout + out.stderr
    assert "archive-states" in (tmp_path / "archive.args").read_text()
    assert "MDL-ARCHIVE-STEP-OK" in out.stdout
    assert out.stdout.index("MDL-ARCHIVE-STEP-OK") < out.stdout.index("MDL-PAPER-TICK-OK")
    assert health(pub)["last_run"]["status"] == "OK"


def test_tick_archive_failure_does_not_block_tick(machine, tmp_path):
    env, pub, _ = machine
    out = tick(env, CAT_MDL_ARCHIVE_PY=str(_archive_py(tmp_path, 3)))
    assert out.returncode == 0, out.stdout + out.stderr
    assert "MDL-ARCHIVE-STEP-FAIL code=3" in out.stdout
    assert health(pub)["last_run"]["status"] == "OK"


def test_tick_script_only_uses_declared_health_steps():
    """Un arrêt pendant une étape inconnue de pilote-health rendrait la santé non écrite (refus du schéma)."""
    steps = set(re.findall(r"\bSTEP=([A-Z]+)", (ROOT / "deploy/mdl_paper/mdl-paper-tick.sh").read_text()))
    assert steps and steps <= set(ph.STEPS), steps - set(ph.STEPS)
