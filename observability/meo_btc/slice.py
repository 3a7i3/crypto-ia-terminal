"""One slice, the feed, the retention and the loop (MEO-BTC-01).

Layout under the operator base directory (created by the install script, owned by the collector):
    captures/<YYYYMMDD>/<slice_id>/   sealed pilot evidence (manifest.json, events.jsonl, frames.bin)  0700
    memory/<YYYYMMDD>/                one MEO-04 memory root per UTC day (256-session bound)           0700
    publications/items/<id>.json      one immutable publication per observer and slice (kept)         0755/0644
    publications/feed.json            the last FEED_MAX publications, the only file the API reads      0644
    ledger.jsonl                      append-only digests of every slice and every purge (kept)
Captures and memory days older than ``retention_days`` are deleted; their digests stay in the ledger
(B02 §5.2: a hash check does not replace expired bytes, so a purged slice can no longer be replayed).
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import shutil
import signal
import stat
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from observability.meo_memory import canon as mc
from observability.meo_memory import engine as me
from observability.meo_memory.store import Store, init_root
from observability.radar_composite import kraken_trade_pilot as ktp
from observability.radar_composite import pilot as l3

from . import report as rp

FEED_SCHEMA = "cat.meo.publication-feed/0.1"
FEED_MAX = 384                     # ≈ 19 h of 15-minute slices × 5 observers (A01, A02, A04, A05, A06); reader cap 400
RETENTION_DAYS = 7                 # decision Mathieu 2026-12-06 (D4)
MEMORY_BUDGET_BYTES = 2048 * 1024 * 1024
MIN_FREE_BYTES = 2 * 1024 ** 3
ITEM_MAX_BYTES = 256 * 1024
EVIDENCE = ("manifest.json", "events.jsonl", "frames.bin")


class SliceRefused(Exception):
    """Configuration or host refusal: nothing was captured."""


def _now_ns() -> int:
    return time.time_ns()


def _day(ns: int) -> str:
    return datetime.fromtimestamp(ns // 1_000_000_000, timezone.utc).strftime("%Y%m%d")


def _slice_id(ns: int) -> str:
    return datetime.fromtimestamp(ns // 1_000_000_000, timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _private_dir(path: Path, mode: int) -> Path:
    path.mkdir(mode=mode, parents=False, exist_ok=True)
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        raise SliceRefused(f"NOT_OWNED_DIRECTORY:{path}")
    os.chmod(path, mode)
    return path


def check_base(base) -> Path:
    b = Path(os.fspath(base))
    if not b.is_absolute() or os.path.realpath(b) != os.path.normpath(b):
        raise SliceRefused("BASE_NOT_ABSOLUTE_CANONICAL")
    try:
        st = os.lstat(b)
    except FileNotFoundError:
        raise SliceRefused("BASE_MISSING") from None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        raise SliceRefused("BASE_NOT_OWNED_DIRECTORY")
    for name, mode in (("captures", 0o700), ("memory", 0o700), ("publications", 0o755)):
        _private_dir(b / name, mode)
    _private_dir(b / "publications" / "items", 0o755)
    return b


def _write_atomic(path: Path, data: bytes, mode: int = 0o644) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with _suppress():
            os.unlink(tmp)
        raise


class _suppress:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return exc[0] is not None and issubclass(exc[0], OSError)


def _append_ledger(base: Path, entry: dict) -> None:
    fd = os.open(base / "ledger.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o640)
    with os.fdopen(fd, "ab") as fh:
        fh.write(rp.canonical(entry) + b"\n")
        fh.flush()
        os.fsync(fh.fileno())


# ---------------------------------------------------------------- capture

def _capture(out: Path, *, synthetic: bool, code_sha256: str | None, start_ns: int):
    if synthetic:
        clock = ktp.FakeNsClock(start_ns // 1_000_000)
        pilot = ktp.TradePilot(out, ktp.FakeKraken(clock, seed=start_ns % 1_000_003), clock,
                               evidence_kind="SYNTHETIC", watchdog_s=None)
        pilot.watchdog_s = None  # a synthetic clock must never arm a real timer
    else:
        if code_sha256 != ktp.code_identity()["digest"]:
            raise SliceRefused("CODE_SHA256_MISMATCH")
        clock = ktp.NsClock()
        pilot = ktp.TradePilot(out, ktp.KrakenTradeSession(clock), clock)
    return pilot, pilot.run()


def _read_members(out: Path) -> dict:
    members = {}
    for name in EVIDENCE:
        fd = os.open(out / name, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            members[name] = fh.read()
    return members


def run_slice(base, *, synthetic: bool = False, code_sha256: str | None = None, now_ns=_now_ns) -> dict:
    """Capture one sealed slice, store it in the day's memory, publish its report. Returns the ledger entry."""
    b = check_base(base)
    if shutil.disk_usage(b).free < MIN_FREE_BYTES:
        raise SliceRefused("DISK_FREE_BELOW_2_GIB")
    start = now_ns()
    sid, day = _slice_id(start), _day(start)
    cap_day = _private_dir(b / "captures" / day, 0o700)
    out = cap_day / sid
    entry = {"type": "SLICE", "slice_id": sid, "synthetic": synthetic, "capture_dir": str(out)}
    capture, reading, memory, failure, report = {}, None, None, None, None
    try:
        pilot, code = _capture(out, synthetic=synthetic, code_sha256=code_sha256, start_ns=start)
        capture.update(status="COMPLETED" if code == 0 else "STOPPED", exit_code=code,
                       stop_code=pilot.stop_code, frames=pilot.frames, code_digest=ktp.code_identity()["digest"])
    except l3.Refused as exc:
        capture.update(status="REFUSED", exit_code=4, stop_code=str(exc), frames=0)
        failure = "CAPTURE_REFUSED:" + str(exc)
    if failure is None and capture["exit_code"] == 3:
        failure = "PREFLIGHT:" + str(capture["stop_code"])
    if failure is None:
        try:
            members = _read_members(out)
            capture.update(manifest_sha256=_sha(members["manifest.json"]),
                           events_sha256=_sha(members["events.jsonl"]), frames_sha256=_sha(members["frames.bin"]))
            verified = me.verify_capture(members, None)
            reading = verified["reading"]
            report = json.loads(verified["report_bytes"])
            root = b / "memory" / day
            if not root.exists():
                init_root(str(root), verified["identity"]["partition"], MEMORY_BUDGET_BYTES)
            memory = Store(str(root)).import_capture(partition=verified["identity"]["partition"], capture_dir=str(out))
            if memory.get("reading_sha256") != mc.sha256(verified["reading_bytes"]):
                raise mc.MemoryRefusal(mc.PROOF_CORRUPT, "READING_SHA_DIFFERS_FROM_MEMORY")
        except mc.MemoryRefusal as exc:
            failure, reading, report = f"MEMORY_{exc.category}:{exc.detail}", None, None
        except OSError as exc:
            failure, reading, report = f"EVIDENCE_UNREADABLE:{errno.errorcode.get(exc.errno, exc.errno)}", None, None
    published = now_ns()
    pubs = rp.build(slice_id=sid, published_ns=published, synthetic=synthetic, capture=capture,
                    reading=reading, memory=memory, failure=failure, report=report)
    digests = {}
    for pub in pubs:
        data = rp.canonical(pub)
        item = b / "publications" / "items" / f"{pub['report_id']}.json"
        fd = os.open(item, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        digests[pub["report_id"]] = _sha(data)
    write_feed(b, synthetic=synthetic, now_ns=published)
    entry.update(capture=capture, failure=failure, publications=digests,
                 reading_sha256=(memory or {}).get("reading_sha256"),
                 memory={k: (memory or {}).get(k) for k in ("result", "knowledge_seq", "import_sha256")},
                 at=rp.iso(published - published % 1_000_000_000))
    _append_ledger(b, entry)
    purge(b, now_ns=published)
    return entry


# ---------------------------------------------------------------- feed and retention

def write_feed(base: Path, *, synthetic: bool, now_ns: int) -> dict:
    items = []
    for p in (base / "publications" / "items").iterdir():
        if p.suffix != ".json" or p.name.startswith(".") or p.is_symlink() or not p.is_file():
            continue
        if p.stat().st_size > ITEM_MAX_BYTES:
            continue
        raw = p.read_bytes().decode("utf-8")
        doc = json.loads(raw)
        items.append((doc.get("published_at") or "", doc.get("report_id") or "", raw))
    items.sort(reverse=True)
    feed = {"schema": FEED_SCHEMA, "generated_at": rp.iso(now_ns - now_ns % 1_000_000_000),
            "evidence_kind": "SYNTHETIC" if synthetic else "HISTORICAL", "retention_days": RETENTION_DAYS,
            "originals": [raw for _p, _i, raw in items[:FEED_MAX]]}
    _write_atomic(base / "publications" / "feed.json", rp.canonical(feed))
    return feed


def _rmtree(path: Path) -> None:
    def onerror(func, p, _exc):
        parent = os.path.dirname(p)
        os.chmod(parent, stat.S_IRWXU)
        if os.path.isdir(p) and not os.path.islink(p):
            os.chmod(p, stat.S_IRWXU)
        func(p)
    shutil.rmtree(path, onerror=onerror)


def purge(base: Path, *, now_ns: int, retention_days: int = RETENTION_DAYS) -> list:
    """Delete capture and memory days older than the retention; record each purge in the ledger."""
    cutoff = (datetime.fromtimestamp(now_ns // 1_000_000_000, timezone.utc).date()
              - timedelta(days=retention_days)).strftime("%Y%m%d")
    done = []
    for kind in ("captures", "memory"):
        for d in sorted((base / kind).iterdir()):
            if len(d.name) == 8 and d.name.isdigit() and d.name < cutoff and not d.is_symlink() and d.is_dir():
                _rmtree(d)
                done.append(f"{kind}/{d.name}")
    if done:
        _append_ledger(base, {"type": "PURGE", "removed": done, "reason": f"RETENTION_{retention_days}_DAYS",
                              "at": rp.iso(now_ns - now_ns % 1_000_000_000)})
    return done


# ---------------------------------------------------------------- loop

class _Stop:
    requested = False


def _sleep(seconds: float) -> None:
    end = time.monotonic() + seconds
    while not _Stop.requested and time.monotonic() < end:
        time.sleep(min(5.0, end - time.monotonic()))


def lock(base: Path):
    fd = os.open(base / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise SliceRefused("ANOTHER_COLLECTOR_HOLDS_THE_LOCK") from None
    return fd


def backoff_s(entry: dict, failures: int) -> int:
    """0 after a good slice; long pause after an HTTP/rate-limit stop; growing pause otherwise."""
    cap = entry.get("capture") or {}
    code = str(cap.get("stop_code") or "")
    if code.startswith(("HTTP_", "KRAKEN_RATE_LIMIT", "THREE_CONSECUTIVE")):
        return 1800
    if entry.get("failure") is None and cap.get("exit_code") in (0, 2):
        return 0
    return min(60 * 2 ** max(failures - 1, 0), 900)


def loop(base, *, code_sha256: str | None, synthetic: bool = False, max_slices: int | None = None) -> int:
    b = check_base(base)
    fd = lock(b)

    def on_term(_sig, _frame):
        # Stop now: the pilot's ``finally`` still seals the partial capture (left unread, purged later).
        _Stop.requested = True
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, on_term)
    failures = done = 0
    try:
        while not _Stop.requested and (max_slices is None or done < max_slices):
            try:
                entry = run_slice(b, synthetic=synthetic, code_sha256=code_sha256)
            except SliceRefused as exc:
                print(json.dumps({"refused": str(exc)}), flush=True)
                if str(exc) == "CODE_SHA256_MISMATCH":
                    return 4
                entry = {"failure": str(exc)}
            done += 1
            failures = 0 if entry.get("failure") is None else failures + 1
            print(json.dumps({k: entry.get(k) for k in ("slice_id", "publications", "failure")}), flush=True)
            _sleep(backoff_s(entry, failures))
    finally:
        os.close(fd)
    return 0
