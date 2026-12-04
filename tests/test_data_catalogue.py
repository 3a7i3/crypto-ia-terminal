"""DATA-03: reviewed data catalogue, strict reader and GET-only route."""
import copy
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observability import data_catalogue
from observability.operator_api import app as api_app

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "docs" / "catalogue" / "CAT_DATA_CATALOGUE.json"
ROUTE = "/api/operator/v1/data-catalogue"


def load():
    return json.loads(CATALOGUE.read_text(encoding="utf-8"))


@pytest.fixture
def client():
    return TestClient(api_app.app)


def test_versioned_catalogue_is_valid_and_complete():
    doc = load()
    assert data_catalogue.valid(doc)
    assert [e["id"] for e in doc["entries"]] == [f"D{n:02d}" for n in range(1, 26)]
    assert CATALOGUE.stat().st_size <= data_catalogue.MAX_BYTES
    # Proposals are not decisions: no retention approved, arbitration pending.
    assert doc["decision_status"] == "PENDING_OPERATOR_ARBITRATION"
    assert all(e["retention"]["approved"] is None for e in doc["entries"])


def test_catalogue_is_sanitised():
    text = CATALOGUE.read_text(encoding="utf-8")
    for needle in ("/home/", "/srv/", "/etc/", "lecanada26", "TOKEN=", "PASSWORD", "BEGIN PGP", "BEGIN OPENSSH"):
        assert needle not in text


def test_irreplaceable_sets_without_observed_copy_stay_visible():
    entries = {e["id"]: e for e in load()["entries"]}
    for key in ("D01", "D02", "D03", "D05", "D10", "D13", "D21"):
        assert entries[key]["off_vps_copy"] == "NONE_OBSERVED"
    assert entries["D10"]["catalogue_status"] == "INACCESSIBLE"
    assert entries["D10"]["profile_p"]["status"] == "PENDING_DECISION"
    assert entries["D22"]["profile_p"]["status"] == "EXCLUDED"
    # D04 is the frozen #535 catalogue: stale for current use, historical by intent.
    assert entries["D04"]["temporal_nature"] == "HISTORICAL"
    assert "STALE" in entries["D04"]["quality"]["result"]


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(extra=1),
    lambda d: d.update(mode="READ_WRITE"),
    lambda d: d.update(decision_status="APPROVED"),
    lambda d: d["source"].update(sha256="abc"),
    lambda d: d.update(catalogue_observed_at_utc="2026-12-03 17:24"),
    lambda d: d.update(entries=[]),
    lambda d: d["entries"].append(copy.deepcopy(d["entries"][0])),
    lambda d: d["entries"][0].update(catalogue_status="ABSENT"),
    lambda d: d["entries"][0].update(off_vps_copy="BACKED_UP"),
    lambda d: d["entries"][0].update(evidence="VERIFIED"),
    lambda d: d["entries"][0].update(id="X1"),
    lambda d: d["entries"][0].update(label=""),
    lambda d: d["entries"][0].update(label="x" * 601),
    lambda d: d["entries"][0].update(observed_at="2026-12-04T00:00Z"),
    lambda d: d["entries"][0].update(observed_at="hier"),
    lambda d: d["entries"][0]["retention"].update(approved=30),
    lambda d: d["entries"][0]["recovery"].pop("method"),
    lambda d: d["entries"][0]["profile_p"].update(status="DONE"),
    lambda d: d["entries"][0].update(quality=None),
])
def test_invalid_documents_are_refused(mutate):
    doc = load()
    mutate(doc)
    assert not data_catalogue.valid(doc)


def test_route_serves_catalogue_with_review_age(client, monkeypatch):
    monkeypatch.setenv("DATA_CATALOGUE_PATH", str(CATALOGUE))
    response = client.get(ROUTE)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["catalogue_age_s"] >= 0
    assert "freshness_classification" not in body
    assert len(body["entries"]) == 25


@pytest.mark.parametrize("prepare, code", [
    (lambda p: None, "DATA_CATALOGUE_MISSING"),
    (lambda p: p.write_text("{", encoding="utf-8"), "DATA_CATALOGUE_INVALID_ARTIFACT"),
    (lambda p: p.write_text('{"a": 1, "a": 2}', encoding="utf-8"), "DATA_CATALOGUE_INVALID_ARTIFACT"),
    (lambda p: p.write_text("x" * (data_catalogue.MAX_BYTES + 1), encoding="utf-8"), "DATA_CATALOGUE_INVALID_ARTIFACT"),
    (lambda p: p.write_text(json.dumps({"entries": []}), encoding="utf-8"), "DATA_CATALOGUE_INVALID_SCHEMA"),
    (lambda p: p.symlink_to(CATALOGUE), "DATA_CATALOGUE_INVALID_ARTIFACT"),
])
def test_route_refuses_bad_artifacts(client, monkeypatch, tmp_path, prepare, code):
    target = tmp_path / "catalogue.json"
    prepare(target)
    monkeypatch.setenv("DATA_CATALOGUE_PATH", str(target))
    response = client.get(ROUTE)
    assert response.status_code == 503
    assert response.json() == {"error_code": code}


def test_future_review_date_is_refused(monkeypatch, tmp_path):
    doc = load()
    target = tmp_path / "catalogue.json"
    target.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setenv("DATA_CATALOGUE_PATH", str(target))
    _, error = data_catalogue.read_catalogue(now_fn=lambda: 0.0)
    assert error == "DATA_CATALOGUE_FUTURE_TIMESTAMP"


def test_route_is_get_only_and_reading_does_not_write(client, monkeypatch, tmp_path):
    target = tmp_path / "catalogue.json"
    target.write_bytes(CATALOGUE.read_bytes())
    os.chmod(target, 0o444)
    before = (target.stat().st_mtime_ns, target.read_bytes())
    monkeypatch.setenv("DATA_CATALOGUE_PATH", str(target))
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(ROUTE).status_code == 405
    assert client.get(ROUTE).status_code == 200
    assert (target.stat().st_mtime_ns, target.read_bytes()) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["catalogue.json"]


def test_builder_reproduces_versioned_catalogue_when_source_is_available(tmp_path):
    source = os.environ.get("DATA_CATALOGUE_SOURCE_CSV")
    if not source:
        pytest.skip("source CSV is kept outside the repository")
    import subprocess
    import sys

    out = tmp_path / "out.json"
    subprocess.run([sys.executable, "-I", str(ROOT / "scripts/data_catalogue/build_catalogue.py"), source, str(out)], check=True)
    assert out.read_bytes() == CATALOGUE.read_bytes()
