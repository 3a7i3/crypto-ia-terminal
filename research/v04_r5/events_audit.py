"""Analyseur déterministe hors ligne d'un journal d'essai V04 (mandat A, §A2–A4 ; tests T01–T10).

Entrée en lecture seule, aucune exécution de code issu du journal, aucune valeur historique inscrite en dur.

Modèle normalisé (un adaptateur traduit chaque format brut vers ce modèle) :
  start                                  début d'essai
  phase      {"phase": int}              changement de phase : tous les états connus sont oubliés
  transition {"pair": str, "state": str} nouvel état d'un couple actif/plateforme, valable jusqu'au suivant
  sample     {"http": int, "health": str} une lecture du candidat ; chaque couple prend son dernier état
                                         connu DANS LA PHASE, sinon UNKNOWN (jamais de report implicite)
  guard      {"load": float, "links": {clé: statut}}  un contrôle du pilote
  stop       {"reason": str}             arrêt de protection
  complete                               fin normale déclarée

Sorties : `result` (calcul stable, empreinte canonique) et `meta` (génération, chemin, horloge), séparés :
deux lectures des mêmes octets donnent le même `result` et la même empreinte (T08).

Adaptateurs :
  r51c  journal `data` de V04-R5.1C : lignes [t, genre, charge…]. VÉRIFIÉ sur les octets fournis.
  r5    journal `events` de R5 : enveloppe [t, phase, genre, …] déduite de la contre-revue ([0,1,"start"]).
        HYPOTHÈSE : seule l'enveloppe est lue (bornes, ordre, genres, phases, start/stop/complete). Le schéma
        des charges utiles n'a pas été vu (run.py 9e710b93… absent) ; les mesures qui en dépendent restent
        UNKNOWN au lieu d'être devinées.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = "cat.v04.events-audit/1"
HISTORIC_THRESHOLD = 3.0      # borne STRICTE du pilote (> 3,0), contre-revue et guard.py R5.1C
HISTORIC_CONSECUTIVE = 8
EXPECTED_LINKS = 7


@dataclass
class Event:
    line: int
    t: float
    kind: str
    data: dict = field(default_factory=dict)
    phase: int | None = None


# --- garde historique ---------------------------------------------------------------------------

def guard_reasons(load, links, threshold=HISTORIC_THRESHOLD) -> list[str]:
    """Motifs d'un contrôle pour le compteur commun : charge strictement > seuil, lien non OK.
    Une charge ou une liste de liens illisible est un motif à part entière (UNKNOWN ≠ sain)."""
    reasons = []
    if not isinstance(load, (int, float)) or not math.isfinite(load):
        reasons.append("load_unknown")
    elif load > threshold:
        reasons.append("load")
    if not isinstance(links, dict):
        reasons.append("links_unknown")
    elif any(status != "OK" for status in links.values()):
        reasons.append("link")
    return reasons


def historic_counter(checks: list[dict], threshold=HISTORIC_THRESHOLD, consecutive=HISTORIC_CONSECUTIVE) -> dict:
    """Reproduction du compteur commun du pilote R5 tel que décrit (contre-revue, §Recalcul) : il augmente sur
    tout contrôle dont la charge est > seuil OU dont un lien est dégradé, revient à 0 sur un contrôle sain,
    arrête au `consecutive`-ième. Les budgets immédiats (mémoire, disque, nombre de liens) sont distincts et
    ne sont pas reproduits ici. Le déclencheur n'est pas une cause : aucun consommateur n'est désigné."""
    streak, mix = 0, []
    for index, check in enumerate(checks):
        reasons = guard_reasons(check.get("load"), check.get("links"), threshold)
        streak = streak + 1 if reasons else 0
        mix = (mix + ["+".join(reasons)])[-consecutive:] if reasons else []
        if streak >= consecutive:
            return {"stopped_at": index, "trigger": dict(sorted(Counter(mix).items())),
                    "cause": "UNKNOWN"}
    return {"stopped_at": None, "trigger": {}, "cause": None}


# --- adaptateurs --------------------------------------------------------------------------------

class Malformed(ValueError):
    pass


def adapt_r51c(raw: list) -> list[tuple[str, dict]]:
    if not (isinstance(raw, list) and len(raw) >= 2 and isinstance(raw[1], str)):
        raise Malformed("envelope")
    kind = raw[1]
    if kind == "begin":
        return [("start", {})]
    if kind == "end":
        return [("complete", {})]
    if kind == "cut":
        return [("fault", {"host": raw[2] if len(raw) > 2 else None})]
    if kind == "invalid":
        link = raw[2] if len(raw) > 2 and isinstance(raw[2], dict) else {}
        return [("sample", {"http": None, "health": link.get("status", "UNKNOWN")})]
    if kind == "pub":
        rows = raw[2] if len(raw) > 2 else None
        if not isinstance(rows, dict):
            raise Malformed("pub payload")
        out = [("transition", {"pair": pair, "state": row[0] if isinstance(row, list) and row else "invalid",
                                "age_ms": row[1] if isinstance(row, list) and len(row) > 1 else None})
               for pair, row in sorted(rows.items())]
        return [*out, ("sample", {"http": None, "health": None})]
    return [("other:" + kind, {})]


def adapt_r5(raw: list) -> list[tuple[str, dict]]:
    if not (isinstance(raw, list) and len(raw) >= 3 and isinstance(raw[2], str)
            and type(raw[1]) is int):
        raise Malformed("envelope")
    return [("phase", {"phase": raw[1]}), (raw[2], {"payload_unparsed": True})]


ADAPTERS = {"r51c": adapt_r51c, "r5": adapt_r5}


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
        if previous_t is not None and t < previous_t:
            anomalies.append({"line": number, "kind": "time_decreasing", "detail": f"{t} < {previous_t}"})
        previous_t = t
        for kind, payload in mapped:
            events.append(Event(number, float(t), kind, payload))
    if data and not data.endswith(b"\n"):
        anomalies.append({"line": data.count(b"\n") + 1, "kind": "truncated_last_line", "detail": "no final newline"})
    return events, anomalies


# --- analyse ------------------------------------------------------------------------------------

def analyse(events: list[Event], anomalies: list[dict], *, warmup_s: float = 60.0, max_gap_s: float | None = None,
            sha256: str | None = None, expected_sha256: str | None = None, guard_checks: list[dict] | None = None,
            universe: list[str] | None = None) -> dict:
    integrity = {"sha256": sha256, "expected_sha256": expected_sha256,
                 "sha256_match": None if expected_sha256 is None else sha256 == expected_sha256}
    first_anomaly = min((a["line"] for a in anomalies), default=None)
    if integrity["sha256_match"] is False:
        first_anomaly = 0                                   # tout le fichier : version différente
    kinds = Counter(e.kind for e in events)
    started = next((e.t for e in events if e.kind == "start"), None)
    t0 = started if started is not None else (events[0].t if events else None)
    stop = next((e for e in events if e.kind == "stop"), None)
    complete = any(e.kind == "complete" for e in events)

    state: dict[str, str] = {}
    phase = None
    pairs = set(universe or [])
    samples, after, health = 0, 0, Counter()
    obs: dict[tuple, Counter] = defaultdict(Counter)
    runs: dict[str, list[dict]] = defaultdict(list)
    last_sample_t, gaps = None, []
    for e in events:
        if first_anomaly is not None and e.line >= first_anomaly:
            break                                           # segment non certifié : on n'interprète plus
        if e.kind == "phase":
            if e.data["phase"] != phase:
                phase, state = e.data["phase"], {}          # aucun report d'un état d'une autre phase (T09)
        elif e.kind == "transition":
            pairs.add(e.data["pair"])
            state[e.data["pair"]] = e.data["state"]
        elif e.kind == "sample":
            samples += 1
            health[f'{e.data.get("http")}/{e.data.get("health")}'] += 1
            if max_gap_s is not None and last_sample_t is not None and e.t - last_sample_t > max_gap_s:
                gaps.append({"from_s": round(last_sample_t - t0, 3), "to_s": round(e.t - t0, 3)})
                for runs_of_pair in runs.values():
                    if runs_of_pair:
                        runs_of_pair[-1]["censored_end"] = True
                censor_next = True
            else:
                censor_next = False
            last_sample_t = e.t
            if t0 is not None and e.t - t0 < warmup_s:
                continue
            after += 1
            for pair in sorted(pairs):
                s = state.get(pair, "UNKNOWN")
                obs[(phase, pair)][s] += 1
                r = runs[pair]
                if r and r[-1]["state"] == s and r[-1]["phase"] == phase and not censor_next:
                    r[-1]["samples"] += 1
                    r[-1]["end_s"] = round(e.t - t0, 3)
                else:
                    r.append({"state": s, "phase": phase, "samples": 1, "start_s": round(e.t - t0, 3),
                              "end_s": round(e.t - t0, 3), "censored_start": censor_next, "censored_end": False})
    complete_seq = first_anomaly is None and complete and stop is None
    for pair_runs in runs.values():
        if pair_runs and not complete_seq:
            pair_runs[-1]["censored_end"] = True             # épisode ouvert : fin non observée

    by_pair = {}
    for (ph, pair), c in sorted(obs.items(), key=lambda x: (str(x[0][0]), x[0][1])):
        eps = Counter(r["state"] for r in runs[pair] if r["phase"] == ph)
        by_pair[f"{ph}|{pair}"] = {"observations": dict(sorted(c.items())), "episodes": dict(sorted(eps.items())),
                                   "open_or_censored": sum(r["censored_end"] or r["censored_start"]
                                                           for r in runs[pair] if r["phase"] == ph)}
    by_venue = defaultdict(Counter)
    for (ph, pair), c in obs.items():
        by_venue[pair.split("/")[-1]].update(c)

    guard = historic_counter(guard_checks) if guard_checks is not None else None
    verdicts = {
        "protection": ("TRIGGERED" if stop or (guard and guard["stopped_at"] is not None) else "NOT_TRIGGERED")
        if first_anomaly is None else "UNCERTIFIED",
        "data_quality": "INCOMPLETE_COVERAGE" if any(s != "ok" for c in obs.values() for s in c) else
        ("COMPLETE_COVERAGE" if obs else "UNKNOWN"),
        "endurance": "COMPLETE_UNQUALIFIED" if complete_seq else "NOT_QUALIFIED",
    }
    if health and stop is not None and "503/DOWN" in health:
        verdicts["publication"] = "DEGRADED_THEN_REFUSED"   # T07 : refus observé, aucun succès d'endurance
    return {
        "format": FORMAT,
        "integrity": integrity,
        "first_anomaly_line": first_anomaly,
        "anomalies": anomalies,
        "bounds": {"first_s": 0.0 if t0 is not None else None,
                   "last_s": round(events[-1].t - t0, 3) if events and t0 is not None else None,
                   "start": started is not None, "stop": stop is not None, "complete": complete,
                   "status": "COMPLETE" if complete_seq else "INCOMPLETE"},
        "kinds": dict(sorted(kinds.items())),
        "samples": {"total": samples, "after_warmup": after, "warmup_s": warmup_s,
                    "http_health": dict(sorted(health.items()))},
        "gaps": gaps,
        "pairs": by_pair,
        "by_venue_observations": {v: dict(sorted(c.items())) for v, c in sorted(by_venue.items())},
        "guard": guard,
        "verdicts": verdicts,
        "unknowns": ["payload schema" if any(e.data.get("payload_unparsed") for e in events) else None,
                     "cause of load" if guard and guard["stopped_at"] is not None else None],
    }


def canonical(result: dict) -> tuple[str, str]:
    text = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return text, hashlib.sha256(text.encode()).hexdigest()


def audit_bytes(data: bytes, fmt: str, **kwargs) -> dict:
    events, anomalies = parse(data, fmt)
    result = analyse(events, anomalies, sha256=hashlib.sha256(data).hexdigest(), **kwargs)
    result["unknowns"] = [u for u in result["unknowns"] if u]
    _, digest = canonical(result)
    return {"result": result, "result_sha256": digest}


def markdown(report: dict) -> str:
    r = report["result"]
    lines = [f"# Audit {r['format']}", "",
             f"- Entrée SHA-256 `{r['integrity']['sha256']}` · attendu {r['integrity']['expected_sha256'] or '—'}",
             f"- Statut {r['bounds']['status']} · dernière borne {r['bounds']['last_s']} s · "
             f"stop {r['bounds']['stop']} · complete {r['bounds']['complete']}",
             f"- Première anomalie ligne {r['first_anomaly_line']} · {len(r['anomalies'])} anomalie(s)",
             f"- Échantillons {r['samples']['total']}, après {r['samples']['warmup_s']} s : {r['samples']['after_warmup']}",
             "- Verdicts : " + ", ".join(f"{k} {v}" for k, v in r["verdicts"].items()),
             f"- Empreinte canonique du résultat `{report['result_sha256']}`", "",
             "| Plateforme | Observations par état |", "|---|---|"]
    for venue, c in r["by_venue_observations"].items():
        lines.append(f"| {venue} | " + ", ".join(f"{k} {v}" for k, v in c.items()) + " |")
    lines += ["", "Inconnues : " + (", ".join(r["unknowns"]) or "aucune déclarée")]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--format", choices=sorted(ADAPTERS), required=True)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--warmup-s", type=float, default=60.0)
    parser.add_argument("--max-gap-s", type=float)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, required=True)
    args = parser.parse_args(argv)
    data = args.journal.read_bytes()
    report = audit_bytes(data, args.format, warmup_s=args.warmup_s, max_gap_s=args.max_gap_s,
                         expected_sha256=args.expected_sha256)
    import datetime
    import platform
    meta = {"generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "input_path": str(args.journal), "python": platform.python_version(),
            "command": ["events_audit", *(argv if argv is not None else __import__("sys").argv[1:])]}
    text, _ = canonical({"meta": meta, **report})          # meta hors de result_sha256
    with args.json.open("x") as stream:
        stream.write(text + "\n")
    with args.markdown.open("x") as stream:
        stream.write(markdown(report))
    print(report["result_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
