"""Lecteur en lecture seule des avis de l'Expert Agent (MOC-EXPERT-01).

Aucune écriture, aucun verrou, aucun lancement. Les avis sont rapatriés de la VM agents par
`cat-agents-pull` dans `EXPERT_REPORTS_PATH` (défaut :
`/srv/cat-obs/agent-reports/observation/expert-agent`), jamais renvoyé au client.

Chaque avis est une enveloppe `cat.observation.runtime-invocation.v1` revalidée ici (identité de
l'expert, mission d'avis dérivée de la cible, sceau). Un avis invalide reste visible comme tel.
Une panne de lecture n'est jamais une liste vide : `connection` le dit.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from agent_bench.observation import contract as c
from agent_bench.observation import invocation as inv
from agent_bench.observation import invocation_reader as rd
from observability.operator_api import agent_invocation_reader as air

EXPERT_CONTRACT = "cat.operator.expert-reviews.v1"
EXPERT_REPORTS_PATH = Path(os.getenv(
    "EXPERT_REPORTS_PATH", "/srv/cat-obs/agent-reports/observation/expert-agent"))
EXPERT = {
    "agent_id": "expert-agent",
    "runner_id": "obs-expert-ro-01",
    "mission_id": "ca0097e5cb3697945f280ded4c980d32165827f689634dfb0d38ff0c4d4d945d",
    "profile_blob_sha1": "57edb1dacdab3d9760f6feaeede40444980cad1c",
}
# É5 V4 : périmètre 2, une mission d'avis séparée sur les tranches MEO publiées (même agent expert,
# runner distinct pour ne jamais partager le verrou du périmètre 1).
EXPERT_MEO = {
    "runner_id": "obs-expert-meo-ro-01",
    "mission_id": "ce535c5347502985ebabd914e32a451e2e39e90bfea650fcb2219bd3f39a7363",
}
MEO_TARGET = "meo-btc"
REVIEWED_AGENTS = ("market-observer", "data-provenance-auditor", "repository-cartographer", MEO_TARGET)
MAX_ITEMS = 20


def _mission_of(target: str) -> str:
    return EXPERT_MEO["mission_id"] if target == MEO_TARGET else EXPERT["mission_id"]


def review_mission_id(target: str) -> str:
    return c.sha256_json({"expert_mission_id": _mission_of(target), "target": target})


def _summary(env: dict) -> dict:
    ct = env["report"]["content"]
    rv = ct.get("review") or {}
    f, u = rv.get("findings") or {}, rv.get("unknowns") or {}
    return {
        "published_utc": env["started_utc"], "verdict": rv.get("verdict"), "lecture": rv.get("lecture") or [],
        "rules": rv.get("rules") or [], "reviewed": rv.get("reviewed"), "previous": rv.get("previous"),
        "mission_changed": rv.get("mission_changed"), "gap_s": rv.get("gap_s"), "late_after_s": rv.get("late_after_s"),
        "findings": {k: len(f.get(k) or []) for k in ("new", "known", "resolved")},
        "findings_new": [x.get("code") for x in (f.get("new") or [])][:10],
        "unknowns": {k: len(u.get(k) or []) for k in ("new", "known", "resolved")},
        "metrics_changed": rv.get("metrics_changed") or [],
        "report_sha256": env["report_sha256"],
    }


def _pending_meo(last_slice: str | None):
    """Tranches 0.2 du flux MEO servi par l'opérateur, postérieures à la dernière revue. None si illisible."""
    from observability.operator_api.meo_publications_reader import MeoPublicationsReader
    res = MeoPublicationsReader().read()
    if not res.ok:
        return None
    sids = set()
    for raw in res.snapshot["originals"]:
        try:
            sid = json.loads(raw).get("slice_id")
        except ValueError:
            continue
        if isinstance(sid, str):
            sids.add(sid)
    return sum(1 for s in sids if last_slice is None or s > last_slice)


def _pending(target: str, last_file: str | None):
    """Cycles de la mission courante de l'agent, postérieurs au dernier cycle revu. None si illisible."""
    if target == MEO_TARGET:
        return _pending_meo(last_file)
    try:
        spec = air._current(air.TARGETS[target])
        dfd = rd._open_dir(air._paths(target)[0], "runs", spec["mission_id"])
    except (OSError, KeyError):
        return None
    try:
        names = [n for n in rd._list_bounded(dfd) if inv.NAME_RE.match(n)]
    except (OSError, OverflowError):
        return None
    finally:
        os.close(dfd)
    return sum(1 for n in names if last_file is None or n > last_file)


def read_reviews(target: str, *, reports: Path | None = None, now_ts: float | None = None,
                 max_items: int = MAX_ITEMS) -> dict:
    if target not in REVIEWED_AGENTS:
        raise KeyError(target)
    now = time.time() if now_ts is None else now_ts
    rmid = review_mission_id(target)
    out = {"contract": EXPERT_CONTRACT, "agent_id": EXPERT["agent_id"], "target_agent_id": target,
           "server_observed_at_utc": inv.utc_iso(now), "connection": None, "connection_reason": None,
           "total": None, "pending_cycles": None, "items": []}
    try:
        dfd = rd._open_dir(reports or EXPERT_REPORTS_PATH, "runs", rmid)
    except OSError as exc:
        kind, why = rd._err_kind(exc)
        out["connection"], out["connection_reason"] = kind, why
        if kind == "ABSENT":
            out["connection_reason"], out["total"] = "aucun avis publié", 0
        out["pending_cycles"] = _pending(target, None) if kind == "ABSENT" else None
        return out
    try:
        try:
            names = rd._list_bounded(dfd)
        except OverflowError:
            out["connection"], out["connection_reason"] = "UNREADABLE", f"plus de {inv.MAX_DIR_ENTRIES} entrées"
            return out
        except OSError as exc:
            out["connection"], out["connection_reason"] = rd._err_kind(exc)
            return out
        cands = sorted((n for n in names if inv.NAME_RE.match(n)), reverse=True)
        out["total"] = len(cands)
        for name in cands[:max_items]:
            item = {"verdict": None, "reason": None, "summary": None, "_key": name}
            try:
                raw, _ = rd._read_at(dfd, name)
                env = json.loads(raw.decode("utf-8"))
            except (OSError, ValueError):
                item.update(verdict="UNREADABLE", reason="fichier illisible")
                out["items"].append(item)
                continue
            runner = EXPERT_MEO["runner_id"] if target == MEO_TARGET else EXPERT["runner_id"]
            v, why = inv.validate_envelope(env, agent_id=EXPERT["agent_id"], runner_id=runner,
                                           mission_id=rmid, now_ts=now,
                                           expected_profile_blob=EXPERT["profile_blob_sha1"])
            item.update(verdict=v, reason=why)
            if v == "VALID" and env.get("state") == "COMPLETED":
                ct = env["report"]["content"]
                if ct.get("expert_mission_id") != _mission_of(target) or \
                        (ct.get("review") or {}).get("target_agent_id") != target:
                    item.update(verdict="INVALID", reason="avis d'une autre mission ou d'un autre agent")
                else:
                    item["summary"] = _summary(env)
            out["items"].append(item)
        out["connection"] = "AVAILABLE"
    finally:
        os.close(dfd)
    # Plusieurs avis peuvent être publiés dans la même seconde : l'ordre suit le cycle revu, pas le nom de l'avis.
    for i in out["items"]:
        rv = (i["summary"] or {}).get("reviewed")
        key = i.pop("_key")
        i["_sort"] = rv["file"] if isinstance(rv, dict) and isinstance(rv.get("file"), str) else key
    out["items"].sort(key=lambda i: i.pop("_sort"), reverse=True)
    last = max((i["summary"]["reviewed"]["file"] for i in out["items"]
                if i["summary"] and isinstance(i["summary"].get("reviewed"), dict)
                and isinstance(i["summary"]["reviewed"].get("file"), str)), default=None)
    out["pending_cycles"] = _pending(target, last)
    return out
