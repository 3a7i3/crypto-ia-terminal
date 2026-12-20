"""Bounded archive of minute records: one file per UTC day, sealed (gzip) after the day, kept 7 days.

Layout under the base directory (created 0755 by systemd StateDirectory, owned by the service account):
    minutes/AAAAMMJJ.jsonl       open day, one canonical JSON line per closed minute
    minutes/AAAAMMJJ.jsonl.gz    sealed day (deterministic gzip, mtime 0)
    reports/AAAAMMJJ.{json,md}   daily reports (report.py), kept 30 days
    ledger.jsonl                 append-only: SEALED, PURGED, PURGED_CAP, TRUNCATED_PARTIAL_LINE, DUPLICATE_MINUTE
    current.json                 live view, replaced atomically
    .writer                      exclusive writer lock (one observatory per base)

Bounds (GPT-I1-04): one hard cap on the bytes of minutes/ + reports/ + ledger.jsonl, split in three budgets so
that two processes never have to coordinate:
    data    = cap − reports − ledger   minute files, sealed days and the temporary file of a seal
    reports = min(4 MiB, cap / 8)      daily reports, written only by the report command
    ledger  = min(256 KiB, cap / 16)   integrity events
Above the data budget the oldest sealed day is purged (PURGED_CAP); a seal that would not fit is abandoned and
the open day stays raw; a record that cannot fit is dropped and counted; an event that cannot be logged blocks
the action that needed it. In every case the state SATURATED is published, never hidden. A report that would
exceed its budget is refused (REPORT_BUDGET_EXCEEDED) and nothing is written. Every file is read and sealed in
bounded chunks. Raw market flows are never stored (doctrine 2026-12-16).
"""
import calendar
import gzip
import hashlib
import io
import json
import os
import re
import time
from pathlib import Path

from observability.meo_observatory.policy import canonical

MINUTE_DAYS = 7
REPORT_DAYS = 30
CAP_BYTES = 100 * 1024 * 1024
_DAY = re.compile(r"(\d{8})\.jsonl(\.gz)?\Z")
_REPORT = re.compile(r"(\d{8})\.(json|md)\Z")


def day_of(ms):
    return time.strftime("%Y%m%d", time.gmtime(ms // 1000))


def _days_before(day, n):
    t = calendar.timegm(time.strptime(day, "%Y%m%d")) - n * 86400
    return time.strftime("%Y%m%d", time.gmtime(t))


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_atomic(path, data):
    tmp = path.with_name("." + path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


CHUNK = 1 << 20
SEAL_RETRY_MS = 3_600_000


def budgets(cap):
    reports = min(4 * 1024 * 1024, cap // 8)
    ledger = min(256 * 1024, cap // 16)
    return {"data": cap - reports - ledger, "reports": reports, "ledger": ledger}


def dir_bytes(path):
    return sum(p.stat().st_size for p in path.iterdir() if p.is_file()) if path.exists() else 0


def iter_lines(path):
    """Lines of a day file (raw or gzip), one at a time, without loading the file."""
    opener = gzip.open if path.name.endswith(".gz") else open
    with opener(path, "rb") as f:
        for line in f:
            if line.strip():
                yield line


def last_line(path):
    """Last complete line of a raw day file, read backwards from the end in bounded chunks."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        end = f.tell()
        buf = b""
        pos = end
        while pos > 0:
            step = min(CHUNK, pos)
            pos -= step
            f.seek(pos)
            buf = f.read(step) + buf
            lines = [x for x in buf.split(b"\n") if x.strip()]
            if len(lines) >= 2 or (pos == 0 and lines):
                return lines[-1]
    return None


def gzip_bytes(raw):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=6) as g:
        g.write(raw)
    return buf.getvalue()


class Archive:
    def __init__(self, base, *, cap_bytes=CAP_BYTES, minute_days=MINUTE_DAYS, report_days=REPORT_DAYS,
                 clock_ms=lambda: time.time_ns() // 1_000_000):
        self.base = Path(base)
        self.minutes = self.base / "minutes"
        self.reports = self.base / "reports"
        self.ledger = self.base / "ledger.jsonl"
        self.cap, self.minute_days, self.report_days = cap_bytes, minute_days, report_days
        self.budget = budgets(cap_bytes)
        self.clock_ms = clock_ms
        self.state = "OK"
        self.saturation = None
        self.dropped = 0
        self.duplicates = 0
        self.unlogged = 0
        self.last_minute = None
        self._seal_retry = {}
        self._lock = None

    # ---- lifecycle -------------------------------------------------------------------------------
    def open(self):
        import fcntl
        self.base.mkdir(parents=True, exist_ok=True)
        self.minutes.mkdir(exist_ok=True)
        self.reports.mkdir(exist_ok=True)
        fd = os.open(self.base / ".writer", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            raise SystemExit("ARRÊT : un autre observatoire écrit déjà dans " + str(self.base)) from None
        self._lock = fd
        for stale in self.minutes.glob(".*.tmp"):        # a seal interrupted by a crash: the raw day is intact
            stale.unlink()
        self._recover()
        return self

    def close(self):
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None

    def _saturate(self, why):
        self.state = "SATURATED"
        self.saturation = why

    def _log(self, event, **fields):
        """Append one integrity event within the ledger budget. False: not logged (caller must not act)."""
        line = canonical(dict(event=event, at_ms=self.clock_ms(), **fields)).encode() + b"\n"
        used = self.ledger.stat().st_size if self.ledger.exists() else 0
        if used + len(line) > self.budget["ledger"]:
            self.unlogged += 1
            self._saturate("LEDGER_BUDGET")
            return False
        with open(self.ledger, "ab") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        return True

    def _recover(self):
        """Truncate a partial last line left by a crash (logged), and learn the last archived minute."""
        for path in sorted(self.minutes.glob("*.jsonl")):
            size = path.stat().st_size
            if not size:
                continue
            with open(path, "rb") as f:
                f.seek(size - 1)
                if f.read(1) == b"\n":
                    continue
            line = last_line(path)                 # the partial tail is the last line: find where it starts
            with open(path, "rb") as f:
                pos = size
                keep = 0
                while pos > 0:
                    step = min(CHUNK, pos)
                    pos -= step
                    f.seek(pos)
                    chunk = f.read(step)
                    i = chunk.rfind(b"\n")
                    if i >= 0:
                        keep = pos + i + 1
                        break
            with open(path, "r+b") as f:
                f.truncate(keep)
                f.flush()
                os.fsync(f.fileno())
            self._log("TRUNCATED_PARTIAL_LINE", file=path.name, bytes_removed=size - keep,
                      partial_sha256=hashlib.sha256(line or b"").hexdigest())
        for path in sorted(self.minutes.iterdir(), reverse=True):
            if not _DAY.match(path.name):
                continue
            line = last_line(path) if not path.name.endswith(".gz") else None
            if path.name.endswith(".gz"):
                for line in iter_lines(path):
                    pass
            if line:
                self.last_minute = json.loads(line)["minute_start_ms"]
                break

    # ---- budgets ---------------------------------------------------------------------------------
    def data_bytes(self):
        return dir_bytes(self.minutes)

    def used_bytes(self):
        return self.data_bytes() + dir_bytes(self.reports) + (self.ledger.stat().st_size if self.ledger.exists() else 0)

    # ---- writing ---------------------------------------------------------------------------------
    def append(self, record):
        """Append one closed minute. Returns True if stored. Duplicate or older minutes are refused."""
        minute = record["minute_start_ms"]
        if self.last_minute is not None and minute <= self.last_minute:
            self.duplicates += 1
            self._log("DUPLICATE_MINUTE", minute_start_ms=minute, last_minute_start_ms=self.last_minute)
            return False
        day = day_of(minute)
        self.seal_before(day)
        self.purge(day)
        line = canonical(record).encode() + b"\n"
        while self.data_bytes() + len(line) > self.budget["data"]:
            if not self._purge_oldest(day):
                self._saturate("DATA_BUDGET")
                self.dropped += 1
                return False
        path = self.minutes / (day + ".jsonl")
        with open(path, "ab") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        self.last_minute = minute
        if self.saturation == "DATA_BUDGET" or self.saturation is None:
            self.state, self.saturation = "OK", None
        return True

    def seal_before(self, day):
        for path in sorted(self.minutes.glob("*.jsonl")):
            m = _DAY.match(path.name)
            if not m or m.group(1) >= day:
                continue
            now = self.clock_ms()
            if now < self._seal_retry.get(path.name, 0):
                continue
            if not self._seal(path, m.group(1), day):
                self._seal_retry[path.name] = now + SEAL_RETRY_MS

    def _seal(self, path, name, today):
        """Stream raw -> gzip (mtime 0) under the data budget; the raw day is removed only once sealed."""
        target = path.with_name(path.name + ".gz")
        tmp = path.with_name("." + target.name + ".tmp")
        for attempt in (0, 1):
            room = self.budget["data"] - self.data_bytes()
            raw_sha, packed_sha = hashlib.sha256(), hashlib.sha256()
            lines = 0

            class _Out(io.RawIOBase):
                written = 0

                def __init__(self, f):
                    self.f = f

                def writable(self):
                    return True

                def write(self, b):
                    _Out.written += len(b)
                    if _Out.written > room:
                        raise OverflowError
                    packed_sha.update(b)
                    return self.f.write(b)

            try:
                with open(tmp, "wb") as f:
                    out = _Out(f)
                    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, compresslevel=6, filename="") as g:
                        with open(path, "rb") as src:
                            while True:
                                chunk = src.read(CHUNK)
                                if not chunk:
                                    break
                                raw_sha.update(chunk)
                                lines += chunk.count(b"\n")
                                g.write(chunk)
                    f.flush()
                    os.fsync(f.fileno())
            except OverflowError:
                tmp.unlink(missing_ok=True)
                if attempt == 0 and self._purge_oldest(today, keep=name):
                    continue
                self._saturate("SEAL_BUDGET")
                return False
            size = tmp.stat().st_size
            if not self._log("SEALED", day=name, sha256=packed_sha.hexdigest(), bytes=size, lines=lines,
                             raw_sha256=raw_sha.hexdigest()):
                tmp.unlink(missing_ok=True)
                return False
            os.replace(tmp, target)
            _fsync_dir(self.minutes)
            path.unlink()
            _fsync_dir(self.minutes)
            return True
        return False

    def _sealed_days(self):
        return sorted(p for p in self.minutes.glob("*.jsonl.gz") if _DAY.match(p.name))

    def _remove(self, path, event):
        sha = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(CHUNK), b""):
                sha.update(chunk)
        if not self._log(event, file=path.name, sha256=sha.hexdigest()):
            return False                       # never delete evidence without its trace
        path.unlink()
        return True

    def purge(self, today):
        """Retention: minutes older than MINUTE_DAYS full days, reports older than REPORT_DAYS."""
        limit = _days_before(today, self.minute_days)
        for path in self._sealed_days():
            if _DAY.match(path.name).group(1) < limit:
                self._remove(path, "PURGED")
        limit = _days_before(today, self.report_days)
        for path in sorted(self.reports.iterdir()):
            m = _REPORT.match(path.name)
            if m and m.group(1) < limit:
                self._remove(path, "PURGED")

    def _purge_oldest(self, today, keep=None):
        """Free data budget: the oldest sealed day before today (reports have their own budget)."""
        for path in self._sealed_days():
            name = _DAY.match(path.name).group(1)
            if name < today and name != keep:
                return self._remove(path, "PURGED_CAP")
        return False

    def write_current(self, doc):
        write_atomic(self.base / "current.json", canonical(doc).encode())

    def status(self):
        return {"state": self.state, "saturation": self.saturation, "dropped_minutes": self.dropped,
                "duplicate_minutes": self.duplicates, "unlogged_events": self.unlogged,
                "cap_bytes": self.cap, "budgets": self.budget,
                "used": {"data": self.data_bytes(), "reports": dir_bytes(self.reports),
                         "ledger": self.ledger.stat().st_size if self.ledger.exists() else 0},
                "retention_days": {"minutes": self.minute_days, "reports": self.report_days}}


def write_report_files(base, day, files, cap_bytes=CAP_BYTES):
    """Write the daily report files within the reports budget, or nothing (GPT-I1-04).

    The budget counts every report file present, including the ones being replaced and the temporary file
    of the atomic write, so the directory never exceeds it, even transiently."""
    reports = Path(base) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    budget = budgets(cap_bytes)["reports"]
    new = sum(len(b) for b in files.values())
    if dir_bytes(reports) + new > budget:
        return False
    for name, data in files.items():
        write_atomic(reports / name, data)
    return True
