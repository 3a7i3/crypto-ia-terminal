"""RADAR-OPT-01, L5 à blanc : capture de ce que la production a déjà publié, puis rejeu ailleurs. Aucun exchange n'est appelé.

    python tools/radar_l5_capture.py capture SORTIE.jsonl.gz AVANT APRÈS…             écarts entre états successifs du dossier publié
    python tools/radar_l5_capture.py replay DÉPART CAPTURE.jsonl.gz TRAVAIL SORTIE.jsonl --code DOSSIER [--incremental] [--check 4]

La capture lit les fichiers et n'écrit rien à côté d'eux. Un fichier est rendu octet pour octet depuis le précédent et son
écart, et son empreinte est vérifiée. Le rejeu donne à chaque version les bougies de la publication réelle comme réponse
de l'exchange, à la même heure de lecture ; le fichier obtenu doit être celui de la production.
"""

import argparse
import base64
import gzip
import hashlib
import json
import resource
import sys
import time
from decimal import Decimal
from pathlib import Path

NAMES = ("1m", "5m", "15m", "1h")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def split(raw: bytes) -> list:
    """En-tête, puis les quatre séries, puis la fin : les morceaux recollés redonnent le fichier."""
    marks = [raw.index(b'"%s":[' % n.encode()) + len(n) + 4 for n in NAMES]
    ends = [*(raw.index(b'],"%s":[' % n.encode()) for n in NAMES[1:]), len(raw) - 4]
    if raw[ends[-1] :] != b"]}}\n":
        raise ValueError("fin du fichier")
    return [raw[: marks[0]], *(raw[a:b] for a, b in zip(marks, ends))]


def delta(old: bytes, new: bytes) -> list:
    """``[place dans l'ancien, longueur reprise, texte ajouté]`` pour une série."""
    at = old.find(new[: new.index(b",") + 1])
    if at < 0:
        return [0, 0, new.decode()]
    low, high = 0, min(len(old) - at, len(new))
    while low < high:
        middle = (low + high + 1) // 2
        if old[at + low : at + middle] == new[low:middle]:
            low = middle
        else:
            high = middle - 1
    return [at, low, new[low:].decode()]


def rebuild(old: bytes, row: dict) -> bytes:
    if "whole" in row:
        return base64.b64decode(row["whole"])
    parts, out = split(old), [row["head"].encode()]
    for i, (name, (at, size, text)) in enumerate(zip(NAMES, row["series"])):
        out += [b'],"%s":[' % name.encode() if i else b"", parts[i + 1][at : at + size], text.encode()]
    return b"".join([*out, b"]}}\n"])


def state(folder: Path) -> dict:
    return {p.stem: p.read_bytes() for p in sorted(folder.glob("*_USDT.json"))}


def capture(args) -> None:
    known = state(args.states[0])
    with gzip.open(args.output, "wt", compresslevel=6) as stream:
        for number, folder in enumerate(args.states[1:]):
            began, rows = time.process_time(), {}
            found = state(folder)
            for symbol, raw in found.items():
                old = known.get(symbol)
                if raw == old:
                    continue
                try:
                    parts = split(raw), split(old)
                    row = {"head": parts[0][0].decode(), "series": [delta(o, n) for o, n in zip(parts[1][1:], parts[0][1:])]}
                    if rebuild(old, row) != raw:
                        raise ValueError("reprise inexacte")
                except (AttributeError, TypeError, ValueError):  # nouveau fichier, ou forme inattendue
                    row = {"whole": base64.b64encode(raw).decode()}
                rows[symbol] = {"sha256": digest(raw), **row}
            gone = sorted(known.keys() - found.keys())
            text = json.dumps({"passe": number, "files": rows, "gone": gone, "unchanged": len(found) - len(rows)}, separators=(",", ":")) + "\n"
            stream.write(text)
            print(json.dumps({"passe": number, "fichiers changés": len(rows), "entiers": sum("whole" in r for r in rows.values()), "octets": len(text), "cpu_s": round(time.process_time() - began, 3)}, ensure_ascii=False), flush=True)
            known = found
    print("taille compressée", args.output.stat().st_size, "; mémoire Mo", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)


def bars_of(raw: bytes, name: str) -> dict:
    return {row[0] // 1000: tuple(map(Decimal, row[1:6])) for row in json.loads(raw)["series"][name]}


def replay(args) -> None:
    sys.path.insert(0, args.code)
    from observability.scanner_radar import bars, bars_collect, collect

    live, notes = args.work / "live", args.work / "notes"
    live.mkdir(parents=True)
    notes.mkdir()
    truth = state(args.start)
    for symbol, raw in truth.items():
        (live / f"{symbol}.json").write_bytes(raw)

    class Venue:
        """Répond avec les bougies publiées par la production."""

        def __init__(self, venue, raw):
            self.wide_minutes, self.raw = venue.wide_minutes, raw

        def minutes(self, client, contract, per, step, start, read_s):
            return {at: bar for at, bar in bars_of(self.raw, {60: "1m", 900: "15m"}[step]).items() if start <= at <= read_s}

    class Client:
        def __init__(self, venue):
            self.venue = venue

    with args.output.open("w") as stream:
        for line in gzip.open(args.capture, "rt"):
            row = json.loads(line)
            quick = None
            if args.incremental:
                from observability.scanner_radar import bars_index

                quick = bars_index.Incremental(notes, collect.encode, collect.store, args.check)
                quick.start(live, sorted(row["files"]))
            cpu, bad, errors = 0.0, [], {}
            for symbol, item in row["files"].items():
                raw = rebuild(truth.get(symbol), item)
                if digest(raw) != item["sha256"]:
                    raise SystemExit("capture incomplète : NON CONCLUANT")
                doc, path = json.loads(raw), live / f"{symbol}.json"
                client = Client(Venue(collect.VENUES[doc["venue"]], raw))
                market = bars_collect.Market(symbol, doc["venue"], doc["contract"], 1)
                began = time.process_time()
                try:
                    if quick:
                        quick.refresh(client, market, path, lambda: doc["read_ms"])
                    else:
                        found = bars_collect.read_market(client, market, bars_collect.load(path), lambda: doc["read_ms"])
                        collect.write(path, found, bars.MAX_BYTES)
                except Exception as exc:
                    errors[symbol] = repr(exc)
                cpu += time.process_time() - began
                if not path.is_file() or path.read_bytes() != raw:
                    bad.append(symbol)
                truth[symbol] = raw
            for symbol in row["gone"]:
                truth.pop(symbol)
                (live / f"{symbol}.json").unlink(missing_ok=True)
            if quick:
                quick.finish(live, 0)
            out = {"passe": row["passe"], "files": len(row["files"]), "different": bad, "errors": errors, "cpu_s": round(cpu, 3), "counts": dict(quick.counts) if quick else None, "why": dict(quick.why) if quick else None}
            stream.write(json.dumps(out, ensure_ascii=False) + "\n")
            print(out, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("capture")
    one.add_argument("output", type=Path)
    one.add_argument("states", type=Path, nargs="+")
    two = commands.add_parser("replay")
    for name in ("start", "capture", "work", "output"):
        two.add_argument(name, type=Path)
    two.add_argument("--code", required=True)
    two.add_argument("--incremental", action="store_true")
    two.add_argument("--check", type=int, default=4)
    args = parser.parse_args()
    {"capture": capture, "replay": replay}[args.command](args)


if __name__ == "__main__":
    main()
