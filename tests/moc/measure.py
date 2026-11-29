"""Measure a bounded public fixture campaign. This is not a cgroup qualification."""

from __future__ import annotations

import json
import math
import platform
import resource
import sqlite3
import tempfile
import time
from pathlib import Path

from observability.moc.executor import Executor
from observability.moc.registry import PILOT
from tests.moc.support import Fixtures


def usage(kind):
    sample = resource.getrusage(kind)
    return sample.ru_utime + sample.ru_stime, sample.ru_maxrss


def quantile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)]


def campaign():
    total_start = time.monotonic()
    parent_before, _ = usage(resource.RUSAGE_SELF)
    child_before, _ = usage(resource.RUSAGE_CHILDREN)
    with tempfile.TemporaryDirectory(prefix="moc-synthetic-bench-") as tmp:
        root = Path(tmp)
        fixtures = Fixtures(root, ("syn-alpha", "syn-beta"))
        for n in range(32):
            fixtures.add(agent="A06" if n % 8 == 0 else "A02", suffix=f"bench-{n}",
                         partition="syn-alpha" if n % 2 == 0 else "syn-beta",
                         instrument=PILOT if n % 3 == 0 else "kraken:spot:ETH/USDT")
        durations, waits, reads, children = [], [], [], []
        volume_peak = 0
        with Executor(root / "run", fixtures.catalog()) as runtime:
            sent_at = {}
            for task in fixtures.works:
                sent_at[task.task_id] = time.monotonic()
                assert runtime.submit(task) == "QUEUED"
            high = runtime.pressure()
            for _ in fixtures.works:
                lease = runtime.take()
                assert lease is not None
                start = time.monotonic()
                cpu_before, _ = usage(resource.RUSAGE_CHILDREN)
                assert runtime.perform(lease) == "ACKED"
                cpu_after, _ = usage(resource.RUSAGE_CHILDREN)
                children.append(cpu_after - cpu_before)
                durations.append(time.monotonic() - start)
                waits.append(start - sent_at[lease.work.task_id])
                reads.append(runtime.last_read_bytes)
                volume_peak = max(volume_peak, runtime.pressure()["storage_bytes"])
            assert runtime.run_once() == "EMPTY"
            ending = runtime.pressure()
        with Executor(root / "run", fixtures.catalog()) as runtime:
            assert all(runtime.status(w) == "ACKED" for w in fixtures.works)
            assert runtime.run_once() == "EMPTY"
            recovery_reads = runtime.last_read_bytes
        parent_after, parent_rss = usage(resource.RUSAGE_SELF)
        child_after, child_rss = usage(resource.RUSAGE_CHILDREN)
    return {
        "environment": {"kernel": platform.release(), "arch": platform.machine(),
                        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                        "cgroup_v2_visible": Path("/sys/fs/cgroup/cgroup.controllers").is_file()},
        "evidence_kind": "SYNTHETIC",
        "tasks": len(durations), "acked_after_restart": len(durations),
        "queue_peak_items": high["pending"], "queue_peak_metadata_bytes": high["metadata_bytes"],
        "storage_observed_boundary_peak_bytes": volume_peak, "storage_final_bytes": ending["storage_bytes"],
        "worker_cpu_peak_s": round(max(children), 6),
        "parent_cpu_delta_s": round(parent_after - parent_before, 6),
        "child_cpu_delta_s": round(child_after - child_before, 6),
        "parent_peak_rss_kib": parent_rss, "largest_child_peak_rss_kib": child_rss,
        "execution_p50_ms": round(1000 * quantile(durations, 0.5), 3),
        "execution_p95_ms": round(1000 * quantile(durations, 0.95), 3),
        "execution_max_ms": round(1000 * max(durations), 3),
        "wait_p95_ms": round(1000 * quantile(waits, 0.95), 3),
        "fixture_and_scientific_read_peak_bytes": max(reads),
        "fixture_and_scientific_read_total_bytes": sum(reads),
        "recovery_scientific_read_bytes": recovery_reads,
        "elapsed_s": round(time.monotonic() - total_start, 3),
        "limits": "Application checks and worker limits only. No effective MOC cgroup/volume proof.",
    }


if __name__ == "__main__":
    print(json.dumps(campaign(), indent=2, sort_keys=True))
