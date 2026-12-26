"""Seconde analyse INDÉPENDANTE du journal `events` R5 (révision A-R2).

Écrite séparément d'`events_audit` : aucun import de ce module, autre méthode (vecteur d'état complet par
sample puis `itertools.groupby`, garde réévaluée depuis les champs bruts). Elle recalcule un sous-ensemble
d'agrégats ; `compare()` vérifie qu'ils sont identiques à ceux d'`events_audit`. Un écart est un résultat.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import sys
from collections import Counter


def crosscheck(data: bytes, warmup_s: float = 60.0) -> dict:
    rows = [json.loads(x) for x in data.splitlines() if x.strip()]
    kinds = Counter(r[2] for r in rows)
    current, vectors, pre_seen, http = {}, [], False, Counter()
    guard_rows, last_rss = [], None
    for r in rows:
        kind = r[2]
        if kind == "launch":
            current = {}
        elif kind == "state":
            current[r[4]] = r[5]
        elif kind == "sample":
            http[f"{r[4]}/{r[5]}"] += 1
            last_rss = r[9]
            read = r[4] == 200 and r[10] is not None
            if r[0] < warmup_s:
                pre_seen = pre_seen or read
                continue
            vectors.append(dict(current) if read else None)
        elif kind == "guard":
            guard_rows.append((r[3], r[4], r[5], r[6], r[7], last_rss))
    pairs = sorted({p for v in vectors if v for p in v})
    per_venue = Counter()
    for v in vectors:
        for p in pairs:
            per_venue[(p.split("/")[1], v.get(p, "UNKNOWN") if v is not None else "NO_READING")] += 1
    segments = {}
    for p in pairs:
        series = [(v.get(p, "UNKNOWN") if v is not None else "NO_READING") for v in vectors]
        groups = [(k, len(list(g))) for k, g in itertools.groupby(series)]
        for i, (k, _) in enumerate(groups):
            if k != "stale":
                continue
            seg = segments.setdefault(p, [0, 0])
            seg[0] += 1
            seg[1] += int((i == 0 and pre_seen) or i == len(groups) - 1
                          or (i > 0 and groups[i - 1][0] == "NO_READING")
                          or (i + 1 < len(groups) and groups[i + 1][0] == "NO_READING"))
    streak, stop_at, trigger = 0, None, []
    for i, (links, mem, free, load, size, rss) in enumerate(guard_rows):
        bad = len(links) != 7 or any(s != "OK" for s in links.values()) or load > 3.0
        streak = streak + 1 if bad else 0
        trigger = trigger + [i] if bad else []
        immediate = mem < 2000000 or free < 15 * 1024 ** 3 or size > 160 * 1024 ** 2 or (rss or 0) > 1100 * 1024 ** 2
        if streak >= 8 or immediate:
            stop_at = i
            break
    return {"kinds": dict(sorted(kinds.items())), "http_health": dict(sorted(http.items())),
            "after_warmup": len(vectors),
            "by_venue": {f"{v}|{s}": n for (v, s), n in sorted(per_venue.items())},
            "stale_segments": {p: {"total": a, "censored": b} for p, (a, b) in sorted(segments.items())},
            "guard_stopped_at": stop_at, "guard_checks": len(guard_rows)}


def from_audit(result: dict) -> dict:
    """Projette la sortie d'events_audit sur les mêmes agrégats."""
    kinds = dict(result["kinds"])
    kinds.pop("phase", None)
    kinds["state"] = kinds.pop("transition", 0)
    return {"kinds": dict(sorted(kinds.items())), "http_health": result["samples"]["http_health"],
            "after_warmup": result["samples"]["after_warmup"],
            "by_venue": {f"{v}|{s}": n for v, c in sorted(result["by_venue_observations"].items())
                         for s, n in sorted(c.items())},
            "stale_segments": {k.split("|")[0]: v for k, v in sorted(result["segments"].items())},
            "guard_stopped_at": result["guard"]["stopped_at"], "guard_checks": result["guard"].get("checks")}


def digest(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def compare(data: bytes, audit_result: dict) -> dict:
    a, b = crosscheck(data), from_audit(audit_result)
    diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    return {"crosscheck_sha256": digest(a), "audit_projection_sha256": digest(b), "differences": diff,
            "identical": not diff}


if __name__ == "__main__":
    print(json.dumps(crosscheck(open(sys.argv[1], "rb").read()), sort_keys=True))
