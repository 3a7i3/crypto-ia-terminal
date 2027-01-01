"""Rejeu hors ligne de Market Pulse contre une référence. Aucun réseau, aucune écriture hors de la sortie.

``python3 tools/market_pulse_replay.py radar.json pulse.jsonl`` compare les 24 quarts d'heure du 1er janvier 2027,
12:00 à 18:00 UTC. Les tolérances sont fixées ici, avant le calcul. Code 1 au premier champ hors tolérance.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observability.market_pulse import index as pulse

START = 1_798_804_800  # 2027-01-01 12:00 UTC
END = START + 6 * 3600
TOLERANCE = {"ohlc": 1e-9, "volume_usdt": 1e-4, "contributions_pts": 1e-9, "somme": 1e-9}


def load(path: Path) -> dict[str, dict[int, tuple]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {
        asset: {at // 1000: (Decimal(close), Decimal(amount)) for at, close, amount in rows}
        for asset, (_venue, _read, rows) in doc.items()
    }


def replay(closes: dict, mode: str, anchor: int, step: int = 900) -> list[dict]:
    """``volume`` : poids de la première heure, indice à partir de la deuxième. Aucune donnée postérieure à t0."""
    assets = tuple(closes)
    before = range(START, anchor, 60)
    volumes = {
        asset: sum((rows[at][1] for at in before), Decimal(0)) if before and all(at in rows for at in before) else None
        for asset, rows in closes.items()
    }
    starts = {asset: rows[anchor - 60][0] if anchor - 60 in rows else None for asset, rows in closes.items()}
    base = pulse.base_of(assets, anchor, mode, starts, volumes)
    return [pulse.bar(base, assets, closes, at, step, {}) for at in range(anchor, END, step)]


def compare(found: list[dict], expected: list[dict]) -> tuple[list[dict], bool]:
    rows, ok = [], len(found) == len(expected)
    for mine, other in zip(found, expected):
        seconds = int(datetime.fromisoformat(other["start"]).timestamp())
        points = mine["contributions"]
        gaps = {
            "ohlc": max(abs(float(a) - b) for a, b in zip(mine["ohlc"], other["ohlc"])),
            "volume_usdt": abs(float(mine["volume"]) - other["volume_usdt"]),
            "contributions_pts": max(abs(float(points[a]) - b) for a, b in other["contributions_pts"].items()),
            "somme": abs(float(sum(points.values()) - (mine["ohlc"][3] - mine["ohlc"][0]))),
        }
        same = (
            mine["start_s"] == seconds
            and set(points) == set(other["contributions_pts"])
            and [mine["up"], mine["down"], mine["flat"]] == [other["up"], other["down"], other["flat"]]
            and f"{mine['usable']}/{len(points)}" == other["coverage"]
            and mine["state"] == "COMPLETE"
        )
        passed = same and all(gaps[name] <= TOLERANCE[name] for name in TOLERANCE)
        ok = ok and passed
        rows.append({"start": other["start"], "ecarts": gaps, "champs_exacts": same, "verdict": "PASS" if passed else "FAIL"})
    return rows, ok


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    closes = load(Path(argv[0]))
    expected = [json.loads(line) for line in Path(argv[1]).read_text(encoding="utf-8").splitlines() if line]
    equal = replay(closes, "equal", START)
    rows, ok = compare(equal, expected)
    first = equal[0]
    volume = replay(closes, "volume", START + 3600)
    top = {name: max(row["ecarts"][name] for row in rows) for name in TOLERANCE}
    print(json.dumps({
        "verdict": "PASS" if ok else "FAIL", "bougies": len(rows), "tolerances": TOLERANCE, "ecart_max": top,
        "premiere": {"ohlc": [round(float(v), 6) for v in first["ohlc"]], "volume_usdt": float(first["volume"]),
                     "hausse": first["up"], "premier_contributeur": pulse.leader(first["contributions"])},
        "volume_fige": {"ancrage": "2027-01-01T13:00:00+00:00", "bougies": len(volume),
                        "completes": sum(row["state"] == "COMPLETE" for row in volume),
                        "premiere_ouverture": float(volume[0]["ohlc"][0]), "derniere_cloture": float(volume[-1]["ohlc"][3])},
        "detail": rows,
    }, ensure_ascii=False, indent=1))  # fmt: skip
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
