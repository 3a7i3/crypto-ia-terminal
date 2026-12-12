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
    assert sorted(pubs) == ["MEO-BTC-" + entry["slice_id"] + "-" + a for a in ("A01", "A02", "A03", "A04", "A05", "A06", "A07")]
    for raw in feed["originals"]:
        pub = json.loads(raw)
        assert pub["schema_version"] == "cat.meo.expert-publication/0.2" and pub["slice_id"] == entry["slice_id"]
        assert pub["producer"]["kind"] == "OBSERVER" and "EXPERT" not in json.dumps(pub["producer"])
        assert pub["nature"] == "FICTIVE" and pub["content"]["body"].startswith("Rapport fictif.")
        assert any("HISTORICAL, jamais LIVE" in x for x in pub["limitations"])
        assert rp.canonical(pub).decode() == raw
    assert ledger(base)[-1]["publications"] == entry["publications"] and len(entry["publications"]) == 7
    assert entry["book"]["status"] == "COMPLETED" and entry["book"]["replay_counters"]["checksum_ok"] > 0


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
    assert len(list((base / "publications" / "items").iterdir())) == 14  # report texts are kept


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
    allowed = {"__future__", "decimal", "errno", "fractions", "fcntl", "hashlib", "json", "os", "re", "shutil", "signal", "stat", "subprocess", "time",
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


# --- É5 V1: A05 VOL-RV-1M-1 and the machine-readable facts -------------------------------------------

def _bar(i, close, status="OBSERVED", base=1_000_000_000_000):
    start = base + i * 60_000_000_000
    return {"start_ns": str(start), "end_ns": str(start + 60_000_000_000), "status": status,
            "close": close if status == "OBSERVED" else None}


def _window(k, closes, status="COVERED", base=1_000_000_000_000):
    start = base + k * 300_000_000_000
    bars = [_bar(5 * k + i, c, "OBSERVED" if c else "OBSERVED_ZERO", base) for i, c in enumerate(closes)]
    return ({"start_ns": str(start), "end_ns": str(start + 300_000_000_000), "status": status, "bars": bars},
            {"start_ns": str(start), "exclusion_reason": None})


def _vol(*windows):
    from observability.meo_btc import observers as ob
    report = {"windows": [w for w, _r in windows]}
    reading = {"windows": [r for _w, r in windows]}
    return ob.volatility(report, reading)


def test_a05_simple_returns_are_exact_and_rounded_once():
    # 100 -> 101 -> 100 -> 100 -> 102 : r = 1/100, -1/101, 0, 2/100
    out = _vol(_window(0, ["100", "101", "100", "100", "102"]))
    row = out["windows"][0]
    assert out["method"] == {"id": "VOL-RV-1M-1", "version": "1", "family": "VOLATILITY", "name": "Volatilité"}
    assert row["returns"] == ["0.01", "-0.009900990099", "0", "0.02"] and row["return_count"] == 4
    # Σ r² = 1/10^4 + 1/101² + 0 + 4/10^4 = 0.0005 + 0.0000980296049407... -> one rounding at 12 decimals
    assert row["realized_variance"] == "0.000598029605" and row["max_abs_return"] == "0.02"
    assert row["broken_pairs"] == 0 and row["reason"] is None


def test_a05_never_fills_an_empty_minute_nor_chains_across_a_hole():
    out = _vol(_window(0, ["100", None, "101", "102", "102"]),      # empty minute breaks two pairs
               _window(1, ["102", "103", "103", "103", "103"], status="PARTIALLY_COVERED"),
               _window(2, ["103", "103", "103", "103", "104"]))
    w0, w1, w2 = out["windows"]
    assert w0["return_count"] == 2 and w0["broken_pairs"] == 2
    assert w1["realized_variance"] is None and w1["reason"] == "WINDOW_NOT_COVERED" and w1["returns"] == []
    assert w2["return_count"] == 4
    # Two separate runs: the partial window is a hole, no return is formed across it.
    assert [r["windows"] for r in out["runs"]] == [1, 1]


def test_a05_contiguous_windows_form_one_run_including_the_boundary_minute():
    out = _vol(_window(0, ["100"] * 5), _window(1, ["100", "100", "100", "100", "110"]))
    (run,) = out["runs"]
    assert run["windows"] == 2 and run["return_count"] == 9 and run["realized_variance"] == "0.01"


def test_a05_without_any_adjacent_observed_minutes_stays_unknown_not_zero():
    out = _vol(_window(0, ["100", None, "101", None, "102"]))
    row = out["windows"][0]
    assert row["realized_variance"] is None and row["reason"] == "NO_ADJACENT_OBSERVED_MINUTES"
    assert row["return_count"] == 0


def test_publications_carry_facts_without_market_values(base):
    entry = sl.run_slice(base, synthetic=True, now_ns=clock(T0, T0 + 2_000_000_000))
    feed = json.loads((base / "publications" / "feed.json").read_text())
    pubs = {json.loads(o)["producer"]["id"][:3]: json.loads(o) for o in feed["originals"]}
    assert set(pubs) == {"A01", "A02", "A03", "A04", "A05", "A06", "A07"}
    for code, pub in pubs.items():
        facts = pub["facts"]
        assert facts["observer"] == code and facts["method"] == pub["producer"]["method"]
        if code != "A06":
            extra = {"latest"} if code == "A07" else set()
            assert set(facts) == {"observer", "method", "windows", "windows_with_values", "unknown_reasons"} | extra
            assert 0 <= facts["windows_with_values"] <= facts["windows"]
    a06 = pubs["A06"]["facts"]
    assert a06["capture_status"] == "COMPLETED" and a06["quality_state"] == "DEGRADED"
    assert "PROBATION" in a06["quality_reason_codes"] and a06["failure"] is None
    assert "Volatilité · tranche " + entry["slice_id"] in pubs["A05"]["content"]["body"]
    assert any("rendements log reste UNKNOWN" in x for x in pubs["A05"]["limitations"])


def test_failure_publication_has_quality_facts(base, monkeypatch):
    pubs = rp.build(slice_id="S", published_ns=T0, synthetic=False, capture={"status": "STOPPED", "stop_code": "X"},
                    reading=None, memory=None, failure="CAPTURE_STOPPED")
    (pub,) = pubs
    assert pub["facts"]["failure"] == "CAPTURE_STOPPED" and pub["facts"]["quality_state"] == "NOT_AVAILABLE"
