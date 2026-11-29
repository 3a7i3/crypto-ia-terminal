"""The sole scientific writer. Its order is seal, confirm, then let the queue ACK."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .contracts import Refusal, canonical, choice, digest, fields, fingerprint, index, object_bytes, sha256
from .queue import Lease
from .registry import Scope
from .report_contract import read_report
from .storage import Limits, ReadBudget, Volume, directory_fd, read_at

FORMAT = "cat.moc.scientific-record/0.1"
RECORD_NAME = re.compile(r"[0-9]{20}\.json")
TEMP_NAME = re.compile(r"\.[0-9]{20}\.partial")
RECORD_OVERHEAD = 4096
MAX_RECORDS = 32768


@dataclass(frozen=True)
class Record:
    name: str
    seal: str
    entry: dict


@dataclass(frozen=True)
class Receipt:
    status: str
    record: Record


def no_fault(_phase: str) -> None:
    """Injection port for the isolated acceptance harness."""


class Publisher:
    def __init__(self, path: Path, partition: str, volume: Volume, limits: Limits):
        self.path, self.partition, self.volume, self.limits = path, partition, volume, limits
        self.fd = directory_fd(path)
        try:
            self.records = self._scan(ReadBudget(self.limits.read_bytes))
        except BaseException:
            os.close(self.fd)
            raise

    @property
    def cap(self) -> int:
        return self.limits.report_bytes + RECORD_OVERHEAD

    def _names(self) -> tuple[list[str], list[str]]:
        names, temporary = [], []
        with os.scandir(self.fd) as entries:
            for entry in entries:
                if len(names) + len(temporary) >= MAX_RECORDS:
                    raise Refusal("BUDGET_EXCEEDED", "JOURNAL_ENTRIES")
                if RECORD_NAME.fullmatch(entry.name):
                    names.append(entry.name)
                elif TEMP_NAME.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                    temporary.append(entry.name)
                else:
                    raise Refusal("INDEX_INCONSISTENT", "JOURNAL_NAME")
        return sorted(names), temporary

    def _scan(self, budget: ReadBudget) -> list[Record]:
        names, _ = self._names()
        records, prior = [], None
        seen, heads = set(), {}
        for seq, name in enumerate(names, 1):
            if name != f"{seq:020d}.json":
                raise Refusal("INDEX_INCONSISTENT", "JOURNAL_SEQUENCE")
            try:
                raw = read_at(self.fd, name, self.cap, budget)
                doc = object_bytes(raw, self.cap, category="INDEX_INCONSISTENT")
                fields(doc, "schema scope seq previous_sha256 task_id execution_id status report")
                choice(doc["schema"], (FORMAT,))
                scope = Scope.from_dict(doc["scope"])
                if scope.partition != self.partition or index(doc["seq"]) != seq or doc["previous_sha256"] != prior:
                    raise Refusal("INDEX_INCONSISTENT", "JOURNAL_CHAIN")
                digest(doc["task_id"])
                digest(doc["execution_id"])
                report = read_report(canonical(doc["report"]), scope, cap=self.limits.report_bytes)
                key = (scope.instrument_id, scope.agent_id, report["logical_id"])
                revision = (key, report["revision_id"])
                if revision in seen:
                    raise Refusal("INDEX_INCONSISTENT", "DUPLICATE_REVISION")
                expected = "COMMITTED" if report["supersedes"] == heads.get(key) else "CONFLICT"
                if doc["status"] != expected or canonical(doc) != raw:
                    raise Refusal("INDEX_INCONSISTENT", "JOURNAL_RECORD")
                if expected == "COMMITTED":
                    heads[key] = report["revision_id"]
                seen.add(revision)
                prior = sha256(raw)
                records.append(Record(name, prior, doc))
            except Refusal as err:
                if err.category in ("BUDGET_EXCEEDED", "INDEX_INCONSISTENT"):
                    raise
                raise Refusal("INDEX_INCONSISTENT", err.detail or err.category) from None
        return records

    def verified_records(self, budget: ReadBudget) -> list[Record]:
        disk = self._scan(budget)
        if disk != self.records:
            raise Refusal("INDEX_INCONSISTENT", "DERIVED_INDEX")
        return disk

    def recover(self, budget: ReadBudget) -> None:
        records = self._scan(budget)
        _, temporary = self._names()
        try:
            for name in temporary:
                os.unlink(name, dir_fd=self.fd)
            # A linked record observed after an interrupted fsync is durable only
            # after the directory has been synced successfully again.
            os.fsync(self.fd)
        except OSError:
            raise Refusal("PUBLICATION_UNCERTAIN", "DIRECTORY_SYNC") from None
        self.records = records

    def _lookup(self, scope: Scope, logical_id: str, revision_id: str | None = None):
        for record in reversed(self.records):
            entry = record.entry
            report = entry["report"]
            if (entry["scope"] == scope.as_dict() and report["logical_id"] == logical_id
                    and ((revision_id is None and entry["status"] == "COMMITTED")
                         or report["revision_id"] == revision_id)):
                return record
        return None

    def reconcile(self, scope: Scope, logical_id: str, revision_id: str, execution_id: str) -> Receipt | None:
        for record in reversed(self.records):
            entry = record.entry
            if entry["execution_id"] == execution_id:
                ids = entry["report"]["logical_id"], entry["report"]["revision_id"]
                if entry["scope"] != scope.as_dict() or ids != (logical_id, revision_id):
                    raise Refusal("INDEX_INCONSISTENT", "GRANT_RECORD_MISMATCH")
                return Receipt(entry["status"], record)
        existing = self._lookup(scope, logical_id, revision_id)
        return Receipt("NO_OP" if existing.entry["status"] == "COMMITTED" else "CONFLICT", existing) if existing else None

    def publish(self, lease: Lease, report_bytes: bytes, budget: ReadBudget, fault=no_fault,
                before_link=lambda: None) -> Receipt:
        scope = lease.work.scope
        if scope.partition != self.partition:
            raise Refusal("INPUT_REFUSED", "PUBLISHER_SCOPE")
        report = read_report(report_bytes, scope, cap=self.limits.report_bytes)
        self.verified_records(budget)
        logical_id, revision_id = report["logical_id"], report["revision_id"]
        existing = self._lookup(scope, logical_id, revision_id)
        if existing:
            return Receipt("NO_OP" if existing.entry["status"] == "COMMITTED" else "CONFLICT", existing)
        current = self._lookup(scope, logical_id)
        parent = current.entry["report"]["revision_id"] if current else None
        status = "COMMITTED" if parent == report["supersedes"] else "CONFLICT"
        seq = len(self.records) + 1
        entry = {"schema": FORMAT, "scope": scope.as_dict(), "seq": str(seq),
                 "previous_sha256": self.records[-1].seal if self.records else None,
                 "task_id": lease.work.task_id, "execution_id": lease.execution_id,
                 "status": status, "report": report}
        data = canonical(entry)
        if len(data) > self.cap or seq >= MAX_RECORDS:
            raise Refusal("BUDGET_EXCEEDED", "JOURNAL_RECORD")
        budget.check(len(data))  # room to confirm the exact record after fsync
        self.volume.check(((len(data) + 4095) // 4096 + 2) * 4096)
        name, temporary = f"{seq:020d}.json", f".{seq:020d}.partial"
        record = Record(name, fingerprint(entry), entry)
        try:
            fault("before_temp")
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o400, dir_fd=self.fd)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                fault("after_temp_write")
                os.fsync(handle.fileno())
            fault("after_file_fsync")
            before_link()
            os.link(temporary, name, src_dir_fd=self.fd, dst_dir_fd=self.fd, follow_symlinks=False)
            fault("after_link")
            os.fsync(self.fd)
            fault("after_directory_fsync")
            os.unlink(temporary, dir_fd=self.fd)
            os.fsync(self.fd)
        except OSError:
            raise Refusal("PUBLICATION_UNCERTAIN", "JOURNAL_WRITE") from None
        self.records.append(record)
        return Receipt(status, record)

    def check_confirmation(self, scope: Scope, retained) -> None:
        name = retained["record_name"]
        if not isinstance(name, str) or not RECORD_NAME.fullmatch(name):
            raise Refusal("INDEX_INCONSISTENT", "ACK_RECORD_NAME")
        offset = int(name[:-5]) - 1
        if not 0 <= offset < len(self.records):
            raise Refusal("INDEX_INCONSISTENT", "ACK_WITHOUT_RECORD")
        record = self.records[offset]
        expected_status = "COMMITTED" if retained["status"] == "ACKED" else "CONFLICT"
        report = record.entry["report"]
        if (record.seal != retained["record_seal"] or record.entry["scope"] != scope.as_dict()
                or record.entry["status"] != expected_status
                or report["logical_id"] != retained["logical_id"]
                or report["revision_id"] != retained["revision_id"]):
            raise Refusal("INDEX_INCONSISTENT", "ACK_RECORD_DIGEST")

    def confirm(self, receipt: Receipt, budget: ReadBudget, fault=no_fault) -> None:
        record = receipt.record
        fault("confirmation_start")
        try:
            raw = read_at(self.fd, record.name, self.cap, budget)
        except Refusal:
            raise Refusal("PUBLICATION_UNCERTAIN", "CONFIRMATION_READ") from None
        fault("during_confirmation")
        if sha256(raw) != record.seal or canonical(record.entry) != raw:
            raise Refusal("PUBLICATION_UNCERTAIN", "CONFIRMATION_DIGEST")
        fault("after_confirmation")
