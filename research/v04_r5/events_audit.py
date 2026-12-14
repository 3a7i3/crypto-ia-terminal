"""Analyseur déterministe hors ligne d'un journal d'essai V04 (mandat A ; T01–T10 ; révision A-R2).

Entrée en lecture seule. Aucun code du journal ni du pilote n'est importé ou exécuté ; aucune valeur
historique n'est inscrite en dur. Bibliothèque standard seulement.

Modèle normalisé (un adaptateur par format brut) :
  start | launch {phase} | phase {phase}
  transition {phase, pair, state, prev_nonok_t}   état d'un couple, valable jusqu'à la transition suivante
  sample {phase, http, health, notfresh, rss, pub_ms, reading}
         reading = une publication a été lue (HTTP 200 et published_ms présent). Un sample sans lecture
         donne NO_READING pour chaque couple : jamais une répétition de l'état précédent.
  guard {links, mem_kib, free_b, load, size_b}     un contrôle du pilote
  stop {returncode, http} | complete {phase, peaks}

Adaptateurs :
  r5    journal `events` du pilote R5 (run.py 9e710b93…) : [t_mono_rel, t_unix, genre, …]. Schéma exact
        fourni en A-R2 et lu dans run.py (fonction emit).
  r51c  journal `data` de V04-R5.1C : [t, genre, charge…].

Sorties : `result` (calcul stable, empreinte canonique `result_sha256`) ; les métadonnées de génération
sont écrites à côté et exclues de l'empreinte (T08).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = "cat.v04.events-audit/2"

# Règles du pilote R5 (run.py 9e710b93…, boucle principale). Paramètres, pas des résultats.
PILOT = {
    "links_expected": 7,
    "load_strictly_above": 3.0,
    "consecutive": 8,
    "mem_available_kib_below": 2_000_000,
    "disk_free_bytes_below": 15 * 1024 ** 3,
    "files_bytes_above": 160 * 1024 ** 2,
    "rss_bytes_above": 1100 * 1024 ** 2,
}


@dataclass
class Event:
    line: int
    t: float
    kind: str
    data: dict = field(default_factory=dict)


# --- garde du pilote ----------------------------------------------------------------------------

def guard_reasons(load, links, rules=PILOT) -> list[str]:
    """Motifs du compteur commun (run.py : `bad=len(h)!=7 or any(s!='OK') or load>3.0`).
    Une valeur illisible est un motif à part entière."""
    reasons = []
    if not isinstance(links, dict):
        reasons.append("links_unknown")
    else:
        if len(links) != rules["links_expected"]:
            reasons.append("links_count")
        if any(status != "OK" for status in links.values()):
            reasons.append("link")
    if not isinstance(load, (int, float)) or not math.isfinite(load):
        reasons.append("load_unknown")
    elif load > rules["load_strictly_above"]:
        reasons.append("load")
    return reasons


def immediate_reasons(check: dict, rules=PILOT) -> list[str]:
    """Budgets immédiats du pilote, évalués au même contrôle (rss = dernier sample)."""
    out = []
    specs = (("mem_kib", "mem_available_kib_below", "memory", lambda v, b: v < b),
             ("free_b", "disk_free_bytes_below", "disk", lambda v, b: v < b),
             ("size_b", "files_bytes_above", "files", lambda v, b: v > b),
             ("rss", "rss_bytes_above", "rss", lambda v, b: v > b))
    for key, rule, name, breached in specs:
        value = check.get(key)
        if value is None:
            if key in check:
                out.append(name + "_unknown")
            continue
        if breached(value, rules[rule]):
            out.append(name)
    return out


def historic_counter(checks: list[dict], rules=PILOT) -> dict:
    """Rejoue la garde du pilote contrôle par contrôle. Arrêt au premier contrôle qui atteint
    `consecutive` mauvais contrôles consécutifs OU dépasse un budget immédiat. Le déclencheur n'est pas
    une cause : `cause` reste UNKNOWN."""
    streak, window, max_streak = 0, [], 0
    for index, check in enumerate(checks):
        reasons = guard_reasons(check.get("load"), check.get("links"), rules)
        immediate = immediate_reasons(check, rules)
        streak = streak + 1 if reasons else 0
        window = (window + ["+".join(reasons)])[-rules["consecutive"]:] if reasons else []
        max_streak = max(max_streak, streak)
        if streak >= rules["consecutive"] or immediate:
            counter = streak >= rules["consecutive"]
            return {"stopped_at": index, "rule": "counter" if counter else "immediate", "immediate": immediate,
                    "trigger": dict(sorted(Counter(window).items())) if counter else {},
                    "max_streak": max_streak, "cause": "UNKNOWN"}
    return {"stopped_at": None, "rule": None, "immediate": [], "trigger": {}, "max_streak": max_streak,
            "cause": None}


# --- adaptateurs --------------------------------------------------------------------------------

class Malformed(ValueError):
    pass


def _int(x):
    return type(x) is int


def _num(x):
    return type(x) in (int, float) and math.isfinite(x)


def adapt_r5(raw: list) -> list[tuple[str, dict]]:
    if not (isinstance(raw, list) and len(raw) >= 3 and _num(raw[1]) and isinstance(raw[2], str)):
        raise Malformed("envelope")
    kind, x = raw[2], raw[3:]
    if kind == "start" and not x:
        return [("start", {})]
    if kind == "launch" and len(x) == 2 and _int(x[0]):
        return [("phase", {"phase": x[0]}), ("launch", {"phase": x[0]})]
    if kind == "state" and len(x) == 4 and _int(x[0]) and isinstance(x[1], str) and isinstance(x[2], str) \
            and (x[3] is None or _num(x[3])):
        return [("transition", {"phase": x[0], "pair": x[1], "state": x[2], "prev_nonok_t": x[3]})]
    if kind == "sample" and len(x) == 8 and _int(x[0]) and _int(x[1]) and _int(x[4]):
        pub = x[7] if _int(x[7]) else None
        return [("sample", {"phase": x[0], "http": x[1], "health": x[2], "notfresh": x[4],
                            "cpu_s": x[5] if _num(x[5]) else None,
                            "rss": x[6] if _int(x[6]) else None, "pub_ms": pub,
                            "reading": x[1] == 200 and pub is not None})]
    if kind == "guard" and len(x) == 5:
        return [("guard", {"links": x[0] if isinstance(x[0], dict) else None,
                           "mem_kib": x[1] if _num(x[1]) else None, "free_b": x[2] if _num(x[2]) else None,
                           "load": x[3] if _num(x[3]) else None, "size_b": x[4] if _num(x[4]) else None})]
    if kind == "stop" and len(x) == 2:
        return [("stop", {"returncode": x[0], "http": x[1]})]
    if kind == "complete" and len(x) == 2:
        return [("complete", {"phase": x[0], "peaks": x[1]})]
    raise Malformed("fields:" + kind)


def adapt_r51c(raw: list) -> list[tuple[str, dict]]:
    if not (isinstance(raw, list) and len(raw) >= 2 and isinstance(raw[1], str)):
        raise Malformed("envelope")
    kind = raw[1]
    if kind == "begin":
        return [("start", {})]
    if kind == "end":
        return [("complete", {})]
    if kind == "invalid":
        link = raw[2] if len(raw) > 2 and isinstance(raw[2], dict) else {}
        return [("sample", {"http": None, "health": link.get("status", "UNKNOWN"), "reading": False})]
    if kind == "pub":
        rows = raw[2] if len(raw) > 2 else None
        if not isinstance(rows, dict):
            raise Malformed("pub payload")
        out = [("transition", {"pair": pair, "state": row[0] if isinstance(row, list) and row else "invalid"})
               for pair, row in sorted(rows.items())]
        return [*out, ("sample", {"http": None, "health": None, "reading": True})]
    return [("other:" + kind, {})]


ADAPTERS = {"r5": adapt_r5, "r51c": adapt_r51c}


def parse(data: bytes, fmt: str) -> tuple[list[Event], list[dict]]:
    adapter = ADAPTERS[fmt]
    events, anomalies = [], []
    previous_t = None
    for number, line in enumerate(data.split(b"\n"), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            t = raw[0] if isinstance(raw, list) and raw else None
            if type(t) not in (int, float) or not math.isfinite(t):
                raise Malformed("time")
            mapped = adapter(raw)
        except (ValueError, Malformed) as exc:
            anomalies.append({"line": number, "kind": "malformed", "detail": type(exc).__name__ + ":" + str(exc)[:60]})
            continue
        if previous_t is not None and t < previous_t:             # temps égaux acceptés
            anomalies.append({"line": number, "kind": "time_decreasing", "detail": f"{t} < {previous_t}"})
        previous_t = t
        for kind, payload in mapped:
            events.append(Event(number, float(t), kind, payload))
    if data and not data.endswith(b"\n"):
        anomalies.append({"line": data.count(b"\n") + 1, "kind": "truncated_last_line", "detail": "no final newline"})
    return events, anomalies


# --- analyse ------------------------------------------------------------------------------------

def _reading(data: dict) -> bool:
    if "reading" in data:
        return bool(data["reading"])
    return data.get("http") == 200


def analyse(events: list[Event], anomalies: list[dict], *, warmup_s: float = 60.0, max_gap_s: float = 2.0,
            sha256: str | None = None, expected_sha256: str | None = None,
            guard_checks: list[dict] | None = None, universe: list[str] | None = None,
            nonok_states_for_segments: tuple[str, ...] = ("stale",)) -> dict:
    integrity = {"sha256": sha256, "expected_sha256": expected_sha256,
                 "sha256_match": None if expected_sha256 is None else sha256 == expected_sha256}
    first_anomaly = min((a["line"] for a in anomalies), default=None)
    if integrity["sha256_match"] is False:
        first_anomaly = 0
    usable = [e for e in events if first_anomaly is None or e.line < first_anomaly]
    kinds = Counter(e.kind for e in usable)
    t0 = next((e.t for e in usable if e.kind == "start"), usable[0].t if usable else None)
    stop = next((e for e in usable if e.kind == "stop"), None)
    complete = any(e.kind == "complete" for e in usable)
    complete_seq = first_anomaly is None and complete and stop is None

    state: dict[str, str] = {}
    phase, pairs = None, set(universe or [])
    samples, after, health = 0, 0, Counter()
    obs: dict[tuple, Counter] = defaultdict(Counter)
    runs: dict[str, list[dict]] = defaultdict(list)
    pre_window_seen = False            # une lecture existe avant la fenêtre : le 1er épisode y est tronqué
    last_sample_t, gaps, intervals = None, [], []
    notfresh_mismatch, transition_noop, phase_mismatch = [], 0, 0
    nonok_durations = []
    last_rss = None
    cpu_points: list[tuple[float, float]] = []          # (t, CPU cumulé de l'enfant), même processus
    checks = [] if guard_checks is None else None
    for e in usable:
        d = e.data
        if e.kind == "phase":
            if d["phase"] != phase:
                phase, state = d["phase"], {}
        elif e.kind == "transition":
            if d.get("phase") is not None and d["phase"] != phase:
                phase_mismatch += 1
            pairs.add(d["pair"])
            if state.get(d["pair"]) == d["state"]:
                transition_noop += 1
            if d["state"] == "ok" and d.get("prev_nonok_t") is not None:
                nonok_durations.append(round(e.t - d["prev_nonok_t"], 3))
            state[d["pair"]] = d["state"]
        elif e.kind == "guard" and checks is not None:
            checks.append({**d, "rss": last_rss, "line": e.line, "t": e.t})
        elif e.kind == "sample":
            samples += 1
            last_rss = d.get("rss")
            if d.get("cpu_s") is not None:
                cpu_points.append((e.t, d["cpu_s"]))
            health[f'{d.get("http")}/{d.get("health")}'] += 1
            gap_before = False
            if last_sample_t is not None:
                intervals.append(e.t - last_sample_t)
                if e.t - last_sample_t > max_gap_s:
                    gaps.append({"from_s": round(last_sample_t - t0, 3), "to_s": round(e.t - t0, 3)})
                    gap_before = True
            last_sample_t = e.t
            reading = _reading(d)
            if reading and "notfresh" in d:
                known_nonok = sum(1 for s in state.values() if s != "ok")
                if known_nonok != d["notfresh"]:
                    notfresh_mismatch.append(e.line)
            if e.t - t0 < warmup_s:
                pre_window_seen = pre_window_seen or reading
                continue
            after += 1
            for pair in sorted(pairs):
                s = state.get(pair, "UNKNOWN") if reading else "NO_READING"
                obs[(phase, pair)][s] += 1
                r = runs[pair]
                if r and r[-1]["state"] == s and r[-1]["phase"] == phase and not gap_before:
                    r[-1]["samples"] += 1
                    r[-1]["end_s"] = round(e.t - t0, 3)
                    continue
                previous = r[-1] if r else None
                if previous is not None and (gap_before or s == "NO_READING"):
                    previous["censored_end"] = True
                r.append({"state": s, "phase": phase, "samples": 1, "start_s": round(e.t - t0, 3),
                          "end_s": round(e.t - t0, 3),
                          "censored_start": gap_before
                          # début inconnu : entre la dernière lecture avant la fenêtre et la première dedans
                          or (previous is None and pre_window_seen)
                          or (previous is not None and previous["state"] == "NO_READING"),
                          "censored_end": False})
    for pair_runs in runs.values():
        if pair_runs and not complete_seq:
            pair_runs[-1]["censored_end"] = True

    by_pair = {}
    for (ph, pair), c in sorted(obs.items(), key=lambda x: (str(x[0][0]), x[0][1])):
        mine = [r for r in runs[pair] if r["phase"] == ph]
        by_pair[f"{ph}|{pair}"] = {
            "observations": dict(sorted(c.items())),
            "episodes": dict(sorted(Counter(r["state"] for r in mine).items())),
            "censored": dict(sorted(Counter(r["state"] for r in mine
                                            if r["censored_start"] or r["censored_end"]).items()))}
    by_venue = defaultdict(Counter)
    for (ph, pair), c in obs.items():
        by_venue[pair.split("/")[-1]].update(c)
    segments: dict[str, dict] = {}
    for pair, pair_runs in runs.items():
        for r in pair_runs:
            if r["state"] in nonok_states_for_segments:
                seg = segments.setdefault(f'{pair}|{r["state"]}', {"total": 0, "censored": 0})
                seg["total"] += 1
                seg["censored"] += int(r["censored_start"] or r["censored_end"])

    guard = historic_counter(guard_checks if guard_checks is not None else checks or [])
    if checks is not None:
        guard["checks"] = len(checks)
        guard["stopped_at_line"] = checks[guard["stopped_at"]]["line"] if guard["stopped_at"] is not None else None
        guard["stop_event_line"] = stop.line if stop else None
        guard["consistent_with_stop"] = ((guard["stopped_at"] is None) == (stop is None)
                                         and (stop is None or guard["stopped_at"] == len(checks) - 1))
    child_cpu = None
    if len(cpu_points) >= 2 and cpu_points[-1][0] > cpu_points[0][0]:
        def rate(a, b):
            inside = [p for p in cpu_points if a <= p[0] <= b]
            if len(inside) < 2 or inside[-1][0] <= inside[0][0]:
                return None
            return round((inside[-1][1] - inside[0][1]) / (inside[-1][0] - inside[0][0]), 3)
        child_cpu = {"cumulative_s": cpu_points[-1][1], "mean_cores": rate(cpu_points[0][0], cpu_points[-1][0])}
        if checks and guard["stopped_at"] is not None and guard["rule"] == "counter":
            first = checks[guard["stopped_at"] - PILOT["consecutive"] + 1]["t"]
            child_cpu["trigger_window_cores"] = rate(first, checks[guard["stopped_at"]]["t"])
    verdicts = {
        "protection": ("UNCERTIFIED" if first_anomaly is not None else
                       "TRIGGERED" if stop is not None or guard["stopped_at"] is not None else "NOT_TRIGGERED"),
        "data_quality": ("INCOMPLETE_COVERAGE" if any(s != "ok" for c in obs.values() for s in c)
                         else "COMPLETE_COVERAGE" if obs else "UNKNOWN"),
        "endurance": "COMPLETE_UNQUALIFIED" if complete_seq else "NOT_QUALIFIED",
        "recovery": "OBSERVED" if kinds.get("launch", 0) >= 2 else "NOT_OBSERVED",
    }
    if stop is not None and health.get("503/DOWN", 0):
        verdicts["publication"] = "DEGRADED_THEN_REFUSED"
    return {
        "format": FORMAT,
        "integrity": integrity,
        "first_anomaly_line": first_anomaly,
        "anomalies": anomalies,
        "bounds": {"last_s": round(usable[-1].t - t0, 3) if usable and t0 is not None else None,
                   "stop_s": round(stop.t - t0, 3) if stop else None,
                   "stop": stop.data if stop else None, "complete": complete,
                   "status": "COMPLETE" if complete_seq else "INCOMPLETE"},
        "kinds": dict(sorted(kinds.items())),
        "samples": {"total": samples, "after_warmup": after, "warmup_s": warmup_s,
                    "http_health": dict(sorted(health.items())),
                    "max_interval_s": round(max(intervals), 3) if intervals else None,
                    "gaps_over_s": max_gap_s, "gaps": gaps},
        "consistency": {"notfresh_mismatch_samples": len(notfresh_mismatch),
                        "first_notfresh_mismatch_line": notfresh_mismatch[0] if notfresh_mismatch else None,
                        "transitions_without_change": transition_noop,
                        "transitions_phase_mismatch": phase_mismatch,
                        "pairs_seen": len(pairs)},
        "nonok_closed_durations_s": {"count": len(nonok_durations),
                                     "max": max(nonok_durations) if nonok_durations else None},
        "pairs": by_pair,
        "by_venue_observations": {v: dict(sorted(c.items())) for v, c in sorted(by_venue.items())},
        "segments": dict(sorted(segments.items())),
        "guard": guard,
        "child_cpu": child_cpu,
        "verdicts": verdicts,
        "unknowns": ["cause of load"] if guard["stopped_at"] is not None else [],
    }


def canonical(result: dict) -> tuple[str, str]:
    text = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return text, hashlib.sha256(text.encode()).hexdigest()


def audit_bytes(data: bytes, fmt: str, **kwargs) -> dict:
    events, anomalies = parse(data, fmt)
    result = analyse(events, anomalies, sha256=hashlib.sha256(data).hexdigest(), **kwargs)
    _, digest = canonical(result)
    return {"result": result, "result_sha256": digest}


def markdown(report: dict) -> str:
    r = report["result"]
    g = r["guard"]
    lines = [f"# Audit {r['format']}", "",
             f"- Entrée SHA-256 `{r['integrity']['sha256']}` · attendu {r['integrity']['expected_sha256'] or '—'}",
             f"- Statut {r['bounds']['status']} · arrêt à {r['bounds']['stop_s']} s · stop {r['bounds']['stop']} · "
             f"complete {r['bounds']['complete']}",
             f"- Première anomalie ligne {r['first_anomaly_line']} · {len(r['anomalies'])} anomalie(s)",
             f"- Genres {r['kinds']}",
             f"- Échantillons {r['samples']['total']}, après {r['samples']['warmup_s']} s : "
             f"{r['samples']['after_warmup']} · santé {r['samples']['http_health']}",
             f"- Garde : arrêt au contrôle {g['stopped_at']} ({g['rule']}), motifs {g['trigger']}, budgets immédiats "
             f"{g['immediate'] or 'aucun'}, cause {g['cause']}",
             "- Verdicts : " + ", ".join(f"{k} {v}" for k, v in r["verdicts"].items()),
             f"- Empreinte canonique du résultat `{report['result_sha256']}`", "",
             "| Plateforme | Observations par état |", "|---|---|"]
    for venue, c in r["by_venue_observations"].items():
        lines.append(f"| {venue} | " + ", ".join(f"{k} {v}" for k, v in c.items()) + " |")
    lines += ["", "Inconnues : " + (", ".join(r["unknowns"]) or "aucune déclarée")]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    import datetime
    import platform
    import sys
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--format", choices=sorted(ADAPTERS), required=True)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--warmup-s", type=float, default=60.0)
    parser.add_argument("--max-gap-s", type=float, default=2.0)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, required=True)
    args = parser.parse_args(argv)
    data = args.journal.read_bytes()
    report = audit_bytes(data, args.format, warmup_s=args.warmup_s, max_gap_s=args.max_gap_s,
                         expected_sha256=args.expected_sha256)
    meta = {"generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "input_path": str(args.journal), "python": platform.python_version(),
            "command": ["events_audit", *(argv if argv is not None else sys.argv[1:])]}
    text, _ = canonical({"meta": meta, **report})            # meta hors de result_sha256
    with args.json.open("x") as stream:
        stream.write(text + "\n")
    with args.markdown.open("x") as stream:
        stream.write(markdown(report))
    print(report["result_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
