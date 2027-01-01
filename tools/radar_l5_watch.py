"""RADAR-OPT-01, L5 option A : capture continue de ce que le Radar publie. PRÉPARÉE, JAMAIS LANCÉE EN PRODUCTION.

    python tools/radar_l5_watch.py watch BOUGIES SORTIE --ranking RADAR.json [--hours 26] [--every 20]
    python tools/radar_l5_watch.py check SORTIE [POUR_LE_REJEU] --published N      N : publications comptées dans le journal systemd du Radar

Lecture seule du dossier des bougies et du classement, aucun appel, aucun service touché. Chaque tour relit les seuls fichiers dont la
date a changé, mais dit combien il en a vu et l'empreinte de l'état entier : un fichier inchangé n'est pas un fichier non observé.
Une ligne au moins par tour, avec l'empreinte de la ligne d'avant ; un fichier par heure ; une copie entière de chaque actif toutes les
deux heures, étalées. Arrêt seul : durée, état initial incomplet, processeur, mémoire, disque, erreur d'écriture, fichier ``STOP``.

``check`` : code 0 pour OK, 3 pour NON_CONCLUANT. Règles et seuils : docs/research/radar_opt01/RADAR_L5_PROTOCOLE_V2.md et RADAR_L5_PROTOCOLE_V2_S6.md.
"""

import argparse
import base64
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import time
import zlib
from collections import deque
from pathlib import Path

from radar_l5_capture import delta, digest, rebuild, split

FORMAT = "radar-l5-capture/2"
WHOLE_S, CPU_SHARE, CPU_WINDOW_S = 7200, 0.02, 600
MEMORY_KB, OUTPUT_BYTES, FREE_BYTES, FREE_MEMORY_KB = 200_000, 300_000_000, 10_000_000_000, 1_000_000
# Seuils du vérificateur, figés avant toute capture réelle (protocole V2, § 4).
HOURS, EVERY_S, CLOCKS_S, TURNS_SHARE = 26, 20, 5, 0.95
GAP_S, LONG_S, LONG_SHARE, COVERED, PUBLISHED, DROP_S = 120, 60, 0.01, 0.99, (0.99, 1.01), 7200
OK, UNSURE = "OK", "NON_CONCLUANT"


def memory(path: str, key: str) -> int:
    return next(int(line.split()[1]) for line in open(path) if line.startswith(key))


def state_digest(shas: dict) -> str:
    return digest("\n".join(f"{symbol} {shas[symbol]}" for symbol in sorted(shas)).encode())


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
    def __init__(self, source: Path, output: Path, hours: float, every: float, ranking: Path | None = None):
        self.source, self.output, self.hours, self.every, self.ranking = source, output, hours, every, ranking
        self.until = time.time() + 3600 * hours
        self.known, self.marks, self.shas, self.whole_at, self.last, self.number, self.spent = {}, {}, {}, {}, "", 0, []
        self.turns, self.ranked_mark, self.ranked = 0, None, None

    def write(self, line: dict) -> None:
        head = {"passe": self.number, "at": round(time.time(), 3), "mono": round(time.monotonic(), 3), "prev": self.last}
        raw = json.dumps({**head, **line}, separators=(",", ":"), ensure_ascii=False).encode()
        self.last, self.number = hashlib.sha256(raw).hexdigest(), self.number + 1
        # Un membre gzip par ligne : un arrêt brutal n'abîme que la dernière.
        with (self.output / time.strftime("capture-%Y%m%d-%H.jsonl.gz", time.gmtime(head["at"]))).open("ab") as stream:
            stream.write(gzip.compress(raw + b"\n", 6))
            stream.flush()
            os.fsync(stream.fileno())

    def rank(self) -> dict:
        """Actifs classés par la production, seulement quand leur fichier a changé."""
        if self.ranking is None:
            return {}
        try:
            stat = self.ranking.stat()
            mark = stat.st_ino, stat.st_mtime_ns, stat.st_size
            if mark == self.ranked_mark:
                return {}
            found = sorted({r["symbol"] for r in json.loads(self.ranking.read_bytes())["rows"] if r["status"] == "RANKED"})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"ranking_error": type(exc).__name__}
        self.ranked_mark = mark
        if found == self.ranked:
            return {}
        self.ranked = found
        return {"ranking": found}

    def turn(self) -> None:
        found, rows, missed, now = {}, {}, {}, time.time()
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
            if self.marks.get(symbol, (None,))[0] == mark and not due:
                continue
            try:
                raw = (self.source / f"{symbol}.json").read_bytes()
            except OSError as exc:
                missed[symbol] = type(exc).__name__
                continue
            old = self.known.get(symbol)
            self.marks[symbol] = mark, mark[1]
            if raw == old and not due:
                continue
            row = {"whole": base64.b64encode(raw).decode()} if due or old is None else row_of(raw, old)
            if "whole" in row:  # étalées : chaque actif a son propre décalage
                self.whole_at[symbol] = now if old is not None else now - int(digest(symbol.encode())[:8], 16) % WHOLE_S
            self.known[symbol], self.shas[symbol] = raw, digest(raw)
            rows[symbol] = {"sha256": self.shas[symbol], "again": raw == old, **row}
            if sum("whole" in row for row in rows.values()) >= 10:  # copies entières par petits paquets : mémoire bornée
                self.write({"turn": self.turns, "first": not self.turns, "files": rows, "gone": {}})
                rows = {}
        gone = {s: round(now - self.marks[s][1] / 1e9, 1) for s in sorted(self.known.keys() - found.keys())}
        for symbol in gone:
            for kept in (self.known, self.marks, self.shas, self.whole_at):
                kept.pop(symbol, None)
        self.write({
            "turn": self.turns, "first": not self.turns, "last": True, "files": rows, "gone": gone, "missed": missed, "seen": len(found),
            "state": state_digest(self.shas), **self.rank(), "cpu_s": round(time.process_time(), 2), "rss_kb": memory("/proc/self/status", "VmRSS"),
        })  # fmt: skip
        self.turns += 1

    def stop(self) -> str:
        now, cpu = time.time(), time.process_time()
        self.spent = [x for x in self.spent if now - x[0] <= CPU_WINDOW_S + self.every] + [(now, cpu)]
        first = self.spent[0]
        if self.turns == 1 and (not self.known or self.ranked is None or set(self.ranked) - self.known.keys()):
            return "état initial incomplet"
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
        self.write({"start": True, "format": FORMAT, "tool": digest(Path(__file__).read_bytes()), "every": self.every, "hours": self.hours, "files": {}, "gone": {}})
        why = ""
        while not why:
            began = time.monotonic()
            self.turn()
            why = self.stop()
            if not why:
                time.sleep(max(0.0, self.every - (time.monotonic() - began)))
        self.write({"end": why, "turns": self.turns, "cpu_s": round(time.process_time(), 2), "rss_kb": memory("/proc/self/status", "VmHWM"), "files": {}, "gone": {}})
        return why


# ── Vérificateur ────────────────────────────────────────────────────────────


def members(raw: bytes):
    """Chaque membre gzip, l'un après l'autre : ce qui précède un dégât reste lisible. Le dégât est levé à la fin."""
    while raw:
        one = zlib.decompressobj(31)
        text = one.decompress(raw)
        if not one.eof:
            raise EOFError("membre coupé")
        yield text
        raw = one.unused_data


def _refuse(text: str):
    raise ValueError(text)


def _number(value, least=0) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= least


def _rows(folder: Path, doubt):
    """``(ligne brute, ligne lue)`` ; ce qui ne se lit pas est un doute, jamais une exception."""
    paths = sorted(folder.glob("capture-*.jsonl.gz")) if folder.is_dir() else []
    if not paths:
        doubt("aucun fichier de capture")
    for path in paths:
        try:
            for text in members(path.read_bytes()):
                for raw in filter(None, text.split(b"\n")):
                    try:
                        row = json.loads(raw, parse_constant=_refuse)
                        good = isinstance(row, dict) and type(row["passe"]) is int and isinstance(row["prev"], str) and isinstance(row["files"], dict)
                        good = good and isinstance(row["gone"], dict | list) and _number(row["at"])
                    except (ValueError, KeyError, RecursionError) as exc:
                        doubt("ligne illisible", f"{path.name}, {type(exc).__name__} {exc}"[:120])
                        row, good = None, True
                    if not good:
                        doubt("ligne illisible", f"{path.name}, champ de forme inattendue")
                        row = None
                    yield raw, row
        except (OSError, EOFError, zlib.error) as exc:
            doubt("fichier compressé abîmé", f"{path.name}, {type(exc).__name__}")


class Check:
    """Relit tout et recompte. Rien de ce que la capture affirme d'elle-même n'est cru sans être refait."""

    def __init__(self, hours: float, every: float, published: int | None, output: Path | None):
        self.hours, self.every, self.published, self.output = hours, every, published, output
        self.watched, self.matter = {}, {}  # doute -> exemples
        self.truth, self.shas, self.venue, self.read_ms, self.broken = {}, {}, {}, {}, {}
        self.at = {}  # actif -> (horloges, tour) de la dernière observation valide, ou du dernier tour sans ce fichier
        self.failing, self.holes, self.out = {}, [], {}  # interruptions en cours, interruptions closes, actifs hors classement
        self.asset_longest, self.asset_over, self.affected = 0.0, 0, set()
        self.out_longest = self.oldest = 0.0
        self.ranked, self.pending = None, None
        self.seen = dict.fromkeys(("rows", "turns", "initial", "versions", "entries", "exits", "venue_changes", "assets_most"), 0)
        self.seen["assets_least"] = None
        self.begun = self.ended = None
        self.first = self.previous = None  # (murale, monotone) du premier et du dernier tour
        self.longest = self.long = 0.0
        self.ranked_s = self.covered_s = 0.0
        self.spent, self.share = deque(), 0.0
        self.kept = None

    def doubt(self, what: str, example="", matter=False) -> None:
        told = (self.matter if matter else self.watched).setdefault(what, [0, []])
        told[0] += 1
        if example != "" and len(told[1]) < 3:
            told[1].append(str(example))

    def observed(self, symbol: str, clock, turn, how="lecture valide") -> None:
        """Ferme l'intervalle de l'actif. Le délai est mesuré avant que la dernière observation soit remplacée."""
        if symbol in self.at:
            self.interval(symbol, clock, turn, how)
        self.at[symbol] = clock, turn

    def interval(self, symbol: str, clock, turn, how) -> None:
        since, known = self.at[symbol]
        seconds = round(max(b - a for a, b in zip(since, clock)), 3)
        self.asset_longest = max(self.asset_longest, seconds)
        if seconds > GAP_S:
            self.asset_over += 1
            self.affected.add(symbol)
            self.doubt("actif non observé trop longtemps", f"{symbol}, {seconds} s jusqu'au tour {turn}")
        failed = self.failing.pop(symbol, None)
        if failed or seconds > GAP_S or how == "fin sans reprise":
            last = None if failed and failed["entered"] else {"turn": known, "at": since[0]}
            first = failed and {k: failed[k] for k in ("turn", "at", "reason")}
            self.holes.append({
                "asset": symbol, "seconds": seconds, "last_valid_observation": last, "first_failed_observation": first,
                "recovery_observation": {"turn": turn, "at": clock[0]} if how == "lecture valide" else None, "closed_by": how,
            })  # fmt: skip

    def files(self, row: dict, clock) -> dict:
        good = {}
        for symbol, item in row["files"].items():
            try:
                whole = rebuild(self.truth.get(symbol), item)
                sha = digest(whole)
                if sha != item["sha256"]:
                    raise ValueError("empreinte")
                venue = re.search(rb'"venue":"(\w+)"', whole[:300])[1]
            except Exception as exc:  # une ligne abîmée peut prendre n'importe quelle forme
                self.broken[symbol] = self.broken.get(symbol, 0) + 1
                self.doubt("fichier impossible à reconstruire", f"{symbol}, ligne {row['passe']}, {type(exc).__name__}")
                for kept in (self.truth, self.shas):
                    kept.pop(symbol, None)
                continue
            new, same = symbol not in self.truth, self.shas.get(symbol) == sha
            if item.get("again") and not (same or new):
                self.doubt("version manquée", f"{symbol}, ligne {row['passe']}")
            if not same:
                good[symbol] = item
                self.seen["initial" if row.get("first") else "versions"] += 1
                self.seen["entries"] += new and not row.get("first") and symbol not in self.broken
                self.seen["venue_changes"] += self.venue.get(symbol, venue) != venue
            self.truth[symbol], self.shas[symbol], self.venue[symbol] = whole, sha, venue
            told = re.search(rb'"read_ms":(\d+)', whole[:300])
            self.read_ms[symbol] = int(told[1]) if told else None
            self.observed(symbol, clock, row.get("turn"))
        return good

    def line(self, raw: bytes, row: dict | None) -> None:
        if row is None:
            self.last = digest(raw)
            return
        if row["prev"] != self.last:
            self.doubt("chaîne rompue", f"ligne {row['passe']}")
        if row["passe"] != self.number:
            self.doubt("numéros de ligne manquants", f"{self.number} attendu, {row['passe']} lu")
        self.last, self.number, self.seen["rows"] = digest(raw), row["passe"] + 1, self.seen["rows"] + 1
        if self.ended is not None:
            self.doubt("ligne après la fin", row["passe"])
        clock = row["at"], row.get("mono")
        if not _number(clock[1]):
            self.doubt("champ absent ou de forme inattendue", "mono")
            clock = clock[0], clock[0]
        if self.clock and (clock[0] < self.clock[0] or clock[1] < self.clock[1]):
            self.doubt("horloge qui recule", f"ligne {row['passe']}")
        self.clock = clock
        good = self.files(row, clock)
        if row.get("start"):
            if self.begun or self.seen["rows"] > 1:
                self.doubt("début mal placé", row["passe"])
            self.begun = row
            if row.get("format") != FORMAT:
                self.doubt("format de capture inattendu", row.get("format"))
            if row.get("every") != self.every or not _number(row.get("hours")) or row["hours"] < self.hours:
                self.doubt("capture prévue autrement", f"{row.get('hours')} h, {row.get('every')} s")
        elif "end" in row:
            self.ended, self.end_row = row["end"], row
            if row.get("turns") != self.seen["turns"]:
                self.doubt("nombre de tours démenti par la fin", f"{row.get('turns')} annoncés, {self.seen['turns']} lus")
        else:
            self.turn(row, clock)
        self.keep(row, good)

    def turn(self, row: dict, clock) -> None:
        number = row.get("turn")
        if number != self.seen["turns"]:
            self.doubt("tour manquant ou répété", f"{self.seen['turns']} attendu, {number} lu")
        if bool(row.get("first")) != (self.seen["turns"] == 0):
            self.doubt("premier tour mal placé", f"ligne {row['passe']}")
        gone = row["gone"] if isinstance(row["gone"], dict) else dict.fromkeys(row["gone"])
        if isinstance(row.get("ranking"), list):
            self.ranked = set(map(str, row["ranking"]))
        if "ranking_error" in row:
            self.doubt("classement illisible", row["ranking_error"])
        for symbol, age in gone.items():
            self.seen["exits"] += 1
            if not _number(age, DROP_S - self.every) or self.ranked is None or symbol in self.ranked:
                self.doubt("disparition sans explication", f"{symbol}, fichier vieux de {age} s")
            if symbol not in self.truth and symbol not in self.broken:
                self.doubt("disparition d'un actif jamais vu", symbol)
            if symbol in self.at:
                self.interval(symbol, clock, number, "disparition")
            for kept in (self.truth, self.shas, self.venue, self.read_ms, self.at):
                kept.pop(symbol, None)
        if row.get("last") is not True:
            self.open = True
            return
        self.open = False
        self.seen["turns"] += 1
        missed = row.get("missed")
        if not isinstance(missed, dict) or type(row.get("seen")) is not int or not isinstance(row.get("state"), str):
            self.doubt("champ absent ou de forme inattendue", "missed, seen ou state")
            missed, row = {}, {"seen": None, "state": None, **row}
        if row["state"] != state_digest(self.shas):
            self.doubt("état différent de celui que la capture a vu", f"tour {number}")
        if row["seen"] != len(self.shas.keys() | missed.keys()):
            self.doubt("actif non observé", f"tour {number} : {row['seen']} sur le disque, {len(self.shas)} suivis")
        least = self.seen["assets_least"]
        self.seen["assets_least"] = len(self.shas) if least is None else min(least, len(self.shas))
        self.seen["assets_most"] = max(self.seen["assets_most"], len(self.shas))
        if not self.shas:
            self.doubt("aucun instrument observé", f"tour {number}")
        for symbol, reason in missed.items():
            entered = symbol not in self.at
            if entered:  # jamais lu : le fichier a pu apparaître juste après le tour précédent
                self.at[symbol] = self.previous or clock, self.seen["turns"] - 2
            elif self.at[symbol][1] == number:
                self.doubt("actif lu et non lu au même tour", f"{symbol}, tour {number}")
            self.failing.setdefault(symbol, {"turn": number, "at": clock[0], "reason": str(reason), "entered": entered})
        for symbol in sorted(self.shas.keys() - missed.keys()):
            self.observed(symbol, clock, number)
        for symbol in sorted(self.failing.keys() - missed.keys() - self.shas.keys()):  # parti avant d'avoir été lu
            self.interval(symbol, clock, number, "disparition")
            self.at.pop(symbol)
        self.describe(clock)
        if self.first is None:
            self.first = clock
            if missed or self.ranked is None or self.ranked - self.shas.keys():
                self.doubt("état initial incomplet", sorted((self.ranked or set()) - self.shas.keys())[:3] or "classement absent ou fichier non lu")
        else:
            steps = [round(b - a, 3) for a, b in zip(self.previous, clock)]
            step = max(steps)
            if min(steps) <= 0:
                self.doubt("horodatages identiques ou en recul", f"tour {number}")
            if abs(steps[0] - steps[1]) > CLOCKS_S:
                self.doubt("horloges en désaccord", f"tour {number} : {steps[0]:.0f} s et {steps[1]:.0f} s")
            if step > GAP_S:
                self.doubt("trou sans observation", f"{step:.0f} s avant le tour {number}")
            self.longest, self.long = max(self.longest, step), self.long + (step if step > LONG_S else 0)
            if self.ranked:
                self.ranked_s += step * len(self.ranked)
                self.covered_s += step * len(self.ranked & self.shas.keys())
        self.previous, self.final = clock, number
        self.resources(row, clock)

    def describe(self, clock) -> None:
        """Âge du contenu et absence du classement : décrits à part, ce ne sont pas des trous d'observation."""
        for symbol in self.shas:
            if self.ranked is not None and symbol not in self.ranked:
                self.out_longest = max(self.out_longest, clock[1] - self.out.setdefault(symbol, clock[1]))
            else:
                self.out.pop(symbol, None)
        for symbol in self.out.keys() - self.shas.keys():
            del self.out[symbol]
        read = [at for symbol in self.shas if (at := self.read_ms.get(symbol)) is not None]
        self.oldest = max(self.oldest, clock[0] - min(read) / 1000) if read else self.oldest

    def resources(self, row: dict, clock) -> None:
        if not _number(row.get("cpu_s")) or not _number(row.get("rss_kb"), 1):
            self.doubt("champ absent ou de forme inattendue", "cpu_s ou rss_kb")
            return
        if row["rss_kb"] > MEMORY_KB:
            self.doubt("mémoire dépassée", f"{row['rss_kb']} Ko")
        self.spent.append((clock[1], row["cpu_s"]))
        while len(self.spent) > 1 and clock[1] - self.spent[1][0] >= CPU_WINDOW_S:
            self.spent.popleft()
        began, cpu = self.spent[0]
        if clock[1] - began >= CPU_WINDOW_S:
            self.share = max(self.share, (row["cpu_s"] - cpu) / (clock[1] - began))

    def keep(self, row: dict, good: dict) -> None:
        if not self.output:
            return
        if row.get("first"):  # premier tour : l'état de départ du rejeu, pas une publication
            for symbol in good:
                (self.output / "depart" / f"{symbol}.json").write_bytes(self.truth[symbol])
        elif good or row["gone"]:
            self.kept.write(json.dumps({"passe": row["passe"], "files": good, "gone": list(row["gone"])}, separators=(",", ":")) + "\n")

    def close(self) -> dict:
        wanted = 3600 * self.hours
        lasted = min(b - a for a, b in zip(self.first, self.previous)) if self.first else 0.0
        left = sorted(symbol for symbol, (_, turn) in self.at.items() if turn != self.final)
        for symbol in left:  # durée réelle inconnue : mesurée jusqu'au dernier tour, jamais déclarée conforme
            self.interval(symbol, self.previous or self.clock, self.final, "fin sans reprise")
            self.doubt("actif non observé à la fin", symbol)
        self.holes.sort(key=lambda hole: -hole["seconds"])
        worst = self.holes[0] if self.holes else {}
        if not self.begun:
            self.doubt("sans début")
        if self.open:
            self.doubt("dernier tour inachevé")
        if self.ended is None:
            self.doubt("sans fin")
        elif self.ended != "durée":
            self.doubt("arrêt avant la durée", self.ended)
        if lasted < wanted - self.every:
            self.doubt("durée observée trop courte", f"{lasted / 3600:.2f} h sur {self.hours} h")
            if self.ended == "durée":
                self.doubt("fin annoncée démentie par la durée")
        elif self.ended is not None and self.clock[0] - self.previous[0] > GAP_S:
            self.doubt("trou sans observation", "entre le dernier tour et la fin")
        expected = max(lasted, wanted) / self.every
        if self.seen["turns"] < TURNS_SHARE * expected:
            self.doubt("trop peu de tours", f"{self.seen['turns']} sur {expected:.0f}")
        if self.long > LONG_SHARE * max(lasted, 1):
            self.doubt("trous cumulés trop longs", f"{self.long:.0f} s")
        covered = self.covered_s / self.ranked_s if self.ranked_s else None
        if covered is None or covered < COVERED:
            self.doubt("univers attendu mal couvert", covered)
        if self.share > CPU_SHARE:
            self.doubt("processeur dépassé", f"{self.share:.2%} d'un cœur sur 10 min")
        end = self.end_row or {}
        if self.ended is not None and not (_number(end.get("cpu_s")) and _number(end.get("rss_kb"), 1)):
            self.doubt("champ absent ou de forme inattendue", "ressources à la fin")
        elif end and end["rss_kb"] > MEMORY_KB:
            self.doubt("mémoire dépassée", f"{end['rss_kb']} Ko")
        if self.published is None:
            self.doubt("nombre de publications de la production non fourni", matter=True)
        elif not self.seen["versions"]:
            self.doubt("aucune version publiée pendant la capture", matter=True)
        elif not PUBLISHED[0] * self.published <= self.seen["versions"] <= PUBLISHED[1] * self.published:
            self.doubt("versions vues et publications de la production en désaccord", f"{self.seen['versions']} sur {self.published}", matter=True)
        for name, key in (("entrée", "entries"), ("sortie", "exits"), ("changement d'exchange de référence", "venue_changes")):
            if not self.seen[key]:
                self.doubt("événement attendu absent", name, matter=True)
        told = [{what: {"fois": n, "exemples": some} for what, (n, some) in found.items()} for found in (self.watched, self.matter)]
        return {
            "verdict": UNSURE if any(told) else OK, "surveillance": "NON PROUVÉE" if told[0] else "PROUVÉE", "matiere": "INSUFFISANTE" if told[1] else "SUFFISANTE",
            "surveillance_doubts": told[0], "matter_doubts": told[1], "tool": (self.begun or {}).get("tool"), "end": self.ended,
            "observed_h": round(lasted / 3600, 3), "longest_gap_s": round(self.longest, 1), "gaps_over_60s_total_s": round(self.long, 1),
            "longest_asset_observation_gap_s": self.asset_longest, "asset_observation_gaps_over_120s": self.asset_over, "assets_affected": sorted(self.affected | set(left)),
            **{key: worst.get(key) for key in ("first_failed_observation", "last_valid_observation", "recovery_observation")},
            "unresolved_gaps_at_end": [hole for hole in self.holes if hole["closed_by"] == "fin sans reprise"],
            "asset_interruptions": len(self.holes), "asset_interruptions_longest": self.holes[:20], "asset_unobserved_total_s": round(sum(h["seconds"] for h in self.holes if h["first_failed_observation"]), 3),
            "longest_out_of_ranking_s": round(self.out_longest, 1), "oldest_content_age_s": round(self.oldest, 1),
            "ranked_covered": covered and round(covered, 5), "cpu_share_max": round(self.share, 5), **self.seen, "assets_broken": self.broken,
        }  # fmt: skip

    def run(self, folder: Path) -> dict:
        self.last, self.number, self.clock, self.open, self.end_row, self.final = "", 0, None, False, None, None
        if self.output:
            (self.output / "depart").mkdir(parents=True)
            self.kept = gzip.open(self.output / "capture.jsonl.gz", "wt")
        try:
            for raw, row in _rows(folder, self.doubt):
                try:
                    self.line(raw, row)
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    self.doubt("ligne de forme inattendue", f"{type(exc).__name__} {exc}"[:120])
        finally:
            if self.kept:
                self.kept.close()
        found = self.close()
        if self.output:  # le verdict accompagne toujours ce qui sert au rejeu
            (self.output / "verdict.json").write_text(json.dumps(found, ensure_ascii=False, indent=1))
        return found


def check(folder: Path, output: Path | None = None, hours: float = HOURS, every: float = EVERY_S, published: int | None = None) -> dict:
    return Check(hours, every, published, output).run(folder)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one, two = commands.add_parser("watch"), commands.add_parser("check")
    one.add_argument("source", type=Path)
    one.add_argument("output", type=Path)
    one.add_argument("--ranking", type=Path, required=True, help="radar.json : actifs classés, donc attendus")
    two.add_argument("folder", type=Path)
    two.add_argument("output", type=Path, nargs="?")
    two.add_argument("--published", type=int, help="somme de candles_written dans le journal du Radar ; sans elle, jamais OK")
    for command in (one, two):
        command.add_argument("--hours", type=float, default=HOURS)
        command.add_argument("--every", type=float, default=EVERY_S)
    args = parser.parse_args()
    if args.command == "watch":
        why = Watch(args.source, args.output, args.hours, args.every, args.ranking).run()
        print(why)
        return 0 if why == "durée" else 3
    found = check(args.folder, args.output, args.hours, args.every, args.published)
    print(json.dumps(found, ensure_ascii=False, indent=1))
    return 0 if found["verdict"] == OK else 3


if __name__ == "__main__":
    raise SystemExit(main())
