"""Route lecture seule des preuves d'invocation : vrai dépôt git, vrai exécuteur, aucun VPS."""
import json
import time

import pytest
from fastapi.testclient import TestClient
from invocation_bench import ZONE_MISSION, lock_content

from agent_bench.observation import executor as ex
from agent_bench.observation import invocation as inv
from observability.operator_api import agent_invocation_reader as air
from observability.operator_api import app as api

URL = "/api/operator/v1/agent-invocations/repository-cartographer"


@pytest.fixture()
def client(monkeypatch, genv):
    monkeypatch.setattr(air, "DEFAULT_REPORTS_PATH", genv.reports)
    # La mission de banc pointe sur le commit du checkout de banc : identité attendue ajustée.
    target = dict(air.TARGETS["repository-cartographer"], mission_id=genv.mission["mission_id"])
    monkeypatch.setitem(air.TARGETS, "repository-cartographer", target)
    return TestClient(api.app), genv


def test_targets_match_the_committed_zone_mission():
    m = json.loads(ZONE_MISSION.read_text(encoding="utf-8"))
    t = air.TARGETS["repository-cartographer"]
    assert t["mission_id"] == m["mission_id"]
    assert t["profile_blob_sha1"] == m["profile"]["blob_sha1"]


def test_unknown_agent_is_refused_with_no_store(client):
    c, _ = client
    r = c.get("/api/operator/v1/agent-invocations/sniper-engine")
    assert r.status_code == 404 and r.json() == {"error_code": "AGENT_NOT_ALLOWED"}
    assert r.headers["cache-control"] == "no-store"


def test_missing_reports_is_explicit_absence_and_gray(client):
    c, _ = client
    r = c.get(URL)
    body = r.json()
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert body["connection"] == "ABSENT" and body["activity"] == "INDETERMINE"
    assert body["display"]["light"] == "GRAY" and body["display"]["valid_until_utc"] is None
    assert body["read_only"] is True


def test_route_never_exposes_the_reports_path(client):
    c, genv = client
    ex.run_once(**genv.kwargs())
    r = c.get(URL)
    assert str(genv.root) not in r.text


def test_valid_terminal_invocation_waits_then_turns_late_and_is_never_refreshed(client):
    c, genv = client
    env, _ = ex.run_once(**genv.kwargs())
    body = c.get(URL).json()
    assert body["connection"] == "AVAILABLE"
    assert body["last_result"] == env["result_status"]
    # R-NEXT : une fin normale récente est une attente normale (BLUE), jamais une panne ni du vert.
    assert body["activity"] == "TERMINE" and body["display"]["light"] == "BLUE"
    assert body["display"]["label"] == "En attente · fin normale"
    assert body["cadence"]["period_s"] == 3600 and body["cadence"]["source"] == "de référence"
    assert body["last_activity_utc"] == env["ended_utc"]
    later = air.read_agent_invocation("repository-cartographer", reports=genv.reports,
                                      now_ts=inv.parse_utc(env["ended_utc"]) + 86400)
    assert later["last_activity_utc"] == env["ended_utc"]
    assert later["server_observed_at_utc"] != body["server_observed_at_utc"]
    assert later["display"]["light"] == "RED"
    assert later["display"]["label"].startswith("En retard · Inactif · fin normale")


def test_waiting_threshold_follows_the_applied_rhythm(client, monkeypatch, tmp_path):
    from observability.operator_api import agent_schedule as sch
    _, genv = client
    env, _ = ex.run_once(**genv.kwargs())
    ended = inv.parse_utc(env["ended_utc"])
    monkeypatch.setattr(sch, "SCHEDULE_ROOT", tmp_path)
    (tmp_path / "state").mkdir()
    state = tmp_path / "state" / "repository-cartographer.json"

    def at(rhythm, dt):
        state.write_text(json.dumps({"applied": rhythm}), encoding="ascii")
        return air.read_agent_invocation("repository-cartographer", reports=genv.reports, now_ts=ended + dt)

    assert air.late_after_s(600) == 900 and air.late_after_s(3600) == 4500
    assert at("10min", 899)["display"]["light"] == "BLUE"
    late = at("10min", 901)
    assert late["display"]["light"] == "RED" and late["display"]["label"].startswith("En retard")
    assert late["cadence"]["source"] == "appliquée"
    assert at("1h", 901)["display"]["light"] == "BLUE"
    off = at("off", 60)
    assert off["display"]["light"] == "RED" and off["display"]["label"] == "Inactif · fin normale"
    assert off["cadence"] == {"period_s": None, "source": "off", "late_after_utc": None}


def test_waiting_valid_until_never_passes_the_late_deadline(client):
    _, genv = client
    env, _ = ex.run_once(**genv.kwargs())
    ended = inv.parse_utc(env["ended_utc"])
    s = air.read_agent_invocation("repository-cartographer", reports=genv.reports, now_ts=ended + 4480)
    assert s["display"]["light"] == "BLUE"
    assert inv.parse_utc(s["display"]["valid_until_utc"]) == ended + 4500


def test_running_invocation_is_green_only_with_kernel_lock(client, holders):
    c, genv = client
    h = holders(genv.reports, lock_content(genv.mission["mission_id"], time.time()))
    body = c.get(URL).json()
    assert body["activity"] == "EN_COURS" and body["life_observed"] is True
    assert body["display"]["light"] == "GREEN"
    assert inv.parse_utc(body["display"]["valid_until_utc"]) <= time.time() + inv.DISPLAY_TTL_S + 1
    h.kill()
    body = c.get(URL).json()
    assert body["activity"] != "EN_COURS" and body["display"]["light"] != "GREEN"


def test_wrong_qualified_profile_is_invalid_gray(client, monkeypatch):
    c, genv = client
    ex.run_once(**genv.kwargs())
    target = dict(air.TARGETS["repository-cartographer"], profile_blob_sha1="0" * 40)
    monkeypatch.setitem(air.TARGETS, "repository-cartographer", target)
    body = c.get(URL).json()
    assert body["connection"] == "INVALID" and body["display"]["light"] == "GRAY"


def test_reader_crash_becomes_gray_unreadable(client, monkeypatch):
    c, _ = client

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(air.rd, "read_status", boom)
    body = c.get(URL).json()
    assert body["connection"] == "UNREADABLE" and body["display"]["light"] == "GRAY"


HIST = URL + "/history"


def test_history_absent_then_lists_each_report_newest_first(client):
    c, genv = client
    body = c.get(HIST).json()
    assert body["connection"] == "ABSENT" and body["total"] == 0 and body["items"] == []
    e1, _ = ex.run_once(**genv.kwargs())
    time.sleep(1.1)
    e2, _ = ex.run_once(**genv.kwargs())
    r = c.get(HIST)
    body = r.json()
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store" and body["read_only"] is True
    assert body["connection"] == "AVAILABLE" and body["total"] == 2
    assert [i["invocation_id"] for i in body["items"]] == [e2["invocation_id"], e1["invocation_id"]]
    it = body["items"][0]
    assert it["verdict"] == "VALID" and it["ended_utc"] == e2["ended_utc"]
    assert set(it["summary"]) == {"seen", "found", "not_concluded", "write_templates", "limits", "errors"}
    assert str(genv.root) not in r.text


def test_history_unknown_agent_404(client):
    c, _ = client
    r = c.get("/api/operator/v1/agent-invocations/sniper-engine/history")
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"


def test_failure_and_unattested_states_are_left_untouched():
    base = {"agent_id": "market-observer", "activity": "TERMINE", "connection": "AVAILABLE",
            "last_state": "FAILED", "last_activity_utc": "2026-12-04T00:00:00Z", "mission_overdue": False,
            "display": {"light": "RED", "label": "Inactif · échec", "reason": "x", "valid_until_utc": None}}
    now = inv.parse_utc("2026-12-04T00:01:00Z")
    assert air._with_waiting(dict(base), now)["display"]["label"] == "Inactif · échec"
    gray = dict(base, last_state="COMPLETED", connection="INVALID",
                display={"light": "GRAY", "label": "Non attesté", "reason": "x", "valid_until_utc": None})
    assert air._with_waiting(dict(gray), now)["display"]["light"] == "GRAY"
    ok = dict(base, last_state="COMPLETED",
              display={"light": "RED", "label": "Inactif · fin normale", "reason": "x", "valid_until_utc": None})
    out = air._with_waiting(dict(ok), now)
    assert out["display"]["light"] == "BLUE" and out["cadence"]["period_s"] == 600
