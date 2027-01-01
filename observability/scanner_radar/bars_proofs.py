"""Journal des preuves du calcul incrémental (RADAR-OPT-01), et verdict d'une période.

    python -m observability.scanner_radar.bars_proofs DOSSIER --candles DOSSIER --passes N [--rules EMPREINTE]

Codes : 0 OK, 1 FAIL, 3 NON_CONCLUANT. Une preuve absente ne donne jamais OK ; une divergence connue l'emporte toujours.

Une ligne de début est sur le disque avant tout raccourci, une ligne de divergence avant la publication, une ligne de fin après
la passe. Chacune porte le numéro de la passe et l'empreinte de la ligne d'avant : un manque ou un changement se voit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import threading
import time
from fnmatch import fnmatch
from pathlib import Path

SCHEMA = "radar-incremental/2"
MAX_BYTES = 256_000_000  # tous les journaux ensemble ; au-delà, plus de raccourci
MAX_PROOFS = 20  # divergences gardées avec leurs fichiers ; les suivantes n'ont que leurs empreintes
LIMIT = 64  # publications par raccourci de suite, au plus, sans nouvelle preuve
LOST = ".preuve-perdue"  # à côté des bougies, donc sur un autre support que le journal
ANCHOR = ".journal"  # dernier numéro vu, à côté des bougies : un journal effacé se voit
LISTS = ("selected", "compared", "full_rebuild", "skipped", "divergent")
OK, FAIL, UNSURE = "OK", "FAIL", "NON_CONCLUANT"


def journals(folder: Path) -> list:
    return sorted(folder.glob("incremental-*.jsonl"))


def _lines(raw: bytes) -> list:
    return [line for line in raw.split(b"\n") if line]


def _digest(line: bytes) -> str:
    return hashlib.sha256(line).hexdigest()


class Journal:
    """Écriture. Une erreur n'est jamais levée vers la passe : elle est rendue, et coupe les raccourcis."""

    def __init__(self, folder: Path):
        self.folder, self.lock = folder, threading.Lock()
        self.path, self.number, self.last = None, 0, ""

    def _write(self, line: dict) -> bool:
        raw = json.dumps({"schema": SCHEMA, "n": self.number, "prev": self.last, **line}, ensure_ascii=False, separators=(",", ":")).encode()
        try:
            # Retour à la ligne devant : une ligne coupée par un arrêt brutal reste seule.
            with self.path.open("ab") as stream:
                stream.write(b"\n" + raw + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            return False
        self.last = _digest(raw)
        return True

    def open(self, at_ms: int, anchor: Path, line: dict) -> bool:
        """Ligne de début. ``False`` : rien ne prouverait cette passe."""
        try:
            found = journals(self.folder)
            previous = _lines(found[-1].read_bytes()) if found else []
            number = 0
            for raw in reversed(previous):  # la dernière ligne peut être coupée
                try:
                    number = int(json.loads(raw)["n"])
                    break
                except (ValueError, KeyError, TypeError):
                    continue
            self.last = _digest(previous[-1]) if previous else ""
            full = sum(path.stat().st_size for path in found) >= MAX_BYTES
        except OSError:
            return False
        seen = _anchor(anchor)
        self.number = max(number, seen) + 1
        day = time.strftime("%Y%m%d", time.gmtime(at_ms / 1000))
        name = f"incremental-{day}.jsonl"
        self.path = self.folder / (max(name, found[-1].name) if found else name)  # l'heure peut reculer, pas le journal
        if full:
            self.path = None  # plein : plus rien ne s'écrit, et plus aucun raccourci n'est permis
            return False
        return self._write({"kind": "start", "at_ms": at_ms, **({"lost_before": True} if seen > number else {}), **line})

    def add(self, line: dict) -> bool:
        with self.lock:
            return self.path is not None and self._write(line)


def _anchor(path: Path) -> int:
    try:
        return int(json.loads(path.read_bytes())["n"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def pass_verdict(line: dict) -> str:
    """Verdict d'une passe seule, d'après sa ligne de fin."""
    if line["divergent"]:
        return FAIL
    return OK if line["compared"] or line["full_rebuild"] and not line["shortcut"] else UNSURE


# ── Verdict d'une période ───────────────────────────────────────────────────


def _inventory(folder: Path) -> tuple[list, list, list]:
    """Noms des preuves de divergence, lignes des journaux, doutes. Un journal illisible n'enlève rien aux autres."""
    raws, doubts = [], []
    try:
        names = sorted(os.listdir(folder))
    except OSError as exc:
        return [], [], [f"dossier du journal illisible : {type(exc).__name__}"]
    for name in names:
        if fnmatch(name, "incremental-*.jsonl"):
            try:
                raws += [(name, line) for line in _lines((folder / name).read_bytes())]
            except OSError as exc:
                doubts.append(f"journal illisible : {name} ({type(exc).__name__})")
    return [name for name in names if name.startswith("divergence-")], raws, doubts


def _tells_divergence(raw: bytes) -> bool:
    """Ce qu'une ligne dit d'une divergence, avant tout contrôle de sa forme ; même coupée, le début suffit."""
    try:
        line = json.loads(raw)
    except (ValueError, RecursionError):
        return b'"kind":"divergence"' in raw or b'"divergent":["' in raw
    return isinstance(line, dict) and (line.get("kind") == "divergence" or bool(line.get("divergent")) or line.get("verdict") == FAIL)


def judge(folder: Path, candles: Path | None = None, passes: int | None = None, rules: str | None = None) -> dict:
    """Relit tout. Le doute ne cache jamais une divergence, et n'est jamais effacé par une bonne nouvelle."""
    fails, totals, seen = [], dict.fromkeys(LISTS, 0), {"passes": 0, "unproven_passes": 0, "shortcut": 0}
    proofs, raws, doubts = _inventory(folder)
    if proofs:
        fails.append(f"{len(proofs)} fichier(s) de preuve de divergence")
    if candles is None:
        doubts.append("marque de preuve perdue non vérifiée")
    else:
        try:
            if LOST in os.listdir(candles):
                fails.append("marque : preuve d'une divergence perdue")
        except OSError as exc:
            doubts.append(f"marque non vérifiable : {type(exc).__name__}")
    if not raws:
        doubts.append("journal absent ou vide")
    last, number, opened, codes, times = "", None, False, set(), []
    for place, (name, raw) in enumerate(raws, 1):
        where = f"{name}, ligne {place}"
        if _tells_divergence(raw):
            fails.append(f"divergence : {where}")
        try:
            line = json.loads(raw)
            kind, n = line["kind"], line["n"]
            if line["schema"] != SCHEMA or kind not in ("start", "divergence", "end") or type(n) is not int or kind == "start" and type(line["at_ms"]) is not int:
                raise ValueError("forme")
            if line["prev"] != last:
                doubts.append(f"chaîne rompue : {where}")
            if kind == "start":
                if opened:
                    doubts.append(f"passe {number} sans fin")
                if number is not None and n != number + 1:
                    doubts.append(f"numéros : {number} puis {n}")
                if number is None and n != 1:
                    doubts.append(f"le journal commence à la passe {n}")
                if line.get("lost_before"):
                    doubts.append(f"journal perdu avant la passe {n}")
                number, opened = n, True
                codes.add(line["rules"])
                times.append(line["at_ms"])
                seen["passes"] += 1
            elif not opened or n != number:
                doubts.append(f"{kind} sans début : {where}")
            if kind == "end":
                opened = False
                for key in LISTS:
                    totals[key] += len(line[key])
                seen["shortcut"] += line["shortcut"]
                if line["verdict"] != pass_verdict(line):
                    doubts.append(f"passe {n} : verdict écrit et listes en désaccord")
                elif line["shortcut"] and not line["compared"]:
                    doubts.append(f"passe {n} : raccourcis sans aucune comparaison")
                seen["unproven_passes"] += line["verdict"] == UNSURE
                if line["max_unproven"] > LIMIT:
                    doubts.append(f"passe {n} : {line['max_unproven']} publications sans preuve")
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            doubts.append(f"ligne illisible : {where} ({type(exc).__name__})")
        last = _digest(raw)
    if opened:
        doubts.append(f"passe {number} sans fin")
    if len(codes) > 1:
        doubts.append("le code a changé pendant la période")
    if rules is not None and codes != {rules}:
        doubts.append("code inattendu")
    if raws and not totals["compared"]:
        doubts.append("aucune comparaison dans la période")
    try:
        if sum(path.stat().st_size for path in journals(folder)) >= MAX_BYTES:
            doubts.append("journal plein : des passes n'y sont pas")
    except OSError:
        doubts.append("taille du journal illisible")
    if passes is None:
        doubts.append("nombre de passes non vérifié")
    elif passes != seen["passes"]:
        doubts.append(f"{passes} passes attendues, {seen['passes']} au journal")
    return {
        "verdict": FAIL if fails else UNSURE if doubts else OK, "from_ms": min(times, default=None), "to_ms": max(times, default=None),
        **seen, **totals, "fail": list(dict.fromkeys(fails)), "doubt": list(dict.fromkeys(doubts)),
    }  # fmt: skip


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--candles", type=Path, help="dossier des bougies, où se trouve la marque de preuve perdue ; sans lui, jamais OK")
    parser.add_argument("--passes", type=int, help="nombre de passes selon une autre source, par exemple systemd ; sans lui, jamais OK")
    parser.add_argument("--rules", help="empreinte attendue du code")
    args = parser.parse_args(argv)
    found = judge(args.folder, args.candles, args.passes, args.rules)
    print(json.dumps(found, ensure_ascii=False, indent=1))
    return {OK: 0, FAIL: 1, UNSURE: 3}[found["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
