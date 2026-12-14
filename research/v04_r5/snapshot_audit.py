"""Audit hors ligne d'une suite d'instantanés perp-depth (#690 §3, R6 : « publier séparément endurance,
fraîcheur par couple et reprise » ; « ne pas confondre disponibilité HTTP et validité des données »).

Entrée : JSONL, une ligne par relevé, sous l'une des deux formes :
  - le document du collecteur `observability/perp_depth.py` : {"published_ms", "assets": {actif: {plateforme: {...}}}}
  - une capture HTTP : {"captured_ms", "http_status", "body": <document> | null}

Pour chaque couple actif × plateforme et chaque relevé, un état dérivé :
  OK        status "ok" et âge (référence − received_ms) ≤ max_age_ms
  STALE     status "ok" mais âge > max_age_ms (le collecteur courant ne périme jamais lui-même un carnet)
  NO_DEPTH  status "ok", carnet frais, mais bande ±5 pb non couverte d'un côté (buy/sell = null)
  ERROR:<T> status d'exception T          ABSENT / PENDING   tels que publiés
  MISSING   couple absent du document     UNREADABLE   relevé HTTP ≠ 200 ou corps illisible

Les répétitions d'un même état sont aussi regroupées en épisodes (début, fin, durée) : 5 563 relevés périmés
peuvent être un seul long épisode ou des centaines de courts, ce que le décompte brut ne dit pas.
L'univers n'est jamais réduit : les couples jamais OK sont listés à part, et le verdict global est publié
deux fois (univers complet ; univers moins ces couples), jamais l'un à la place de l'autre.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

DEFAULT_MAX_AGE_MS = 10_000
DEFAULT_WARMUP_MS = 60_000


def _reference_ms(record: dict) -> tuple[int | None, int | None, dict | None]:
    if "assets" in record:
        return 200, record.get("published_ms"), record
    status = record.get("http_status")
    body = record.get("body") if status == 200 else None
    ref = record.get("captured_ms")
    if body is not None and not isinstance(body.get("assets"), dict):
        body = None
    return status, ref, body


def derive(cell: dict | None, ref_ms: int | None, max_age_ms: int) -> str:
    if cell is None:
        return "MISSING"
    status = cell.get("status")
    if status == "ok":
        received = cell.get("received_ms")
        if ref_ms is None or not isinstance(received, (int, float)):
            return "STALE"                      # âge non démontrable : jamais compté frais
        if ref_ms - received > max_age_ms:
            return "STALE"
        if cell.get("buy") is None or cell.get("sell") is None:
            return "NO_DEPTH"
        return "OK"
    if status in ("absent", "pending"):
        return status.upper()
    return f"ERROR:{status}"


def audit(lines: list[str], max_age_ms: int = DEFAULT_MAX_AGE_MS, warmup_ms: int = DEFAULT_WARMUP_MS,
          universe: list[tuple[str, str]] | None = None) -> dict:
    records = [json.loads(line) for line in lines if line.strip()]
    parsed = [_reference_ms(r) for r in records]
    refs = [p[1] for p in parsed if p[1] is not None]
    t0 = min(refs) if refs else None
    if universe is None:
        seen = set()
        for _, _, body in parsed:
            if body:
                for asset, venues in body["assets"].items():
                    seen.update((asset, venue) for venue in venues)
        universe = sorted(seen)
    http = Counter(str(p[0]) for p in parsed)
    counts = {pair: Counter() for pair in universe}
    episodes = {pair: [] for pair in universe}
    global_full, global_reduced, warm = Counter(), Counter(), 0
    per_sample_ok = []
    states_by_sample = []
    for status, ref, body in parsed:
        if t0 is not None and ref is not None and ref - t0 < warmup_ms:
            continue
        warm += 1
        row = {}
        for asset, venue in universe:
            if body is None:
                state = "UNREADABLE"
            else:
                state = derive(body["assets"].get(asset, {}).get(venue), ref, max_age_ms)
            row[(asset, venue)] = state
            counts[(asset, venue)][state] += 1
            run = episodes[(asset, venue)]
            if run and run[-1]["state"] == state:
                run[-1]["end_ms"] = ref
                run[-1]["samples"] += 1
            else:
                run.append({"state": state, "start_ms": ref, "end_ms": ref, "samples": 1})
        states_by_sample.append(row)
        per_sample_ok.append(sum(1 for s in row.values() if s == "OK"))
    never_ok = sorted(p for p in universe if counts[p]["OK"] == 0)
    reduced = [p for p in universe if p not in never_ok]
    for row in states_by_sample:
        global_full["OK" if all(row[p] == "OK" for p in universe) else "NOT_OK"] += 1
        global_reduced["OK" if reduced and all(row[p] == "OK" for p in reduced) else "NOT_OK"] += 1
    pairs = {}
    for pair in universe:
        by_state = defaultdict(list)
        for ep in episodes[pair]:
            by_state[ep["state"]].append(ep)
        pairs[f"{pair[0]}/{pair[1]}"] = {
            "samples": dict(counts[pair]),
            "episodes": {s: {"count": len(eps),
                             "longest_ms": max((e["end_ms"] - e["start_ms"]) for e in eps
                                               if e["end_ms"] is not None and e["start_ms"] is not None)
                             if any(e["start_ms"] is not None for e in eps) else None}
                         for s, eps in sorted(by_state.items())},
        }
    by_venue = defaultdict(Counter)
    for (asset, venue), c in counts.items():
        by_venue[venue].update(c)
    return {
        "schema": "cat.v04r5.snapshot-audit/1",
        "input_sha256": hashlib.sha256("".join(lines).encode()).hexdigest(),
        "records": len(records), "http_status": dict(http),
        "max_age_ms": max_age_ms, "warmup_ms": warmup_ms, "records_after_warmup": warm,
        "universe_size": len(universe),
        "global_full_universe": dict(global_full),
        "never_ok_pairs": [f"{a}/{v}" for a, v in never_ok],
        "global_without_never_ok_pairs": dict(global_reduced),
        "ok_pairs_per_sample": {"min": min(per_sample_ok, default=None), "max": max(per_sample_ok, default=None)},
        "by_venue_samples": {v: dict(c) for v, c in sorted(by_venue.items())},
        "pairs": pairs,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path)
    parser.add_argument("--max-age-ms", type=int, default=DEFAULT_MAX_AGE_MS)
    parser.add_argument("--warmup-ms", type=int, default=DEFAULT_WARMUP_MS)
    args = parser.parse_args(argv)
    lines = args.jsonl.read_text(encoding="utf-8").splitlines(keepends=True)
    print(json.dumps(audit(lines, args.max_age_ms, args.warmup_ms), indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
