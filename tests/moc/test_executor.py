from __future__ import annotations

import errno
import json
import os
import select
import signal
import sqlite3
import subprocess
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from observability.moc.activity import activity_view
from observability.moc.contracts import Refusal, canonical
from observability.moc.executor import Executor, child_run
from observability.moc.registry import PILOT, PROFILES, Scope
from observability.moc.storage import Limits, MIB, ReadBudget
from tests.moc.support import FixtureClock, Fixtures, golden, stamp


class Acceptance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state"
        self.clock = FixtureClock()
        self.fixtures = Fixtures(self.root, ("syn-alpha", "syn-beta"))

    def open(self, **settings):
        return Executor(self.state, self.fixtures.catalog(), clock=self.clock, **settings)

    def journal(self, partition="syn-alpha"):
        return self.state / partition / "scientific"

    def records(self, partition="syn-alpha"):
        return sorted(self.journal(partition).glob("*.json"))

    def saved_status(self, work):
        path = self.state / work.scope.partition / "operational.sqlite"
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            return db.execute("SELECT status FROM jobs WHERE task_id=?", (work.task_id,)).fetchone()[0]

    def test_C01_C18_same_code_distinct_instruments_and_partitions(self):
        a = self.fixtures.add()
        b = self.fixtures.add(instrument="kraken:spot:ETH/USDT")
        c = self.fixtures.add(partition="syn-beta")
        with self.open() as runtime:
            self.assertEqual([entry["name"] for entry in runtime.profiles("syn-alpha", PILOT)],
                             [value[0] for value in PROFILES.values()])
            for item in (a, b, c):
                self.assertEqual(runtime.submit(item), "QUEUED")
            for _ in (a, b, c):
                self.assertEqual(runtime.run_once(), "ACKED")
            for item in (a, b, c):
                page = runtime.history.page(item.scope, "REPORTS")
                self.assertEqual(len(page["items"]), 1)
                self.assertEqual(page["scope"], item.scope.as_dict())
                other = b if item == a else a
                revision = runtime.history.page(other.scope, "REPORTS")["items"][0]["revision_id"]
                self.assertIsNone(runtime.history.report(item.scope, revision))
            self.assertEqual((len(self.records()), len(self.records("syn-beta"))), (2, 1))

    def test_C04_same_science_under_distinct_attempts_no_op(self):
        report = golden("A02")
        a = self.fixtures.add(report=report)
        b = self.fixtures.add(report=report, pretty=True)
        with self.open() as runtime:
            self.assertEqual(runtime.submit(a), "QUEUED")
            self.assertEqual(runtime.run_once(), "ACKED")
            first = runtime.history.report(a.scope, report["revision_id"])
            self.clock.advance(5)
            self.assertEqual(runtime.submit(a), "NO_OP")
            self.assertEqual(runtime.submit(b), "QUEUED")
            self.assertEqual(runtime.run_once(), "ACKED")
            self.assertEqual(runtime.history.report(b.scope, report["revision_id"]), first)
            self.assertEqual(len(self.records()), 1)
            acknowledgements = [x for x in runtime.history.page(a.scope, "INVOCATIONS")["items"] if x["event"] == "ACKED"]
            self.assertEqual([x["reason"] for x in acknowledgements], ["COMMITTED", "NO_OP"])
            self.assertNotEqual(acknowledgements[0]["execution"], acknowledgements[1]["execution"])

    def test_C05_parent_fork_and_no_duplicate_conflict(self):
        initial = golden("A02")
        first = self.fixtures.add(report=initial)
        children = []
        for value in ("7", "8"):
            report = golden("A02")
            report["payload"]["measures"][0]["value"] = value
            report["supersedes"] = initial["revision_id"]
            report["revision_reason"] = "FIXTURE_CORRECTION"
            children.append(stamp(report))
        tasks = [first] + [self.fixtures.add(report=report) for report in children]
        tasks.append(self.fixtures.add(report=children[-1], pretty=True))
        with self.open() as runtime:
            for task in tasks:
                runtime.submit(task)
            self.assertEqual([runtime.run_once() for _ in tasks], ["ACKED", "ACKED", "CONFLICT", "CONFLICT"])
            seen = runtime.history.page(first.scope, "REPORTS")["items"]
            self.assertEqual([row["status"] for row in seen], ["COMMITTED", "COMMITTED", "CONFLICT"])
            self.assertEqual(runtime.history.report(first.scope, initial["revision_id"]), canonical(initial))

    def test_C06_late_evidence_and_cursor_scope(self):
        def late(proof, reference):
            if reference["id"] == "p1":
                proof["time"]["knowledge_seq"] = "4"

        bad = self.fixtures.add(mutate_proof=late)
        a = self.fixtures.add(suffix="a")
        b = self.fixtures.add(suffix="b")
        later = self.fixtures.add(suffix="c")
        with self.open() as runtime:
            runtime.submit(bad)
            self.assertEqual(runtime.run_once(), "REFUSED")
            self.assertEqual(runtime.history.page(bad.scope, "REPORTS")["state"], "EMPTY")
            for item in (a, b):
                runtime.submit(item)
                self.assertEqual(runtime.run_once(), "ACKED")
            head = runtime.history.page(a.scope, "REPORTS", limit=1)
            self.assertIsNotNone(head["next_cursor"])
            runtime.submit(later)
            runtime.run_once()
            page = runtime.history.page(a.scope, "REPORTS", cursor=head["next_cursor"])
            self.assertEqual((len(page["items"]), page["head"], page["next_cursor"]), (1, "2", None))
            for scope, family in ((Scope("syn-beta", PILOT, "A02"), False),
                                  (Scope("syn-alpha", "kraken:spot:ETH/USDT", "A02"), False), (a.scope, True)):
                with self.subTest(scope=scope), self.assertRaisesRegex(Refusal, "INVALID_CURSOR"):
                    runtime.history.page(scope, "REPORTS", family=family, cursor=head["next_cursor"])
            with self.assertRaisesRegex(Refusal, "INVALID_CURSOR"):
                runtime.history.page(a.scope, "INVOCATIONS", cursor=head["next_cursor"])

    def test_C06_same_knowledge_other_series_or_anchor_is_refused(self):
        def wrong_series(item, proof):
            if proof["id"] == "p1":
                item["source_series_id"] = "fixture:other-series"

        def wrong_anchor(item, proof):
            if proof["id"] == "p1":
                item["anchor"] = {**item["anchor"], "receipt_seq": "2"}

        bad = [self.fixtures.add(suffix="series", mutate_proof=wrong_series),
               self.fixtures.add(suffix="anchor", mutate_proof=wrong_anchor)]
        with self.open() as runtime:
            for task in bad:
                runtime.submit(task)
                self.assertEqual(runtime.run_once(), "REFUSED")
            self.assertFalse(self.records())

    def test_C02_C09_corrupt_or_missing_proof_is_never_a_publication(self):
        absent = self.fixtures.add(suffix="absent")
        corrupt = self.fixtures.add(suffix="corrupt")
        malformed = self.fixtures.add(mutate_proof=lambda record, ref: record.update(claim={}))
        for item, remove in ((absent, True), (corrupt, False)):
            manifest = json.loads(self.fixtures.file(item, item.manifest_sha256).read_bytes())
            target = self.fixtures.file(item, manifest["proofs"][0]["sha256"])
            target.unlink() if remove else target.write_bytes(b"{}")
        with self.open() as runtime:
            for item in (absent, corrupt, malformed):
                runtime.submit(item)
                self.assertEqual(runtime.run_once(), "REFUSED")
            events = runtime.history.page(absent.scope, "INVOCATIONS")["items"]
            self.assertEqual([x["reason"] for x in events if x["event"] == "REFUSED"],
                             ["PROOF_UNAVAILABLE", "PROOF_CORRUPT", "INPUT_REFUSED"])
            self.assertEqual(self.records(), [])

    def test_C02_read_budget_and_symlink_refuse_without_publication(self):
        a = self.fixtures.add(suffix="link")
        b = self.fixtures.add(suffix="budget")
        manifest = json.loads(self.fixtures.file(a, a.manifest_sha256).read_bytes())
        target = self.fixtures.file(a, manifest["proofs"][0]["sha256"])
        data = target.read_bytes()
        outside = self.root / "outside.json"
        outside.write_bytes(data)
        target.unlink()
        target.symlink_to(outside)
        catalog = self.fixtures.catalog()
        with self.assertRaisesRegex(Refusal, "READ_BYTES"):
            catalog.inspect(b, ReadBudget(1))
        with self.open() as runtime:
            runtime.submit(a)
            self.assertEqual(runtime.run_once(), "REFUSED")
            self.assertFalse(self.records())

    def test_C11_worker_operating_system_denies_file_and_network(self):
        task = self.fixtures.add()
        proof = self.fixtures.file(task, task.manifest_sha256)
        certificate = self.root / "synthetic-certificate.json"
        certificate.write_bytes(b"fixture")
        with self.open() as runtime:
            runtime.submit(task)
            runtime.run_once()
            targets = {"proof": proof, "config": self.state / "root.json", "certificate": certificate,
                       "queue": self.state / "syn-alpha" / "operational.sqlite", "journal": self.records()[0]}
            for role, target in targets.items():
                with self.subTest(role=role):
                    mode = target.stat().st_mode & 0o777
                    target.chmod(0o600)
                    expected = target.read_bytes()
                    deadline = time.monotonic() + 4
                    got = child_run(str(target).encode(), Limits(), lambda: deadline - time.monotonic(),
                                    lambda: None, probe="rights", lock_fd=runtime._lock)
                    self.assertEqual(json.loads(got), {key: errno.EPERM for key in
                                     ("read_file", "write_file", "network_socket")})
                    self.assertEqual(target.read_bytes(), expected)
                    target.chmod(mode)
                    self.trace("rights", {"role": role, **json.loads(got)})

    @staticmethod
    def trace(kind, item):
        if os.environ.get("MOC_ACCEPTANCE_TRACE") == "1":
            print("MOC_TRACE " + json.dumps({"kind": kind, **item}, sort_keys=True), flush=True)

    def test_C12_kill_at_publication_boundaries(self):
        # Real process deaths, including between the first fsync and the ACK.
        phases = ("after_grant", "before_temp", "after_temp_write", "after_file_fsync",
                  "after_link", "after_directory_fsync", "confirmation_start", "during_confirmation",
                  "after_confirmation", "before_ack", "after_ack")
        for ordinal, phase in enumerate(phases):
            with self.subTest(phase=phase):
                self.state = self.root / f"kill-{ordinal}"
                task = self.fixtures.add(suffix=str(ordinal))
                with self.open() as runtime:
                    runtime.submit(task)
                pid = os.fork()
                if pid == 0:
                    def fault(stage):
                        if stage == phase:
                            os._exit(77)
                    try:
                        with self.open(fault=fault) as runtime:
                            runtime.run_once()
                    finally:
                        os._exit(99)
                _, result = os.waitpid(pid, 0)
                self.assertEqual(os.waitstatus_to_exitcode(result), 77)
                before = self.saved_status(task)
                self.assertEqual(before, "ACKED" if phase == "after_ack" else "PUBLISHING")
                with self.open() as runtime:
                    recovered = runtime.status(task)
                    if ordinal < phases.index("after_link"):
                        self.assertEqual(recovered, "QUEUED")
                        self.assertEqual(runtime.run_once(), "ACKED")
                    else:
                        self.assertEqual(recovered, "ACKED")
                    self.assertEqual(len(self.records()), 1)
                    self.assertEqual(runtime.run_once(), "EMPTY")
                self.trace("process_death", {"phase": phase, "exit_code": 77, "before_recovery": before,
                           "after_recovery": recovered, "final_state": "ACKED", "scientific_records": 1})

    def test_C12_uncertainty_blocks_all_progress_until_verified(self):
        task = self.fixtures.add()
        other = self.fixtures.add(suffix="other", partition="syn-beta")

        def interrupted(stage):
            if stage == "during_confirmation":
                raise OSError("fixture read interruption")

        with self.open(fault=interrupted) as runtime:
            runtime.submit(task)
            self.assertEqual(runtime.run_once(), "PUBLICATION_UNCERTAIN")
            self.assertEqual(runtime.status(task), "PUBLICATION_UNCERTAIN")
            with self.assertRaisesRegex(Refusal, "RECONCILIATION_REQUIRED"):
                runtime.submit(other)
            self.assertEqual(len(self.records()), 1)
            runtime.recover()
            self.assertEqual(runtime.status(task), "ACKED")
            self.assertEqual(runtime.submit(other), "QUEUED")
        with self.open() as runtime:
            self.assertEqual(runtime.run_once(), "ACKED")
            self.assertEqual(len(self.records()), 1)

    def test_C12_uncertain_corrupt_record_cannot_be_acknowledged(self):
        task = self.fixtures.add()

        def interrupted(stage):
            if stage == "confirmation_start":
                raise OSError("confirmation")

        with self.open(fault=interrupted) as runtime:
            runtime.submit(task)
            self.assertEqual(runtime.run_once(), "PUBLICATION_UNCERTAIN")
            damaged = self.records()[0]
            damaged.chmod(0o600)
            damaged.write_bytes(b"{}")
            with self.assertRaisesRegex(Refusal, "INDEX_INCONSISTENT"):
                runtime.recover()
            self.assertEqual(runtime.status(task), "PUBLICATION_UNCERTAIN")
        with self.assertRaisesRegex(Refusal, "INDEX_INCONSISTENT"):
            self.open()
        self.assertEqual(self.saved_status(task), "PUBLICATION_UNCERTAIN")

    def test_C13_global_exclusion_expiry_and_restart_fence(self):
        task = self.fixtures.add()
        other = self.fixtures.add(partition="syn-beta")
        with self.open() as runtime:
            with self.assertRaisesRegex(Refusal, "WRITER_BUSY"):
                self.open()
            runtime.submit(task)
            runtime.submit(other)
            old = runtime.take()
            self.assertIsNone(runtime.take())
            self.clock.advance(31)
            newer = runtime.take()
            self.assertNotEqual(old.execution_id, newer.execution_id)
            with self.assertRaisesRegex(Refusal, "STALE_ATTEMPT"):
                runtime.perform(old)
            self.assertEqual(self.records(), [])
        with self.open() as runtime:
            with self.assertRaisesRegex(Refusal, "STALE_ATTEMPT"):
                runtime.perform(newer)
            self.assertEqual(runtime.run_once(), "ACKED")
            self.assertEqual(runtime.run_once(), "ACKED")

    def test_C13_supervisor_death_terminates_real_worker_before_restart(self):
        work = self.fixtures.add()
        with self.open() as runtime:
            runtime.submit(work)
        read_end, write_end = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_end)
            try:
                with self.open() as runtime:
                    original_popen = subprocess.Popen
                    worker_pid = None

                    def observed_popen(*args, **kwargs):
                        nonlocal worker_pid
                        child = original_popen(*args, **kwargs)
                        worker_pid = child.pid
                        return child

                    def runner(data, limits, remaining, started):
                        def ready():
                            started()
                            os.write(write_end, str(worker_pid).encode("ascii"))
                        with patch("observability.moc.executor.subprocess.Popen", side_effect=observed_popen):
                            return child_run(data, limits, remaining, ready, probe="timeout", lock_fd=runtime._lock)
                    runtime.runner = runner
                    runtime.run_once()
            finally:
                os._exit(99)
        os.close(write_end)
        try:
            self.assertTrue(select.select([read_end], [], [], 6)[0])
            worker_pid = int(os.read(read_end, 32))
            worker = os.pidfd_open(worker_pid)
            try:
                os.kill(pid, signal.SIGKILL)
                self.assertTrue(select.select([worker], [], [], 6)[0], "orphan worker")
            finally:
                os.close(worker)
        finally:
            os.close(read_end)
            waited, _ = os.waitpid(pid, os.WNOHANG)
            if not waited:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        self.assertEqual(self.saved_status(work), "RUNNING")
        with self.open() as runtime:
            self.assertEqual(runtime.status(work), "QUEUED")
            self.assertEqual(runtime.run_once(), "ACKED")
            self.assertEqual(len(self.records()), 1)
        self.trace("worker_parent_death", {"worker_terminated": True, "initial_state": "RUNNING",
                   "state_after_restart": "QUEUED", "final_state": "ACKED", "scientific_records": 1})

    def test_C13_wall_timeout_rlimit_as_and_bounded_retries(self):
        for probe, reason in (("timeout", "WORKER_TIMEOUT"), ("resource", "WORKER_RESOURCE")):
            with self.subTest(probe=probe):
                self.state = self.root / probe
                task = self.fixtures.add(suffix=probe)

                def runner(data, limits, remaining, started):
                    return child_run(data, limits, remaining, started, probe=probe)

                use = Limits(wall_seconds=0.35, retries=2)
                with self.open(limits=use, runner=runner) as runtime:
                    runtime.submit(task)
                    self.assertEqual(runtime.run_once(), "QUEUED")
                    self.assertEqual(runtime.run_once(), "EMPTY")
                    self.clock.advance(3)
                    self.assertEqual(runtime.run_once(), "QUEUED")
                    self.clock.advance(3)
                    self.assertEqual(runtime.run_once(), "FAILED")
                    self.assertEqual(runtime.run_once(), "EMPTY")
                    rows = runtime.history.page(task.scope, "INVOCATIONS", limit=100)["items"]
                    self.assertEqual(sum(r["reason"] == reason and r["event"] == "FAILED" for r in rows), 3)
                    self.assertFalse(self.records())

    def test_C14_cardinality_bytes_and_quality_reserve(self):
        normal = [self.fixtures.add(suffix=f"n{i}") for i in range(4)]
        quality = [self.fixtures.add("A06", suffix=f"q{i}", partition="syn-beta") for i in range(2)]
        with self.open(limits=Limits(queue_items=4, quality_slots=1)) as runtime:
            self.assertEqual([runtime.submit(w) for w in normal], ["QUEUED"] * 3 + ["DEFERRED"])
            self.assertEqual([runtime.submit(w) for w in quality], ["QUEUED", "DEFERRED"])
            self.assertEqual(runtime.pressure()["pending"], 4)
            self.assertTrue(runtime.pressure()["queue_warning"])
            self.assertEqual(runtime.take().work, quality[0])
        self.state = self.root / "byte-cap"
        with self.open(limits=Limits(queue_bytes=len(canonical(normal[0].as_dict())))) as runtime:
            self.assertEqual(runtime.submit(normal[0]), "QUEUED")
            self.assertEqual(runtime.submit(quality[0]), "DEFERRED")
            self.assertEqual(runtime.pressure()["pending"], 1)

    def test_C14_full_default_limits_and_threshold(self):
        ordinary = [self.fixtures.add(suffix=f"ordinary-{n}",
                    partition="syn-alpha" if n % 2 == 0 else "syn-beta") for n in range(225)]
        quality = [self.fixtures.add("A06", suffix=f"quality-{n}", partition="syn-beta") for n in range(33)]
        with self.open() as runtime:
            self.assertEqual([runtime.submit(work) for work in ordinary[:204]], ["QUEUED"] * 204)
            self.assertFalse(runtime.pressure()["queue_warning"])
            self.assertEqual(runtime.submit(ordinary[204]), "QUEUED")
            self.assertTrue(runtime.pressure()["queue_warning"])
            self.assertEqual([runtime.submit(work) for work in ordinary[205:]], ["QUEUED"] * 19 + ["DEFERRED"])
            self.assertEqual([runtime.submit(work) for work in quality], ["QUEUED"] * 32 + ["DEFERRED"])
            self.assertEqual(runtime.pressure()["pending"], 256)
            self.assertEqual(runtime.take().work, quality[0])
            self.trace("queue", {"ordinary_admitted": 224, "reserved_admitted": 32,
                                  "warning_first_task": 205, "state": runtime.pressure()})

    def test_C14_storage_quota_leaves_last_publication_readable(self):
        a = self.fixtures.add(suffix="kept")
        b = self.fixtures.add(suffix="deferred")
        with self.open(limits=Limits(storage_bytes=2 * MIB, reserve_bytes=MIB // 2)) as runtime:
            runtime.submit(a)
            self.assertEqual(runtime.run_once(), "ACKED")
            report_id = runtime.history.page(a.scope, "REPORTS")["items"][0]["revision_id"]
            fill = self.state / "synthetic-volume-fill"
            with fill.open("wb") as f:
                f.truncate(2 * MIB - MIB // 2 - runtime.pressure()["storage_bytes"] + 8192)
            self.assertEqual(runtime.submit(b), "DEFERRED")
            self.assertIsNotNone(runtime.history.report(a.scope, report_id))
            with fill.open("wb") as f:
                f.truncate(2 * MIB)
            with self.assertRaisesRegex(Refusal, "BUDGET_EXCEEDED"):
                runtime.submit(b)
            self.assertEqual(runtime.pressure()["state"], "SATURATED")
            self.assertIsNotNone(runtime.history.report(a.scope, report_id))

    def test_C15_index_inconsistency_and_durable_ack_witness(self):
        a = self.fixtures.add()
        with self.open() as runtime:
            runtime.submit(a)
            runtime.run_once()
            runtime.publishers[a.scope.partition].records.clear()
            with self.assertRaisesRegex(Refusal, "DERIVED_INDEX"):
                runtime.history.page(a.scope, "REPORTS")
            runtime.recover()
            self.assertEqual(runtime.history.page(a.scope, "REPORTS")["state"], "AVAILABLE")
        self.records()[0].unlink()
        with self.assertRaisesRegex(Refusal, "ACK_WITHOUT_RECORD"):
            self.open()

    def test_C16_C17_synthetic_activity_clock_and_nonconnected_state(self):
        a = self.fixtures.add("A06", report=golden("A06"))
        with self.open() as runtime:
            ordinary = activity_view(runtime, "syn-alpha", PILOT)
            self.assertTrue(all(row["current_state"] == "NOT_CONNECTED" for row in ordinary["lines"]))
            self.assertTrue(all(not row["segments"] for row in ordinary["lines"]))
            runtime.submit(a)
            lease = runtime.take()
            running = activity_view(runtime, "syn-alpha", PILOT, demonstration=True)
            self.assertTrue(all(not row["segments"] for row in running["lines"]))
            self.assertEqual(runtime.perform(lease), "ACKED")
            self.clock.advance(2)
            used = activity_view(runtime, "syn-alpha", PILOT, demonstration=True)
            self.assertEqual(used["evidence_kind"], "SYNTHETIC")
            self.assertEqual(len(used["lines"]), 6)
            quality = used["lines"][-1]
            self.assertEqual([s["state"] for s in quality["segments"]], ["RUNNING"])
            self.assertEqual(quality["current_state"], "UNKNOWN")
            other = activity_view(runtime, "syn-alpha", "kraken:spot:ETH/USDT", demonstration=True)
            self.assertTrue(all(not row["segments"] for row in other["lines"]))
            self.clock.wall += 4 * 10**9
            check = activity_view(runtime, "syn-alpha", PILOT, demonstration=True)
            self.assertEqual(check["lines"][-1]["reason_code"], "CLOCK_DISCONTINUITY")
            self.assertFalse(check["lines"][-1]["segments"])

    def test_C17_activity_clips_to_left_edge_and_never_extends(self):
        work = self.fixtures.add()
        def runner(data, limits, remaining, started):
            def start():
                started()
                self.clock.advance(10)
            return child_run(data, limits, remaining, start)
        with self.open(runner=runner) as runtime:
            runtime.submit(work)
            self.assertEqual(runtime.run_once(), "ACKED")
            self.clock.advance(895)
            view = activity_view(runtime, "syn-alpha", PILOT, demonstration=True, ttl_seconds=4)
            segment = view["lines"][1]["segments"][0]
            self.assertEqual(segment["started_at_utc"], view["window_start_utc"])
            self.assertLess(segment["ended_at_utc"], view["window_end_utc"])
            self.assertEqual(segment["ended_at_utc"], segment["observed_through_utc"])
            self.assertGreater(view["valid_until_utc"], view["server_observed_at_utc"])
            self.clock.advance(30)
            expired = activity_view(runtime, "syn-alpha", PILOT, demonstration=True)
            self.assertFalse(expired["lines"][1]["segments"])

    def test_C02_candidate_without_matching_attestation_is_refused(self):
        task = self.fixtures.add()
        def tampered(data, limits, remaining, start):
            start()
            return data + b" "
        with self.open(runner=tampered) as runtime:
            runtime.submit(task)
            self.assertEqual(runtime.run_once(), "REFUSED")
            self.assertFalse(self.records())
            rows = runtime.history.page(task.scope, "INVOCATIONS")["items"]
            self.assertEqual(rows[-1]["reason"], "PROOF_CORRUPT")

    def test_C16_C17_error_point_no_fabricated_duration(self):
        a = self.fixtures.add()
        def runner(data, limits, remaining, started):
            return child_run(data, limits, remaining, started, probe="resource")
        with self.open(runner=runner, limits=replace(Limits(), retries=0)) as runtime:
            runtime.submit(a)
            self.assertEqual(runtime.run_once(), "FAILED")
            view = activity_view(runtime, "syn-alpha", PILOT, demonstration=True)
            marker = view["lines"][1]["markers"][0]
            self.assertEqual(marker["reason_code"], "WORKER_RESOURCE")
            self.assertIn("at_utc", marker)
            self.assertNotIn("ended_at_utc", marker)


if __name__ == "__main__":
    unittest.main()
