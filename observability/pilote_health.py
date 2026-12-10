"""STAB-1 : santé du tick horaire du Pilote (cat.pilote-health/1), stdlib seulement.

Chaque passage du tick (deploy/mdl_paper/mdl-paper-tick.sh) se termine, réussi ou non, par
`record` : le document garde le dernier passage (étape en échec, code de sortie, paires
collectées), la dernière réussite, les échecs consécutifs et l'historique des 7 derniers jours.
Le tick lui-même n'est jamais modifié : ce module ne fait qu'écrire un constat.

    python3 -I observability/pilote_health.py record --pub DIR --status OK|FAIL --step STEP \
        --started 2026-12-08T22:02:00Z --exit-code 0 --code-sha SHA [--pairs-ok N --pairs-failed M]
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = "cat.pilote-health/1"
FILE = "pilote-health.json"
HISTORY_DAYS = 7
MAX_HISTORY = 24 * HISTORY_DAYS + 24
STATUSES = ("OK", "FAIL")
STEPS = ("PREPARE", "DISK", "PRECHECK", "COLLECT", "TICK", "PUBLISH", "VERIFY", "DONE")  # DISK, PRECHECK : audit 2026-12-10
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_SHA = re.compile(r"[0-9a-f]{40}|UNKNOWN")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seconds(stamp: str) -> float:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _count(value) -> bool:
    return value is None or (type(value) is int and 0 <= value <= 100_000)


def valid_run(run) -> bool:
    keys = {"started_at", "ended_at", "status", "step", "exit_code", "code_sha", "pairs_ok", "pairs_failed"}
    if type(run) is not dict or set(run) != keys:
        return False
    if not all(type(run[k]) is str and _STAMP.fullmatch(run[k]) for k in ("started_at", "ended_at")):
        return False
    if run["ended_at"] < run["started_at"] or run["status"] not in STATUSES or run["step"] not in STEPS:
        return False
    if type(run["exit_code"]) is not int or not 0 <= run["exit_code"] <= 255:
        return False
    if (run["status"] == "OK") != (run["exit_code"] == 0 and run["step"] == "DONE"):
        return False
    return type(run["code_sha"]) is str and bool(_SHA.fullmatch(run["code_sha"])) and _count(run["pairs_ok"]) \
        and _count(run["pairs_failed"])


def valid(doc) -> bool:
    keys = {"schema", "last_run", "last_ok_at", "consecutive_failures", "history"}
    if type(doc) is not dict or set(doc) != keys or doc["schema"] != SCHEMA:
        return False
    if not valid_run(doc["last_run"]):
        return False
    if doc["last_ok_at"] is not None and not (type(doc["last_ok_at"]) is str and _STAMP.fullmatch(doc["last_ok_at"])):
        return False
    if type(doc["consecutive_failures"]) is not int or not 0 <= doc["consecutive_failures"] <= MAX_HISTORY:
        return False
    hist = doc["history"]
    if type(hist) is not list or not 0 < len(hist) <= MAX_HISTORY or not all(valid_run(r) for r in hist):
        return False
    if hist[-1] != doc["last_run"]:
        return False
    return all(a["started_at"] <= b["started_at"] for a, b in itertools.pairwise(hist))


def record(previous: dict | None, run: dict) -> dict:
    """Ajoute un passage ; garde 7 jours d'historique compté depuis ce passage."""
    if not valid_run(run):
        raise ValueError("passage invalide")
    hist = list(previous["history"]) if previous and valid(previous) else []
    hist = [r for r in hist if r["started_at"] <= run["started_at"]] + [run]
    cutoff = (datetime.fromtimestamp(_seconds(run["started_at"]), timezone.utc)
              - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    hist = [r for r in hist if r["started_at"] >= cutoff][-MAX_HISTORY:]
    failures = 0
    for r in reversed(hist):
        if r["status"] == "OK":
            break
        failures += 1
    last_ok = next((r["ended_at"] for r in reversed(hist) if r["status"] == "OK"), None)
    if last_ok is None and previous and valid(previous):
        last_ok = previous["last_ok_at"]
    return {"schema": SCHEMA, "last_run": run, "last_ok_at": last_ok,
            "consecutive_failures": failures, "history": hist}


def load(path: Path) -> dict | None:
    try:
        with path.open("rb") as stream:
            data = stream.read(1_000_001)
        doc = json.loads(data) if len(data) <= 1_000_000 else None
    except (OSError, ValueError):
        return None
    return doc if valid(doc) else None


def write(doc: dict, pub: Path) -> Path:
    target = pub / FILE
    with tempfile.NamedTemporaryFile("w", dir=pub, prefix=".pilote-health.", suffix=".partial", delete=False) as s:
        tmp = Path(s.name)
        try:
            os.fchmod(s.fileno(), 0o644)
            json.dump(doc, s, sort_keys=True, separators=(",", ":"), allow_nan=False)
            s.flush()
            os.fsync(s.fileno())
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
    return target


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="pilote_health")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--pub", type=Path, required=True)
    r.add_argument("--status", choices=STATUSES, required=True)
    r.add_argument("--step", choices=STEPS, required=True)
    r.add_argument("--started", required=True)
    r.add_argument("--exit-code", type=int, required=True)
    r.add_argument("--code-sha", default="UNKNOWN")
    r.add_argument("--pairs-ok", type=int)
    r.add_argument("--pairs-failed", type=int)
    a = p.parse_args(argv)
    run = {"started_at": a.started, "ended_at": utc_now(), "status": a.status, "step": a.step,
           "exit_code": a.exit_code, "code_sha": a.code_sha, "pairs_ok": a.pairs_ok, "pairs_failed": a.pairs_failed}
    try:
        doc = record(load(a.pub / FILE), run)
    except ValueError as exc:
        print(f"PILOTE-HEALTH-REFUSED {exc}", file=sys.stderr)
        return 2
    write(doc, a.pub)
    print(f"PILOTE-HEALTH {run['status']} {run['step']} échecs_consécutifs={doc['consecutive_failures']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
