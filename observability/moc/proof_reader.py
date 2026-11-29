"""Read-only access to explicitly pinned synthetic fixture bundles."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from .contracts import Refusal, array, canonical, choice, digest, fields, object_bytes, sha256, token
from .registry import Scope, Work, partition_name
from .report_contract import MAX_REPORT_BYTES, read_report
from .storage import ReadBudget, directory_fd, read_at

MANIFEST = "cat.moc.synthetic-bundle/0.1"
ATTESTATION = "cat.moc.synthetic-proof/0.1"
FIXTURE_ARTIFACT_LIMIT = 128 * 1024


@dataclass(frozen=True)
class VerifiedFixture:
    work: Work
    report_bytes: bytes


class FixtureCatalog:
    def __init__(self, roots: dict[str, Path], grants: list[Work]):
        paths = {partition_name(k): Path(v) for k, v in roots.items()}
        if not paths or len(set(p.resolve() for p in paths.values())) != len(paths):
            raise Refusal("INPUT_REFUSED", "CATALOG_PARTITION_ROOTS")
        for key, path in paths.items():
            if not path.is_absolute() or path.resolve() != path:
                raise Refusal("INPUT_REFUSED", "CATALOG_ROOT")
            if any(other != key and paths[other] in path.parents for other in paths):
                raise Refusal("INPUT_REFUSED", "CATALOG_NESTED_ROOT")
        self.roots = MappingProxyType(paths)
        self.grants = frozenset(grants)
        if any(item.scope.partition not in paths for item in self.grants):
            raise Refusal("INPUT_REFUSED", "CATALOG_GRANT")

    def authorize(self, work: Work) -> None:
        if not isinstance(work, Work) or work not in self.grants:
            raise Refusal("INPUT_REFUSED", "WORK_OUTSIDE_GRANT")

    @staticmethod
    def _file(root: int, expected: str, cap: int, budget: ReadBudget) -> bytes:
        data = read_at(root, digest(expected) + ".json", cap, budget)
        if sha256(data) != expected:
            raise Refusal("PROOF_CORRUPT", "FILE_DIGEST")
        return data

    def inspect(self, work: Work, budget: ReadBudget, *, report_cap: int = MAX_REPORT_BYTES) -> VerifiedFixture:
        self.authorize(work)
        fd = directory_fd(self.roots[work.scope.partition])
        try:
            return self._verify(fd, work, budget, report_cap)
        finally:
            os.close(fd)

    def _verify(self, fd: int, work: Work, budget: ReadBudget, report_cap: int) -> VerifiedFixture:
        raw = self._file(fd, work.manifest_sha256, FIXTURE_ARTIFACT_LIMIT, budget)
        manifest = object_bytes(raw, FIXTURE_ARTIFACT_LIMIT, category="PROOF_CORRUPT")
        fields(manifest, "schema scope source_series_id binding_ref time anchor method report_sha256 proofs")
        choice(manifest["schema"], (MANIFEST,))
        if Scope.from_dict(manifest["scope"]) != work.scope:
            raise Refusal("INPUT_REFUSED", "MANIFEST_SCOPE")
        report = read_report(self._file(fd, manifest["report_sha256"], report_cap, budget),
                             work.scope, cap=report_cap)
        for key in ("source_series_id", "binding_ref", "time", "method"):
            if report[key] != manifest[key]:
                raise Refusal("INPUT_REFUSED", "PROOF_SNAPSHOT_MISMATCH")
        if report["scope"]["anchor"] != manifest["anchor"]:
            raise Refusal("INPUT_REFUSED", "PROOF_ANCHOR")
        entries = array(manifest["proofs"], cap=32)
        if len(entries) != len(report["proof_refs"]):
            raise Refusal("PROOF_UNAVAILABLE", "PROOF_SET")
        for entry, proof in zip(entries, report["proof_refs"]):
            fields(entry, "id sha256")
            if entry["id"] != proof["id"]:
                raise Refusal("PROOF_UNAVAILABLE", "PROOF_SET_OR_ORDER")
            self._attestation(fd, entry["sha256"], work, report, proof, budget)
        return VerifiedFixture(work, canonical(report))

    def _attestation(self, fd: int, expected: str, work: Work, report: dict, proof: dict,
                     budget: ReadBudget) -> None:
        obj = object_bytes(self._file(fd, expected, FIXTURE_ARTIFACT_LIMIT, budget),
                           FIXTURE_ARTIFACT_LIMIT, category="PROOF_CORRUPT")
        fields(obj, "schema scope ref role source_series_id binding_ref time anchor status claim")
        choice(obj["schema"], (ATTESTATION,))
        choice(obj["status"], ("ATTESTED_FIXTURE",))
        token(obj["ref"], fixture=True)
        if Scope.from_dict(obj["scope"]) != work.scope or obj["ref"] != proof["ref"] or obj["role"] != proof["role"]:
            raise Refusal("PROOF_CORRUPT", "ATTESTATION_IDENTITY")
        for key in ("source_series_id", "binding_ref", "time"):
            if obj[key] != report[key]:
                raise Refusal("PROOF_CORRUPT", "ATTESTATION_BOUND")
        if obj["anchor"] != report["scope"]["anchor"]:
            raise Refusal("PROOF_CORRUPT", "ATTESTATION_BOUND")

        claim = obj["claim"]
        if proof["role"] == "OBSERVATION_QUALITY":
            fields(claim, "quality_state reason_codes coverage")
            expected_claim = {"quality_state": report["quality"]["state"],
                              "reason_codes": report["quality"]["reason_codes"], "coverage": report["coverage"]}
        else:
            fields(claim, "measures", "transport_event")
            items = [item for item in report["payload"]["measures"] if item["proof_id"] == proof["id"]]
            expected_claim = {"measures": items}
            transport = report["payload"].get("transport_event")
            if transport and transport["proof_id"] == proof["id"]:
                expected_claim["transport_event"] = transport
            if not items and "transport_event" not in expected_claim:
                raise Refusal("PROOF_CORRUPT", "ATTESTATION_WITHOUT_SUPPORT")
        if claim != expected_claim:
            raise Refusal("PROOF_CORRUPT", "ATTESTATION_CLAIM")
