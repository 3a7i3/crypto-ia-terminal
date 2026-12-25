"""EX-MKT-06 : lecture seule du contexte publié par ``observability.scanner_radar.collect --context``.

La route recopie la publication et y ajoute l'heure du serveur et un retard constaté. Elle ne recalcule et ne
complète rien ; une panne reste une erreur, jamais une valeur nulle.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from observability.operator_api.bounded_file import read_regular_file
from observability.scanner_radar.context import MAX_BYTES, validate

PATH_ENV = "OPERATOR_MARKET_CONTEXT_PATH"
LATE_AFTER_MS = 180_000  # une publication par minute ; la passe du quart d'heure peut en prendre deux
REFUSE_AFTER_MS = 2 * 3_600_000
CLOCK_TOLERANCE_MS = 60_000


class ContextUnavailable(Exception):
    pass


def read(now_ms: int | None = None) -> dict:
    configured = os.environ.get(PATH_ENV, "").strip()
    if not configured:
        raise ContextUnavailable("CONTEXT_NOT_CONFIGURED")
    result = read_regular_file(Path(configured), MAX_BYTES)
    if result.error is not None:
        raise ContextUnavailable("CONTEXT_MISSING" if result.error == "MISSING" else "CONTEXT_UNREADABLE")
    try:
        doc = validate(json.loads(result.raw))
    except (ValueError, TypeError, KeyError, RecursionError):
        raise ContextUnavailable("CONTEXT_INVALID") from None
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    age = now - doc["generated_ms"]
    if age < -CLOCK_TOLERANCE_MS:
        raise ContextUnavailable("CONTEXT_FUTURE")
    if age > REFUSE_AFTER_MS:
        raise ContextUnavailable("CONTEXT_TOO_OLD")
    return {**doc, "served_ms": now, "late": age > LATE_AFTER_MS}
