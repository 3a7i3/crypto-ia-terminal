"""The 1 Hz loop: read the publication, feed the observatory, archive closed minutes, refresh current.json.

No network is used. SIGTERM/SIGINT stop the loop at the next tick; the minute in progress is not archived
(it would be incomplete and a restart in the same minute would duplicate it): it is reported as abandoned.
"""
import os
import signal
import time

from observability.meo_observatory import archive as arc
from observability.meo_observatory import source as src
from observability.meo_observatory.timing import Observatory

CURRENT_SCHEMA = "meo-observatory-current/1"
CURRENT_EVERY_S = 10


class _Stop(Exception):
    pass


def run(input_path, fmt, base, nature, *, seconds=0, period=1.0, cap_bytes=arc.CAP_BYTES,
        wall_ms=lambda: time.time_ns() // 1_000_000, mono_ms=lambda: time.monotonic_ns() // 1_000_000,
        sleep=time.sleep):
    archive = arc.Archive(base, cap_bytes=cap_bytes, clock_ms=wall_ms).open()
    obs = Observatory(fmt, nature)
    started = wall_ms()
    stop = []

    def handler(*_):
        stop.append(True)

    old = {s: signal.signal(s, handler) for s in (signal.SIGTERM, signal.SIGINT)}
    tick = time.monotonic()
    reads = 0
    last_current = None
    try:
        while not stop and (not seconds or reads < seconds):
            reading = src.read(input_path, fmt)
            now_wall, now_mono = wall_ms(), mono_ms()
            for record in obs.ingest(reading, now_wall, now_mono):
                archive.append(record)
            reads += 1
            if last_current is None or now_mono - last_current >= CURRENT_EVERY_S * 1000:
                last_current = now_mono
                write_current(archive, obs, started, now_wall, input_path)
            tick += period
            delay = tick - time.monotonic()
            if delay < 0:
                # Late: do not burst to catch up (that would invent reads); restart the cadence from now.
                tick = time.monotonic()
                delay = 0
            sleep(delay)
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        try:
            write_current(archive, obs, started, wall_ms(), input_path, stopping=True)
        finally:
            archive.close()
    return 0


def write_current(archive, obs, started, now, input_path, stopping=False):
    doc = {
        "schema": CURRENT_SCHEMA, "written_ms": now, "nature": obs.nature, "input_format": obs.fmt,
        "input_path": str(input_path),
        "lock_guarantee": "B03_PRODUCER_LOCK_CHECKED" if obs.fmt == src.B03 else "NONE",
        "decision_use": False, "policy": obs.policy_ref,
        "process": {"started_ms": started, "pid": os.getpid(), "stopping": stopping,
                    "abandoned_minute_start_ms": obs.minute if stopping else None},
        "archive": archive.status(),
        "live": obs.current(),
    }
    archive.write_current(doc)
