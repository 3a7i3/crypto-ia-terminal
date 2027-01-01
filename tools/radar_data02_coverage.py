"""RADAR-DATA-02 : couverture temporelle de chaque fichier de bougies publié. Lecture seule, bibliothèque standard.

    python radar_data02_coverage.py DOSSIER_DES_BOUGIES SORTIE.json.gz

Attendu : ce que le Radar demande lui-même (``covered_from`` : 1 500 minutes jusqu'à la lecture ; 300, 960 et 240 bougies pour
les autres séries). Rien n'est complété ni corrigé. Une absence n'est pas encore une erreur : sa cause se cherche à part.
"""

import gzip
import json
import sys
from pathlib import Path

STEP = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}
KEEP = {"1m": 1500, "5m": 300, "15m": 960, "1h": 240}


def runs(times: list, step: int) -> list:
    out = []
    for at in times:
        if out and at == out[-1][1] + step:
            out[-1][1] = at
        else:
            out.append([at, at])
    return out


def series(rows: list, name: str, read_ms: int) -> dict:
    step, now = STEP[name], read_ms // 1000
    end = now // step * step
    wanted = range(end - (KEEP[name] - 1) * step, end + 1, step)
    times = [row[0] // 1000 for row in rows]
    have = set(times)
    missing = [at for at in wanted if at not in have]
    # La bougie ouverte à l'heure de lecture peut ne pas encore exister : ce n'est pas un manque.
    pending = [at for at in missing if at > (max(have) if have else 0) and now - at < 180]
    missing = [at for at in missing if at not in pending]
    first = min(have) if have else None
    return {
        "expected_first": wanted[0], "first": first, "last": max(have) if have else None, "expected": len(wanted) - len(pending), "pending": len(pending),
        "present": len(have & set(wanted)), "missing": len(missing), "old_edge": sum(at < first for at in missing) if have else len(missing),
        "inner": sum(at > first for at in missing) if have else 0, "duplicates": len(times) - len(have), "disorder": sum(a >= b for a, b in zip(times, times[1:])),
        "holes": runs(missing, step),
    }  # fmt: skip


def cover(doc: dict) -> dict:
    found = {name: series(doc["series"][name], name, doc["read_ms"]) for name in STEP}
    return {**{k: doc[k] for k in ("symbol", "venue", "contract", "read_ms", "change_24h_pct")}, "series": found}


def main() -> None:
    docs = [cover(json.loads(path.read_bytes())) for path in sorted(Path(sys.argv[1]).glob("*_USDT.json"))]
    with gzip.open(sys.argv[2], "wt") as stream:
        json.dump(docs, stream)
    print(len(docs))


if __name__ == "__main__":
    main()
