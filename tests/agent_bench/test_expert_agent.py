"""Expert Agent (MOC-EXPERT-01) : règles pures, invocation sur de vrais cycles scellés, lecteur API."""
import copy
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from agent_bench.observation import executor as ex
from agent_bench.observation import expert_agent as ea
from agent_bench.observation import invocation as inv
from agent_bench.observation import runtime_observer as ro

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "docs/agents/observation/examples"
MISSION = json.loads((EXAMPLES / "expert_agent_mission.json").read_text(encoding="utf-8"))
MARKET = json.loads((EXAMPLES / "market_observer_mission.json").read_text(encoding="utf-8"))
MARKET_T = next(t for t in MISSION["targets"] if t["agent_id"] == "market-observer")


def git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, text=True).stdout.strip()


# --- Mission et cohérence avec le lecteur API ------------------------------------------------------

def test_mission_is_sealed_and_targets_the_three_production_agents():
    ea.validate_mission(MISSION)
    assert MISSION["mission_id"] == ea.mission_id_of(MISSION)
    assert [t["agent_id"] for t in MISSION["targets"]] == ["market-observer", "data-provenance-auditor",
                                                           "repository-cartographer"]
    assert MISSION["profile"]["blob_sha1"] == git(REPO, "hash-object", MISSION["profile"]["source_path"])
    for bad in ({"reports": "/srv/abs"}, {"reports": "../x"}, {"agent_id": "expert-agent"}, {"rhythm_s": 5}):
        m = copy.deepcopy(MISSION)
        m["targets"][0].update(bad)
        m["mission_id"] = ea.mission_id_of(m)
        with pytest.raises(ex.Refused):
            ea.validate_mission(m)
    m = copy.deepcopy(MISSION)
    m["budget"]["max_reviews_per_run"] = 999
    with pytest.raises(ex.Refused):
        ea.validate_mission(m)  # mission_id non recalculé, et budget hors borne


def test_api_reader_identity_matches_mission_and_agent_targets():
    from observability.operator_api import agent_invocation_reader as air
    from observability.operator_api import expert_review_reader as er
    assert er.EXPERT["mission_id"] == MISSION["mission_id"]
    assert er.EXPERT["profile_blob_sha1"] == MISSION["profile"]["blob_sha1"]
    assert set(er.REVIEWED_AGENTS) - {er.MEO_TARGET} == {t["agent_id"] for t in MISSION["targets"]}
    for t in MISSION["targets"]:
        a = air.TARGETS[t["agent_id"]]
        assert (a["runner_id"], a["profile_blob_sha1"]) == (t["runner_id"], t["profile_blob_sha1"])
        assert er.review_mission_id(t["agent_id"]) == ea.review_mission_id(MISSION["mission_id"], t["agent_id"])


# --- Règles pures ------------------------------------------------------------------------------------

def cyc(name_ts, *, status="COMPLETE", state="COMPLETED", findings=(), unknowns=(), metrics=None,
        validation="VALID", mission="a" * 64):
    started = f"{name_ts[:4]}-{name_ts[4:6]}-{name_ts[6:8]}T{name_ts[9:11]}:{name_ts[11:13]}:{name_ts[13:15]}Z"
    content = {"status": status, "findings": list(findings), "unknowns": list(unknowns), "metrics": metrics or {}}
    env = {"state": state, "result_status": status if state == "COMPLETED" else None, "started_utc": started,
           "ended_utc": started, "interruption_reason": None if state == "COMPLETED" else "boom",
           "report_sha256": "r" * 64, "report": {"content": content} if state == "COMPLETED" else None}
    return {"file": f"{name_ts}_{'0' * 32}.json", "mission_id": mission, "invocation_id": "0" * 32,
            "envelope_sha256": "e" * 64, "validation": validation, "validation_reason": "ok", "env": env}


T = MARKET_T  # rythme 600 s


def test_clean_cycle_on_time_is_ras():
    r = ea.review_cycle(cyc("20261206T120000Z"), cyc("20261206T115000Z"), [], T)
    assert r["verdict"] == "RAS" and r["gap_s"] == 600
    assert {x["rule"]: x["outcome"] for x in r["rules"]}["E2"] == "OK"


def test_late_cycle_is_to_watch():
    r = ea.review_cycle(cyc("20261206T130000Z"), cyc("20261206T120000Z"), [], T)
    assert r["verdict"] == "A_SURVEILLER" and r["gap_s"] == 3600 and r["late_after_s"] == 900


def test_new_finding_then_known_then_resolved():
    warn = {"code": "ROW_STALE", "severity": "WARN", "source": "scanner_rows", "claim": "lignes anciennes"}
    note = {"code": "FLAG_MULTI_PATH", "claim": "flag lu sur 2 chemins"}  # cartographe : sans gravité
    p0, p1 = cyc("20261206T114000Z"), cyc("20261206T115000Z", findings=[note])
    r = ea.review_cycle(p1, p0, [], T)
    assert r["verdict"] == "A_SURVEILLER" and [f["code"] for f in r["findings"]["new"]] == ["FLAG_MULTI_PATH"]
    p2 = cyc("20261206T120000Z", findings=[note])
    r = ea.review_cycle(p2, p1, [p0], T)
    assert r["verdict"] == "RAS" and r["findings"]["known"][0]["cycles"] == 2  # constat sans gravité connu : mentionné
    p3 = cyc("20261206T121000Z", findings=[warn])
    r = ea.review_cycle(p3, p2, [p1, p0], T)
    assert r["verdict"] == "A_SURVEILLER" and r["findings"]["resolved"] == [{"key": "FLAG_MULTI_PATH",
                                                                              "code": "FLAG_MULTI_PATH"}]


def test_alert_finding_or_failed_run_or_broken_seal_is_anomaly():
    alert = {"code": "MARKET_SNAPSHOT_FRESHNESS", "severity": "ALERT", "source": "operator_market", "claim": "x"}
    prev = cyc("20261206T115000Z", findings=[alert])
    assert ea.review_cycle(cyc("20261206T120000Z", findings=[alert]), prev, [], T)["verdict"] == "ANOMALIE"
    assert ea.review_cycle(cyc("20261206T120000Z", state="TIMEOUT"), prev, [], T)["verdict"] == "ANOMALIE"
    assert ea.review_cycle(cyc("20261206T120000Z", status="BLOCKED"), prev, [], T)["verdict"] == "ANOMALIE"
    bad = cyc("20261206T120000Z", validation="INVALID")
    r = ea.review_cycle(bad, prev, [], T)
    assert r["verdict"] == "ANOMALIE" and r["findings"]["new"] == []  # rien n'est tiré d'une preuve invalide


def test_unknowns_stay_unknown_new_ones_are_to_watch():
    u = {"code": "SOURCE_UNREADABLE", "source": "operator_market", "reason": "HTTP 503"}
    p0 = cyc("20261206T115000Z", status="PARTIAL")
    r = ea.review_cycle(cyc("20261206T120000Z", status="PARTIAL", unknowns=[u]), p0, [], T)
    assert r["verdict"] == "A_SURVEILLER" and r["unknowns"]["new"] == ["SOURCE_UNREADABLE@operator_market"]
    p1 = cyc("20261206T120000Z", status="PARTIAL", unknowns=[u])
    r = ea.review_cycle(cyc("20261206T121000Z", status="PARTIAL", unknowns=[u]), p1, [p0], T)
    assert r["verdict"] == "RAS" and r["unknowns"]["known"] == ["SOURCE_UNREADABLE@operator_market"]
    r = ea.review_cycle(cyc("20261206T121000Z", status="PARTIAL"), cyc("20261206T120000Z"), [], T)
    assert r["verdict"] == "A_SURVEILLER"  # COMPLETE → PARTIAL


def test_metrics_are_copied_as_is_and_shape_errors_are_indeterminate():
    a = cyc("20261206T115000Z", metrics={"rows": 12, "live_ratio": 1.0, "nested": {"x": 1}})
    b = cyc("20261206T120000Z", metrics={"rows": 11, "live_ratio": 1.0})
    r = ea.review_cycle(b, a, [], T)
    assert r["metrics_changed"] == [{"key": "rows", "previous": 12, "current": 11}] and r["verdict"] == "RAS"
    odd = cyc("20261206T120000Z")
    del odd["env"]["report"]["content"]["findings"]
    assert ea.review_cycle(odd, a, [], T)["verdict"] == "INDETERMINE"


def test_plan_reviews_first_pass_takes_only_the_latest_then_only_newer():
    cycles = [(f"2026120{d}T000000Z_{'0' * 32}.json", "m") for d in range(1, 5)]
    assert ea.plan_reviews(cycles, None, 20) == [3]
    assert ea.plan_reviews(cycles, cycles[1][0], 20) == [2, 3]
    assert ea.plan_reviews(cycles, cycles[3][0], 20) == []
    assert ea.plan_reviews([], None, 20) == []


# --- Invocation réelle sur des cycles scellés du Market Observer -------------------------------------

@pytest.fixture()
def bench(tmp_path):
    co = tmp_path / "checkout"
    rels = [f"agent_bench/observation/{p.name}" for p in (REPO / "agent_bench/observation").glob("*.py")] \
        + ["agent_bench/__init__.py", MARKET["profile"]["source_path"], MISSION["profile"]["source_path"]]
    for rel in rels:
        (co / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, co / rel)
    git(co.parent, "init", "-q", "-b", "main", str(co))
    git(co, "add", "-A")
    git(co, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "code")
    root = tmp_path / "srv"
    (root / MARKET_T["reports"]).mkdir(parents=True)
    (tmp_path / "expert").mkdir()
    return co, git(co, "rev-parse", "HEAD"), root, tmp_path / "expert"


def market_cycle(co, sha, root, clock):
    from tests.agent_bench.test_obs_agent_market_observer import health, resp

    def fetcher(port, path):
        sid = next(s["id"] for s in MARKET["sources"] if s["path"] == path and s["port"] == port)
        h = health()
        h["collector"]["last_success_ms"] = str(int(clock() * 1000) - 5000)
        return resp(h=h)[sid]
    env, name = ro.run_once(mission=MARKET, checkout=co, reports=root / MARKET_T["reports"],
                            runner_id="obs-market-ro-01", code_sha=sha, fetcher=fetcher, clock=clock)
    return name


def run_expert(co, sha, root, reports, clock=time.time):
    return ea.run_once(mission=MISSION, checkout=co, sources_root=root, reports=reports,
                       runner_id="obs-expert-ro-01", code_sha=sha, clock=clock)


def test_expert_reviews_each_new_cycle_once_and_publishes_valid_envelopes(bench, monkeypatch):
    co, sha, root, reports = bench
    t0 = time.time() - 3000
    n1 = market_cycle(co, sha, root, lambda: t0)
    n2 = market_cycle(co, sha, root, lambda: t0 + 600)
    pub, skipped = run_expert(co, sha, root, reports)
    assert [p["reviewed"] for p in pub] == [n2]  # premier passage : le dernier cycle seul
    assert {s["agent_id"] for s in skipped} == {"data-provenance-auditor", "repository-cartographer"}
    assert run_expert(co, sha, root, reports)[0] == []  # idempotent
    n3 = market_cycle(co, sha, root, lambda: t0 + 1200)
    n4 = market_cycle(co, sha, root, lambda: t0 + 2400)  # 20 min après : en retard
    pub, _ = run_expert(co, sha, root, reports)
    assert [p["reviewed"] for p in pub] == [n3, n4] and n1 < n2
    rmid = ea.review_mission_id(MISSION["mission_id"], "market-observer")
    files = sorted((reports / "runs" / rmid).iterdir())
    assert len(files) == 3
    envs = [json.loads(f.read_text()) for f in files]
    for env in envs:
        assert inv.validate_envelope(env, agent_id="expert-agent", runner_id="obs-expert-ro-01", mission_id=rmid,
                                     now_ts=time.time() + 5,
                                     expected_profile_blob=MISSION["profile"]["blob_sha1"]) == ("VALID", "ok")
        assert "agent_bench/observation/expert_agent.py" in env["verification"]["executed_modules"]
    by_reviewed = {e["report"]["content"]["review"]["reviewed"]["file"]: e["report"]["content"]["review"] for e in envs}
    assert by_reviewed[n4]["gap_s"] == 1200 and by_reviewed[n4]["verdict"] in ("A_SURVEILLER", "ANOMALIE")
    assert by_reviewed[n3]["previous"]["file"] == n2

    # Lecteur API sur les mêmes dossiers.
    from fastapi.testclient import TestClient

    from observability.operator_api import agent_invocation_reader as air
    from observability.operator_api import app as api
    from observability.operator_api import expert_review_reader as er
    monkeypatch.setattr(er, "EXPERT_REPORTS_PATH", reports)
    monkeypatch.setattr(air, "MARKET_REPORTS_PATH", root / MARKET_T["reports"])
    c = TestClient(api.app)
    body = c.get("/api/operator/v1/agent-invocations/market-observer/expert-reviews").json()
    assert body["connection"] == "AVAILABLE" and body["total"] == 3 and body["pending_cycles"] == 0
    assert [i["verdict"] for i in body["items"]] == ["VALID"] * 3
    assert body["items"][0]["summary"]["reviewed"]["file"] == n4 and body["items"][0]["summary"]["lecture"]
    assert c.get("/api/operator/v1/agent-invocations/expert-agent/expert-reviews").status_code == 404
    assert c.post("/api/operator/v1/agent-invocations/market-observer/expert-reviews").status_code == 405
    absent = c.get("/api/operator/v1/agent-invocations/repository-cartographer/expert-reviews").json()
    assert absent["connection"] == "ABSENT" and absent["total"] == 0 and absent["items"] == []

    # Un avis altéré reste visible comme invalide, jamais comme un avis.
    f = files[-1]
    env = json.loads(f.read_text())
    env["report"]["content"]["review"]["verdict"] = "RAS"
    f.write_text(json.dumps(env))
    body = c.get("/api/operator/v1/agent-invocations/market-observer/expert-reviews").json()
    assert body["items"][0]["verdict"] == "INVALID" and body["items"][0]["summary"] is None


def test_tampered_agent_cycle_is_reviewed_as_anomaly(bench):
    co, sha, root, reports = bench
    t0 = time.time() - 1000
    market_cycle(co, sha, root, lambda: t0)
    run_expert(co, sha, root, reports)
    n2 = market_cycle(co, sha, root, lambda: t0 + 600)
    p = root / MARKET_T["reports"] / "runs" / MARKET["mission_id"] / n2
    env = json.loads(p.read_text())
    env["report"]["content"]["status"] = "COMPLETE" if env["report"]["content"]["status"] != "COMPLETE" else "PARTIAL"
    p.write_text(json.dumps(env))
    pub, _ = run_expert(co, sha, root, reports)
    assert pub == [{"agent_id": "market-observer", "file": pub[0]["file"], "reviewed": n2, "verdict": "ANOMALIE"}]


def test_symlinked_agent_folder_is_never_followed(bench, tmp_path):
    co, sha, root, reports = bench
    t0 = time.time() - 1000
    market_cycle(co, sha, root, lambda: t0)
    real = root / MARKET_T["reports"]
    moved = tmp_path / "elsewhere"
    real.rename(moved)
    os.symlink(moved, real)
    pub, skipped = run_expert(co, sha, root, reports)
    assert pub == [] and any(s["agent_id"] == "market-observer" for s in skipped)


def test_expert_refuses_a_modified_checkout_before_locking(bench):
    co, sha, root, reports = bench
    (co / MISSION["profile"]["source_path"]).write_text("modifié\n")
    with pytest.raises(ex.Refused) as e:
        run_expert(co, sha, root, reports)
    assert e.value.code == "PROFILE_MODIFIED" and not (reports / "locks").exists()
