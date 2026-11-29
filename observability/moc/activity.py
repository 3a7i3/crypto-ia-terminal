"""Passive T07-oriented projection of bounded synthetic supervisor evidence."""

from __future__ import annotations

from datetime import datetime, timezone

from .contracts import Refusal, fingerprint
from .registry import PROFILES, SYNTHETIC, Scope

SCHEMA = "cat.moc.activity/0.1"
NS = 10**9
WINDOW_NS = 15 * 60 * NS
MAX_OPERATIONS = 256


def utc(ns: int) -> str:
    seconds, fraction = divmod(ns, NS)
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + f".{fraction:09d}Z"


def _evidence(partition: str, event: dict) -> str:
    return fingerprint({"partition": partition, "sequence": str(event["seq"]),
                        "epoch": str(event["epoch"]), "execution": event["execution"],
                        "event": event["event"], "utc_ns": str(event["utc_ns"]),
                        "mono_ns": str(event["mono_ns"]), "reason": event["reason"]})


def _line(partition, key, events, start, end, now_mono, tolerance, truncated, demo) -> dict:
    name, track, label = PROFILES[key]
    result = {"agent_id": key, "agent_role": "MOC_OBSERVER", "name": name, "track": track, "label": label,
              "connection_state": "SYNTHETIC" if demo else "NOT_CONNECTED",
              "current_state": "UNKNOWN" if demo else "NOT_CONNECTED",
              "last_activity_at": None, "last_report_at": None, "segments": [], "markers": [],
              "coverage": "PARTIAL" if demo else "UNKNOWN"}
    if not demo:
        return result
    open_attempts = {}
    accepted = []
    last = None
    for event in events:
        t, mono = event["utc_ns"], event["mono_ns"]
        if event["agent"] != key:
            continue
        if t > end or mono > now_mono or (last is not None and (t < last[0] or mono < last[1])):
            result["markers"] = []
            result["reason_code"] = "CLOCK_DISCONTINUITY"
            return result
        if last is not None and abs((t - last[0]) - (mono - last[1])) > tolerance:
            result["markers"] = []
            result["reason_code"] = "CLOCK_DISCONTINUITY"
            return result
        last = (t, mono)
        eid = event["execution"]
        if event["event"] == "RUNNING" and eid and eid not in open_attempts:
            open_attempts[eid] = event
        elif event["event"] == "WORKER_EXIT" and eid in open_attempts:
            begin = open_attempts.pop(eid)
            left, right = max(start, begin["utc_ns"]), min(end, t)
            if left < right:
                segment = {"execution_id": eid, "state": "RUNNING", "started_at_utc": utc(left),
                           "ended_at_utc": utc(right), "observed_through_utc": utc(right),
                           "evidence_refs": [_evidence(partition, begin), _evidence(partition, event)],
                           "clock_basis": "HOST_UTC_MONOTONIC_CHECKED"}
                if accepted and left < accepted[-1][0]:
                    result["markers"] = []
                    result["reason_code"] = "OVERLAPPING_EXECUTIONS"
                    return result
                accepted.append((right, segment))
            if event["reason"] and start <= t <= end:
                result["markers"].append({"state": "ERROR", "at_utc": utc(t),
                                          "reason_code": event["reason"], "evidence_ref": _evidence(partition, event)})
        elif event["event"] in ("ABANDONED", "FAILED", "REFUSED"):
            open_attempts.pop(eid, None)
            if start <= t <= end and event["event"] == "REFUSED":
                result["markers"].append({"state": "ERROR", "at_utc": utc(t),
                                          "reason_code": event["reason"], "evidence_ref": _evidence(partition, event)})
    if last is not None and abs((end - last[0]) - (now_mono - last[1])) > tolerance:
        result["markers"] = []
        result["reason_code"] = "CLOCK_DISCONTINUITY"
        return result
    result["segments"] = [segment for _, segment in accepted]
    if last is not None and last[0] >= start:
        result["last_activity_at"] = utc(last[0])
    if truncated:
        result["reason_code"] = "EVENT_LIMIT"
    return result


def activity_view(executor, partition: str, instrument_id: str, *, demonstration: bool = False,
                  ttl_seconds: int = 5, clock_tolerance_ns: int = 100_000_000) -> dict:
    """A local candidate projection. The ordinary Terminal surface stays unconnected."""
    scope = Scope(partition, instrument_id, "A01")
    queue = executor._queue(scope)
    if (type(demonstration) is not bool or type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 60
            or type(clock_tolerance_ns) is not int or not 0 <= clock_tolerance_ns <= NS):
        raise Refusal("INPUT_REFUSED", "ACTIVITY_PARAMETERS")
    now, mono = executor.clock.sample()
    start = now - WINDOW_NS
    # A preceding start can prove the part of a completed invocation visible at the left edge.
    events = queue.recent_activity(scope, start - int(executor.limits.wall_seconds * NS),
                                   MAX_OPERATIONS + 1) if demonstration else []
    truncated = len(events) > MAX_OPERATIONS
    lines = [_line(partition, key, events[-MAX_OPERATIONS:], start, now, mono,
                   clock_tolerance_ns, truncated, demonstration) for key in PROFILES]
    return {"schema_version": SCHEMA, "partition": partition, "instrument_id": instrument_id,
            "source_id": "fixture:moc03b-supervisor", "source_version": "1",
            "evidence_kind": SYNTHETIC, "demonstration": demonstration,
            "window_start_utc": utc(start), "window_end_utc": utc(now),
            "server_observed_at_utc": utc(now), "valid_until_utc": utc(now + ttl_seconds * NS),
            "coverage": "PARTIAL" if demonstration else "UNKNOWN",
            "availability": "AVAILABLE" if demonstration else "NOT_CONNECTED",
            "lines": lines}
