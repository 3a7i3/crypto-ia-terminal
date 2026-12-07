"""Rythme des agents en lecture seule : la route POST de rythme est retirée (décision 2026-12-04).

L'API lit seulement l'état publié dans ``state/`` ; aucune route ne mutait plus rien.
"""
import calendar
import os
import time

import pytest
from fastapi.testclient import TestClient

from observability.operator_api import agent_schedule as sch
from observability.operator_api import app as api

URL = "/api/operator/v1/agent-invocations/repository-cartographer/schedule"
WHO = "operator@example.test"
TOKEN = "ab" * 32
H = {"x-cat-operator": "schedule", "x-cat-operator-identity": WHO, "x-cat-relay-token": TOKEN,
     "content-type": "application/json"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    (tmp_path / "requests").mkdir()
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(sch, "SCHEDULE_ROOT", tmp_path)
    monkeypatch.delenv("AGENT_SCHEDULE_ALLOW_TEST", raising=False)
    monkeypatch.setenv("CAT_OPERATOR_LOGINS", f"{WHO},second@example.test")
    tok = tmp_path / "relay.token"
    tok.write_text(TOKEN + "\n")
    os.chmod(tok, 0o640)
    monkeypatch.setenv("CAT_RELAY_TOKEN_FILE", str(tok))
    sch.reset_memory()
    yield TestClient(api.app), tmp_path
    sch.reset_memory()


def test_get_is_read_only_and_explicit(env):
    c, _ = env
    b = c.get(URL).json()
    assert b["requested"] is None and b["applied"] is None and b["allowed"] == []
    assert b["writable"] is False and b["reason"] == "aucun état appliqué publié"


@pytest.mark.parametrize("agent", ["repository-cartographer", "data-provenance-auditor", "market-observer"])
def test_post_schedule_is_gone_for_every_agent(env, agent):
    c, d = env
    r = c.post(f"/api/operator/v1/agent-invocations/{agent}/schedule", content=b'{"rhythm":"10min"}', headers=H)
    assert r.status_code == 405
    assert not list((d / "requests").iterdir()) and not list((d / "state").iterdir())


def test_no_route_mutates():
    mut = [(r.path, sorted(r.methods & {"POST", "PUT", "PATCH", "DELETE"}))
           for r in api.app.routes if (getattr(r, "methods", None) or set()) & {"POST", "PUT", "PATCH", "DELETE"}]
    assert mut == []


def test_operator_identity_route(env, monkeypatch):
    c, _ = env
    u = "/api/operator/v1/operator-identity"
    ok = {"x-cat-operator-identity": WHO, "x-cat-relay-token": TOKEN}
    assert c.get(u, headers=ok).json() == {"identity": WHO, "authorized": True, "reason": None}
    assert c.get(u, headers={"x-cat-operator-identity": WHO}).json()["reason"] == "RELAY_TOKEN_INVALID"
    assert c.get(u).json()["authorized"] is False


def test_state_symlink_is_not_followed(env, tmp_path_factory):
    c, d = env
    secret = tmp_path_factory.mktemp("outside") / "secret.json"
    secret.write_text('{"applied":"1h"}')
    os.symlink(secret, d / "state" / "repository-cartographer.json")
    b = c.get(URL).json()
    assert b["applied"] is None and b["connection"] == "UNREADABLE"


def test_applied_status_is_read_back(env):
    c, d = env
    (d / "state" / "repository-cartographer.json").write_text(
        '{"applied":"1h","applied_utc":"2026-11-22T07:00:00Z","next_utc":"2026-11-22T08:00:00Z"}')
    b = c.get(URL).json()
    assert b["applied"] == "1h" and b["next_utc"].endswith(":00:00Z")


def test_next_slot_follows_the_clock_after_each_pass(tmp_path):
    (tmp_path / "state").mkdir()
    st = tmp_path / "state" / "repository-cartographer.json"
    st.write_text('{"applied":"10min","applied_utc":"2026-11-22T08:24:00Z","next_utc":"2026-11-22T08:30:00Z"}')

    def at(s):
        return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))

    rs = sch.read_schedule
    assert rs("repository-cartographer", root=tmp_path, now_ts=at("2026-11-22T08:24:10Z"))["next_utc"] == "2026-11-22T08:30:00Z"
    assert rs("repository-cartographer", root=tmp_path, now_ts=at("2026-11-22T08:30:01Z"))["next_utc"] == "2026-11-22T08:40:00Z"
    st.write_text('{"applied":"1h"}')
    assert rs("repository-cartographer", root=tmp_path, now_ts=at("2026-11-22T09:20:00Z"))["next_utc"] == "2026-11-22T10:00:00Z"
    st.write_text('{"applied":"off","next_utc":"2026-11-22T10:00:00Z"}')
    assert rs("repository-cartographer", root=tmp_path)["next_utc"] is None
