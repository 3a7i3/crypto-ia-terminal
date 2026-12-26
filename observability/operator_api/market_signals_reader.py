"""EX-MKT-14 : lecture seule des signaux publiés par ``observability.scanner_radar.collect --context``.

La route recopie la publication, posée à côté du contexte, sans rien recalculer ; une panne reste une erreur.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from observability.operator_api.bounded_file import read_regular_file
from observability.operator_api.market_context_reader import PATH_ENV
from observability.scanner_radar.signals import MAX_BYTES, NAME, validate

REFUSE_AFTER_MS = 2 * 3_600_000


class SignalsUnavailable(Exception):
    pass


def read(now_ms: int | None = None) -> dict:
    configured = os.environ.get(PATH_ENV, "").strip()
    if not configured:
        raise SignalsUnavailable("SIGNALS_NOT_CONFIGURED")
    result = read_regular_file(Path(configured).with_name(NAME), MAX_BYTES)
    if result.error is not None:
        raise SignalsUnavailable("SIGNALS_MISSING" if result.error == "MISSING" else "SIGNALS_UNREADABLE")
    try:
        doc = validate(json.loads(result.raw))
    except (ValueError, RecursionError):
        raise SignalsUnavailable("SIGNALS_INVALID") from None
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    if now - doc["window_end_ms"] > REFUSE_AFTER_MS:
        raise SignalsUnavailable("SIGNALS_TOO_OLD")
    return doc
