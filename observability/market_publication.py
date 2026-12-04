"""DATA-05: qualify the served MARKET artifact against declared historical publications.

The cause established by DATA-01: ``/market`` serves the frozen #535 catalogue,
which no current producer updates, so the API rightly classifies it STALE.
This module does not change that classification and does not touch the
artifact. It hashes the bytes actually served and, only on an exact sha256
match with a reviewed declaration, says that the publication is historical by
intent. Anything else stays UNDECLARED.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import time
from datetime import datetime, timezone
from pathlib import Path

from observability.event_center_contract import utc_seconds
from observability.runtime_service_artifact import read_document

MAX_ARTIFACT_BYTES = 4 * 1024 * 1024
DEFAULT_REGISTRY = "docs/catalogue/HISTORICAL_PUBLICATIONS.json"
ENTRY_KEYS = {"artifact_sha256", "reference", "catalogue_id", "intended_use",
              "data_generated_at_utc", "published_at_utc", "note"}


def _text(value, limit=400) -> bool:
    return type(value) is str and 0 < len(value) <= limit and value == value.strip()


def valid_registry(doc) -> bool:
    if type(doc) is not dict or set(doc) != {"schema_version", "product", "authority", "publications"}:
        return False
    if (doc["schema_version"], doc["product"], doc["authority"]) != (
            "1.0.0", "HistoricalPublicationRegistry", "DATA_GOVERNANCE_REVIEW"):
        return False
    rows = doc["publications"]
    if type(rows) is not list or not 0 < len(rows) <= 32:
        return False
    for row in rows:
        if type(row) is not dict or set(row) != ENTRY_KEYS:
            return False
        if type(row["artifact_sha256"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", row["artifact_sha256"]):
            return False
        if row["intended_use"] != "HISTORICAL_FROZEN":
            return False
        if type(row["catalogue_id"]) is not str or not re.fullmatch(r"D\d{2}", row["catalogue_id"]):
            return False
        if not (_text(row["reference"], 64) and _text(row["note"])):
            return False
        generated, published = utc_seconds(row["data_generated_at_utc"]), utc_seconds(row["published_at_utc"])
        if generated is None or published is None or generated > published:
            return False
    return len({row["artifact_sha256"] for row in rows}) == len(rows)


def artifact_sha256(path: Path) -> str:
    """sha256 of the served bytes; bounded, regular file, no symlink."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("INVALID_PATH")
        raw = source.read(MAX_ARTIFACT_BYTES + 1)
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise ValueError("OUTPUT_LIMIT")
    return hashlib.sha256(raw).hexdigest()


def qualify(market_path: Path, *, now_fn=time.time):
    """Return (qualification, None) or (None, error_code)."""
    registry_path = Path(os.getenv("MARKET_PUBLICATION_REGISTRY_PATH", DEFAULT_REGISTRY))
    try:
        registry, _ = read_document(registry_path)
    except (OSError, ValueError, TypeError, RecursionError):
        return None, "MARKET_PUBLICATION_REGISTRY_INVALID"
    if not valid_registry(registry):
        return None, "MARKET_PUBLICATION_REGISTRY_INVALID"
    try:
        digest = artifact_sha256(market_path)
    except (OSError, ValueError):
        return None, "MARKET_PUBLICATION_ARTIFACT_UNAVAILABLE"
    match = next((row for row in registry["publications"] if row["artifact_sha256"] == digest), None)
    checked = datetime.fromtimestamp(now_fn(), timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {
        "schema_version": "1.0.0",
        "product": "MarketPublicationQualification",
        "authority": "DATA_GOVERNANCE_REVIEW",
        "mode": "READ_ONLY",
        "publication_class": "HISTORICAL_FROZEN" if match else "UNDECLARED",
        "artifact_sha256": digest,
        "declaration": None if match is None else {k: match[k] for k in sorted(ENTRY_KEYS - {"artifact_sha256"})},
        "checked_at_utc": checked,
    }, None
