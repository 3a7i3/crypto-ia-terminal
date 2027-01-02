"""SYS-TRIALS-02 L3-0 : sert le relevé ``cat.host-vitals/1``. GET seul, aucune mesure faite ici.

Les compteurs bruts ne servent qu'au producteur et ne sont pas rendus. Un relevé absent, refusé ou daté dans le futur
est une erreur nommée, jamais une machine « normale ».
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from observability.host_vitals import MAX_BYTES, valid
from observability.operator_api.bounded_file import read_regular_file

PATH_ENV = "OPERATOR_HOST_VITALS_PATH"
STALE_AFTER_MS = 15 * 60_000  # trois passages manqués, comme host_capacity_reader
FUTURE_MS = 60_000


def read_vitals(now_ms: int | None = None) -> tuple[dict | None, str | None]:
    configured = os.environ.get(PATH_ENV, "").strip()
    if not configured:
        return None, "HOST_VITALS_NOT_CONFIGURED"
    result = read_regular_file(Path(configured), MAX_BYTES)
    if result.error is not None:
        return None, "HOST_VITALS_MISSING" if result.error == "MISSING" else "HOST_VITALS_UNREADABLE"
    try:
        doc = json.loads(result.raw)
    except (ValueError, RecursionError):
        return None, "HOST_VITALS_INVALID"
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    if not valid(doc):
        return None, "HOST_VITALS_INVALID"
    if doc["observed_ms"] > now + FUTURE_MS:
        return None, "HOST_VITALS_FUTURE"
    del doc["counters"]
    return {**doc, "served_ms": now, "stale": now - doc["observed_ms"] > STALE_AFTER_MS}, None
