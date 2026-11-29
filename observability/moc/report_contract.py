"""MOC-02 report validation and the immutable L5 identity preimages.

The policies here are wire-format fixtures. They have no market data access,
scientific calculation or admission authority.
"""

from __future__ import annotations

import re

from .contracts import (
    Refusal, array, canonical, choice, decimal, digest, fields, fingerprint,
    index, object_bytes, token, tokens,
)
from .registry import FIXTURE_INSTRUMENTS, PROFILES, SYNTHETIC, Scope

SCHEMA = "cat.moc.report/0.1"
MAX_REPORT_BYTES = 32 * 1024
QUALITY = ("VERIFIED", "DEGRADED", "RESYNCING", "INVALID", "UNKNOWN", "NOT_AVAILABLE", "UNRESOLVED")
IDENTITY = ("schema_version", "type", "agent_id", "instrument_id", "binding_ref",
            "evidence_kind", "source_series_id")
TIME_AXES = ("NATIVE", "RECEIPT_SEQ")
PROOF_ROLES = ("SOURCE_REPORT", "OBSERVATION_QUALITY", "TRANSPORT_RECEIPT", "FIXTURE_CONTROL")
SIGNAL = re.compile(r"[A-Z][A-Z0-9_]{1,80}")


def logical_id(report: dict) -> str:
    preimage = {key: report[key] for key in IDENTITY}
    for group, names in (("method", ("id", "version")), ("scope", ("use_id", "channel", "anchor")),
                         ("time", ("axis", "basis"))):
        preimage.update({f"{group}.{name}": report[group][name] for name in names})
    return fingerprint(preimage)


def revision_id(report: dict) -> str:
    return fingerprint({key: value for key, value in report.items() if key != "revision_id"})


def reason(value) -> None:
    if not isinstance(value, str) or not SIGNAL.fullmatch(value):
        raise Refusal("INPUT_REFUSED", "REASON_CODE")


def _time(report: dict) -> None:
    when, scope = report["time"], report["scope"]
    fields(when, "axis basis receipt_bounds knowledge_seq")
    choice(when["axis"], TIME_AXES)
    choice(when["basis"], ("UNATTESTED",))
    if when["knowledge_seq"] is not None:
        index(when["knowledge_seq"])
    bounds = {}
    for bound in array(when["receipt_bounds"]):
        fields(bound, "session_id channel through_seq")
        key = (token(bound["session_id"], fixture=True), token(bound["channel"]))
        if key in bounds:
            raise Refusal("INPUT_REFUSED", "RECEIPT_DUPLICATE")
        bounds[key] = index(bound["through_seq"])
    if list(bounds) != sorted(bounds):
        raise Refusal("INPUT_REFUSED", "RECEIPT_ORDER")

    anchor = scope["anchor"]
    if report["type"] == "WINDOW":
        fields(anchor, "kind session_id start_ns end_ns segment_id")
        choice(anchor["kind"], ("WINDOW",))
        choice(when["axis"], ("NATIVE",))
        if index(anchor["start_ns"]) >= index(anchor["end_ns"]):
            raise Refusal("INPUT_REFUSED", "WINDOW_BOUNDS")
        index(anchor["segment_id"])
    else:
        fields(anchor, "kind session_id receipt_seq item_index event_code")
        choice(anchor["kind"], ("RECEIPT",))
        choice(when["axis"], ("RECEIPT_SEQ",))
        choice(anchor["event_code"], (report["payload"]["code"],))
        index(anchor["item_index"])
    key = (token(anchor["session_id"], fixture=True), scope["channel"])
    if key not in bounds or ("receipt_seq" in anchor and index(anchor["receipt_seq"]) > bounds[key]):
        raise Refusal("INPUT_REFUSED", "RECEIPT_BOUND")


def _coverage(coverage: dict, scope: dict) -> None:
    fields(coverage, "state ratio gaps")
    choice(coverage["state"], ("COVERED", "PARTIAL", "UNKNOWN"))
    if coverage["state"] == "UNKNOWN":
        if coverage["ratio"] is not None or coverage["gaps"] is not None:
            raise Refusal("INPUT_REFUSED", "UNKNOWN_COVERAGE")
        return
    anchor = scope["anchor"]
    if anchor["kind"] != "WINDOW":
        raise Refusal("INPUT_REFUSED", "COVERAGE_NEEDS_WINDOW")
    ratio = decimal(coverage["ratio"])
    gaps = array(coverage["gaps"])
    if len(coverage["ratio"].partition(".")[2]) > 12 or not 0 <= ratio <= 1:
        raise Refusal("INPUT_REFUSED", "COVERAGE_RATIO")
    if coverage["state"] == "COVERED" and (ratio != 1 or gaps):
        raise Refusal("INPUT_REFUSED", "COVERED_WITH_GAP")
    if coverage["state"] == "PARTIAL" and (ratio >= 1 or not gaps):
        raise Refusal("INPUT_REFUSED", "PARTIAL_WITHOUT_GAP")
    end = index(anchor["end_ns"])
    previous = index(anchor["start_ns"])
    for gap in gaps:
        fields(gap, "start_ns end_ns")
        start, stop = index(gap["start_ns"]), index(gap["end_ns"])
        if not previous <= start < stop <= end:
            raise Refusal("INPUT_REFUSED", "GAP_ORDER_OR_SCOPE")
        previous = stop


def _measure(measure: dict, refs: dict) -> str:
    fields(measure, "measure_id unit status value quality_proof_id proof_id", "bounds reason_code")
    name = token(measure["measure_id"])
    choice(measure["unit"], ("BTC", "count"))
    choice(measure["status"], ("VALUE", "BOUNDED", "UNKNOWN"))
    choice(measure["proof_id"], refs)
    quality_ref = token(measure["quality_proof_id"])
    if refs.get(quality_ref) != "OBSERVATION_QUALITY":
        raise Refusal("INPUT_REFUSED", "MEASURE_QUALITY_PROOF")
    status = measure["status"]
    if status == "VALUE":
        if "bounds" in measure or "reason_code" in measure:
            raise Refusal("INPUT_REFUSED", "VALUE_FIELDS")
        value = decimal(measure["value"])
        if measure["unit"] == "count":
            index(measure["value"])
        if name == "volume_base" and value < 0:
            raise Refusal("INPUT_REFUSED", "VOLUME_SIGN")
    else:
        reason(measure.get("reason_code"))
        if measure["value"] is not None or (status == "UNKNOWN" and "bounds" in measure):
            raise Refusal("INPUT_REFUSED", "UNKNOWN_VALUE")
        if status == "BOUNDED":
            bounds = fields(measure.get("bounds"), "lo hi")
            if measure["unit"] != "BTC" or decimal(bounds["lo"]) > decimal(bounds["hi"]):
                raise Refusal("INPUT_REFUSED", "MEASURE_BOUNDS")
    return name


def _method(report: dict) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    method, payload = report["method"], report["payload"]
    fields(method, "id version producer_ref numeric_profile")
    choice(method["version"], ("1",))
    token(method["producer_ref"], fixture=True)
    token(method["numeric_profile"], fixture=True)
    method_id = method["id"]
    if method_id == "FLOW_PROJECTION":
        choice(report["agent_id"], ("A02",))
        choice(report["type"], ("WINDOW",))
        return "FLOW_WINDOW", ("volume_base", "delta_base"), ("volume_base.value", "delta_base.bounds")
    if method_id == "QUALITY_PROJECTION":
        choice(report["agent_id"], ("A06",))
        choice(report["type"], ("EVENT",))
        return "SOURCE_TRANSPORT_INTERRUPTED", ("missing_trade_count",), ("transport_event",)
    choice(method_id, ("FIXTURE_PROJECTION",))
    choice(report["type"], ("DIAGNOSTIC",))
    return "FIXTURE_DIAGNOSTIC", ("synthetic_count",), ("synthetic_count.value",)


def _payload(report: dict, refs: dict) -> None:
    code, expected_order, required = _method(report)
    payload = fields(report["payload"], "code measures", "transport_event" if code == "SOURCE_TRANSPORT_INTERRUPTED" else "")
    choice(payload["code"], (code,))
    scope = report["scope"]
    use = {"FLOW_WINDOW": "TRADE_FLOW", "SOURCE_TRANSPORT_INTERRUPTED": "QUALITY_DIAGNOSTIC",
           "FIXTURE_DIAGNOSTIC": "FIXTURE_ONLY"}[code]
    choice(scope["use_id"], (use,))
    choice(scope["channel"], ("trade",) if use != "FIXTURE_ONLY" else ("fixture",))
    choice(report["admission"]["use_id"], ("TRADE_FLOW",) if use != "FIXTURE_ONLY" else ("FIXTURE_ONLY",))
    measures = array(payload["measures"])
    names = tuple(_measure(item, refs) for item in measures)
    if names != expected_order:
        raise Refusal("INPUT_REFUSED", "METHOD_MEASURE_ORDER")
    for measure in measures:
        unit = "BTC" if measure["measure_id"] in ("volume_base", "delta_base") else "count"
        choice(measure["unit"], (unit,))
    transport = payload.get("transport_event")
    if transport is not None:
        fields(transport, "state proof_id")
        choice(transport["state"], ("CLOSED",))
        if refs.get(token(transport["proof_id"])) != "TRANSPORT_RECEIPT":
            raise Refusal("INPUT_REFUSED", "TRANSPORT_PROOF")

    completeness = fields(report["completeness"], "state required missing", "reason_codes")
    choice(completeness["state"], ("PENDING", "PARTIAL", "COMPLETE", "UNAVAILABLE"))
    if tuple(tokens(completeness["required"])) != required:
        raise Refusal("INPUT_REFUSED", "METHOD_REQUIRED_ORDER")
    present = set()
    for measure in measures:
        if measure["status"] == "VALUE":
            present.add(measure["measure_id"] + ".value")
            if measure["measure_id"] == "delta_base":
                present.add("delta_base.bounds")  # exact delta is a degenerate interval
        if measure["status"] == "BOUNDED":
            present.add(measure["measure_id"] + ".bounds")
    if transport is not None:
        present.add("transport_event")
    missing = [key for key in required if key not in present]
    if tokens(completeness["missing"]) != missing:
        raise Refusal("INPUT_REFUSED", "COMPLETENESS_MISSING")
    if completeness["state"] == "COMPLETE" and (missing or (report["type"] == "WINDOW" and report["coverage"]["state"] != "COVERED")):
        raise Refusal("INPUT_REFUSED", "FALSE_COMPLETENESS")
    for item in tokens(completeness.get("reason_codes", [])):
        reason(item)
    if report["type"] == "WINDOW" and report["coverage"]["state"] != "COVERED" and present:
        raise Refusal("INPUT_REFUSED", "WINDOW_MEASURE_WITHOUT_COVERAGE")


def read_report(raw: bytes, scope: Scope | None = None, *, cap: int = MAX_REPORT_BYTES) -> dict:
    report = object_bytes(raw, min(cap, MAX_REPORT_BYTES))
    fields(report, "schema_version type agent_id instrument_id binding_ref source_series_id evidence_kind "
           "source_evidence_kind scope method admission time quality coverage completeness proof_refs "
           "payload logical_id revision_id supersedes", "revision_reason")
    choice(report["schema_version"], (SCHEMA,))
    choice(report["type"], ("WINDOW", "EVENT", "DIAGNOSTIC"))
    choice(report["evidence_kind"], (SYNTHETIC,))
    choice(report["source_evidence_kind"], (SYNTHETIC,))
    choice(report["instrument_id"], FIXTURE_INSTRUMENTS)
    choice(report["agent_id"], PROFILES)
    if scope and (report["instrument_id"], report["agent_id"]) != (scope.instrument_id, scope.agent_id):
        raise Refusal("INPUT_REFUSED", "REPORT_SCOPE")
    token(report["binding_ref"], fixture=True)
    token(report["source_series_id"], fixture=True)
    fields(report["scope"], "use_id channel anchor")
    token(report["scope"]["channel"])
    fields(report["admission"], "state use_id ref")
    choice(report["admission"]["state"], ("PROBATION", "DISCOVERED"))
    token(report["admission"]["ref"], fixture=True)

    refs = {}
    locators = set()
    for proof in array(report["proof_refs"], cap=32):
        fields(proof, "id role ref")
        key, locator = token(proof["id"]), token(proof["ref"], fixture=True)
        choice(proof["role"], PROOF_ROLES)
        if key in refs or locator in locators:
            raise Refusal("INPUT_REFUSED", "PROOF_DUPLICATE")
        refs[key] = proof["role"]
        locators.add(locator)
    if not refs or list(refs) != sorted(refs):
        raise Refusal("INPUT_REFUSED", "PROOF_ORDER")
    quality = fields(report["quality"], "state reason_codes proof_ids")
    choice(quality["state"], QUALITY)
    quality_ids = tokens(quality["proof_ids"], ordered=True)
    if not quality_ids or any(refs.get(key) != "OBSERVATION_QUALITY" for key in quality_ids):
        raise Refusal("INPUT_REFUSED", "QUALITY_PROOF")
    reasons = tokens(quality["reason_codes"])
    if quality["state"] != "VERIFIED" and not reasons:
        raise Refusal("INPUT_REFUSED", "QUALITY_REASON")
    for item in reasons:
        reason(item)

    fields(report["payload"], "code measures", "transport_event")
    _time(report)
    _coverage(report["coverage"], report["scope"])
    _payload(report, refs)

    logical, revision = digest(report["logical_id"]), digest(report["revision_id"])
    if report["supersedes"] is not None:
        digest(report["supersedes"])
        reason(report.get("revision_reason"))
        if report["supersedes"] == revision:
            raise Refusal("INPUT_REFUSED", "SELF_PARENT")
    elif "revision_reason" in report:
        raise Refusal("INPUT_REFUSED", "REVISION_WITHOUT_PARENT")
    if logical_id(report) != logical or revision_id(report) != revision:
        raise Refusal("INPUT_REFUSED", "REPORT_FINGERPRINT")
    if len(canonical(report)) > cap:
        raise Refusal("BUDGET_EXCEEDED", "CANONICAL_REPORT_BYTES")
    return report
