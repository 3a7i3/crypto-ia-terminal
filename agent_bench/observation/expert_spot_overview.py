"""Read-only deterministic MEO spot coverage review. Offline, no execution authority."""
import argparse
import json
import time
from collections import Counter
from pathlib import Path


def review(doc, now_ms):
    if doc["schema"] != "meo-spot-overview/1":
        raise ValueError("unsupported overview")
    missing = Counter()
    venues = {}
    comparable = 0
    identities = []
    findings = []
    seen = set()
    for row in doc["rows"]:
        pair = row["pair"]
        if pair in seen:
            findings.append("DUPLICATE_PAIR")
        seen.add(pair)
        for venue, book in row["books"].items():
            counts = venues.setdefault(venue, {"listed": 0, "valid_bbo": 0})
            counts["listed"] += 1
            if book is not None:
                counts["valid_bbo"] += 1
            facts = row.get("observations", {}).get(venue)
            if facts is None:
                missing["OBSERVATION_ABSENT"] += 1
            else:
                missing.update(facts["missing"])
        can_compare = doc["aligned"] and all(row["books"].get(v) for v in ("Kraken", "MEXC"))
        if can_compare:
            comparable += 1
        if bool(can_compare) != ("gap_bp" in row):
            findings.append("INCONSISTENT_COMPARISON")
        if row.get("gap_bp", 0) > 0:
            identities.append(pair)
    if comparable != doc["comparable"] or venues != doc["coverage"]:
        findings.append("COVERAGE_MISMATCH")
    age = now_ms - doc["received_ms"]
    if not 0 <= age <= 90000:
        findings.append("SNAPSHOT_EXPIRED_OR_FUTURE")
    if doc["source_errors"]:
        findings.append("SOURCE_UNAVAILABLE")
    if not doc["aligned"]:
        findings.append("COMPARISON_WINDOW_UNAVAILABLE")
    return {"domain": "MEO_SPOT_COVERAGE_REVIEW", "received_ms": doc["received_ms"],
            "reviewed_ms": now_ms, "age_ms": age, "coverage": venues, "comparable": comparable,
            "field_gaps": dict(missing), "findings": sorted(set(findings)),
            "positive_gap_symbols_to_check": sorted(identities),
            "verdict": "REVIEW_REQUIRED" if findings else "PARTIAL" if missing else "FIELDS_COMPLETE",
            "execution_authority": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    with args.snapshot.open("rb") as stream:
        body = stream.read(4_000_001)
    if len(body) > 4_000_000:
        raise ValueError("overview too large")
    print(json.dumps(review(json.loads(body), time.time_ns() // 1_000_000), sort_keys=True))
