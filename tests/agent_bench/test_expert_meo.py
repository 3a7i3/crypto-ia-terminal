"""É5 V4 : Expert Agent, périmètre 2 — un avis déterministe par tranche MEO publiée (règles M1–M5)."""
import copy
import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from agent_bench.observation import executor as ex
from agent_bench.observation import expert_agent as ea
from agent_bench.observation import invocation as inv
from agent_bench.observation import meo_feed_pull as mp
from observability.meo_btc import report as rp
from tests.meo_btc.test_observers import W0, fixture

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "docs/agents/observation/examples"
MEO = json.loads((EXAMPLES / "expert_agent_meo_mission.json").read_text(encoding="utf-8"))
BASE = json.loads((EXAMPLES / "expert_agent_mission.json").read_text(encoding="utf-8"))
TARGET = MEO["targets"][0]
RUNNER = "obs-expert-meo-ro-01"


def git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, text=True).stdout.strip()


def slice_pubs(sid, *, failure=None, drop=(), without_facts=False, reason_codes=("PROBATION",)):
    report, reading = fixture()
    reading = copy.deepcopy(reading)
    reading["quality"]["reason_codes"] = list(reason_codes)
    pubs = rp.build(slice_id=sid, published_ns=W0, synthetic=False,
                    capture={"status": "STOPPED" if failure else "COMPLETED", "frames": 9},
                    reading=None if failure else reading, memory={"reading_sha256": "r"}, failure=failure,
                    report=None if failure else report)
    out = []
    for p in pubs:
        if p["report_id"][-3:] in drop:
            continue
        if without_facts:
            p.pop("facts", None)
        out.append(rp.canonical(p).decode())
    return out


def feed(*originals, kind="HISTORICAL"):
    return {"schema": "cat.meo.publication-feed/0.1", "generated_at": "2026-12-06T22:00:00Z",
            "evidence_kind": kind, "retention_days": 7, "originals": [o for group in originals for o in group]}


def review(feed_doc, sid, prev_sid=None):
    slices, seen = ea.meo_slices(feed_doc)
    return ea.review_meo_slice(sid, slices[sid], prev_sid, slices.get(prev_sid), seen, TARGET)


S1, S2, S3 = "20261206T120000Z", "20261206T121500Z", "20261206T131500Z"


# --- Mission -----------------------------------------------------------------------------------------

def test_meo_mission_is_sealed_shares_the_expert_profile_and_matches_the_api_reader():
    from observability.operator_api import expert_review_reader as er
    ea.validate_mission(MEO)
    assert MEO["domain"] == "MEO_PUBLICATION_REVIEW" and MEO["profile"] == BASE["profile"]
    assert TARGET == {"agent_id": "meo-btc", "expected_observers": ["A01", "A02", "A03", "A04", "A05", "A06"],
                      "feed": "meo-feed/feed.json", "rhythm_s": 900}
    assert er.EXPERT_MEO["mission_id"] == MEO["mission_id"] and er.MEO_TARGET == "meo-btc"
    assert er.review_mission_id("meo-btc") == ea.review_mission_id(MEO["mission_id"], "meo-btc")
    for bad in ({"feed": "/abs"}, {"feed": "../x"}, {"expected_observers": ["A01"]},
                {"expected_observers": ["A06", "A01"]}, {"expected_observers": ["A07", "A06"]}, {"extra": 1}):
        m = copy.deepcopy(MEO)
        m["targets"][0].update(bad)
        m["mission_id"] = ea.mission_id_of(m)
        with pytest.raises(ex.Refused):
            ea.validate_mission(m)


# --- Règles pures ------------------------------------------------------------------------------------

def test_complete_slice_on_time_is_ras_and_says_nothing_about_the_market():
    doc = feed(slice_pubs(S1), slice_pubs(S2))
    rv = review(doc, S2, S1)
    assert rv["verdict"] == "RAS", rv["rules"]
    assert [r["rule"] for r in rv["rules"]] == ["M1", "M2", "M3", "M4", "M5"]
    assert rv["gap_s"] == 900 and rv["reviewed"]["observers"] == ["A01", "A02", "A03", "A04", "A05", "A06"]
    assert len(rv["reviewed"]["publications_sha256"]) == 6
    text = json.dumps(rv, ensure_ascii=False)
    for word in ("100.75", "102.25", "prix", "hausse", "baisse", "achat", "vente"):
        assert word not in text


def test_missing_observer_is_anomaly_only_if_it_was_published_before():
    doc = feed(slice_pubs(S1, drop=("A05",)))
    rv = review(doc, S1)
    m2 = next(r for r in rv["rules"] if r["rule"] == "M2")
    assert m2["outcome"] == "INFO" and "pas encore installé" in m2["text"] and rv["verdict"] == "RAS"
    doc = feed(slice_pubs(S1), slice_pubs(S2, drop=("A05",)))
    rv = review(doc, S2, S1)
    assert rv["verdict"] == "ANOMALIE" and "A05" in rv["lecture"][1]


def test_unread_slice_late_slice_and_new_quality_reason_are_to_watch():
    rv = review(feed(slice_pubs(S1), slice_pubs(S2, failure="CAPTURE_STOPPED")), S2, S1)
    assert rv["verdict"] == "A_SURVEILLER" and rv["reviewed"]["result_status"] == "NOT_READ"
    rv = review(feed(slice_pubs(S2), slice_pubs(S3)), S3, S2)
    assert rv["gap_s"] == 3600 and rv["verdict"] == "A_SURVEILLER"
    rv = review(feed(slice_pubs(S1), slice_pubs(S2, reason_codes=("PROBATION", "NEW_REASON"))), S2, S1)
    assert rv["verdict"] == "A_SURVEILLER" and any("NEW_REASON" in x for x in rv["lecture"])


def test_tampered_or_conflicting_publications_are_anomaly():
    pubs = slice_pubs(S1)
    a = json.loads(pubs[0])
    a["nature"] = "FICTIVE"
    rv = review(feed([json.dumps(a)] + pubs[1:]), S1)
    assert rv["verdict"] == "ANOMALIE"
    b = json.loads(pubs[0])
    b["content"]["body"] += " modifié"
    rv = review(feed(pubs, [json.dumps(b)]), S1)
    assert rv["verdict"] == "ANOMALIE" and "deux fois" in rv["rules"][0]["text"]


def test_publications_without_facts_are_indeterminate_and_unknowns_stay_unknown():
    rv = review(feed(slice_pubs(S1, without_facts=True)), S1)
    assert rv["verdict"] == "INDETERMINE"
    # É4: an undeterminable slice is never read as "conforme" (nit seen on the first review, 2026-12-07).
    assert not any("conforme" in line for line in rv["lecture"])
    assert rv["lecture"][1].startswith("Tranche non qualifiable : A06 sans facts lisibles")
    rv = review(feed(slice_pubs(S1, without_facts=True), slice_pubs(S2, without_facts=True)), S2, S1)
    assert rv["verdict"] == "INDETERMINE" and not any("conforme" in line for line in rv["lecture"])
    rv = review(feed(slice_pubs(S1)), S1)
    assert "A01:WINDOW_NOT_COVERED" in rv["unknowns"]["new"]
    m5 = next(r for r in rv["rules"] if r["rule"] == "M5")
    assert m5["outcome"] == "INFO" and "UNKNOWN, pas 0" in m5["text"]


def test_0_1_publications_are_ignored():
    legacy = json.dumps({"schema_version": "cat.meo.expert-publication/0.1", "report_id": "MEO-BTC-20261206T124741Z",
                         "producer": {"kind": "EXPERT_AGENT", "id": "x"}, "nature": "REAL"})
    slices, _ = ea.meo_slices(feed([legacy], slice_pubs(S1)))
    assert list(slices) == [S1]


# --- Invocation réelle -------------------------------------------------------------------------------

@pytest.fixture()
def bench(tmp_path):
    co = tmp_path / "checkout"
    rels = [f"agent_bench/observation/{p.name}" for p in (REPO / "agent_bench/observation").glob("*.py")] \
        + ["agent_bench/__init__.py", MEO["profile"]["source_path"]]
    for rel in rels:
        (co / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, co / rel)
    git(co.parent, "init", "-q", "-b", "main", str(co))
    git(co, "add", "-A")
    git(co, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "code")
    root = tmp_path / "srv"
    (root / "meo-feed").mkdir(parents=True)
    (tmp_path / "expert").mkdir()
    return co, git(co, "rev-parse", "HEAD"), root, tmp_path / "expert"


def put(root, doc):
    (root / "meo-feed" / "feed.json").write_text(json.dumps(doc))


def run(co, sha, root, reports):
    return ea.run_once(mission=MEO, checkout=co, sources_root=root, reports=reports, runner_id=RUNNER, code_sha=sha)


def test_expert_reviews_each_new_slice_once_and_the_api_serves_them(bench, monkeypatch, tmp_path):
    co, sha, root, reports = bench
    assert run(co, sha, root, reports) == ([], [{"agent_id": "meo-btc", "reason": "ABSENT"}])
    put(root, feed(slice_pubs(S1), slice_pubs(S2)))
    pub, skipped = run(co, sha, root, reports)
    assert [p["reviewed"] for p in pub] == [S2] and skipped == []  # premier passage : la dernière tranche seule
    assert run(co, sha, root, reports)[0] == []
    put(root, feed(slice_pubs(S1), slice_pubs(S2), slice_pubs(S3)))
    pub, _ = run(co, sha, root, reports)
    assert pub == [{"agent_id": "meo-btc", "file": pub[0]["file"], "reviewed": S3, "verdict": "A_SURVEILLER"}]
    rmid = ea.review_mission_id(MEO["mission_id"], "meo-btc")
    files = sorted((reports / "runs" / rmid).iterdir())
    for f in files:
        env = json.loads(f.read_text())
        assert inv.validate_envelope(env, agent_id="expert-agent", runner_id=RUNNER, mission_id=rmid,
                                     now_ts=time.time() + 5,
                                     expected_profile_blob=MEO["profile"]["blob_sha1"]) == ("VALID", "ok")
        assert env["report"]["content"]["domain"] == "MEO_PUBLICATION_REVIEW"

    from fastapi.testclient import TestClient

    from observability.operator_api import app as api
    from observability.operator_api import expert_review_reader as er
    monkeypatch.setattr(er, "EXPERT_REPORTS_PATH", reports)
    served = tmp_path / "served-feed.json"
    served.write_text(json.dumps(feed(slice_pubs(S1), slice_pubs(S2), slice_pubs(S3))))
    monkeypatch.setenv("OPERATOR_MEO_PUBLICATIONS_PATH", str(served))
    c = TestClient(api.app)
    body = c.get("/api/operator/v1/agent-invocations/meo-btc/expert-reviews").json()
    assert body["connection"] == "AVAILABLE" and body["total"] == 2 and body["pending_cycles"] == 0
    assert [i["verdict"] for i in body["items"]] == ["VALID", "VALID"]
    assert body["items"][0]["summary"]["reviewed"]["file"] == S3
    assert body["items"][0]["summary"]["verdict"] == "A_SURVEILLER"
    assert c.post("/api/operator/v1/agent-invocations/meo-btc/expert-reviews").status_code == 405
    # Les avis du périmètre 1 ne sont pas mélangés à ceux de MEO.
    other = c.get("/api/operator/v1/agent-invocations/market-observer/expert-reviews").json()
    assert other["connection"] == "ABSENT"


def test_synthetic_or_unreadable_feed_is_skipped_never_reviewed(bench):
    co, sha, root, reports = bench
    put(root, feed(slice_pubs(S1), kind="SYNTHETIC"))
    pub, skipped = run(co, sha, root, reports)
    assert pub == [] and skipped[0]["reason"] == "FEED_NOT_HISTORICAL"
    (root / "meo-feed" / "feed.json").write_text("{")
    pub, skipped = run(co, sha, root, reports)
    assert pub == [] and skipped and skipped[0]["agent_id"] == "meo-btc"


# --- Transport GET (VM agents) -----------------------------------------------------------------------

def test_pull_keeps_the_previous_copy_when_the_feed_is_invalid(tmp_path, capsys):
    dest = tmp_path / "meo-feed"
    dest.mkdir()
    good = json.dumps(feed(slice_pubs(S1))).encode()
    assert mp.main(["--dest", str(dest)], fetcher=lambda _u: good) == 0
    assert (dest / "feed.json").read_bytes() == good and oct((dest / "feed.json").stat().st_mode & 0o777) == "0o640"
    for bad in (b"{", json.dumps(feed(slice_pubs(S2), kind="SYNTHETIC")).encode(), b'{"schema": 1}'):
        assert mp.main(["--dest", str(dest)], fetcher=lambda _u, b=bad: b) == 2
        assert (dest / "feed.json").read_bytes() == good
    assert [p.name for p in dest.iterdir()] == ["feed.json"]

    def down(_u):
        raise OSError("connection refused")
    assert mp.main(["--dest", str(dest)], fetcher=down) == 2
    assert "KEPT_PREVIOUS" in capsys.readouterr().out.splitlines()[-1]


def test_operator_relay_lets_only_get_on_the_exact_meo_feed_path_through():
    import http.client
    import http.server
    import importlib.util
    import threading

    spec = importlib.util.spec_from_file_location("relay", REPO / "deploy/agents_vm/operator/cat-market-relay.py")
    relay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relay)
    up_port, paths = relay.ROUTES[18090]
    assert paths == {"/api/operator/v1/market", "/api/operator/v1/meo/publications", "/api/operator/v1/chain-health"}

    class Up(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Up)
    front = http.server.ThreadingHTTPServer(("127.0.0.1", 0), relay.handler_for(up.server_address[1], paths))
    for s in (up, front):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        def call(method, path):
            c = http.client.HTTPConnection("127.0.0.1", front.server_address[1], timeout=5)
            c.request(method, path)
            r = c.getresponse()
            r.read()
            return r.status
        assert call("GET", "/api/operator/v1/meo/publications") == 200
        assert call("GET", "/api/operator/v1/meo/live") == 403
        assert call("GET", "/api/operator/v1/meo/publications?x=1") == 403
        assert call("POST", "/api/operator/v1/meo/publications") == 405
    finally:
        up.shutdown()
        front.shutdown()
