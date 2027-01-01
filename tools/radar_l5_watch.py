"""RADAR-OPT-01, L5 option A : capture continue de ce que le Radar publie. PRÉPARÉE, JAMAIS LANCÉE EN PRODUCTION.

    python tools/radar_l5_watch.py watch BOUGIES SORTIE --hours 26 [--every 20]
    python tools/radar_l5_watch.py check SORTIE [POUR_LE_REJEU]         intégrité, trous par actif ; état de départ et capture au format du rejeu

Lecture seule du dossier des bougies, aucun appel, aucun service touché. Chaque tour relit les seuls fichiers dont la date a changé.
Une ligne par tour, numérotée, avec l'empreinte de la ligne d'avant ; un fichier par heure ; une copie entière de chaque actif toutes
les deux heures, étalées. Arrêt seul : durée, processeur, mémoire, disque, erreur d'écriture, fichier ``STOP``.
"""

import argparse
import base64
import gzip
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from radar_l5_capture import delta, digest, rebuild, split

WHOLE_S, CPU_SHARE, CPU_WINDOW_S = 7200, 0.02, 600
MEMORY_KB, OUTPUT_BYTES, FREE_BYTES, FREE_MEMORY_KB = 200_000, 300_000_000, 10_000_000_000, 1_000_000


def memory(path: str, key: str) -> int:
    return next(int(line.split()[1]) for line in open(path) if line.startswith(key))


def row_of(raw: bytes, old: bytes | None) -> dict:
    try:
        parts = split(raw), split(old)
        row = {"head": parts[0][0].decode(), "series": [delta(o, n) for o, n in zip(parts[1][1:], parts[0][1:])]}
        if rebuild(old, row) != raw:
            raise ValueError("reprise inexacte")
        return row
    except (AttributeError, TypeError, ValueError):
        return {"whole": base64.b64encode(raw).decode()}


class Watch:
    def __init__(self, source: Path, output: Path, hours: float, every: float):
        self.source, self.output, self.until, self.every = source, output, time.time() + 3600 * hours, every
        self.known, self.marks, self.whole_at, self.last, self.number, self.spent = {}, {}, {}, "", 0, []
        self.turns = 0

    def write(self, line: dict) -> None:
        raw = json.dumps({"passe": self.number, "at": round(time.time(), 3), "prev": self.last, **line}, separators=(",", ":"), ensure_ascii=False).encode()
        self.last, self.number = hashlib.sha256(raw).hexdigest(), self.number + 1
        # Un membre gzip par ligne : un arrêt brutal n'abîme que la dernière.
        with (self.output / time.strftime("capture-%Y%m%d-%H.jsonl.gz", time.gmtime())).open("ab") as stream:
            stream.write(gzip.compress(raw + b"\n", 6))
            stream.flush()
            os.fsync(stream.fileno())

    def turn(self) -> None:
        found, rows, now = {}, {}, time.time()
        with os.scandir(self.source) as entries:
            for entry in entries:
                if entry.name.endswith("_USDT.json"):
                    try:
                        stat = entry.stat()
                    except FileNotFoundError:
                        continue
                    found[entry.name[:-5]] = stat.st_ino, stat.st_mtime_ns, stat.st_size
        for symbol, mark in sorted(found.items()):
            due = now - self.whole_at.get(symbol, 0) >= WHOLE_S
            if self.marks.get(symbol) == mark and not due:
                continue
            try:
                raw = (self.source / f"{symbol}.json").read_bytes()
            except FileNotFoundError:
                continue
            old = self.known.get(symbol)
            if raw == old and not due:
                self.marks[symbol] = mark
                continue
            row = {"whole": base64.b64encode(raw).decode()} if due or old is None else row_of(raw, old)
            if "whole" in row:  # étalées : chaque actif a son propre décalage
                self.whole_at[symbol] = now if old is not None else now - int(digest(symbol.encode())[:8], 16) % WHOLE_S
            rows[symbol] = {"sha256": digest(raw), "again": raw == old, **row}
            self.known[symbol], self.marks[symbol] = raw, mark
            if sum("whole" in row for row in rows.values()) >= 10:  # copies entières par petits paquets : mémoire bornée
                self.write({"first": not self.turns, "files": rows, "gone": []})
                rows = {}
        gone = sorted(self.known.keys() - found.keys())
        for symbol in gone:
            for kept in (self.known, self.marks, self.whole_at):
                kept.pop(symbol, None)
        self.write({"first": not self.turns, "files": rows, "gone": gone})
        self.turns += 1

    def stop(self) -> str:
        now, cpu = time.time(), time.process_time()
        self.spent = [x for x in self.spent if now - x[0] <= CPU_WINDOW_S + self.every] + [(now, cpu)]
        first = self.spent[0]
        if now - first[0] >= CPU_WINDOW_S and (cpu - first[1]) / (now - first[0]) > CPU_SHARE:
            return "processeur"
        if memory("/proc/self/status", "VmRSS") > MEMORY_KB:
            return "mémoire de la capture"
        if memory("/proc/meminfo", "MemAvailable") < FREE_MEMORY_KB:
            return "mémoire de la machine"
        if sum(p.stat().st_size for p in self.output.glob("capture-*")) > OUTPUT_BYTES:
            return "taille de la capture"
        if shutil.disk_usage(self.output).free < FREE_BYTES:
            return "disque"
        if (self.output / "STOP").exists():
            return "demande"
        return "durée" if now >= self.until else ""

    def run(self) -> str:
        if any(self.output.glob("capture-*")):
            raise SystemExit("dossier déjà utilisé")
        os.nice(19)
        self.write({"start": True, "tool": digest(Path(__file__).read_bytes()), "every": self.every, "files": {}, "gone": []})
        why = ""
        while not why:
            began = time.monotonic()
            self.turn()
            why = self.stop()
            if not why:
                time.sleep(max(0.0, self.every - (time.monotonic() - began)))
        self.write({"end": why, "cpu_s": round(time.process_time(), 2), "rss_kb": memory("/proc/self/status", "VmHWM"), "files": {}, "gone": []})
        return why


def check(folder: Path, output: Path | None) -> dict:
    """Chaîne, empreintes, trous. Un trou ou une ligne abîmée : NON_CONCLUANT, jamais comblé."""
    last, number, truth, doubts, broken, versions, gap, before = "", 0, {}, [], {}, 0, 0.0, None
    begun = ended = None
    if output:
        (output / "depart").mkdir(parents=True)
    kept = gzip.open(output / "capture.jsonl.gz", "wt") if output else None
    for path in sorted(folder.glob("capture-*.jsonl.gz")):
        try:
            lines = gzip.decompress(path.read_bytes()).split(b"\n")
        except (OSError, EOFError) as exc:
            doubts.append(f"{path.name} : {type(exc).__name__}")
            continue
        for raw in filter(None, lines):
            row = json.loads(raw)
            if row["prev"] != last or row["passe"] != number:
                doubts.append(f"chaîne rompue à la ligne {row['passe']}")
            last, number = hashlib.sha256(raw).hexdigest(), row["passe"] + 1
            begun, ended = begun or row.get("start"), row.get("end", ended)
            gap, before = max(gap, row["at"] - (before or row["at"])), row["at"]
            good = {}
            for symbol, item in row["files"].items():
                try:
                    whole = rebuild(truth.get(symbol), item)
                    if digest(whole) != item["sha256"]:
                        raise ValueError("empreinte")
                except (AttributeError, TypeError, ValueError, KeyError):
                    broken[symbol] = broken.get(symbol, 0) + 1
                    truth.pop(symbol, None)
                    continue
                if truth.get(symbol) != whole:
                    versions += 1
                    good[symbol] = item
                truth[symbol] = whole
            for symbol in row["gone"]:
                truth.pop(symbol, None)
            if kept and row.get("first"):  # premier tour : l'état de départ du rejeu, pas une publication
                for symbol in good:
                    (output / "depart" / f"{symbol}.json").write_bytes(truth[symbol])
            elif kept and (good or row["gone"]):
                kept.write(json.dumps({"passe": row["passe"], "files": good, "gone": row["gone"]}, separators=(",", ":")) + "\n")
    if kept:
        kept.close()
    doubts += [] if begun else ["sans début"]
    doubts += [] if ended == "durée" else [f"fin : {ended}"]
    doubts += [f"{sum(broken.values())} version(s) illisible(s)"] if broken else []
    return {"verdict": "NON_CONCLUANT" if doubts else "OK", "doubts": doubts, "rows": number, "versions": versions, "assets_broken": broken, "longest_gap_s": round(gap, 1)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one, two = commands.add_parser("watch"), commands.add_parser("check")
    one.add_argument("source", type=Path)
    one.add_argument("output", type=Path)
    one.add_argument("--hours", type=float, default=26)
    one.add_argument("--every", type=float, default=20)
    two.add_argument("folder", type=Path)
    two.add_argument("output", type=Path, nargs="?")
    args = parser.parse_args()
    if args.command == "watch":
        print(Watch(args.source, args.output, args.hours, args.every).run())
    else:
        print(json.dumps(check(args.folder, args.output), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
