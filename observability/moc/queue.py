"""Persistent operating journal, stable work keys and restart-invalidated leases."""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .contracts import Refusal, canonical, fingerprint, object_bytes
from .registry import Scope, Work
from .storage import Limits, Volume, allocation

ACTIVE = ("QUEUED", "LEASED", "RUNNING", "PUBLISHING", "PUBLICATION_UNCERTAIN")
WRITING = ("PUBLISHING", "PUBLICATION_UNCERTAIN")
LEASED = ("LEASED", "RUNNING")
SCHEMA = """
CREATE TABLE identity(partition TEXT PRIMARY KEY, epoch INTEGER NOT NULL);
CREATE TABLE jobs(
    task_id TEXT PRIMARY KEY, body BLOB NOT NULL, agent TEXT NOT NULL,
    status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, epoch INTEGER,
    execution TEXT, expires INTEGER, ready INTEGER NOT NULL DEFAULT 0,
    logical_id TEXT, revision_id TEXT, record_name TEXT, record_seal TEXT
);
CREATE TABLE events(
    seq INTEGER PRIMARY KEY, task_id TEXT NOT NULL, instrument TEXT NOT NULL, agent TEXT NOT NULL,
    event TEXT NOT NULL, reason TEXT, execution TEXT, epoch INTEGER NOT NULL,
    utc_ns INTEGER NOT NULL, mono_ns INTEGER NOT NULL
);
CREATE INDEX events_scope ON events(instrument,agent,seq);
CREATE INDEX events_family ON events(instrument,seq);
"""


@dataclass(frozen=True)
class Clock:
    @staticmethod
    def sample() -> tuple[int, int]:
        return time.time_ns(), time.monotonic_ns()

    @staticmethod
    def monotonic() -> int:
        return time.monotonic_ns()


@dataclass(frozen=True)
class Lease:
    work: Work
    epoch: int
    number: int
    execution_id: str
    expires_ns: int


class Queue:
    def __init__(self, path: Path, partition: str, volume: Volume, limits: Limits, clock: Clock):
        self.path, self.partition, self.volume, self.limits, self.clock = path, partition, volume, limits, clock
        if not path.exists():
            volume.check(128 * 1024, critical=True)
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
            os.close(fd)
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise Refusal("INPUT_REFUSED", "QUEUE_PATH")
        self.db = sqlite3.connect(path, timeout=0.25, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            mode = self.db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            if mode != "delete":
                raise Refusal("INDEX_INCONSISTENT", "SQLITE_JOURNAL_MODE")
            self.db.execute("PRAGMA synchronous=EXTRA")
            self.db.execute("PRAGMA temp_store=MEMORY")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                tables = self.db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                if tables:
                    raise Refusal("INDEX_INCONSISTENT", "QUEUE_UNVERSIONED")
                with self.transaction(critical=True):
                    for statement in SCHEMA.strip().split(";"):
                        if statement.strip():
                            self.db.execute(statement)
                    self.db.execute("INSERT INTO identity VALUES (?,0)", (partition,))
                    self.db.execute("PRAGMA user_version=1")
            elif version != 1:
                raise Refusal("INDEX_INCONSISTENT", "QUEUE_SCHEMA")
            with self.transaction(critical=True):
                row = self.db.execute("SELECT * FROM identity").fetchall()
                if len(row) != 1 or row[0]["partition"] != partition:
                    raise Refusal("INDEX_INCONSISTENT", "QUEUE_PARTITION")
                self.epoch = row[0]["epoch"] + 1
                self.db.execute("UPDATE identity SET epoch=?", (self.epoch,))
                self.db.execute("UPDATE jobs SET ready=0 WHERE status='QUEUED' AND ready>0")
        except BaseException:
            self.db.close()
            raise

    @contextmanager
    def transaction(self, *, critical: bool):
        # DELETE mode may hold the database and its rollback journal concurrently.
        # Reserve for both copies and filesystem/rollback headers before accepting a write.
        used_without_db = self.volume.used() - allocation(self.path)
        remaining = self.volume.ceiling(critical=critical) - used_without_db
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        pages = (remaining - 64 * 1024) // (2 * (page_size + 16))
        if pages < max(1, self.db.execute("PRAGMA page_count").fetchone()[0]):
            raise Refusal("BUDGET_EXCEEDED", "SQLITE_PEAK")
        self.db.execute(f"PRAGMA max_page_count={pages:d}")
        try:
            self.db.execute("BEGIN IMMEDIATE")
            yield
            self.volume.check(critical=critical)
            self.db.execute("COMMIT")
        except BaseException as exc:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            if isinstance(exc, sqlite3.Error):
                category = "BUDGET_EXCEEDED" if getattr(exc, "sqlite_errorcode", 0) == sqlite3.SQLITE_FULL else "OPERATIONAL_STORE_ERROR"
                raise Refusal(category, getattr(exc, "sqlite_errorname", "SQLITE")) from None
            raise

    def _row(self, work: Work):
        return self.db.execute("SELECT * FROM jobs WHERE task_id=?", (work.task_id,)).fetchone()

    def status(self, work: Work) -> str | None:
        row = self._row(work)
        return row["status"] if row else None

    def pending(self) -> tuple[int, int, int]:
        marks = ",".join("?" for _ in ACTIVE)
        row = self.db.execute(
            f"SELECT count(*),coalesce(sum(length(body)),0),coalesce(sum(agent!='A06'),0)"
            f" FROM jobs WHERE status IN ({marks})", ACTIVE).fetchone()
        return tuple(row)

    def _event(self, work: Work, state: str, *, execution: str | None = None, reason: str | None = None) -> None:
        utc_ns, mono_ns = self.clock.sample()
        self.db.execute(
            "INSERT INTO events(task_id,instrument,agent,event,reason,execution,epoch,utc_ns,mono_ns)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (work.task_id, work.scope.instrument_id, work.scope.agent_id, state, reason, execution,
             self.epoch, utc_ns, mono_ns))

    def defer(self, work: Work, reason: str) -> None:
        with self.transaction(critical=True):
            self._event(work, "DEFERRED", reason=reason)

    def add(self, work: Work) -> None:
        if work.scope.partition != self.partition:
            raise Refusal("INPUT_REFUSED", "WORK_PARTITION")
        body = canonical(work.as_dict())
        with self.transaction(critical=False):
            self.db.execute("INSERT INTO jobs(task_id,body,agent,status) VALUES(?,?,?,'QUEUED')",
                            (work.task_id, body, work.scope.agent_id))
            self._event(work, "QUEUED")

    def next_work(self) -> Work | None:
        row = self.db.execute(
            "SELECT body FROM jobs WHERE status='QUEUED' AND ready<=?"
            " ORDER BY CASE agent WHEN 'A06' THEN 0 ELSE 1 END, rowid LIMIT 1",
            (self.clock.monotonic(),)).fetchone()
        return Work.from_dict(object_bytes(row["body"], 4096)) if row else None

    def lease(self, work: Work) -> Lease:
        with self.transaction(critical=True):
            row = self._row(work)
            if row is None or row["status"] != "QUEUED" or row["ready"] > self.clock.monotonic():
                raise Refusal("INPUT_REFUSED", "WORK_NOT_READY")
            number = row["attempts"] + 1
            execution = fingerprint({"task_id": work.task_id, "epoch": str(self.epoch), "attempt": number})
            expires = self.clock.monotonic() + int(self.limits.wall_seconds * 1e9)
            self.db.execute(
                "UPDATE jobs SET status='LEASED',attempts=?,epoch=?,execution=?,expires=? WHERE task_id=?",
                (number, self.epoch, execution, expires, work.task_id))
            self._event(work, "LEASED", execution=execution)
        return Lease(work, self.epoch, number, execution, expires)

    def _current(self, lease: Lease, allowed: tuple[str, ...], *, expiry: bool = True):
        row = self._row(lease.work)
        if (row is None or row["status"] not in allowed or lease.epoch != self.epoch
                or row["epoch"] != lease.epoch or row["execution"] != lease.execution_id
                or row["attempts"] != lease.number or row["expires"] != lease.expires_ns
                or (expiry and self.clock.monotonic() >= row["expires"])):
            raise Refusal("STALE_ATTEMPT", "FENCE_OR_EXPIRY")
        return row

    def worker_started(self, lease: Lease) -> None:
        with self.transaction(critical=True):
            self._current(lease, ("LEASED",))
            self.db.execute("UPDATE jobs SET status='RUNNING' WHERE task_id=?", (lease.work.task_id,))
            self._event(lease.work, "RUNNING", execution=lease.execution_id)

    def worker_exit(self, lease: Lease, reason: str | None = None) -> None:
        with self.transaction(critical=True):
            self._current(lease, ("RUNNING",), expiry=False)
            self._event(lease.work, "WORKER_EXIT", execution=lease.execution_id, reason=reason)

    def grant(self, lease: Lease, logical_id: str, revision_id: str) -> None:
        with self.transaction(critical=True):
            self._current(lease, ("RUNNING",))
            self.db.execute("UPDATE jobs SET status='PUBLISHING',logical_id=?,revision_id=? WHERE task_id=?",
                            (logical_id, revision_id, lease.work.task_id))
            self._event(lease.work, "PUBLISHING", execution=lease.execution_id)

    def uncertain(self, lease: Lease) -> None:
        with self.transaction(critical=True):
            self._current(lease, ("PUBLISHING",), expiry=False)
            self.db.execute("UPDATE jobs SET status='PUBLICATION_UNCERTAIN' WHERE task_id=?", (lease.work.task_id,))
            self._event(lease.work, "PUBLICATION_UNCERTAIN", execution=lease.execution_id)

    def issued(self):
        for row in self.db.execute("SELECT * FROM jobs WHERE status IN ('LEASED','RUNNING','PUBLISHING','PUBLICATION_UNCERTAIN')"):
            yield Work.from_dict(object_bytes(row["body"], 4096)), row

    def conclude(self, work: Work, row, state: str, reason: str, record_name: str, record_seal: str) -> None:
        with self.transaction(critical=True):
            updated = self.db.execute("UPDATE jobs SET status=?,record_name=?,record_seal=? WHERE task_id=? AND status=? AND execution=?",
                                      (state, record_name, record_seal, work.task_id, row["status"], row["execution"]))
            if updated.rowcount != 1:
                raise Refusal("STALE_ATTEMPT", "CONCLUDE_RACE")
            self._event(work, state, execution=row["execution"], reason=reason)

    def confirmations(self):
        rows = self.db.execute("SELECT body,logical_id,revision_id,record_name,record_seal,status FROM jobs"
                               " WHERE status IN ('ACKED','CONFLICT')")
        for row in rows:
            yield Work.from_dict(object_bytes(row["body"], 4096)), row

    def stop_attempt(self, work: Work, row, reason: str, *, retry: bool, abandoned: bool = False) -> str:
        allowed = retry and row["attempts"] <= self.limits.retries
        ready = 0 if abandoned or not allowed else self.clock.monotonic() + (2 ** (row["attempts"] - 1)) * 10**9
        next_status = "QUEUED" if allowed else ("FAILED" if retry else "REFUSED")
        state = "ABANDONED" if abandoned else ("FAILED" if retry else "REFUSED")
        with self.transaction(critical=True):
            self._event(work, state, execution=row["execution"], reason=reason)
            updated = self.db.execute(
                "UPDATE jobs SET status=?, ready=?, execution=NULL, expires=NULL, logical_id=NULL,revision_id=NULL"
                " WHERE task_id=? AND status=? AND execution=?",
                (next_status, ready, work.task_id, row["status"], row["execution"]))
            if updated.rowcount != 1:
                raise Refusal("STALE_ATTEMPT", "RETRY_RACE")
            if allowed:
                self._event(work, "QUEUED", reason="RETRY")
        return next_status

    def head(self) -> int:
        return self.db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]

    def events(self, scope: Scope, head: int, after: int, limit: int, *, family: bool = False) -> list[dict]:
        if scope.partition != self.partition:
            raise Refusal("INPUT_REFUSED", "JOURNAL_SCOPE")
        if family:
            rows = self.db.execute(
                "SELECT * FROM events WHERE instrument=? AND seq>? AND seq<=? ORDER BY seq LIMIT ?",
                (scope.instrument_id, after, head, limit))
        else:
            rows = self.db.execute(
                "SELECT * FROM events WHERE instrument=? AND agent=? AND seq>? AND seq<=? ORDER BY seq LIMIT ?",
                (scope.instrument_id, scope.agent_id, after, head, limit))
        return [dict(row) for row in rows]

    def recent_activity(self, scope: Scope, since: int, cap: int) -> list[dict]:
        if scope.partition != self.partition:
            raise Refusal("INPUT_REFUSED", "ACTIVITY_SCOPE")
        rows = self.db.execute(
            "SELECT * FROM events WHERE instrument=? AND epoch=? AND utc_ns>=?"
            " AND event IN ('RUNNING','WORKER_EXIT','ABANDONED','FAILED','REFUSED')"
            " ORDER BY seq DESC LIMIT ?", (scope.instrument_id, self.epoch, since, cap))
        return [dict(row) for row in reversed(rows.fetchall())]
