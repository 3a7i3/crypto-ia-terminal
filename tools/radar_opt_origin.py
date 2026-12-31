"""RADAR-OPT-01 : d'où vient un index ? Fichiers de bougies arbitraires, avec ou sans leur index, puis deux passes normales.

    python tools/radar_opt_origin.py CODE ESSAIS GRAINE TOURS SORTIE.jsonl [incremental]

À lancer avec R0 puis R3, mêmes graines : les lignes « files » et « out » doivent être égales. En mode incrémental, chaque
index présent après une passe doit décrire exactement un fichier accepté par ``bars.validate`` et jamais le fichier modifié.
"""

import hashlib
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

CODE, TESTS, SEED, ROUNDS, OUTPUT = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), Path(sys.argv[5])
QUICK = "incremental" in sys.argv[6:]
sys.path[:0] = [CODE]
sys.path.append(TESTS)
from radar_opt01_scenarios import COINS, HOUR, minutes, run  # noqa: E402
from radar_opt01_world import Radar, World  # noqa: E402

from observability.scanner_radar import bars, bars_collect  # noqa: E402


def encode(doc) -> bytes:
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def spoil(raw: bytes, rng) -> tuple:
    """Un fichier que personne n'a validé."""
    kind = rng.choice(["octet", "prix", "montant", "minute retirée", "quart retiré", "heure de lecture", "contrat", "coupé", "échange de lignes", "ligne répétée", "intact"])
    doc, name = json.loads(raw), rng.choice(["1m", "5m", "15m", "1h"])
    rows = doc["series"][name]
    i = rng.randrange(1, len(rows) - 1)
    if kind == "octet":
        at = rng.randrange(len(raw))
        return kind, raw[:at] + bytes([rng.randrange(32, 127)]) + raw[at + 1 :]
    if kind == "prix":
        rows[i][rng.randrange(1, 5)] = str(rng.randrange(1, 10**6) / 1000)
    elif kind == "montant":
        rows[i][5] = str(rng.randrange(0, 10**9))
    elif kind == "minute retirée":
        del doc["series"]["1m"][-rng.randrange(2, 1400)]
    elif kind == "quart retiré":
        del doc["series"]["15m"][rng.randrange(1, len(doc["series"]["15m"]) - 1)]
    elif kind == "heure de lecture":
        doc["read_ms"] += rng.choice([-3_600_000, -60_000, 60_000, 3_600_000])
    elif kind == "contrat":
        doc["contract"] += "X"
    elif kind == "coupé":
        return kind, raw[: rng.randrange(len(raw))]
    elif kind == "échange de lignes":
        rows[i], rows[i + 1] = rows[i + 1], rows[i]
    elif kind == "ligne répétée":
        rows.insert(i, rows[i])
    return kind, encode(doc)


def main() -> None:
    rng, world, origin = random.Random(SEED), World(7), Path(tempfile.mkdtemp(prefix="origine-"))
    for coin, venue in COINS:
        world.lost[venue, coin, HOUR - 7200] = 10**12
    run(world, Radar(world, origin, 0 if QUICK else None), minutes(HOUR + 240, 3))
    with OUTPUT.open("w") as stream:
        for turn in range(ROUNDS):
            folder = origin / f"essai-{turn}"
            shutil.copytree(origin / "live", folder / "live")
            made, foreign = [], {}
            for path in sorted((folder / "live").glob("*_USDT.json")):
                kind, new = spoil(path.read_bytes(), rng)
                keep = rng.random() < 0.3  # le reste perd son index
                path.write_bytes(new)
                index = path.with_name(f".{path.stem}.index")
                if QUICK and not keep:
                    index.unlink()
                made.append([path.stem, kind, "index gardé" if keep else "sans index"])
                if kind != "intact":
                    foreign[path.stem] = hashlib.sha256(new).hexdigest()
            radar = Radar(world, folder, 0 if QUICK else None)
            row = {"tour": turn, "essais": made, "passes": []}
            for at in minutes(HOUR + 440, 2):
                try:
                    step = run(world, radar, [at])[0]
                except Exception as exc:  # la passe entière s'arrête : à comparer aussi
                    step = {"now": world.now_ms, "out": f"passe arrêtée : {type(exc).__name__}: {exc}", "urls": None, "files": radar.prints()}
                step["index"] = {}
                if QUICK:
                    from observability.scanner_radar import bars_index

                    for path in sorted(radar.live.glob(".*_USDT.index")):
                        symbol = path.name[1:-6]
                        body, raw = bars_index.unseal(path.read_bytes()), (radar.live / f"{symbol}.json").read_bytes()
                        same = body["sha256"] == hashlib.sha256(raw).hexdigest()
                        if same:
                            bars.validate(json.loads(raw))
                        step["index"][symbol] = "décrit le fichier validé" if same else "ne décrit pas le fichier"
                        # Le fichier modifié n'a un index à lui que s'il n'a jamais été remplacé : interdit.
                        assert body["sha256"] != foreign.get(symbol), (turn, symbol, made)
                    step["counts"] = dict(radar.quick.counts) if getattr(radar, "quick", None) else {}
                row["passes"].append(step)
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            shutil.rmtree(folder)
    shutil.rmtree(origin)


assert bars_collect
main()
