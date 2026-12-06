"""Expert Agent (MOC-EXPERT-01) : un avis déterministe par cycle de chaque agent d'observation.

Décision Mathieu 2026-12-06 20:21Z : règles déterministes, pas de LLM. Contrat B02 v0.2 §6 :
l'expert ne lit que des publications déjà scellées (jamais d'entrée LIVE), ne calcule aucune
valeur d'autorité et ne décide rien.

Entrées : les enveloppes `runs/<mission>/<AAAAMMJJThhmmssZ>_<id>.json` des agents cibles, lues sous
une racine (`--sources-root`, `/srv/cat-agents` sur la VM agents) sans suivre de lien symbolique.
Toutes les missions d'un agent sont lues : le cartographe et le DPA changent de mission à chaque
commit de main, le cycle précédent peut donc appartenir à une autre mission.

Sortie : une enveloppe `cat.observation.runtime-invocation.v1` par cycle revu, dans
`<reports>/runs/<mission d'avis de la cible>/`. La mission d'avis d'une cible est dérivée
(`review_mission_id`) : chaque agent garde son propre historique d'avis (rétention 20).

Idempotence : un cycle n'est revu que s'il est postérieur au dernier cycle revu pour cette cible.
Premier passage pour une cible : seul son dernier cycle est revu (pas de rattrapage).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import sys
import time
from pathlib import Path

from agent_bench.observation import contract as c
from agent_bench.observation import executor as ex
from agent_bench.observation import invocation as inv
from agent_bench.observation import invocation_reader as rd
from agent_bench.observation import runtime_observer as ro

EXPERT_MISSION_CONTRACT = "cat.observation.expert-mission.v1"
AGENT_ID = "expert-agent"
DOMAIN = "AGENT_CYCLE_REVIEW"
MISSION_KEYS = {"contract", "agent_id", "mission_id", "domain", "profile", "targets", "budget"}
TARGET_KEYS = {"agent_id", "runner_id", "profile_blob_sha1", "reports", "rhythm_s"}
MAX_TARGETS = 8
MAX_REVIEWS_PER_RUN = 20
MAX_NAMES_PER_TARGET = 5000
HISTORY_DEPTH = 20            # cycles relus pour compter la persistance d'un constat
MAX_METRICS_CHANGED = 12
MIN_LATE_SLACK_S = 300

VERDICTS = ("RAS", "A_SURVEILLER", "ANOMALIE", "INDETERMINE")
_RANK = {"OK": 0, "INFO": 0, "WARN": 1, "UNKNOWN": 2, "ALERT": 3}
VERDICT_LABEL = {"RAS": "RAS", "A_SURVEILLER": "À surveiller", "ANOMALIE": "Anomalie",
                 "INDETERMINE": "Indéterminé"}
LIMITS = ["READ_ONLY_SEALED_ENVELOPES", "NO_NETWORK", "NO_LIVE_INPUT", "NO_AUTHORITY_RECALCULATION",
          "NO_OWN_THRESHOLDS", "REVIEW_IS_NOT_AN_ACTION"]


# --- Mission ------------------------------------------------------------------------------------

def mission_id_of(mission: dict) -> str:
    return c.sha256_json({k: v for k, v in mission.items() if k != "mission_id"})


def review_mission_id(expert_mission_id: str, target_agent_id: str) -> str:
    """Mission d'avis d'une cible : un dossier `runs/<id>` par agent revu."""
    return c.sha256_json({"expert_mission_id": expert_mission_id, "target": target_agent_id})


def _safe_rel(p) -> bool:
    return (isinstance(p, str) and p and not p.startswith("/") and ".." not in p.split("/")
            and all(ch.isprintable() and ch not in " \\" for ch in p))


def validate_mission(m) -> None:
    if not isinstance(m, dict) or set(m) != MISSION_KEYS:
        raise ex.Refused("MISSION_REJECTED", "schéma")
    if m["contract"] != EXPERT_MISSION_CONTRACT or m["agent_id"] != AGENT_ID or m["domain"] != DOMAIN:
        raise ex.Refused("MISSION_REJECTED", "contrat ou agent")
    if m["mission_id"] != mission_id_of(m):
        raise ex.Refused("MISSION_REJECTED", "mission_id")
    p = m["profile"]
    if not (isinstance(p, dict) and set(p) == {"source_path", "blob_sha1"} and _safe_rel(p["source_path"])
            and inv.HEX40.match(str(p["blob_sha1"]))):
        raise ex.Refused("MISSION_REJECTED", "profil")
    ts = m["targets"]
    if not (isinstance(ts, list) and 0 < len(ts) <= MAX_TARGETS):
        raise ex.Refused("MISSION_REJECTED", "cibles")
    seen = set()
    for t in ts:
        if not (isinstance(t, dict) and set(t) == TARGET_KEYS and inv.ID_RE.match(str(t["agent_id"]))
                and t["agent_id"] != AGENT_ID and inv.ID_RE.match(str(t["runner_id"]))
                and inv.HEX40.match(str(t["profile_blob_sha1"])) and _safe_rel(t["reports"])
                and isinstance(t["rhythm_s"], int) and not isinstance(t["rhythm_s"], bool)
                and 60 <= t["rhythm_s"] <= 7 * 86400):
            raise ex.Refused("MISSION_REJECTED", "cible")
        if t["agent_id"] in seen:
            raise ex.Refused("MISSION_REJECTED", "cible en double")
        seen.add(t["agent_id"])
    b = m["budget"]
    if not (isinstance(b, dict) and set(b) == {"max_wall_ms", "max_reviews_per_run"}
            and isinstance(b["max_wall_ms"], int) and 0 < b["max_wall_ms"] <= inv.MAX_RUN_S * 1000
            and isinstance(b["max_reviews_per_run"], int) and 0 < b["max_reviews_per_run"] <= MAX_REVIEWS_PER_RUN):
        raise ex.Refused("MISSION_REJECTED", "budget")


# --- Lecture bornée des cycles d'un agent -------------------------------------------------------

def list_cycles(reports: Path):
    """[(nom, mission_id)] de tous les cycles publiés, ordre chronologique. Lève OSError/OverflowError."""
    dfd = rd._open_dir(reports, "runs")
    try:
        missions = [n for n in rd._list_bounded(dfd) if inv.HEX64.match(n)]
    finally:
        os.close(dfd)
    out = []
    for mid in missions:
        try:
            mfd = rd._open_dir(reports, "runs", mid)
        except OSError:
            continue  # lien symbolique ou dossier disparu : ignoré, jamais suivi
        try:
            out.extend((n, mid) for n in rd._list_bounded(mfd) if inv.NAME_RE.match(n))
        finally:
            os.close(mfd)
        if len(out) > MAX_NAMES_PER_TARGET:
            raise OverflowError
    return sorted(out)


def read_cycle(reports: Path, name: str, mission_id: str, target: dict, now_ts: float) -> dict:
    """Cycle lu et classé. Ne lève pas : un fichier illisible est un cycle ILLISIBLE."""
    cyc = {"file": name, "mission_id": mission_id, "invocation_id": inv.NAME_RE.match(name).group(2),
           "envelope_sha256": None, "validation": None, "validation_reason": None, "env": None}
    try:
        dfd = rd._open_dir(reports, "runs", mission_id)
        try:
            raw, _ = rd._read_at(dfd, name)
        finally:
            os.close(dfd)
        cyc["envelope_sha256"] = inv.hashlib_sha256(raw)
        env = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as exc:
        cyc["validation"], cyc["validation_reason"] = "UNREADABLE", type(exc).__name__
        return cyc
    klass, why = inv.validate_envelope(env, agent_id=target["agent_id"], runner_id=target["runner_id"],
                                       mission_id=mission_id, now_ts=now_ts,
                                       expected_profile_blob=target["profile_blob_sha1"])
    cyc["validation"], cyc["validation_reason"], cyc["env"] = klass, why, env if isinstance(env, dict) else None
    return cyc


# --- Règles (pures) -----------------------------------------------------------------------------

def _content(cyc):
    env = cyc.get("env") or {}
    rep = env.get("report") if isinstance(env, dict) else None
    return (rep or {}).get("content") if isinstance(rep, dict) else None


def _finding_key(f):
    if not isinstance(f, dict) or not isinstance(f.get("code"), str):
        return None
    return f["code"] + (f"@{f['source']}" if isinstance(f.get("source"), str) else "")


def _findings(ct):
    if not isinstance(ct, dict) or not isinstance(ct.get("findings"), list):
        return None
    out = {}
    for f in ct["findings"]:
        k = _finding_key(f)
        if k is not None:
            sev = f.get("severity") if f.get("severity") in ("WARN", "ALERT") else None
            prev = out.get(k)
            if prev is None or (sev == "ALERT") or (sev == "WARN" and prev["severity"] is None):
                out[k] = {"key": k, "code": f["code"], "severity": sev,
                          "claim": str(f.get("claim") or "")[:200]}
    return out


def _unknown_key(u):
    if not isinstance(u, dict):
        return None
    code = u.get("code") or u.get("reason")
    if not isinstance(code, str):
        return None
    where = u.get("source") or u.get("path")
    return code + (f"@{where}" if isinstance(where, str) else "")


def _unknowns(ct):
    if not isinstance(ct, dict) or not isinstance(ct.get("unknowns"), list):
        return None
    return sorted({k for k in map(_unknown_key, ct["unknowns"]) if k})


def _scalar_metrics(ct):
    m = ct.get("metrics") if isinstance(ct, dict) else None
    if not isinstance(m, dict):
        return {}
    return {k: v for k, v in m.items() if isinstance(k, str) and (v is None or isinstance(v, (str, int, float, bool)))}


def _late_after(rhythm_s: int) -> int:
    return rhythm_s + max(MIN_LATE_SLACK_S, rhythm_s // 4)


def _started(cyc):
    env = cyc.get("env") or {}
    return inv.parse_utc(env.get("started_utc")) if isinstance(env, dict) else None


def review_cycle(cyc: dict, previous: dict | None, history: list, target: dict) -> dict:
    """Avis déterministe sur un cycle. `history` : cycles antérieurs (plus récent d'abord)."""
    rules, lecture = [], []
    env = cyc.get("env") if isinstance(cyc.get("env"), dict) else {}
    agent = target["agent_id"]

    # E1 — sceau et identité
    if cyc["validation"] == "VALID":
        rules.append({"rule": "E1", "outcome": "OK", "text": "Enveloppe scellée valide, identité conforme."})
    else:
        why = cyc.get("validation_reason") or "inconnu"
        rules.append({"rule": "E1", "outcome": "ALERT",
                      "text": f"Enveloppe {cyc['validation'] or 'INCONNUE'} : {why}."})
        lecture.append(f"Le cycle {cyc['file']} n'est pas une preuve valide ({why}) : aucun constat n'en est tiré.")

    # E2 — régularité
    late_s = _late_after(target["rhythm_s"])
    gap = None
    if previous is not None and _started(previous) is not None and _started(cyc) is not None:
        gap = int(_started(cyc) - _started(previous))
    if previous is None:
        rules.append({"rule": "E2", "outcome": "INFO", "text": "Premier cycle revu : pas d'écart mesurable."})
    elif gap is None:
        rules.append({"rule": "E2", "outcome": "UNKNOWN", "text": "Écart avec le cycle précédent non mesurable."})
    elif gap > late_s:
        rules.append({"rule": "E2", "outcome": "WARN",
                      "text": f"Cycle en retard : {gap} s depuis le précédent (attendu ≤ {late_s} s)."})
        lecture.append(f"{gap // 60} min se sont écoulées depuis le cycle précédent, au-delà du rythme annoncé.")
    else:
        rules.append({"rule": "E2", "outcome": "OK", "text": f"À l'heure : {gap} s depuis le précédent."})

    findings_diff = {"new": [], "resolved": [], "known": []}
    unknowns_diff = {"new": [], "resolved": [], "known": []}
    metrics_changed = []
    shape_ok = True

    if cyc["validation"] == "VALID":
        state, status = env.get("state"), env.get("result_status")
        prev_status = ((previous or {}).get("env") or {}).get("result_status") if previous else None
        # E3 — résultat
        if state != "COMPLETED":
            rules.append({"rule": "E3", "outcome": "ALERT",
                          "text": f"Exécution {state} : {env.get('interruption_reason') or 'motif absent'}."})
            lecture.append(f"L'exécution s'est terminée en {state}.")
        elif status in ("BLOCKED", "FAILED"):
            rules.append({"rule": "E3", "outcome": "ALERT", "text": f"Résultat {status}."})
            lecture.append(f"Le rapport est {status} : l'agent n'a pas pu conclure.")
        elif status == "PARTIAL" and prev_status == "COMPLETE":
            rules.append({"rule": "E3", "outcome": "WARN", "text": "Résultat dégradé : COMPLETE → PARTIAL."})
            lecture.append("Le résultat passe de COMPLETE à PARTIAL.")
        elif status == "PARTIAL" and prev_status is None:
            rules.append({"rule": "E3", "outcome": "WARN", "text": "Résultat PARTIAL, sans cycle précédent comparable."})
        elif status == "PARTIAL":
            rules.append({"rule": "E3", "outcome": "INFO", "text": f"Résultat PARTIAL, comme au cycle précédent ({prev_status})."})
        else:
            change = f" (précédent : {prev_status})" if prev_status and prev_status != status else ""
            rules.append({"rule": "E3", "outcome": "OK", "text": f"Résultat {status}{change}."})
            if prev_status in ("PARTIAL", "BLOCKED", "FAILED"):
                lecture.append(f"Le résultat revient à {status} après {prev_status}.")

        if state == "COMPLETED":
            ct = _content(cyc)
            cur_f, cur_u = _findings(ct), _unknowns(ct)
            if cur_f is None or cur_u is None:
                shape_ok = False
                rules.append({"rule": "E4", "outcome": "UNKNOWN", "text": "Rapport sans liste findings/unknowns lisible."})
            else:
                prev_ct = _content(previous) if previous and previous.get("validation") == "VALID" else None
                prev_f, prev_u = _findings(prev_ct), _unknowns(prev_ct)
                # Persistance : nombre de cycles consécutifs antérieurs portant le constat.
                hist_f = [_findings(_content(h)) for h in history if h.get("validation") == "VALID"]

                def streak(k):
                    n = 0
                    for hf in hist_f:
                        if hf is None or k not in hf:
                            break
                        n += 1
                    return n

                # E4 — constats
                worst = "OK"
                for k, f in sorted(cur_f.items()):
                    known = prev_f is not None and k in prev_f
                    row = {"key": k, "code": f["code"], "severity": f["severity"], "claim": f["claim"]}
                    if known:
                        row["cycles"] = streak(k) + 2  # cycle courant + précédent + antérieurs consécutifs
                        findings_diff["known"].append(row)
                    else:
                        findings_diff["new"].append(row)
                    if f["severity"] == "ALERT":
                        worst = "ALERT"
                    elif (f["severity"] == "WARN" or not known) and worst != "ALERT":
                        worst = "WARN"
                if prev_f is not None:
                    findings_diff["resolved"] = [{"key": k, "code": f["code"]} for k, f in sorted(prev_f.items())
                                                 if k not in cur_f]
                n_new, n_known, n_res = (len(findings_diff[x]) for x in ("new", "known", "resolved"))
                if not cur_f and not n_res:
                    rules.append({"rule": "E4", "outcome": "OK", "text": "Aucun constat."})
                else:
                    rules.append({"rule": "E4", "outcome": worst,
                                  "text": f"Constats : {n_new} nouveau(x), {n_known} connu(s), {n_res} résolu(s)."})
                for row in findings_diff["new"][:3]:
                    sev = f" [{row['severity']}]" if row["severity"] else ""
                    lecture.append(f"Nouveau constat {row['code']}{sev} : {row['claim'] or 'sans libellé'}.")
                for row in findings_diff["known"]:
                    if row["severity"] == "ALERT":
                        lecture.append(f"Constat ALERT {row['code']} toujours présent ({row['cycles']} cycles).")
                if n_res:
                    lecture.append(f"{n_res} constat(s) résolu(s) depuis le cycle précédent.")

                # E5 — inconnues
                if prev_u is not None:
                    unknowns_diff["new"] = [u for u in cur_u if u not in prev_u]
                    unknowns_diff["known"] = [u for u in cur_u if u in prev_u]
                    unknowns_diff["resolved"] = [u for u in prev_u if u not in cur_u]
                else:
                    unknowns_diff["new"] = list(cur_u)
                if unknowns_diff["new"]:
                    rules.append({"rule": "E5", "outcome": "WARN",
                                  "text": f"{len(unknowns_diff['new'])} nouvelle(s) inconnue(s), "
                                          f"{len(unknowns_diff['known'])} connue(s)."})
                    lecture.append(f"Nouvelle inconnue : {unknowns_diff['new'][0]} (reste UNKNOWN, pas 0).")
                elif cur_u:
                    rules.append({"rule": "E5", "outcome": "INFO",
                                  "text": f"{len(cur_u)} inconnue(s) déjà connue(s), toujours UNKNOWN."})
                else:
                    rules.append({"rule": "E5", "outcome": "OK", "text": "Aucune inconnue."})
                if unknowns_diff["resolved"]:
                    lecture.append(f"{len(unknowns_diff['resolved'])} inconnue(s) levée(s).")

                # E6 — métriques recopiées
                cur_m, prev_m = _scalar_metrics(ct), _scalar_metrics(prev_ct)
                if prev_ct is not None:
                    for k in sorted(set(cur_m) | set(prev_m)):
                        if cur_m.get(k, "ABSENT") != prev_m.get(k, "ABSENT"):
                            metrics_changed.append({"key": k, "previous": prev_m.get(k, "ABSENT"),
                                                    "current": cur_m.get(k, "ABSENT")})
                    total_changed = len(metrics_changed)
                    metrics_changed = metrics_changed[:MAX_METRICS_CHANGED]
                    rules.append({"rule": "E6", "outcome": "INFO",
                                  "text": f"{total_changed} métrique(s) modifiée(s), valeurs recopiées sans seuil."})
                else:
                    rules.append({"rule": "E6", "outcome": "INFO", "text": "Pas de cycle précédent comparable pour les métriques."})

    worst = max((_RANK[r["outcome"]] for r in rules), default=0)
    if any(r["outcome"] == "ALERT" for r in rules):
        verdict = "ANOMALIE"
    elif not shape_ok:
        verdict = "INDETERMINE"
    elif worst >= _RANK["WARN"]:
        verdict = "A_SURVEILLER"
    else:
        verdict = "RAS"
    if not lecture:
        lecture.append("Cycle conforme, rien de nouveau par rapport au précédent." if previous
                       else "Premier cycle revu : conforme.")
    lecture.insert(0, f"{agent} · cycle {cyc['file'][:16]} · avis {VERDICT_LABEL[verdict]}.")

    def ref(x):
        if x is None:
            return None
        e = x.get("env") if isinstance(x.get("env"), dict) else {}
        return {"file": x["file"], "mission_id": x["mission_id"], "invocation_id": x["invocation_id"],
                "envelope_sha256": x["envelope_sha256"], "validation": x["validation"],
                "validation_reason": x["validation_reason"], "state": e.get("state"),
                "result_status": e.get("result_status"), "started_utc": e.get("started_utc"),
                "ended_utc": e.get("ended_utc"), "report_sha256": e.get("report_sha256")}

    return {
        "target_agent_id": agent, "target_runner_id": target["runner_id"],
        "reviewed": ref(cyc), "previous": ref(previous),
        "mission_changed": bool(previous and previous["mission_id"] != cyc["mission_id"]),
        "verdict": verdict, "rules": rules, "lecture": lecture[:6],
        "findings": findings_diff, "unknowns": unknowns_diff, "metrics_changed": metrics_changed,
        "gap_s": gap, "late_after_s": late_s,
    }


def review_content(review: dict, mission: dict, rmid: str) -> dict:
    status = "COMPLETE" if review["verdict"] != "INDETERMINE" and review["reviewed"]["validation"] == "VALID" \
        else "PARTIAL"
    return {"contract": inv.RUNTIME_REPORT_CONTRACT, "agent_id": AGENT_ID, "mission_id": rmid, "domain": DOMAIN,
            "expert_mission_id": mission["mission_id"],
            "profile": {"path": "profile:" + mission["profile"]["source_path"],
                        "blob_sha1": mission["profile"]["blob_sha1"]},
            "status": status, "review": review, "limits": LIMITS}


# --- Dernier cycle revu -------------------------------------------------------------------------

def last_reviewed(reports: Path, rmid: str):
    """Nom du cycle le plus récent déjà revu pour cette mission d'avis, ou None. Lève OSError sauf absence.

    Le maximum est pris sur tous les avis lisibles : plusieurs avis publiés dans la même seconde ne
    sont pas ordonnés par leur nom.
    """
    try:
        dfd = rd._open_dir(reports, "runs", rmid)
    except FileNotFoundError:
        return None
    best = None
    try:
        for n in rd._list_bounded(dfd):
            if not inv.NAME_RE.match(n):
                continue
            try:
                raw, _ = rd._read_at(dfd, n)
                f = json.loads(raw.decode("utf-8"))["report"]["content"]["review"]["reviewed"]["file"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if isinstance(f, str) and inv.NAME_RE.match(f) and (best is None or f > best):
                best = f
        return best
    finally:
        os.close(dfd)


# --- Invocation ---------------------------------------------------------------------------------

def plan_reviews(cycles: list, last: str | None, limit: int):
    """Index des cycles à revoir : postérieurs au dernier revu ; sinon le dernier seul."""
    if not cycles:
        return []
    if last is None:
        return [len(cycles) - 1]
    idx = [i for i, (n, _m) in enumerate(cycles) if n > last]
    return idx[:limit]


def run_once(*, mission, checkout: Path, sources_root: Path, reports: Path, runner_id, code_sha,
             clock=time.time, verify=True):
    if not (isinstance(code_sha, str) and inv.HEX40.match(code_sha)):
        raise ex.Refused("CODE_SHA_INVALID")
    if not inv.ID_RE.match(runner_id):
        raise ex.Refused("RUNNER_ID_INVALID")
    validate_mission(mission)
    verification = ro.verify_code(checkout, code_sha=code_sha, mission=mission) if verify else None
    max_run_s = min(inv.MAX_RUN_S, mission["budget"]["max_wall_ms"] / 1000)
    limit = mission["budget"]["max_reviews_per_run"]
    published, skipped = [], []
    lock = ex.RunnerLock(reports, runner_id).acquire()

    def _alarm(_s, _f):
        raise ex._Timeout()

    def _term(_s, _f):
        raise ex._Interrupted()

    old_alarm, old_term = signal.signal(signal.SIGALRM, _alarm), signal.signal(signal.SIGTERM, _term)
    try:
        signal.setitimer(signal.ITIMER_REAL, max_run_s)
        for target in mission["targets"]:
            rmid = review_mission_id(mission["mission_id"], target["agent_id"])
            troot = sources_root / target["reports"]
            try:
                ex._cleanup_partials(reports, rmid)
                cycles = list_cycles(troot)
                last = last_reviewed(reports, rmid)
            except FileNotFoundError:
                skipped.append({"agent_id": target["agent_id"], "reason": "ABSENT"})
                continue
            except (OSError, OverflowError) as exc:
                skipped.append({"agent_id": target["agent_id"], "reason": type(exc).__name__})
                continue
            now = clock()
            for i in plan_reviews(cycles, last, limit):
                cyc = read_cycle(troot, *cycles[i], target, now)
                hist = [read_cycle(troot, *cycles[j], target, now) for j in range(i - 1, max(-1, i - 1 - HISTORY_DEPTH), -1)]
                previous = hist[0] if hist else None
                review = review_cycle(cyc, previous, hist[1:], target)
                content = review_content(review, mission, rmid)
                started = clock()
                report = c.seal_report(content, {"observed_at_utc": inv.utc_iso(started), "code_sha": code_sha})
                env = {
                    "contract": inv.RUNTIME_INVOCATION_CONTRACT, "contract_version": inv.CONTRACT_VERSION,
                    "invocation_id": secrets.token_hex(16), "agent_id": AGENT_ID, "runner_id": runner_id,
                    "mission_id": rmid, "profile_blob_sha1": mission["profile"]["blob_sha1"],
                    "code_sha": code_sha, "started_utc": inv.utc_iso(started),
                    "ended_utc": inv.utc_iso(max(clock(), started)), "state": "COMPLETED", "exit_code": 0,
                    "interruption_reason": None, "result_status": content["status"],
                    "report_sha256": report["report_sha256"], "content_sha256": report["content_sha256"],
                    "limits": {"max_run_s": max_run_s, "max_reviews_per_run": limit, "targets": len(mission["targets"])},
                    "verification": verification, "report": report,
                }
                try:
                    name = ex.publish(reports, env)
                except OSError as exc:
                    raise ex.Refused("PUBLICATION_FAILED", type(exc).__name__) from exc
                published.append({"agent_id": target["agent_id"], "file": name, "reviewed": cyc["file"],
                                  "verdict": review["verdict"]})
    except ex._Timeout:
        skipped.append({"agent_id": None, "reason": f"TIMEOUT > {max_run_s} s"})
    except (ex._Interrupted, KeyboardInterrupt):
        skipped.append({"agent_id": None, "reason": "INTERRUPTED"})
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_alarm)
        signal.signal(signal.SIGTERM, old_term)
        lock.release()
    return published, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m agent_bench.observation.expert_agent",
                                 description="Expert Agent : un avis déterministe par nouveau cycle d'agent.")
    ap.add_argument("--mission", required=True)
    ap.add_argument("--checkout", required=True)
    ap.add_argument("--sources-root", required=True)
    ap.add_argument("--reports", required=True)
    ap.add_argument("--runner-id", required=True)
    ap.add_argument("--code-sha", required=True)
    a = ap.parse_args(argv)
    out = {"contract": inv.RUNTIME_INVOCATION_CONTRACT, "agent_id": AGENT_ID}
    try:
        mission = json.loads(Path(a.mission).read_text(encoding="utf-8"))
        ex._apply_rlimits(inv.MAX_RUN_S)
        published, skipped = run_once(mission=mission, checkout=Path(a.checkout), sources_root=Path(a.sources_root),
                                      reports=Path(a.reports), runner_id=a.runner_id, code_sha=a.code_sha)
    except ex.Refused as exc:
        out.update({"outcome": "REFUSED" if exc.code != "PUBLICATION_FAILED" else "PUBLICATION_FAILED",
                    "code": exc.code, "detail": exc.detail})
        print(json.dumps(out, ensure_ascii=False))
        return ex.EXIT_PUBLICATION_FAILED if exc.code == "PUBLICATION_FAILED" else ex.EXIT_REFUSED
    except (OSError, ValueError) as exc:
        out.update({"outcome": "REFUSED", "code": "CONFIGURATION_INVALID", "detail": type(exc).__name__})
        print(json.dumps(out, ensure_ascii=False))
        return ex.EXIT_REFUSED
    out.update({"outcome": "PUBLISHED" if published else "NOTHING_NEW", "reviews": published, "skipped": skipped})
    print(json.dumps(out, ensure_ascii=False))
    return ex.EXIT_PUBLISHED_OK


if __name__ == "__main__":
    sys.exit(main())
