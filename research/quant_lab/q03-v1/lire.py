"""Affiche les contacts d'une zone par préfixe d'identifiant Q02."""

import datetime
import gzip
import json
import sys


def utc(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M"
    )


prefix = sys.argv[1] if len(sys.argv) > 1 else "13945327dbf12f23"
with gzip.open("registre.jsonl.gz") as stream:
    matches = [r for r in map(json.loads, stream) if r["zone"]["id"].startswith(prefix)]
if len(matches) != 1:
    sys.exit(f"{len(matches)} résultats, préciser un identifiant unique")
record = matches[0]
zone = record["zone"]
print(zone["symbol"], zone["side"], zone["bounds"], zone["id"])
print(
    "Reconnaissance UTC", utc(zone["recognized_ms"]), "Fin UTC", utc(record["end_ms"])
)
print(record["touches"], "contacts distincts")
for e in record["events"]:
    print(utc(e["known_ms"]), e["state"], e["close"], *e["flags"])
    if "outcomes" in e:
        for h in ("1", "4", "24"):
            obs = e["outcomes"][h]
            print(
                h + " h",
                "inconnu"
                if obs is None
                else f"{obs['return_bp']:+.2f} pb à {utc(obs['known_ms'])} UTC",
            )
