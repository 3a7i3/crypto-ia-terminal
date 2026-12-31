"""RADAR-PROFILE-01 : temps et CPU de chaque phase d'une passe, une ligne JSONL par passe.

Éteint par défaut : sans ``--profile``, ``span`` et ``stage`` rendent un objet vide et rien n'est mesuré ni écrit.
La mesure ne change ni l'ordre, ni les valeurs, ni les erreurs du calcul, et sa propre panne n'arrête pas une passe.

Deux niveaux, car ``time.process_time_ns`` compte tous les fils à la fois :

* ``stage`` : étapes successives du fil principal, avec le CPU de tout le processus. Elles ne se recouvrent pas.
* ``span`` : opérations faites dans les fils, avec le CPU du fil seul, hors opérations imbriquées. Leurs durées sont
  cumulées sur les fils : elles peuvent dépasser la durée de la passe. Leur ``process_cpu_time_ns`` reste ``null``.

Ni adresse, ni réponse, ni message d'erreur dans le journal : seulement des noms, des nombres et des types d'erreur.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import resource
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "market-radar-profile/1"
MAX_BYTES = 64_000_000  # plafond du journal : au-delà, plus rien n'est écrit et rien n'est effacé
MAX_LINE = 200_000
CADENCE_S, SECOND = 60, 20  # minuterie livrée : chaque minute, à la seconde 20
STAGES = (
    "load_previous", "candles_followed", "volumes_load", "venues_read", "volumes_write", "assets", "prices", "publication",
    "validate", "signals", "radar_write", "candles_new", "context",
)  # fmt: skip
CATEGORIES = {
    "http": "network", "json": "decode", "wait": "wait", "normalise": "normalise", "write": "write", "candles": "candles",
    "volumes": "volumes", "assets": "ranking", "signals": "signals", "context": "context",
}  # fmt: skip
COLUMNS = (
    "phase_name", "stage", "exchange", "category", "wall_time_ns", "process_cpu_time_ns", "thread_cpu_time_ns",
    "call_count", "success_count", "failure_count", "items_processed", "bytes_processed", "failures",
)  # fmt: skip
_CGROUP = Path("/sys/fs/cgroup")
_active: _Run | None = None


class _Off:
    """Mesure éteinte."""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def add(self, items=0, size=0) -> None:
        pass

    def fail(self) -> None:
        pass

    acquired = published = failed = fail

    def result(self, code: int, doc=None) -> None:
        pass

    facts = result


_OFF = _Off()


def span(name: str, venue: str | None = None):
    """Une opération ; ``venue`` se transmet aux opérations imbriquées du même fil."""
    run = _active
    return _OFF if run is None else _Span(run, name, venue)


def stage(name: str):
    run = _active
    return _OFF if run is None else _Stage(run, name)


def current():
    return _active or _OFF


class _Tally:
    __slots__ = ("wall", "cpu", "calls", "bad", "items", "size", "errors")

    def __init__(self):
        self.wall = self.cpu = self.calls = self.bad = self.items = 0
        self.size = None  # non mesuré, à distinguer de zéro octet
        self.errors: dict = {}

    def count(self, wall: int, cpu: int, items: int, size: int | None, error: str | None) -> None:
        self.wall += wall
        self.cpu += cpu
        self.calls += 1
        self.items += items
        if size is not None:
            self.size = (self.size or 0) + size
        if error:
            self.bad += 1
            self.errors[error] = self.errors.get(error, 0) + 1

    def merge(self, other: _Tally) -> None:
        for name in ("wall", "cpu", "calls", "bad", "items"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        if other.size is not None:
            self.size = (self.size or 0) + other.size
        for error, count in other.errors.items():
            self.errors[error] = self.errors.get(error, 0) + count

    def fields(self) -> dict:
        out = {
            "call_count": self.calls,
            "success_count": self.calls - self.bad,
            "failure_count": self.bad,
            "items_processed": self.items,
            "bytes_processed": self.size,
        }
        return {**out, "failures": self.errors} if self.errors else out


class _Timed:
    __slots__ = ("run", "name", "items", "size", "error", "wall", "cpu")

    def __init__(self, run: _Run, name: str):
        self.run, self.name = run, name
        self.items, self.size, self.error = 0, None, None

    def add(self, items: int = 0, size: int | None = None) -> None:
        self.items += items
        if size is not None:
            self.size = (self.size or 0) + size

    def fail(self) -> None:
        """Échec rendu comme une valeur vide, sans exception."""
        self.error = "NO_RESULT"


def _error(exc_type, exc) -> str:
    code = getattr(exc, "code", None)
    return f"{exc_type.__name__}:{code}" if type(code) is int else exc_type.__name__


class _Span(_Timed):
    __slots__ = ("venue", "parent", "inner_wall", "inner_cpu")

    def __init__(self, run: _Run, name: str, venue: str | None):
        super().__init__(run, name)
        self.venue = venue

    def __enter__(self):
        local = self.run.local
        self.parent = parent = getattr(local, "top", None)
        if self.venue is None and parent is not None:
            self.venue = parent.venue
        local.top = self
        self.inner_wall = self.inner_cpu = 0
        self.wall, self.cpu = time.perf_counter_ns(), time.thread_time_ns()
        return self

    def __exit__(self, exc_type, exc, _):
        cpu, wall = time.thread_time_ns() - self.cpu, time.perf_counter_ns() - self.wall
        local, parent = self.run.local, self.parent
        local.top = parent
        if parent is not None:
            parent.inner_wall += wall
            parent.inner_cpu += cpu
        error = self.error if exc_type is None else _error(exc_type, exc)
        tally = self.run.tally((self.run.stage, self.name, self.venue))
        tally.count(wall - self.inner_wall, cpu - self.inner_cpu, self.items, self.size, error)
        return False


class _Stage(_Timed):
    __slots__ = ()

    def __enter__(self):
        self.run.stage = self.name
        self.wall, self.cpu = time.perf_counter_ns(), time.process_time_ns()
        return self

    def __exit__(self, exc_type, exc, _):
        cpu, wall = time.process_time_ns() - self.cpu, time.perf_counter_ns() - self.wall
        self.run.stage = None
        error = self.error if exc_type is None else _error(exc_type, exc)
        self.run.stages.setdefault(self.name, _Tally()).count(wall, cpu, self.items, self.size, error)
        return False


def _utc(ns: int | None) -> str | None:
    if ns is None:
        return None
    at = datetime.fromtimestamp(ns // 1_000_000_000, timezone.utc)
    return f"{at:%Y-%m-%dT%H:%M:%S}.{ns // 1_000_000 % 1000:03}Z"


def planned(start_ns: int) -> int:
    """Dernier rendez-vous de la minuterie avant ce départ."""
    step, shift = CADENCE_S * 10**9, SECOND * 10**9
    return (start_ns - shift) // step * step + shift


def _source() -> dict:
    """Identité du code qui tourne : dossier de version, s'il porte un SHA, et empreinte des fichiers exécutés."""
    folder = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(folder.glob("*.py")):
        digest.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    release = folder.parents[1].name
    return {"commit": release if re.fullmatch(r"[0-9a-f]{12,40}", release) else None, "source_sha256": digest.hexdigest()}


def _kernel() -> dict:
    """Compteurs du service tenus par le noyau (groupe v2) ; vide s'ils sont illisibles."""
    out: dict = {}
    try:
        lines = Path("/proc/self/cgroup").read_text().splitlines()
        folder = _CGROUP / next(line[3:] for line in lines if line.startswith("0::")).lstrip("/")
        stat = dict(line.split() for line in (folder / "cpu.stat").read_text().splitlines())
        for name, key in (("periods", "nr_periods"), ("throttled_periods", "nr_throttled")):
            if key in stat:
                out[name] = int(stat[key])
        if "throttled_usec" in stat:
            out["throttled_ns"] = int(stat["throttled_usec"]) * 1000
        some = (folder / "cpu.pressure").read_text().split("\n")[0]
        out["pressure_some_ns"] = int(some.rsplit("total=", 1)[1]) * 1000
    except (OSError, ValueError, StopIteration, IndexError):
        pass
    return out


class _Run:
    """Une passe mesurée, de l'entrée dans ``main`` à sa sortie."""

    def __init__(self, path: Path, startup: bool):
        self.path, self.pending = path, path.with_name(f".{path.name}.encours")
        self.local, self.lock, self.tallies = threading.local(), threading.Lock(), []
        self.stage: str | None = None
        self.stages: dict = {}
        self.id = uuid.uuid4().hex
        self.held, self.code, self.doc = False, None, None
        self.published_ns = self.published_wall = None
        self.previous_ns = None
        self.start_ns, self.wall = time.time_ns(), time.perf_counter_ns()
        self.cpu, self.usage = time.process_time_ns(), resource.getrusage(resource.RUSAGE_SELF)
        # CPU dépensé avant ``main`` : interpréteur et imports. Inconnu si le processus a déjà servi à autre chose.
        self.before = self.cpu if startup else None
        self.kernel = _kernel()

    def tally(self, key: tuple) -> _Tally:
        """Un compteur par fil : aucun verrou pendant le calcul."""
        own = getattr(self.local, "tallies", None)
        if own is None:
            own = self.local.tallies = {}
            with self.lock:
                self.tallies.append(own)
        found = own.get(key)
        if found is None:
            found = own[key] = _Tally()
        return found

    # ── Repères posés par la passe ──────────────────────────────────────────

    def acquired(self) -> None:
        """Verrou obtenu : une marque restée d'une passe précédente prouve qu'elle a été coupée."""
        try:
            self.held = True
            left = self._left_over()
            if left:
                self._append(left)
            self.previous_ns = self._last_start()
            mark = {"pass_id": self.id, "start_ns": self.start_ns, "pid": os.getpid()}
            self.pending.write_text(json.dumps(mark), encoding="utf-8")
        except Exception as exc:  # la mesure ne doit jamais arrêter une passe
            _complain(exc)

    def published(self) -> None:
        self.published_ns, self.published_wall = time.time_ns(), time.perf_counter_ns() - self.wall

    def facts(self, doc: dict) -> None:
        self.doc = doc

    def result(self, code: int) -> None:
        self.code = code

    # ── Journal ─────────────────────────────────────────────────────────────

    def _left_over(self) -> dict | None:
        try:
            mark = json.loads(self.pending.read_bytes())
            start = mark["start_ns"]
            return {
                "schema": SCHEMA,
                "pass_id": str(mark["pass_id"])[:32],
                "status": "INTERRUPTED",
                "error": "KILLED",
                "exit_code": None,
                "start_utc": _utc(start),
                "start_ns": start,
                "end_utc": None,
                "wall_time_ns": None,
                "process_cpu_time_ns": None,
            }
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError):
            return {"schema": SCHEMA, "pass_id": None, "status": "INTERRUPTED", "error": "MARK_UNREADABLE",
                    "exit_code": None, "start_utc": None, "start_ns": None, "end_utc": None,
                    "wall_time_ns": None, "process_cpu_time_ns": None}  # fmt: skip

    def _last_start(self) -> int | None:
        try:
            with open(self.path, "rb") as stream:
                stream.seek(max(0, os.fstat(stream.fileno()).st_size - MAX_LINE))
                lines = stream.read().splitlines()
        except FileNotFoundError:
            return None
        for line in reversed(lines):
            try:
                found = json.loads(line)
                if found["status"] != "SKIPPED" and type(found["start_ns"]) is int:
                    return found["start_ns"]
            except (ValueError, KeyError, TypeError):
                continue
        return None

    def _append(self, record: dict) -> None:
        raw = (json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n").encode()
        if len(raw) > MAX_LINE:
            raise ValueError("ligne trop longue")
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC, 0o640)
        try:
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":
                raw = b"\n" + raw  # une ligne coupée reste seule illisible
            if size + len(raw) > MAX_BYTES:
                raise ValueError("journal plein")
            os.write(fd, raw)
        finally:
            os.close(fd)

    def close(self, exc_type, exc) -> None:
        try:
            self._append(self.record(exc_type, exc))
            if self.held:
                self.pending.unlink(missing_ok=True)
        except Exception as failure:
            _complain(failure)

    def _status(self, exc_type) -> str:
        if exc_type is not None:
            return "ERROR" if issubclass(exc_type, Exception) else "INTERRUPTED"
        if not self.held:
            return "SKIPPED" if self.code == 0 else "REFUSED"
        if self.code == 0:
            return "OK"
        return "FAILED" if self.published_ns is None else "DEGRADED"

    def _timing(self, end_ns: int) -> dict:
        slot, step = planned(self.start_ns), CADENCE_S * 10**9
        gap = None if self.previous_ns is None else self.start_ns - self.previous_ns
        return {
            "planned_utc": _utc(slot),
            "start_delay_ns": self.start_ns - slot,
            # Rendez-vous restés sans passe entre le départ précédent et celui-ci.
            "missed_slots": None if gap is None else max(0, (slot - planned(self.previous_ns)) // step - 1),
            "start_gap_ns": gap,
            "gap_vs_cadence_ns": None if gap is None else gap - step,
            "published_utc": _utc(self.published_ns),
            "publication_delay_ns": None if self.published_ns is None else self.published_ns - slot,
            "publication_after_start_ns": self.published_wall,
            # Positif : la passe a fini après le rendez-vous suivant.
            "end_vs_next_slot_ns": end_ns - slot - step,
        }

    def record(self, exc_type=None, exc=None) -> dict:
        wall, cpu, end_ns = time.perf_counter_ns() - self.wall, time.process_time_ns() - self.cpu, time.time_ns()
        usage, kernel = resource.getrusage(resource.RUSAGE_SELF), _kernel()
        merged: dict = {}
        with self.lock:
            for own in self.tallies:
                for key, tally in list(own.items()):
                    merged.setdefault(key, _Tally()).merge(tally)
        stages = [_stage_row(name, self.stages.get(name)) for name in STAGES]
        writing = self.stages.get("radar_write")
        return {
            "schema": SCHEMA,
            "pass_id": self.id,
            "status": self._status(exc_type),
            "error": None if exc_type is None else _error(exc_type, exc),
            "exit_code": self.code,
            "code": {**_source(), "python": platform.python_version()},
            "start_utc": _utc(self.start_ns),
            "start_ns": self.start_ns,
            "end_utc": _utc(end_ns),
            "wall_time_ns": wall,
            "process_cpu_time_ns": cpu,
            "cpu_before_main_ns": self.before,
            "user_cpu_s": round(usage.ru_utime - self.usage.ru_utime, 6),
            "system_cpu_s": round(usage.ru_stime - self.usage.ru_stime, 6),
            "kernel": {name: kernel[name] - self.kernel[name] for name in kernel if name in self.kernel} or None,
            "timing": self._timing(end_ns),
            "publication_wall_time_ns": None if writing is None else writing.wall,
            "counts": _counts(self.doc),
            "requests": _requests(merged),
            "cpu_outside_stages_ns": cpu - sum(tally.cpu for tally in self.stages.values()),
            "stages": stages,
            # En colonnes : bien plus court que des objets répétés. ``operations`` les rend lisibles.
            "operations": {"columns": COLUMNS, "rows": [_span_row(k, merged[k]) for k in sorted(merged, key=lambda k: tuple(map(str, k)))]},
        }


def _stage_row(name: str, tally: _Tally | None) -> dict:
    ran = tally is not None
    return {
        "phase_name": name,
        "wall_time_ns": tally.wall if ran else None,
        "process_cpu_time_ns": tally.cpu if ran else None,
        **(tally or _Tally()).fields(),
    }


def _span_row(key: tuple, tally: _Tally) -> list:
    where, name, venue = key
    category = CATEGORIES.get(name.split(".")[0], "other")
    counts = (tally.calls, tally.calls - tally.bad, tally.bad, tally.items, tally.size, tally.errors or None)
    return [name, where, venue, category, tally.wall, None, tally.cpu, *counts]


def operations(record: dict) -> list:
    """Opérations d'une ligne du journal, une par objet."""
    held = record["operations"]
    return [dict(zip(held["columns"], row)) for row in held["rows"]]


def _requests(merged: dict) -> dict:
    out: dict = {}
    for (_, name, venue), tally in merged.items():
        if name == "http.request":
            found = out.setdefault(venue, {"sent": 0, "valid": 0, "failed": 0, "failures": {}})
            found["sent"] += tally.calls
            found["valid"] += tally.calls - tally.bad
            found["failed"] += tally.bad
            for error, count in tally.errors.items():
                found["failures"][error] = found["failures"].get(error, 0) + count
    return dict(sorted(out.items()))


def _counts(doc: dict | None) -> dict:
    """Comptes du classement publié ; ``null`` quand rien n'a été publié."""
    if doc is None:
        return dict.fromkeys(("assets_examined", "assets_ranked", "assets_excluded", "contracts_examined", "contracts_read"))
    ranked = sum(row["status"] == "RANKED" for row in doc["rows"])
    return {
        "assets_examined": len(doc["rows"]),
        "assets_ranked": ranked,
        "assets_excluded": len(doc["rows"]) - ranked,
        "contracts_examined": sum(venue["contracts"] for venue in doc["venues"]),
        "contracts_read": sum(venue["read"] for venue in doc["venues"]),
    }


def _complain(exc: BaseException) -> None:
    print(f"RADAR_PROFILE_FAILED {type(exc).__name__}", file=sys.stderr)


class session:
    """Mesure la passe si ``path`` est donné. Une erreur de la passe est notée, puis continue sa route."""

    def __init__(self, path: Path | None, startup: bool = False):
        self.path, self.startup = path, startup

    def __enter__(self):
        global _active
        if self.path is None:
            return _OFF
        try:
            _active = _Run(self.path, self.startup)
        except Exception as exc:
            _complain(exc)
        return current()

    def __exit__(self, exc_type, exc, _):
        global _active
        run, _active = _active, None
        if run is not None:
            run.close(exc_type, exc)
        return False


def journal(value: str) -> Path:
    """Destination du journal : jamais un fichier du Radar."""
    path = Path(value)
    if path.suffix != ".jsonl" or not path.name[:1].isalnum():
        raise argparse.ArgumentTypeError("le journal doit finir par .jsonl")
    return path
