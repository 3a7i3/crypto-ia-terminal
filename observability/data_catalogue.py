"""DATA-03: strict reader for the reviewed data catalogue (read-only).

The catalogue is a reviewed governance document, not a live measurement. Its
freshness is the date of the last review; each entry keeps its own observation
date and its own last-production text. Nothing here scans the disk, opens a
dataset or decides a retention.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from observability.event_center_contract import utc_seconds
from observability.runtime_service_artifact import read_document

MAX_BYTES = 65_536
MAX_ENTRIES = 64
MAX_TEXT = 600
DEFAULT_PATH = "docs/catalogue/CAT_DATA_CATALOGUE.json"

TOP_KEYS = {"schema_version", "product", "authority", "mode", "revision", "source",
            "catalogue_observed_at_utc", "decision_status", "entries"}
ENTRY_KEYS = {"id", "label", "temporal_nature", "catalogue_status", "status_detail",
              "last_production", "observed_at", "quality", "retention", "recovery",
              "off_vps_copy", "profile_p", "evidence", "evidence_detail"}
TEMPORAL = {"HISTORICAL", "LIVE", "MIXED", "UNKNOWN", "NOT_APPLICABLE"}
STATUSES = {"RECENSEE", "INACCESSIBLE", "NON_RECENSEE"}
OFF_VPS = {"NONE_OBSERVED", "OUTSIDE_VPS", "UNKNOWN"}
PROFILE_P = {"INCLUDED", "PENDING_DECISION", "EXCLUDED", "NOT_IN_P"}
EVIDENCE = {"V", "R", "H", "U"}
DECISIONS = {"PENDING_OPERATOR_ARBITRATION", "ARBITRATED"}
_ID = re.compile(r"D\d{2}")
_OBSERVED = re.compile(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}Z)?")


def _text(value, *, nullable=False) -> bool:
    if value is None:
        return nullable
    return type(value) is str and 0 < len(value) <= MAX_TEXT and value == value.strip()


def _shape(value, keys) -> bool:
    return type(value) is dict and set(value) == keys


def _observed_seconds(value):
    if type(value) is not str or not _OBSERVED.fullmatch(value):
        return None
    return utc_seconds(value[:-1] + ":00Z" if "T" in value else value + "T00:00:00Z")


def valid_entry(entry) -> bool:
    if not _shape(entry, ENTRY_KEYS) or type(entry["id"]) is not str or not _ID.fullmatch(entry["id"]):
        return False
    if (entry["temporal_nature"] not in TEMPORAL or entry["catalogue_status"] not in STATUSES
            or entry["off_vps_copy"] not in OFF_VPS or entry["evidence"] not in EVIDENCE):
        return False
    if not (_text(entry["label"]) and _text(entry["evidence_detail"])
            and _text(entry["status_detail"], nullable=True)
            and _text(entry["last_production"], nullable=True)):
        return False
    if _observed_seconds(entry["observed_at"]) is None:
        return False
    quality, retention, recovery, profile = (entry[k] for k in ("quality", "retention", "recovery", "profile_p"))
    if not (_shape(quality, {"controls", "result"})
            and all(_text(quality[k], nullable=True) for k in quality)):
        return False
    # No retention duration is approved yet: the field exists, and stays empty.
    if not (_shape(retention, {"category", "approved"}) and _text(retention["category"])
            and _text(retention["approved"], nullable=True)):
        return False
    if not (_shape(recovery, {"criticality", "restore_level", "export_required", "method"})
            and all(_text(recovery[k]) for k in ("criticality", "restore_level", "export_required"))
            and _text(recovery["method"], nullable=True)):
        return False
    return (_shape(profile, {"status", "note"}) and profile["status"] in PROFILE_P
            and _text(profile["note"], nullable=True))


def valid(doc) -> bool:
    if not _shape(doc, TOP_KEYS):
        return False
    if (doc["schema_version"], doc["product"], doc["authority"], doc["mode"]) != (
            "1.0.0", "DataCatalogue", "DATA_GOVERNANCE_REVIEW", "READ_ONLY"):
        return False
    if not _text(doc["revision"]) or doc["decision_status"] not in DECISIONS:
        return False
    source = doc["source"]
    if not (_shape(source, {"name", "sha256"}) and _text(source["name"])
            and type(source["sha256"]) is str and re.fullmatch(r"[0-9a-f]{64}", source["sha256"])):
        return False
    reviewed = utc_seconds(doc["catalogue_observed_at_utc"])
    entries = doc["entries"]
    if reviewed is None or type(entries) is not list or not 0 < len(entries) <= MAX_ENTRIES:
        return False
    if not all(valid_entry(e) for e in entries):
        return False
    ids = [e["id"] for e in entries]
    if len(set(ids)) != len(ids):
        return False
    # An entry cannot claim an observation later than the catalogue review.
    return all(_observed_seconds(e["observed_at"]) <= reviewed for e in entries)


def read_catalogue(*, now_fn=time.time):
    """Return (document with catalogue_age_s, None) or (None, error_code)."""
    path = Path(os.getenv("DATA_CATALOGUE_PATH", DEFAULT_PATH))
    try:
        doc, _ = read_document(path, max_bytes=MAX_BYTES)
    except FileNotFoundError:
        return None, "DATA_CATALOGUE_MISSING"
    except (OSError, ValueError, TypeError, RecursionError):
        return None, "DATA_CATALOGUE_INVALID_ARTIFACT"
    if not valid(doc):
        return None, "DATA_CATALOGUE_INVALID_SCHEMA"
    age = now_fn() - utc_seconds(doc["catalogue_observed_at_utc"])
    if age < 0:
        return None, "DATA_CATALOGUE_FUTURE_TIMESTAMP"
    return {**doc, "catalogue_age_s": int(age)}, None
