"""EX-MKT-04 : lecture seule du fichier publié par ``observability.scanner_radar.collect``.

La route recopie la publication et y ajoute l'heure du serveur et un retard constaté. Elle ne
recalcule, ne reclasse et ne complète rien ; une panne reste une erreur, jamais une liste vide.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from observability.operator_api.bounded_file import read_regular_file
from observability.scanner_radar.contract import MAX_BYTES, WINDOW_MS, validate

PATH_ENV = "OPERATOR_SCANNER_RADAR_PATH"
LATE_AFTER_MS = WINDOW_MS + 5 * 60_000  # le quart d'heure suivant aurait dû être publié
REFUSE_AFTER_MS = 2 * 3_600_000  # au-delà, le classement n'est plus montré
CLOCK_TOLERANCE_MS = 60_000


class RadarUnavailable(Exception):
    def __init__(self, code: str, last_window_end_ms: int | None = None):
        super().__init__(code)
        self.code = code
        self.last_window_end_ms = last_window_end_ms


def read(now_ms: int | None = None) -> dict:
    configured = os.environ.get(PATH_ENV, "").strip()
    if not configured:
        raise RadarUnavailable("RADAR_NOT_CONFIGURED")
    result = read_regular_file(Path(configured), MAX_BYTES)
    if result.error is not None:
        raise RadarUnavailable("RADAR_MISSING" if result.error == "MISSING" else "RADAR_UNREADABLE")
    try:
        doc = validate(json.loads(result.raw))
    except (ValueError, TypeError, KeyError, RecursionError):
        raise RadarUnavailable("RADAR_INVALID") from None
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    if doc["generated_ms"] > now + CLOCK_TOLERANCE_MS:
        raise RadarUnavailable("RADAR_FUTURE")
    end = doc["window"]["end_ms"]
    if now - end > REFUSE_AFTER_MS:
        raise RadarUnavailable("RADAR_TOO_OLD", end)
    return {**doc, "served_ms": now, "late": now - end > LATE_AFTER_MS}
