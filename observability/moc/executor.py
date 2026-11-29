"""SYNTHETIC local coordinator. One worker in flight for the entire MOC root."""

from __future__ import annotations

import fcntl
import os
import resource
import select
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

from .contracts import Refusal, canonical, object_bytes
from .proof_reader import FixtureCatalog
from .readers import History
from .publisher import Publisher, no_fault
from .queue import LEASED, WRITING, Clock, Lease, Queue
from .registry import PROFILES, SYNTHETIC, Scope, Work
from .report_contract import read_report
from .storage import Limits, ReadBudget, Volume, directory_fd, read_at
from .worker import READY

WORKER = Path(__file__).with_name("worker.py").resolve()
ROOT_SCHEMA = "cat.moc.synthetic-root/0.1"


def child_run(data: bytes, limits: Limits, remaining, started, *, probe: str = "echo",
              lock_fd: int | None = None) -> bytes:
    """Launch the generic worker, attest sandbox readiness, and bound its lifetime."""
    if len(data) > limits.report_bytes:
        raise Refusal("BUDGET_EXCEEDED", "WORKER_INPUT")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", str(WORKER), probe, str(limits.cpu_seconds), str(os.getpid())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            # A read-only lock stays held until a surviving child exits.
            # The sandbox grants no syscall access to that descriptor except close.
            pass_fds=() if lock_fd is None else (lock_fd,), cwd="/",
            env={"LANG": "C.UTF-8"}, start_new_session=True, bufsize=0)
    except OSError:
        raise Refusal("WORKER_UNAVAILABLE", "SPAWN") from None
    try:
        header = bytearray()
        while len(header) < len(READY):
            left = remaining()
            if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
                raise Refusal("WORKER_TIMEOUT", "SANDBOX_START")
            block = os.read(proc.stdout.fileno(), len(READY) - len(header))
            if not block:
                raise Refusal("WORKER_UNAVAILABLE", "SANDBOX_LOAD")
            header.extend(block)
        if bytes(header) != READY:
            raise Refusal("WORKER_UNAVAILABLE", "SANDBOX_PROTOCOL")
        started()
        try:
            output, _ = proc.communicate(data, timeout=max(0, remaining()))
        except subprocess.TimeoutExpired:
            raise Refusal("WORKER_TIMEOUT", "WALL_LIMIT") from None
        if proc.returncode == 74 or proc.returncode in (-signal.SIGXCPU, -signal.SIGKILL):
            raise Refusal("WORKER_RESOURCE", "CHILD_RESOURCE_EXIT")
        if proc.returncode:
            raise Refusal("WORKER_FAILED", "CHILD_EXIT")
        if len(output) > limits.report_bytes:
            raise Refusal("BUDGET_EXCEEDED", "WORKER_OUTPUT")
        return output
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
        proc.stdin.close()
        proc.stdout.close()


class Executor:
    def __init__(self, root: Path, catalog: FixtureCatalog, *, limits: Limits = Limits(),
                 clock: Clock = Clock(), fault=no_fault, runner=None):
        self.root = Path(root)
        checkout = WORKER.parents[2]
        if (not self.root.is_absolute() or self.root.resolve() != self.root
                or self.root == checkout or checkout in self.root.parents
                or self.root in checkout.parents):
            raise Refusal("INPUT_REFUSED", "LOCAL_RECIPE_ROOT")
        if any(p == self.root or self.root in p.parents or p in self.root.parents for p in catalog.roots.values()):
            raise Refusal("INPUT_REFUSED", "CATALOG_AND_STATE_MUST_BE_SEPARATE")
        if not self.root.exists():
            self.root.mkdir(mode=0o700)
        mode = self.root.stat()
        if mode.st_uid != os.geteuid() or stat.S_IMODE(mode.st_mode) & 0o077:
            raise Refusal("INPUT_REFUSED", "PRIVATE_RECIPE_ROOT_REQUIRED")
        self.catalog, self.limits, self.clock, self.fault = catalog, limits, clock, fault
        self.volume = Volume(self.root, limits)
        self._lock = os.open(self.root / "coordinator.lock",
                             os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        self.runner = runner if runner is not None else self._run_worker
        self.queues: dict[str, Queue] = {}
        self.publishers: dict[str, Publisher] = {}
        self.health = "RECOVERING"
        self.last_read_bytes = 0
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._open_partitions()
            self.recover()
            self.history = History(self)
        except BlockingIOError:
            self.close()
            raise Refusal("WRITER_BUSY", "MOC_GROUP") from None
        except BaseException:
            self.close()
            raise

    def _open_partitions(self) -> None:
        expected = {"schema": ROOT_SCHEMA, "partitions": sorted(self.catalog.roots), "evidence_kind": SYNTHETIC}
        fd = directory_fd(self.root)
        try:
            names = set(os.listdir(fd))
            if names == {"coordinator.lock"}:
                self.volume.check(16 * 1024, critical=True)
                marker = os.open("root.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o400, dir_fd=fd)
                with os.fdopen(marker, "wb") as file:
                    file.write(canonical(expected))
                    file.flush()
                    os.fsync(file.fileno())
                os.fsync(fd)
            else:
                found = object_bytes(read_at(fd, "root.json", 4096, ReadBudget(4096)), 4096)
                if found != expected or names - {"coordinator.lock", "root.json", *self.catalog.roots}:
                    raise Refusal("INPUT_REFUSED", "ROOT_PARTITIONS")
        finally:
            os.close(fd)
        for key in sorted(self.catalog.roots):
            partition = self.root / key
            journal = partition / "scientific"
            if not journal.exists():
                self.volume.check(16 * 1024, critical=True)
                partition.mkdir(mode=0o700, exist_ok=True)
                journal.mkdir(mode=0o700, exist_ok=True)
            qfd = directory_fd(partition)
            os.close(qfd)
            self.queues[key] = Queue(partition / "operational.sqlite", key, self.volume, self.limits, self.clock)
            self.publishers[key] = Publisher(journal, key, self.volume, self.limits)

    def close(self) -> None:
        for publisher in self.publishers.values():
            os.close(publisher.fd)
        self.publishers.clear()
        for queue in self.queues.values():
            queue.db.close()
        self.queues.clear()
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def _queue(self, scope: Scope) -> Queue:
        if not isinstance(scope, Scope) or scope.partition not in self.queues:
            raise Refusal("INPUT_REFUSED", "PARTITION_NOT_REGISTERED")
        return self.queues[scope.partition]

    def _issued(self) -> list:
        return [(queue, work, row) for queue in self.queues.values() for work, row in queue.issued()]

    def _available(self) -> None:
        if self.health in ("PUBLICATION_UNCERTAIN", "RECOVERING") or any(
            row["status"] in WRITING for _, _, row in self._issued()
        ):
            raise Refusal("PUBLICATION_UNCERTAIN", "RECONCILIATION_REQUIRED")

    def submit(self, work: Work) -> str:
        self._available()
        if self.health == "SATURATED":
            raise Refusal("BUDGET_EXCEEDED", "OPERATIONAL_RESERVE")
        self.catalog.authorize(work)
        queue = self._queue(work.scope)
        if queue.status(work) is not None:
            return "NO_OP"
        counts = [item.pending() for item in self.queues.values()]
        total = sum(x[0] for x in counts)
        octets = sum(x[1] for x in counts)
        ordinary = sum(x[2] for x in counts)
        if (total >= self.limits.queue_items or octets + len(canonical(work.as_dict())) > self.limits.queue_bytes
                or (work.scope.agent_id != "A06" and ordinary >= self.limits.queue_items - self.limits.quality_slots)):
            return self._defer(queue, work, "QUEUE_LIMIT")
        try:
            queue.add(work)
        except Refusal as exc:
            if exc.category != "BUDGET_EXCEEDED":
                raise
            return self._defer(queue, work, exc.detail)
        return "QUEUED"

    def _defer(self, queue: Queue, work: Work, reason: str) -> str:
        try:
            queue.defer(work, reason)
        except Refusal as exc:
            if exc.category == "BUDGET_EXCEEDED":
                self.health = "SATURATED"
            raise
        return "DEFERRED"

    def status(self, work: Work) -> str | None:
        self.catalog.authorize(work)
        return self._queue(work.scope).status(work)

    def pressure(self) -> dict:
        counts = [queue.pending() for queue in self.queues.values()]
        pending = sum(item[0] for item in counts)
        metadata = sum(item[1] for item in counts)
        return {"pending": pending, "metadata_bytes": metadata, "storage_bytes": self.volume.used(),
                "queue_warning": pending * 5 >= self.limits.queue_items * 4
                or metadata * 5 >= self.limits.queue_bytes * 4, "state": self.health}

    def take(self) -> Lease | None:
        """Lease one task globally, preferring available quality-profile work."""
        self._available()
        if self.health == "SATURATED":
            raise Refusal("BUDGET_EXCEEDED", "OPERATIONAL_RESERVE")
        for queue, work, row in self._issued():
            if self.clock.monotonic() < row["expires"]:
                return None
            queue.stop_attempt(work, row, "LEASE_EXPIRED", retry=True, abandoned=True)
        available = [w for q in self.queues.values() if (w := q.next_work()) is not None]
        if not available:
            return None
        chosen = min(available, key=lambda work: work.scope.agent_id != "A06")
        self.catalog.authorize(chosen)
        return self._queue(chosen.scope).lease(chosen)

    @staticmethod
    def _cpu() -> float:
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
        return time.process_time() + children.ru_utime + children.ru_stime

    def _remaining(self, lease: Lease, start_cpu: float) -> float:
        if self._cpu() - start_cpu >= self.limits.cpu_seconds:
            raise Refusal("WORKER_RESOURCE", "SUPERVISOR_CPU")
        return (lease.expires_ns - self.clock.monotonic()) / 1e9

    def _require_time(self, lease: Lease, start_cpu: float) -> None:
        if self._remaining(lease, start_cpu) <= 0:
            raise Refusal("STALE_ATTEMPT", "WALL_LIMIT")

    def _run_worker(self, data, limits, remaining, started):
        return child_run(data, limits, remaining, started, lock_fd=self._lock)

    def perform(self, lease: Lease) -> str:
        """Run a leased fixture and commit only a candidate matching its verified view."""
        self._available()
        queue = self._queue(lease.work.scope)
        queue._current(lease, ("LEASED",))
        self.catalog.authorize(lease.work)
        started = self._cpu()
        budget = ReadBudget(self.limits.read_bytes)
        granted = False
        publisher = self.publishers[lease.work.scope.partition]
        try:
            snapshot = self.catalog.inspect(lease.work, budget, report_cap=self.limits.report_bytes)
            self._require_time(lease, started)
            candidate = self.runner(snapshot.report_bytes, self.limits, lambda: self._remaining(lease, started),
                                    lambda: queue.worker_started(lease))
            queue.worker_exit(lease)
            if candidate != snapshot.report_bytes:
                raise Refusal("PROOF_CORRUPT", "CANDIDATE_NOT_ATTESTED")
            report = read_report(candidate, lease.work.scope, cap=self.limits.report_bytes)
            self._require_time(lease, started)
            queue.grant(lease, report["logical_id"], report["revision_id"])
            granted = True
            self.fault("after_grant")
            receipt = publisher.publish(lease, candidate, budget, self.fault,
                                        before_link=lambda: self._require_time(lease, started))
            publisher.confirm(receipt, budget, self.fault)
            self._require_time(lease, started)
            self.fault("before_ack")
            state = "CONFLICT" if receipt.status == "CONFLICT" else "ACKED"
            queue.conclude(lease.work, queue._current(lease, ("PUBLISHING",), expiry=False),
                           state, receipt.status, receipt.record.name, receipt.record.seal)
        except (Refusal, OSError) as exc:
            if granted:
                self.health = "PUBLICATION_UNCERTAIN"
                row = queue._row(lease.work)
                if row is not None and row["status"] == "PUBLISHING":
                    try:
                        queue.uncertain(lease)
                    except Refusal:
                        # PUBLISHING itself blocks wider progress and survives restart.
                        pass
                return "PUBLICATION_UNCERTAIN"
            row = queue._current(lease, LEASED, expiry=False)
            kind = exc.category if isinstance(exc, Refusal) else "LOCAL_IO"
            if row["status"] == "RUNNING" and kind.startswith("WORKER_"):
                queue.worker_exit(lease, kind)
            return queue.stop_attempt(lease.work, row, kind, retry=kind in (
                "WORKER_TIMEOUT", "WORKER_RESOURCE", "WORKER_FAILED", "STALE_ATTEMPT"))
        finally:
            self.last_read_bytes = budget.used
        self.fault("after_ack")
        return state

    def run_once(self) -> str:
        lease = self.take()
        return self.perform(lease) if lease else "EMPTY"

    def recover(self) -> None:
        """Clear a barrier only by inspecting a bounded, resynced scientific authority."""
        self.health = "RECOVERING"
        budget = ReadBudget(self.limits.read_bytes)
        try:
            for publisher in self.publishers.values():
                publisher.recover(budget)
            for key, queue in self.queues.items():
                journal = self.publishers[key]
                for work, row in queue.confirmations():
                    journal.check_confirmation(work.scope, row)
            for queue, work, row in self._issued():
                self.catalog.authorize(work)
                if row["status"] in LEASED:
                    queue.stop_attempt(work, row, "RESTART_FENCE", retry=True, abandoned=True)
                    continue
                journal = self.publishers[work.scope.partition]
                receipt = journal.reconcile(work.scope, row["logical_id"], row["revision_id"], row["execution"])
                if receipt is None:
                    queue.stop_attempt(work, row, "NO_DURABLE_RECORD", retry=True, abandoned=True)
                else:
                    journal.confirm(receipt, budget)
                    queue.conclude(work, row, "CONFLICT" if receipt.status == "CONFLICT" else "ACKED",
                                   receipt.status, receipt.record.name, receipt.record.seal)
        except (Refusal, OSError):
            self.health = "PUBLICATION_UNCERTAIN"
            raise
        finally:
            self.last_read_bytes = budget.used
        self.health = "READY"

    def profiles(self, partition: str, instrument_id: str) -> tuple[dict, ...]:
        scope = Scope(partition, instrument_id, "A01")
        self._queue(scope)
        return tuple({"scope": Scope(partition, instrument_id, key).as_dict(), "name": value[0],
                      "track": value[1], "connection_state": "NOT_CONNECTED"}
                     for key, value in PROFILES.items())
