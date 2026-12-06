"""MEO-BTC-01: sealed slice -> MEO-04 memory -> deterministic report -> feed -> GET route (synthetic venue only)."""

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observability.meo_btc import report as rp
from observability.meo_btc import slice as sl
from observability.operator_api import app as api_app
from observability.operator_api.meo_publications_reader import MeoPublicationsReader, check_feed

T0 = 1_796_550_000_000_000_000  # 2026-12-06T... UTC, fixed


@pytest.fixture
def base(tmp_path):
    b = tmp_path / "meo"
    b.mkdir(mode=0o755)
    return b


def clock(*values):
    it = iter(values)
    return lambda: next(it)


def ledger(b):
    return [json.loads(line) for line in (b / "ledger.jsonl").read_text().splitlines()]


def test_synthetic_slice_end_to_end(base):
    entry = sl.run_slice(base, synthetic=True, now_ns=clock(T0, T0 + 2_000_000_000))
    assert entry["failure"] is None and entry["capture"]["status"] == "COMPLETED"
    assert entry["memory"]["result"] == "IMPORTED" and entry["memory"]["knowledge_seq"] == 1
    day = entry["slice_id"][:8]
    assert (base / "memory" / day / "meo-memory-root.json").is_file()
    assert oct((base / "captures").stat().st_mode & 0o777) == "0o700"
    feed = json.loads((base / "publications" / "feed.json").read_text())
    check_feed(feed)
    assert feed["evidence_kind"] == "SYNTHETIC" and feed["retention_days"] == 7
    pubs = {json.loads(o)["report_id"]: json.loads(o) for o in feed["originals"]}
    assert sorted(pubs) == ["MEO-BTC-" + entry["slice_id"] + "-" + a for a in ("A01", "A02", "A04", "A06")]
    for raw in feed["originals"]:
        pub = json.loads(raw)
        assert pub["schema_version"] == "cat.meo.expert-publication/0.2" and pub["slice_id"] == entry["slice_id"]
        assert pub["producer"]["kind"] == "OBSERVER" and "EXPERT" not in json.dumps(pub["producer"])
        assert pub["nature"] == "FICTIVE" and pub["content"]["body"].startswith("Rapport fictif.")
        assert any("HISTORICAL, jamais LIVE" in x for x in pub["limitations"])
        assert rp.canonical(pub).decode() == raw
    assert ledger(base)[-1]["publications"] == entry["publications"] and len(entry["publications"]) == 4


def test_report_leaves_out_snapshot_windows_and_keeps_exact_values():
    w = {"start_ns": "1795834200000000000", "end_ns": "1795834500000000000", "status": "COVERED",
         "trade_count": 7, "volume_base": "0.03171528", "buy_volume": "0.02531154", "sell_volume": "0.00640374",
         "unknown_volume": "0", "price_first": "59948.0", "price_last": "59977.7", "price_change": "29.7",
         "delta": "0.01890780", "delta_status": "EXACT", "alignment": "ALIGNED", "alignment_reason": None,
         "exclusion_reason": None}
    pre = {**w, "start_ns": "1795833900000000000", "end_ns": "1795834200000000000", "trade_count": 31,
           "exclusion_reason": "OVERLAPS_SUBSCRIPTION"}
    reading = {"schema": "meo-03-reading/0.1", "windows": [pre, w], "first_desalignment": None,
               "quality": {"state": "DEGRADED", "reason_codes": ["PROBATION"]}, "admission": {"instrument_admission": "PROBATION"},
               "rule": {"id": "DESALIGN-1", "version": "1"}, "time_basis": "UNATTESTED", "limits": ["L"]}
    report = {"windows": [], "trade_coverage": {}, "transport_continuity": {}, "ledger": {}}
    pubs = rp.build(slice_id="S", published_ns=T0, synthetic=False, capture={"status": "COMPLETED", "frames": 3},
                    reading=reading, memory={"reading_sha256": "r", "result": "IMPORTED"}, failure=None, report=report)
    pub = next(p for p in pubs if p["report_id"] == "MEO-BTC-S-A02")
    assert pub["producer"] == {"kind": "OBSERVER", "id": "A02 Flux transactionnel", "method": "DESALIGN-1 v1",
                               "family": "FLOW", "reporter": "meo-btc-rapporteur-deterministe/2"}
    body = pub["content"]["body"]
    assert pub["nature"] == "REAL" and not body.startswith("Rapport fictif.")
    assert "31 trades" not in body and "7 trades" in body
    assert "volume 0.03171528 BTC" in body and "(+29.7)" in body and "delta +0.01890780 BTC" in body
    assert "prix et flux dans le même sens" in body
    assert pub["analysis_period"]["start_at"].endswith(":00Z") and pub["limitations"][0] == "L"


def test_failure_is_published_not_hidden(base, monkeypatch):
    def refuse(_members, _reading):
        raise sl.mc.MemoryRefusal(sl.mc.PROOF_CORRUPT, "TEST")
    monkeypatch.setattr(sl.me, "verify_capture", refuse)
    entry = sl.run_slice(base, synthetic=True, now_ns=clock(T0, T0 + 1))
    assert entry["failure"] == "MEMORY_PROOF_CORRUPT:TEST"
    originals = json.loads((base / "publications" / "feed.json").read_text())["originals"]
    assert len(originals) == 1  # only the quality observer speaks when nothing was read
    pub = json.loads(originals[0])
    assert pub["report_id"].endswith("-A06") and pub["producer"]["family"] == "QUALITY"
    assert "MEMORY_PROOF_CORRUPT:TEST" in pub["content"]["body"]
    assert "pas une absence d'activité" in pub["content"]["body"]


def test_real_run_refuses_a_code_digest_mismatch(base):
    with pytest.raises(sl.SliceRefused, match="CODE_SHA256_MISMATCH"):
        sl.run_slice(base, synthetic=False, code_sha256="0" * 64, now_ns=clock(T0, T0))


def test_two_slices_same_day_and_retention(base):
    sl.run_slice(base, synthetic=True, now_ns=clock(T0, T0 + 1))
    second = sl.run_slice(base, synthetic=True, now_ns=clock(T0 + 900 * 10**9, T0 + 901 * 10**9))
    assert second["memory"]["knowledge_seq"] == 2
    feed = json.loads((base / "publications" / "feed.json").read_text())
    assert json.loads(feed["originals"][0])["slice_id"] == second["slice_id"]
    old = base / "captures" / "20200101"
    old.mkdir()
    (base / "memory" / "20200101").mkdir()
    sub = old / "x"
    sub.mkdir()
    (sub / "f").write_text("x")
    os.chmod(sub / "f", 0o400)
    os.chmod(sub, 0o500)
    assert sl.purge(base, now_ns=T0) == ["captures/20200101", "memory/20200101"]
    assert not old.exists() and (base / "captures" / second["slice_id"][:8]).exists()
    assert ledger(base)[-1]["type"] == "PURGE" and ledger(base)[-1]["reason"] == "RETENTION_7_DAYS"
    assert len(list((base / "publications" / "items").iterdir())) == 8  # report texts are kept


def test_backoff_and_lock(base):
    assert sl.backoff_s({"failure": None, "capture": {"exit_code": 0}}, 0) == 0
    assert sl.backoff_s({"failure": None, "capture": {"exit_code": 2, "stop_code": "HTTP_429"}}, 1) == 1800
    assert sl.backoff_s({"failure": "X", "capture": {}}, 3) == 240
    assert sl.backoff_s({"failure": "X"}, 10) == 900
    fd = sl.lock(sl.check_base(base))
    try:
        with pytest.raises(sl.SliceRefused, match="ANOTHER_COLLECTOR"):
            sl.lock(base)
    finally:
        os.close(fd)


def test_get_route_serves_the_feed_read_only(base):
    sl.run_slice(base, synthetic=True, now_ns=clock(T0, T0 + 1))
    client = TestClient(api_app.app)
    api_app.configure_meo_publications_reader(None)
    os.environ.pop("OPERATOR_MEO_PUBLICATIONS_PATH", None)
    api_app.configure_meo_publications_reader(None)
    r = client.get("/api/operator/v1/meo/publications")
    assert r.status_code == 503 and r.json() == {"error_code": "MEO_PUBLICATIONS_NOT_CONFIGURED"}
    feed_path = base / "publications" / "feed.json"
    api_app.configure_meo_publications_reader(str(feed_path))
    try:
        r = client.get("/api/operator/v1/meo/publications")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert r.json() == json.loads(feed_path.read_text())
        assert client.post("/api/operator/v1/meo/publications").status_code == 405
        doc = json.loads(feed_path.read_text())
        doc["evidence_kind"] = "HISTORICAL"  # FICTIVE publications cannot be served as real
        feed_path.write_text(json.dumps(doc))
        assert client.get("/api/operator/v1/meo/publications").json() == {"error_code": "MEO_PUBLICATIONS_INVALID_SCHEMA"}
        assert MeoPublicationsReader(str(base / "absent.json")).read().error_code == "MEO_PUBLICATIONS_MISSING"
    finally:
        api_app.configure_meo_publications_reader(None)


def test_no_engine_import_outside_the_memory_bridge():
    import ast
    allowed = {"__future__", "decimal", "errno", "fcntl", "hashlib", "json", "os", "shutil", "signal", "stat", "time",
               "datetime", "pathlib", "argparse", "sys", "observability.meo_memory", "observability.meo_memory.store",
               "observability.radar_composite"}
    for p in Path("observability/meo_btc").glob("*.py"):
        text = p.read_text()
        assert "market_flow" not in text and "meo_reading" not in text, p
        for n in ast.walk(ast.parse(text)):
            if isinstance(n, ast.Import):
                assert {a.name for a in n.names} <= allowed, p
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                assert n.module in allowed, (p, n.module)
