"""EX-MKT-04 : lecture seule des bougies publiées par ``observability.scanner_radar.bars_collect``.

La route recopie une série d'un contrat et y ajoute l'heure du serveur, la minute du prix et deux retards
séparés : celui de la lecture (``late``) et celui du prix (``price_late``). Elle ne
recalcule ni ne complète rien ; une panne reste une erreur, jamais une série vide.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from observability.operator_api.bounded_file import read_regular_file
from observability.scanner_radar.bars import MAX_BYTES, STEP_S, validate
from observability.scanner_radar.contract import SYMBOL

PATH_ENV = "OPERATOR_MARKET_CANDLES_DIR"
MAX_ROWS = 500
LATE_AFTER_MS = 180_000
REFUSE_AFTER_MS = 2 * 3_600_000
CLOCK_TOLERANCE_MS = 60_000


class CandlesUnavailable(Exception):
    def __init__(self, code: str, status: int = 503, read_ms: int | None = None):
        super().__init__(code)
        self.code, self.status, self.read_ms = code, status, read_ms


def read(symbol: str, interval: str, now_ms: int | None = None) -> dict:
    if SYMBOL.fullmatch(symbol) is None or interval not in STEP_S:
        raise CandlesUnavailable("CANDLES_BAD_REQUEST", 400)
    folder = os.environ.get(PATH_ENV, "").strip()
    if not folder:
        raise CandlesUnavailable("CANDLES_NOT_CONFIGURED")
    result = read_regular_file(Path(folder) / f"{symbol}.json", MAX_BYTES)
    if result.error is not None:
        raise CandlesUnavailable("CANDLES_MISSING" if result.error == "MISSING" else "CANDLES_UNREADABLE")
    try:
        doc = validate(json.loads(result.raw))
    except (ValueError, TypeError, KeyError, RecursionError):
        raise CandlesUnavailable("CANDLES_INVALID") from None
    if doc["symbol"] != symbol:
        raise CandlesUnavailable("CANDLES_INVALID")
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    age = now - doc["read_ms"]
    if age < -CLOCK_TOLERANCE_MS:
        raise CandlesUnavailable("CANDLES_FUTURE")
    if age > REFUSE_AFTER_MS:
        raise CandlesUnavailable("CANDLES_TOO_OLD", read_ms=doc["read_ms"])
    series = doc.pop("series")
    price_minute_ms = series["1m"][-1][0]
    # Le prix est la clôture de cette minute : il ne peut pas être plus récent que sa fin ni que la lecture.
    price_until_ms = min(price_minute_ms + 60_000, doc["read_ms"])
    return {
        **doc,
        "interval": interval,
        "step_ms": STEP_S[interval] * 1000,
        "price": series["1m"][-1][4],
        "price_minute_ms": price_minute_ms,
        "price_until_ms": price_until_ms,
        "price_late": now - price_until_ms > LATE_AFTER_MS,
        "rows": series[interval][-MAX_ROWS:],
        "served_ms": now,
        "late": age > LATE_AFTER_MS,
    }
