"""Audit hors ligne de fraîcheur d'instantanés perp-depth, selon une politique NOMMÉE (révision A-R1).

La version précédente appliquait un seuil de 10 000 ms sur la seule réception, sans rejet du futur : elle ne
reproduisait ni le lecteur R4 ni l'écran de main (contre-revue, point 2). Désormais :

  r4       reproduction de `health._row` du candidat (R5.1B/C, sha256 9376c32d…) : âge réception ET horloge
           source ≤ 2 000 ms mesurés depuis l'horloge du LECTEUR, rejet du futur, champs numériques, book_ref.
  main_ui  règle de `frontend/src/views/PerpDepth.tsx` sur main : seul l'âge réception > 2 000 ms masque
           achats/ventes (« Périmé ») ; bid/ask/spread restent affichés ; un âge futur est ramené à 0.

L'horloge du lecteur n'est connue que pour une capture ({"captured_ms", "http_status", "body"}). Pour un
document brut du collecteur, l'âge ne peut pas être recalculé : l'état est AGE_UNKNOWN, jamais OK.
Une ligne qui n'est pas un objet JSON est comptée « malformed » (plus d'AttributeError, ex. [0,1,"start"]).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

MAX_AGE_MS = 2000
POLICIES = ("r4", "main_ui")


def _num(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def _book_ref_ok(ref, asset, venue):
    if not isinstance(ref, str) or len(ref) > 512:
        return False
    try:
        tag, name, market, session, gen, seq, nonce = json.loads(ref)
    except (ValueError, TypeError):
        return False
    return ((tag, name, market) == ("book/1", venue, asset + "/USDT:USDT") and isinstance(session, str)
            and len(session) == 32 and all(c in "0123456789abcdef" for c in session)
            and all(type(i) is int and i > 0 for i in (gen, seq)) and type(nonce) in (str, int, type(None)))


def derive_r4(row, asset, venue, published, now) -> str:
    """Miroir de health._row (statut seul). `now` None → AGE_UNKNOWN pour un état ok."""
    if not isinstance(row, dict):
        return "missing"
    state = row.get("status")
    if state != "ok":
        return state if isinstance(state, str) and state.isidentifier() and len(state) <= 64 else "invalid"
    if now is None:
        return "AGE_UNKNOWN"
    received = row.get("received_ms")
    if type(received) is not int or received <= 0:
        return "invalid"
    if received > published:
        return "future"
    if now - received > MAX_AGE_MS:
        return "stale"
    source = row.get("exchange_ms")
    if source is not None:
        if not _num(source) or not source:
            return "invalid"
        if source > received:
            return "future"
        if now - source > MAX_AGE_MS:
            return "stale"
    if not all(_num(row.get(k)) for k in ("bid", "ask", "spread_bp")):
        return "invalid"
    if not 0 < row["bid"] < row["ask"] or row["spread_bp"] <= 0:
        return "invalid"
    if any(k not in row or (row[k] is not None and not _num(row[k])) for k in ("buy", "sell")):
        return "invalid"
    if not _book_ref_ok(row.get("book_ref"), asset, venue):
        return "unverified"
    return "ok"


def derive_main_ui(row, asset, venue, published, now) -> str:
    if not isinstance(row, dict) or row.get("status") != "ok":
        return "unavailable"
    if now is None or type(row.get("received_ms")) not in (int, float):
        return "AGE_UNKNOWN"
    age = max(0, now - row["received_ms"])                  # un futur devient « 0 s »
    return "depth_masked_prices_shown" if age > MAX_AGE_MS else "shown"


DERIVE = {"r4": derive_r4, "main_ui": derive_main_ui}


def audit(lines: list[str], policy: str = "r4") -> dict:
    derive = DERIVE[policy]
    records, malformed = [], 0
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if not isinstance(record, dict):
            malformed += 1
            continue
        records.append(record)
    counts, http = defaultdict(Counter), Counter()
    for record in records:
        if "assets" in record:
            body, now, status = record, None, "raw"
        else:
            status = record.get("http_status")
            body = record.get("body") if status == 200 else None
            now = record.get("captured_ms") if type(record.get("captured_ms")) is int else None
        http[str(status)] += 1
        if not isinstance(body, dict) or not isinstance(body.get("assets"), dict):
            continue
        published = body.get("published_ms")
        for asset, group in body["assets"].items():
            for venue, row in (group.items() if isinstance(group, dict) else []):
                counts[f"{asset}/{venue}"][derive(row, asset, venue, published, now)] += 1
    return {"schema": "cat.v04r5.snapshot-audit/2", "policy": policy, "max_age_ms": MAX_AGE_MS,
            "input_sha256": hashlib.sha256("".join(lines).encode()).hexdigest(),
            "records": len(records), "malformed_lines": malformed, "http_status": dict(sorted(http.items())),
            "pairs": {k: dict(sorted(v.items())) for k, v in sorted(counts.items())}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("jsonl", type=Path)
    parser.add_argument("--policy", choices=POLICIES, default="r4")
    args = parser.parse_args(argv)
    lines = args.jsonl.read_text(encoding="utf-8").splitlines(keepends=True)
    print(json.dumps(audit(lines, args.policy), indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
