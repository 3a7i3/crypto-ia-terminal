"""Sonde de charge par processus (#690 §3 : « séparer la charge normale de l'hôte, la consommation des
deux collecteurs et les autres tâches »).

Lit uniquement /proc (stat, loadavg, <pid>/stat, <pid>/status). Deux relevés successifs donnent, pour chaque
processus étiqueté, les cœurs consommés sur l'intervalle ; le reste de l'hôte est « other ». La charge système
(loadavg) est rapportée telle quelle ET normalisée par le nombre de cœurs : une charge de 3,0 n'a pas le même
sens sur 2 ou sur 8 cœurs. Un processus disparu ou illisible donne None (UNKNOWN ≠ 0), jamais 0.

Usage (lecture seule, borné) :
    python -I -m research.v04_r5.proc_probe --pid prod=1234 --pid candidate=5678 \
        --interval 5 --count 12 --out /tmp/probe.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
MAX_COUNT = 17_280          # 24 h à 5 s : la sonde ne tourne jamais sans borne
MIN_INTERVAL_S = 1.0


@dataclass(frozen=True)
class HostTimes:
    busy_ticks: int
    total_ticks: int


@dataclass(frozen=True)
class ProcTimes:
    cpu_s: float            # utime + stime (processus) ou usage_usec (cgroup, enfants compris)
    rss_kib: int | None
    threads: int | None


def parse_host_stat(text: str) -> HostTimes:
    """Première ligne « cpu » de /proc/stat. idle + iowait sont non occupés ; steal est compté occupé
    (le temps volé par l'hyperviseur n'est pas disponible pour nos processus)."""
    for line in text.splitlines():
        if line.startswith("cpu "):
            values = [int(v) for v in line.split()[1:]]
            values += [0] * (10 - len(values))
            user, nice, system, idle, iowait, irq, softirq, steal = values[:8]
            busy = user + nice + system + irq + softirq + steal
            return HostTimes(busy_ticks=busy, total_ticks=busy + idle + iowait)
    raise ValueError("no aggregate cpu line")


def parse_loadavg(text: str) -> tuple[float, float, float, int, int]:
    """load1, load5, load15, runnable, total. Le nombre de tâches exécutables aide à distinguer une charge
    CPU (runnable élevé) d'une attente disque (état D, compté dans loadavg mais pas runnable)."""
    parts = text.split()
    runnable, total = parts[3].split("/")
    return float(parts[0]), float(parts[1]), float(parts[2]), int(runnable), int(total)


def parse_pid_stat(stat_text: str, status_text: str | None = None, clk_tck: int = CLK_TCK) -> ProcTimes:
    # Le nom (champ 2) peut contenir espaces et parenthèses : on coupe après la DERNIÈRE « ) ».
    tail = stat_text[stat_text.rindex(")") + 2:].split()
    utime, stime = int(tail[11]), int(tail[12])       # champs 14 et 15 de proc(5)
    threads = int(tail[17])                            # champ 20
    rss_kib = None
    if status_text:
        for line in status_text.splitlines():
            if line.startswith("VmRSS:"):
                rss_kib = int(line.split()[1])
    return ProcTimes(cpu_s=(utime + stime) / clk_tck, rss_kib=rss_kib, threads=threads)


def read_proc(pid: int, proc: Path = Path("/proc")) -> ProcTimes | None:
    try:
        stat = (proc / str(pid) / "stat").read_text()
        try:
            status = (proc / str(pid) / "status").read_text()
        except OSError:
            status = None
        return parse_pid_stat(stat, status)
    except (OSError, ValueError, IndexError):
        return None


def parse_cgroup(cpu_stat: str, memory_current: str | None = None) -> ProcTimes:
    """cgroup v2 d'une unité systemd : usage_usec compte le processus principal ET ses enfants. C'est la
    mesure à préférer : un PID d'enveloppe (shell, `timeout`, ExecStart) consomme ~0 et renvoie le vrai
    coût dans « other » (constaté sur ce banc, voir le rapport)."""
    usage = next(int(line.split()[1]) for line in cpu_stat.splitlines() if line.startswith("usage_usec "))
    rss = int(memory_current.strip()) // 1024 if memory_current else None
    return ProcTimes(cpu_s=usage / 1e6, rss_kib=rss, threads=None)


def read_cgroup(path: Path) -> ProcTimes | None:
    try:
        try:
            memory = (path / "memory.current").read_text()
        except OSError:
            memory = None
        return parse_cgroup((path / "cpu.stat").read_text(), memory)
    except (OSError, ValueError, StopIteration, IndexError):
        return None


def attribute(prev_host: HostTimes, host: HostTimes, prev: dict[str, ProcTimes | None],
              cur: dict[str, ProcTimes | None], cpu_count: int, elapsed_s: float) -> dict:
    """Cœurs consommés sur l'intervalle, par étiquette et pour le reste de l'hôte."""
    total = host.total_ticks - prev_host.total_ticks
    busy = host.busy_ticks - prev_host.busy_ticks
    host_busy_cores = (busy / total * cpu_count) if total > 0 and cpu_count > 0 else None
    labels: dict[str, float | None] = {}
    for label, now in cur.items():
        before = prev.get(label)
        if now is None or before is None or now.cpu_s < before.cpu_s or elapsed_s <= 0:
            labels[label] = None                       # disparu, relancé ou illisible : inconnu
        else:
            labels[label] = (now.cpu_s - before.cpu_s) / elapsed_s
    known = [v for v in labels.values() if v is not None]
    other = None
    if host_busy_cores is not None and len(known) == len(labels):
        other = max(0.0, host_busy_cores - sum(known))
    return {"host_busy_cores": host_busy_cores, "labels_cores": labels, "other_cores": other}


def _read(target, proc: Path) -> ProcTimes | None:
    return read_cgroup(target) if isinstance(target, Path) else read_proc(target, proc)


def sample(pids: dict[str, int | Path], interval_s: float, count: int, proc: Path = Path("/proc"),
           sleep=time.sleep, monotonic=time.monotonic, wall=time.time, cpu_count=os.cpu_count):
    """pids : étiquette → PID (int) ou répertoire cgroup v2 (Path)."""
    if not (MIN_INTERVAL_S <= interval_s and 1 <= count <= MAX_COUNT):
        raise ValueError("interval or count out of bounds")
    cores = cpu_count() or 0
    prev_host = parse_host_stat((proc / "stat").read_text())
    prev = {label: _read(target, proc) for label, target in pids.items()}
    t0 = monotonic()
    for _ in range(count):
        sleep(interval_s)
        t1 = monotonic()
        host = parse_host_stat((proc / "stat").read_text())
        cur = {label: _read(target, proc) for label, target in pids.items()}
        load1, load5, load15, runnable, tasks = parse_loadavg((proc / "loadavg").read_text())
        row = {"schema": "cat.v04r5.proc-probe/1", "observed_ms": int(wall() * 1000),
               "interval_s": round(t1 - t0, 3), "cpu_count": cores,
               "load1": load1, "load5": load5, "load15": load15,
               "load1_per_core": round(load1 / cores, 3) if cores else None,
               "runnable": runnable, "tasks": tasks,
               **attribute(prev_host, host, prev, cur, cores, t1 - t0),
               "rss_kib": {k: (v.rss_kib if v else None) for k, v in cur.items()},
               "threads": {k: (v.threads if v else None) for k, v in cur.items()}}
        yield row
        prev_host, prev, t0 = host, cur, t1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", action="append", default=[], help="label=pid (répétable)")
    parser.add_argument("--cgroup", action="append", default=[],
                        help="label=/sys/fs/cgroup/system.slice/<unité>.service (répétable, préféré)")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    pids = {}
    for item in args.pid:
        label, _, pid = item.partition("=")
        pids[label] = int(pid)
    for item in args.cgroup:
        label, _, path = item.partition("=")
        pids[label] = Path(path)
    with args.out.open("x") as stream:              # jamais d'écrasement d'un relevé existant
        for row in sample(pids, args.interval, args.count):
            stream.write(json.dumps(row, sort_keys=True) + "\n")
            stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
