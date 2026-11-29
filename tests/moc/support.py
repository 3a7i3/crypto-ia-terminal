"""Public synthetic inputs for the MOC substrate acceptance tests."""

from __future__ import annotations

import json
from pathlib import Path

from observability.moc.contracts import canonical, sha256
from observability.moc.proof_reader import ATTESTATION, MANIFEST, FixtureCatalog
from observability.moc.registry import PILOT, SYNTHETIC, Scope, Work
from observability.moc.report_contract import SCHEMA, logical_id, revision_id

HERE = Path(__file__).parent
NS = 10**9


class FixtureClock:
    def __init__(self):
        self.wall = 1800000000 * NS
        self.mono = 1000 * NS

    def advance(self, seconds):
        self.wall += int(seconds * NS)
        self.mono += int(seconds * NS)

    def sample(self):
        self.advance(0.001)
        return self.wall, self.mono

    def monotonic(self):
        return self.mono


def golden(agent):
    return json.loads((HERE / "fixtures" / (agent.lower() + "-l5.json")).read_bytes())


def stamp(report):
    report["logical_id"] = logical_id(report)
    report["revision_id"] = revision_id(report)
    return report


def generic(scope, suffix, *, value="1"):
    method = {"id": "FIXTURE_PROJECTION", "version": "1",
              "producer_ref": "fixture:code:generic", "numeric_profile": "fixture:exact-decimal"}
    session = f"fixture:{scope.partition}:{suffix}"
    return stamp({
        "schema_version": SCHEMA, "type": "DIAGNOSTIC", "agent_id": scope.agent_id,
        "instrument_id": scope.instrument_id, "binding_ref": "fixture:binding:generic",
        "source_series_id": session, "evidence_kind": SYNTHETIC, "source_evidence_kind": SYNTHETIC,
        "scope": {"use_id": "FIXTURE_ONLY", "channel": "fixture",
                  "anchor": {"kind": "RECEIPT", "session_id": session, "receipt_seq": "1",
                             "item_index": "0", "event_code": "FIXTURE_DIAGNOSTIC"}},
        "method": method, "admission": {"state": "DISCOVERED", "use_id": "FIXTURE_ONLY",
                                         "ref": "fixture:admission:generic"},
        "time": {"axis": "RECEIPT_SEQ", "basis": "UNATTESTED", "knowledge_seq": "1",
                 "receipt_bounds": [{"session_id": session, "channel": "fixture", "through_seq": "1"}]},
        "quality": {"state": "VERIFIED", "reason_codes": [], "proof_ids": ["q1"]},
        "coverage": {"state": "UNKNOWN", "ratio": None, "gaps": None},
        "completeness": {"state": "COMPLETE", "required": ["synthetic_count.value"], "missing": []},
        "proof_refs": [{"id": "p1", "ref": "fixture:record:1", "role": "SOURCE_REPORT"},
                       {"id": "q1", "ref": "fixture:quality:1", "role": "OBSERVATION_QUALITY"}],
        "payload": {"code": "FIXTURE_DIAGNOSTIC", "measures": [
            {"measure_id": "synthetic_count", "unit": "count", "status": "VALUE", "value": value,
             "quality_proof_id": "q1", "proof_id": "p1"}]},
        "supersedes": None,
    })


class Fixtures:
    def __init__(self, root: Path, parts=("syn-alpha",)):
        self.root = root
        self.roots = {key: root / key for key in parts}
        self.works = []
        for directory in self.roots.values():
            directory.mkdir()

    def _seal(self, key, raw):
        sha = sha256(raw)
        path = self.roots[key] / (sha + ".json")
        if not path.is_file():
            path.write_bytes(raw)
        return sha

    def add(self, agent="A02", *, suffix="01", partition="syn-alpha", instrument=PILOT,
            report=None, pretty=False, mutate_proof=None, mutate_manifest=None):
        scope = Scope(partition, instrument, agent)
        report = generic(scope, suffix) if report is None else report
        payload = report["payload"]
        anchor = report["scope"]["anchor"]
        context = {"scope": scope.as_dict(), "source_series_id": report["source_series_id"],
                   "binding_ref": report["binding_ref"], "time": report["time"], "anchor": anchor}
        manifest = {**context, "schema": MANIFEST, "method": report["method"], "proofs": []}
        report_bytes = json.dumps(report, indent=2).encode() if pretty else canonical(report)
        manifest["report_sha256"] = self._seal(partition, report_bytes)
        for proof in report["proof_refs"]:
            if proof["role"] == "OBSERVATION_QUALITY":
                claim = {"quality_state": report["quality"]["state"],
                         "reason_codes": report["quality"]["reason_codes"], "coverage": report["coverage"]}
            else:
                claim = {"measures": [m for m in payload["measures"] if m["proof_id"] == proof["id"]]}
                if "transport_event" in payload and payload["transport_event"]["proof_id"] == proof["id"]:
                    claim["transport_event"] = payload["transport_event"]
            record = {**context, "schema": ATTESTATION, "role": proof["role"], "ref": proof["ref"],
                      "status": "ATTESTED_FIXTURE", "claim": claim}
            if mutate_proof:
                mutate_proof(record, proof)
            digest = self._seal(partition, canonical(record))
            manifest["proofs"].append({"id": proof["id"], "sha256": digest})
        if mutate_manifest:
            mutate_manifest(manifest)
        work = Work(scope, self._seal(partition, canonical(manifest)))
        self.works.append(work)
        return work

    def catalog(self):
        return FixtureCatalog(self.roots, self.works)

    def file(self, work, digest):
        return self.roots[work.scope.partition] / (digest + ".json")
