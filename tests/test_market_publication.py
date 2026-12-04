"""DATA-05: historical qualification of the served MARKET artifact (additive, read-only)."""
import copy
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observability import market_publication
from observability.operator_api import app as api_app

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "docs" / "catalogue" / "HISTORICAL_PUBLICATIONS.json"
ROUTE = "/api/operator/v1/market-publication"


def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


@pytest.fixture
def served(tmp_path, monkeypatch):
    """Point /market at a tmp artifact and declare that artifact's sha."""
    artifact = tmp_path / "market.json"
    artifact.write_bytes(b'{"frozen": "#535 stand-in"}')
    doc = registry()
    doc["publications"][0]["artifact_sha256"] = hashlib.sha256(artifact.read_bytes()).hexdigest()
    declared = tmp_path / "registry.json"
    declared.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setenv("MARKET_PUBLICATION_REGISTRY_PATH", str(declared))
    previous = api_app.get_market_reader().path
    api_app.configure_market_reader(artifact)
    yield artifact
    api_app.configure_market_reader(previous)


def test_versioned_registry_declares_only_the_535_catalogue():
    doc = registry()
    assert market_publication.valid_registry(doc)
    [row] = doc["publications"]
    assert row["artifact_sha256"] == "aed28d3835188b4722ac0abb697ad62d2ba75519f043f5553518953398117501"
    assert (row["reference"], row["catalogue_id"], row["intended_use"]) == ("#535", "D04", "HISTORICAL_FROZEN")
    # Consistent with the DATA-03 catalogue row for D04.
    catalogue = json.loads((ROOT / "docs/catalogue/CAT_DATA_CATALOGUE.json").read_text(encoding="utf-8"))
    d04 = next(e for e in catalogue["entries"] if e["id"] == "D04")
    assert d04["temporal_nature"] == "HISTORICAL" and row["published_at_utc"] == d04["last_production"]


def test_declared_artifact_is_historical_and_market_stays_stale(served):
    client = TestClient(api_app.app)
    body = client.get(ROUTE).json()
    assert body["publication_class"] == "HISTORICAL_FROZEN"
    assert body["declaration"]["reference"] == "#535"
    assert body["artifact_sha256"] == hashlib.sha256(served.read_bytes()).hexdigest()
    assert "freshness_classification" not in body


def test_one_changed_byte_makes_it_undeclared(served):
    served.write_bytes(served.read_bytes() + b" ")
    body = TestClient(api_app.app).get(ROUTE).json()
    assert body["publication_class"] == "UNDECLARED"
    assert body["declaration"] is None


def test_route_does_not_write_the_artifact(served):
    before = (served.stat().st_mtime_ns, served.read_bytes())
    client = TestClient(api_app.app)
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(ROUTE).status_code == 405
    assert client.get(ROUTE).status_code == 200
    assert (served.stat().st_mtime_ns, served.read_bytes()) == before


def test_missing_or_symlinked_artifact_is_unavailable(served, tmp_path):
    link = tmp_path / "link.json"
    link.symlink_to(served)
    api_app.configure_market_reader(link)
    response = TestClient(api_app.app).get(ROUTE)
    assert response.status_code == 503
    assert response.json() == {"error_code": "MARKET_PUBLICATION_ARTIFACT_UNAVAILABLE"}
    api_app.configure_market_reader(tmp_path / "absent.json")
    assert TestClient(api_app.app).get(ROUTE).json() == {"error_code": "MARKET_PUBLICATION_ARTIFACT_UNAVAILABLE"}


def test_invalid_registry_is_refused(served, monkeypatch, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("MARKET_PUBLICATION_REGISTRY_PATH", str(bad))
    response = TestClient(api_app.app).get(ROUTE)
    assert response.status_code == 503
    assert response.json() == {"error_code": "MARKET_PUBLICATION_REGISTRY_INVALID"}


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(extra=1),
    lambda d: d.update(publications=[]),
    lambda d: d["publications"][0].update(intended_use="CURRENT"),
    lambda d: d["publications"][0].update(artifact_sha256="aed28d38"),
    lambda d: d["publications"][0].update(published_at_utc="2026-10-28T00:00:00Z"),
    lambda d: d["publications"][0].update(reference=""),
    lambda d: d["publications"].append(copy.deepcopy(d["publications"][0])),
])
def test_registry_validation(mutate):
    doc = registry()
    mutate(doc)
    assert not market_publication.valid_registry(doc)


def test_market_route_contract_is_unchanged():
    # /market keeps its keys: no new field that a closed-schema client would reject.
    source = (ROOT / "observability/operator_api/app.py").read_text(encoding="utf-8")
    block = source[source.index('@app.get("/api/operator/v1/market")'):]
    block = block[:block.index("\n\n\n")]
    assert "publication_class" not in block
