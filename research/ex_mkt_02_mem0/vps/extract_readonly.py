#!/usr/bin/env python3
"""MEM-0 M1 — read-only extractor, to be launched by the operator on the VPS (never by an agent).

    python3 -I -B extract_readonly.py i1 --out ~/mem0-extract/i1-<stamp>.tar.gz
    python3 -I -B extract_readonly.py kraken --day AAAAMMJJ --out ~/mem0-extract/kraken-<day>.tar.gz [--slice ID ...]

Standalone: standard library only, imports nothing from the repository, needs no sudo and refuses to run as root.
It reads, never modifies, and writes exactly one new file (``--out``, created with O_EXCL, mode 0600) plus nothing
else. Every source file is opened with O_NOFOLLOW; a symlink, a non-regular file or a budget overflow stops the
extraction with a non-zero code and no output.

``i1``: every sealed day ``minutes/AAAAMMJJ.jsonl.gz`` that exists (one, two... up to seven: whatever is there),
the open day ``minutes/AAAAMMJJ.jsonl`` cut at its last complete line (the writer may be appending), ``ledger.jsonl``
cut the same way, and the daily reports. Nothing is inferred about the days that are absent.

``kraken``: the listing of the day's sealed slices (manifest with a ``sealed`` block) and the witness slice chosen by
the published rule (or the ``--slice`` ids given, labelled INCIDENT by the vault): trades and ``-book`` captures,
three files each, unchanged. ``/srv/cat-meo/captures`` is 0700 for ``cat-meo``: if it is not readable by the
operator account, the extractor stops with code 3 (a read access decision is needed; this script never escalates).
"""
import argparse
import calendar
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time

BUNDLE_SCHEMA = "cat-mem0-bundle/1"
BUDGET = 512 * 1024 * 1024
SALT = "EX-MKT-02-KRAKEN-WITNESS/1"
_DAY = re.compile(r"20[0-9]{6}")
_SLICE = re.compile(r"[0-9]{8}T[0-9]{6}Z")


class Stop(Exception):
    def __init__(self, code, why):
        super().__init__(why)
        self.code, self.why = code, why


def read(path, cap):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except PermissionError:
        raise Stop(3, f"NOT_READABLE_AS_OPERATOR:{path}") from None
    except OSError as exc:
        raise Stop(2, f"UNREADABLE:{path}:{exc.__class__.__name__}") from None
    with os.fdopen(fd, "rb") as f:
        import stat
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Stop(2, f"NOT_A_REGULAR_FILE:{path}")
        data = f.read(cap + 1)
    if len(data) > cap:
        raise Stop(2, f"BUDGET_EXCEEDED:{path}")
    return data


def complete_lines(data):
    cut = data.rfind(b"\n") + 1
    return data[:cut], len(data) - cut


def listdir(path):
    try:
        return sorted(os.listdir(path))
    except PermissionError:
        raise Stop(3, f"NOT_READABLE_AS_OPERATOR:{path}") from None
    except FileNotFoundError:
        raise Stop(2, f"ABSENT:{path}") from None


class Budget:
    def __init__(self):
        self.left = BUDGET

    def take(self, data):
        self.left -= len(data)
        if self.left < 0:
            raise Stop(2, "TOTAL_BUDGET_EXCEEDED")
        return data


def i1(base, budget):
    files, meta = {}, {"base": base, "open_day_partial_bytes_dropped": 0, "ledger_partial_bytes_dropped": 0}
    mdir = os.path.join(base, "minutes")
    for name in listdir(mdir):
        m = re.fullmatch(r"(20[0-9]{6})\.jsonl(\.gz)?", name)
        if not m:
            continue
        data = budget.take(read(os.path.join(mdir, name), BUDGET))
        if m.group(2):
            files["minutes/" + name] = ("I1_SEALED_DAY", data)
        else:
            data, dropped = complete_lines(data)
            meta["open_day_partial_bytes_dropped"] += dropped
            files["minutes/" + name] = ("I1_OPEN_DAY", data)
    led = os.path.join(base, "ledger.jsonl")
    if os.path.lexists(led):
        data, dropped = complete_lines(budget.take(read(led, BUDGET)))
        meta["ledger_partial_bytes_dropped"] = dropped
        files["ledger.jsonl"] = ("I1_LEDGER", data)
    rdir = os.path.join(base, "reports")
    if os.path.isdir(rdir):
        for name in listdir(rdir):
            if re.fullmatch(r"20[0-9]{6}\.(json|md)", name):
                files["reports/" + name] = ("I1_REPORT", budget.take(read(os.path.join(rdir, name), BUDGET)))
    meta["sealed_days"] = sorted(p[8:16] for p, (r, _b) in files.items() if r == "I1_SEALED_DAY")
    meta["open_days"] = sorted(p[8:16] for p, (r, _b) in files.items() if r == "I1_OPEN_DAY")
    if not files:
        raise Stop(2, "NOTHING_TO_EXTRACT")
    return "I1", files, meta


def rule_choice(day, listing):
    seed = hashlib.sha256(f"{SALT}|{day}".encode()).hexdigest()
    start = calendar.timegm(time.strptime(day, "%Y%m%d")) + (int(seed, 16) % 96) * 900
    cands = [s for s in listing if s[:8] == day and calendar.timegm(time.strptime(s, "%Y%m%dT%H%M%SZ")) >= start]
    return min(cands) if cands else None


def kraken(captures, day, slices, budget):
    ddir = os.path.join(captures, day)
    listing = []
    for name in listdir(ddir):
        if _SLICE.fullmatch(name):
            try:
                man = json.loads(read(os.path.join(ddir, name, "manifest.json"), 1 << 20))
            except Stop as exc:
                if exc.code == 3:
                    raise
                continue
            if isinstance(man, dict) and isinstance(man.get("sealed"), dict):
                listing.append(name)
    chosen = list(slices) or [rule_choice(day, listing)]
    if chosen == [None]:
        raise Stop(2, "NO_SEALED_SLICE_AFTER_SLOT")
    files = {f"listing-{day}.json": ("KRAKEN_LISTING", json.dumps(
        {"day": day, "slices": listing}, sort_keys=True, separators=(",", ":")).encode())}
    for sid in chosen:
        if not _SLICE.fullmatch(sid) or sid[:8] != day:
            raise Stop(2, f"BAD_SLICE_ID:{sid}")
        for sub in (sid, sid + "-book"):
            if not os.path.isdir(os.path.join(ddir, sub)):
                continue
            for n in ("manifest.json", "events.jsonl", "frames.bin"):
                files[f"{sub}/{n}"] = ("KRAKEN_CAPTURE", budget.take(read(os.path.join(ddir, sub, n), BUDGET)))
    return "KRAKEN_WITNESS", files, {"captures": captures, "day": day, "listed_sealed_slices": len(listing),
                                     "selected": chosen, "selection": "INCIDENT" if slices else "RULE"}


def write_bundle(out, source, files, meta, nature):
    me = read(os.path.abspath(__file__), 1 << 20)
    man = {"schema": BUNDLE_SCHEMA, "source": source, "nature": nature,
           "extracted_at_ms": time.time_ns() // 1_000_000, "extracted_at_basis": "VPS_WALL_CLOCK_UNATTESTED",
           "extractor": {"name": "extract_readonly.py", "sha256": hashlib.sha256(me).hexdigest(),
                         "python": sys.version.split()[0]}, "meta": meta,
           "files": [{"path": p, "role": r, "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
                     for p, (r, b) in sorted(files.items())]}
    members = {"bundle.json": json.dumps(man, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(),
               **{p: b for p, (_r, b) in files.items()}}
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(members):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode, info.uid, info.gid = len(members[name]), 0, 0o644, 0, 0
            tar.addfile(info, io.BytesIO(members[name]))
    data = gzip.compress(raw.getvalue(), compresslevel=6, mtime=0)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return {"out": out, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "files": len(files),
            "extracted_at_ms": man["extracted_at_ms"], "meta": meta}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="extract_readonly")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("i1")
    a1.add_argument("--base", default="/var/lib/cat-meo-observatory")
    a2 = sub.add_parser("kraken")
    a2.add_argument("--captures", default="/srv/cat-meo/captures")
    a2.add_argument("--day", required=True)
    a2.add_argument("--slice", action="append", default=[])
    for s in (a1, a2):
        s.add_argument("--out", required=True)
        s.add_argument("--nature", default="OBSERVATION", choices=("OBSERVATION", "SYNTHETIC"))
    a = ap.parse_args(argv)
    try:
        if os.geteuid() == 0:
            raise Stop(2, "REFUSED_AS_ROOT")
        out = os.path.abspath(a.out)
        src = os.path.realpath(a.base if a.cmd == "i1" else a.captures)
        if os.path.lexists(out):
            raise Stop(2, "OUT_EXISTS")
        if os.path.realpath(os.path.dirname(out)).startswith(src + os.sep) or os.path.realpath(os.path.dirname(out)) == src:
            raise Stop(2, "OUT_INSIDE_SOURCE")
        budget = Budget()
        if a.cmd == "i1":
            source, files, meta = i1(a.base, budget)
        else:
            if not _DAY.fullmatch(a.day):
                raise Stop(2, "BAD_DAY")
            source, files, meta = kraken(a.captures, a.day, a.slice, budget)
        print(json.dumps(write_bundle(out, source, files, meta, a.nature), sort_keys=True))
        return 0
    except Stop as exc:
        print(json.dumps({"stopped": exc.why, "code": exc.code}))
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
