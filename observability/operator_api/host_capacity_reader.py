"""DATA-04: read the per-VM capacity documents published by observability.host_capacity.

Configuration (operator drop-in): OPERATOR_HOST_CAPACITY_FILES =
"cat-operators=/var/lib/cat-host-capacity/cat-operators.json,agents=/srv/cat-obs/reports/host-capacity/agents.json".
Every expected host is always listed: a missing or invalid file is a visible
state, never an absent row (UNKNOWN ≠ 0). Nothing here scans a directory.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path

from observability.host_capacity import HOST_ID, valid
from observability.runtime_service_artifact import read_document

STALE_AFTER_S = 900          # 3 publication periods of 5 min
DISK_ALERT_RATIO = 0.80      # proposal D4, shown as a flag, decides nothing
MAX_BYTES = 65_536


def configured() -> list[tuple[str, Path]] | None:
    raw = os.getenv("OPERATOR_HOST_CAPACITY_FILES", "").strip()
    if not raw:
        return None
    rows = []
    for item in raw.split(","):
        host, _, path = item.strip().partition("=")
        if not HOST_ID.fullmatch(host) or not path.startswith("/"):
            return None
        rows.append((host, Path(path)))
    return rows if 0 < len(rows) <= 8 and len({h for h, _ in rows}) == len(rows) else None


def _seconds(stamp: str) -> float:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def read_host(host: str, path: Path, now: float) -> dict:
    try:
        doc, _ = read_document(path, max_bytes=MAX_BYTES)
    except FileNotFoundError:
        return {"host": host, "status": "MISSING", "age_s": None, "snapshot": None}
    except (OSError, ValueError, TypeError, RecursionError):
        return {"host": host, "status": "INVALID", "age_s": None, "snapshot": None}
    if not valid(doc) or doc["host"] != host:
        return {"host": host, "status": "INVALID", "age_s": None, "snapshot": None}
    age = now - _seconds(doc["observed_at"])
    if age < -60:
        return {"host": host, "status": "FUTURE_TIMESTAMP", "age_s": None, "snapshot": None}
    for fs in doc["filesystems"]:
        fs["usage_alert"] = fs["total_bytes"] > 0 and fs["used_bytes"] >= DISK_ALERT_RATIO * fs["total_bytes"]
    return {"host": host, "status": "STALE" if age > STALE_AFTER_S else "FRESH",
            "age_s": max(0, int(age)), "snapshot": doc}


def read_hosts(*, now_fn=time.time):
    """Return (document, None) or (None, error_code)."""
    rows = configured()
    if rows is None:
        return None, "HOST_CAPACITY_NOT_CONFIGURED"
    now = now_fn()
    return {"schema": "cat.operator.host-capacities/1", "stale_after_s": STALE_AFTER_S,
            "disk_alert_ratio": DISK_ALERT_RATIO,
            "hosts": [read_host(h, p, now) for h, p in rows]}, None
