"""SYS-TRIALS-02 L3-0 : processeur, attente, réseau, horloge et services d'une machine, avec 24 h de points.

Publication séparée de ``cat.host-capacity/1``, dont le contrat est fermé : y ajouter un champ ferait refuser la
réponse par l'écran Système. Même programme horaire (toutes les 5 minutes), même dossier, un fichier de plus.
Lit ``/proc`` et ``/sys`` seulement. N'ouvre aucun fichier de données, n'arrête et ne lance rien.

Règles :
- processeur et réseau se calculent entre deux passages ; le premier, ou celui qui suit un redémarrage, vaut ``null``,
  jamais 0 ;
- la mémoire d'un service est donnée en deux parts : ``own`` (propre) et ``total`` (avec le cache, que le système
  peut reprendre) ;
- le processeur de chaque service n'est volontairement PAS publié : un essai en aveugle peut porter dessus ;
- un service sans groupe actif est ``running: false`` ; ``down_since_ms`` dit depuis quel passage.

Usage : python3 -I observability/host_vitals.py --host cat-operators --out DOSSIER
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import tempfile
import time
from itertools import pairwise
from pathlib import Path

SCHEMA = "cat.host-vitals/1"
DAY_MS = 86_400_000
MAX_POINTS = 289  # 24 h à 5 minutes, bornes comprises
MIN_GAP_MS, MAX_GAP_MS = 30_000, 30 * 60_000  # en dehors, la moyenne ne dirait plus « les 5 dernières minutes »
MAX_BYTES = 200_000
MAX_INT = 2**53 - 1
HOST_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
TIME_ERROR, STA_UNSYNC = 5, 0x0040

# True : doit tourner sans arrêt. False : lancé par un minuteur, son absence entre deux passages est normale.
SERVICES = {
    "cat-market-tape": True, "cat-market-books": True, "cat-meo-perp-depth": True, "cat-meo-btc": True,
    "cat-meo-live": True, "cat-meo-observatory": True, "cat-f01": True, "cat-trials": True,
    "crypto-operator-api": True, "crypto-operator-web": True,
    "cat-market-radar": False, "cat-mdl-paper-tick": False, "cat-mdl-factory": False,
}
POINT = ("at_ms", "cpu_pct", "wait_pct", "available_bytes", "rx_bps", "tx_bps")
SERVICE = {"unit", "continuous", "running", "down_since_ms", "own_bytes", "total_bytes", "limit_bytes", "oom_kills"}


def _pairs(text: str) -> dict[str, int]:
    return {row[0]: int(row[1]) for row in map(str.split, text.splitlines()) if len(row) == 2 and row[1].isdigit()}


def processor(stat: str) -> tuple[int, int, int]:
    """Temps total, temps libre (attente disque comprise) et heure de démarrage."""
    lines = {row.split()[0]: row.split()[1:] for row in stat.splitlines() if row.strip()}
    times = [int(x) for x in lines["cpu"][:8]]  # les temps « invité » sont déjà comptés dans les premiers
    return sum(times), times[3] + times[4], int(lines["btime"][0]) * 1000


def pressure(text: str) -> float | None:
    """Part du temps où au moins une tâche attendait un cœur, moyenne du noyau sur 5 minutes."""
    found = re.search(r"^some .*\bavg300=(\d+(?:\.\d+)?)", text, re.MULTILINE)
    return min(100.0, float(found[1])) if found else None


def network(text: str) -> tuple[int, int] | None:
    """Octets reçus et envoyés, hors boucle locale et interfaces virtuelles."""
    rx = tx = seen = 0
    for line in text.splitlines():
        name, mark, rest = line.partition(":")
        if mark and re.fullmatch(r"e(n|th)[a-z0-9]+", name.strip()):
            values = rest.split()
            rx, tx, seen = rx + int(values[0]), tx + int(values[8]), 1
    return (rx, tx) if seen else None


class _Timex(ctypes.Structure):
    _fields_ = [("modes", ctypes.c_uint), ("offset", ctypes.c_long), ("freq", ctypes.c_long),
                ("maxerror", ctypes.c_long), ("esterror", ctypes.c_long), ("status", ctypes.c_int),
                ("_rest", ctypes.c_byte * 256)]


def clock() -> bool | None:
    """Vrai si le noyau tient son horloge pour synchronisée. Lecture seule : ``modes`` vaut 0."""
    try:
        state = _Timex()
        code = ctypes.CDLL(None, use_errno=True).adjtimex(ctypes.byref(state))
    except (OSError, AttributeError):
        return None
    return None if code < 0 else code != TIME_ERROR and not state.status & STA_UNSYNC


def _read(path: Path) -> str | None:
    try:
        return path.read_text()
    except OSError:
        return None


def service(root: Path, unit: str, continuous: bool, before: dict | None, now_ms: int) -> dict:
    row = {"unit": unit, "continuous": continuous, "running": False, "down_since_ms": None,
           "own_bytes": None, "total_bytes": None, "limit_bytes": None, "oom_kills": None}
    folder = root / f"{unit}.service"
    if _pairs(_read(folder / "cgroup.events") or "").get("populated") != 1:
        if continuous:
            row["down_since_ms"] = (before or {}).get("down_since_ms") or now_ms
        return row
    row["running"] = True
    row["own_bytes"] = _pairs(_read(folder / "memory.stat") or "").get("anon")
    for key, name in (("total_bytes", "memory.current"), ("limit_bytes", "memory.max")):
        text = (_read(folder / name) or "").strip()
        row[key] = int(text) if text.isdigit() and int(text) <= MAX_INT else None
    row["oom_kills"] = _pairs(_read(folder / "memory.events") or "").get("oom_kill")
    return row


def collect(host: str, previous: dict | None, *, proc=Path("/proc"), groups=Path("/sys/fs/cgroup/system.slice"),
            now_ms: int | None = None, synchronized=clock) -> dict:
    at = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    total, idle, boot = processor((proc / "stat").read_text())
    traffic = network((proc / "net/dev").read_text())
    counters = {"at_ms": at, "boot_ms": boot, "cpu_total": total, "cpu_idle": idle,
                "rx_bytes": traffic[0] if traffic else None, "tx_bytes": traffic[1] if traffic else None}
    old = previous["counters"] if previous else None
    cpu = rx = tx = None
    # btime peut bouger d'une seconde quand l'horloge est recalée : ce n'est pas un redémarrage.
    if old and abs(old["boot_ms"] - boot) <= 2000 and MIN_GAP_MS <= at - old["at_ms"] <= MAX_GAP_MS:
        spent = total - old["cpu_total"]
        if spent > 0 and 0 <= idle - old["cpu_idle"] <= spent:
            cpu = round(100 * (1 - (idle - old["cpu_idle"]) / spent), 1)
        if traffic and old["rx_bytes"] is not None:
            moved = [new - was for new, was in zip(traffic, (old["rx_bytes"], old["tx_bytes"]))]
            if min(moved) >= 0:
                rx, tx = (x * 1000 // (at - old["at_ms"]) for x in moved)
    available = _pairs((proc / "meminfo").read_text().replace(":", "").replace(" kB", ""))["MemAvailable"] * 1024
    point = [at, cpu, pressure(_read(proc / "pressure/cpu") or ""), available, rx, tx]
    kept = [row for row in (previous["points"] if previous else []) if at - DAY_MS <= row[0] < at]
    known = {row["unit"]: row for row in (previous["services"] if previous else [])}
    return {"schema": SCHEMA, "host": host, "observed_ms": at, "boot_ms": boot, "clock_synchronized": synchronized(),
            "counters": counters, "points": [*kept, point][-MAX_POINTS:],
            "services": [service(groups, unit, always, known.get(unit), at) for unit, always in SERVICES.items()]}


def _count(x) -> bool:
    return type(x) is int and 0 <= x <= MAX_INT


def _share(x) -> bool:
    return type(x) in (int, float) and 0 <= x <= 100


def _valid_point(row) -> bool:
    return (type(row) is list and len(row) == len(POINT) and _count(row[0]) and all(x is None or _share(x) for x in row[1:3])
            and _count(row[3]) and all(x is None or _count(x) for x in row[4:]))


def _valid_service(row) -> bool:
    return (type(row) is dict and set(row) == SERVICE and row["unit"] in SERVICES and type(row["continuous"]) is bool
            and type(row["running"]) is bool and not (row["running"] and row["down_since_ms"] is not None)
            and all(row[k] is None or _count(row[k])
                    for k in ("down_since_ms", "own_bytes", "total_bytes", "limit_bytes", "oom_kills")))


def valid(doc) -> bool:
    keys = {"schema", "host", "observed_ms", "boot_ms", "clock_synchronized", "counters", "points", "services"}
    if type(doc) is not dict or set(doc) != keys or doc["schema"] != SCHEMA:
        return False
    counters, points, services = doc["counters"], doc["points"], doc["services"]
    return bool(
        type(doc["host"]) is str and HOST_ID.fullmatch(doc["host"]) and _count(doc["observed_ms"]) and _count(doc["boot_ms"])
        and (doc["clock_synchronized"] is None or type(doc["clock_synchronized"]) is bool)
        and type(counters) is dict and set(counters) == {"at_ms", "boot_ms", "cpu_total", "cpu_idle", "rx_bytes", "tx_bytes"}
        and all(_count(counters[k]) for k in ("at_ms", "boot_ms", "cpu_total", "cpu_idle"))
        and all(counters[k] is None or _count(counters[k]) for k in ("rx_bytes", "tx_bytes"))
        and (counters["rx_bytes"] is None) == (counters["tx_bytes"] is None)
        and type(points) is list and 0 < len(points) <= MAX_POINTS and all(map(_valid_point, points))
        and all(a[0] < b[0] for a, b in pairwise(points)) and points[-1][0] == doc["observed_ms"]
        and type(services) is list and len(services) <= len(SERVICES) and all(map(_valid_service, services))
        and len({row["unit"] for row in services}) == len(services))


def load(path: Path, host: str) -> dict | None:
    """Relevé précédent, ou ``None`` : l'historique repart alors de zéro, sans rien inventer."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        doc = json.loads(raw) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    return doc if valid(doc) and doc["host"] == host else None


def write(doc: dict, target: Path) -> None:
    with tempfile.NamedTemporaryFile("w", dir=target.parent, suffix=".partial", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), 0o644)
            json.dump(doc, stream, separators=(",", ":"), allow_nan=False)
            stream.flush()
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not HOST_ID.fullmatch(args.host):
        parser.error("identifiant de machine invalide")
    target = args.out / f"{args.host}-vitals.json"
    doc = collect(args.host, load(target, args.host))
    if not valid(doc):
        parser.error("relevé invalide")
    write(doc, target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
