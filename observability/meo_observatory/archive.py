"""Bounded archive of minute records: one file per UTC day, sealed (gzip) after the day, kept 7 days.

Layout under the base directory (created 0755 by systemd StateDirectory, owned by the service account):
    minutes/AAAAMMJJ.jsonl       open day, one canonical JSON line per closed minute
    minutes/AAAAMMJJ.jsonl.gz    sealed day (deterministic gzip, mtime 0)
    reports/AAAAMMJJ.{json,md}   daily reports (report.py), kept 30 days
    ledger.jsonl                 append-only: SEALED, PURGED, PURGED_CAP, TRUNCATED_PARTIAL_LINE, DUPLICATE_MINUTE
    current.json                 live view, replaced atomically
    .writer                      exclusive writer lock (one observatory per base)

Bounds: a hard cap on the bytes of minutes/ + reports/ + ledger.jsonl. Above it the oldest sealed day is purged
(PURGED_CAP). If nothing can be purged, records are dropped and counted: the state SATURATED is published,
never hidden. Raw market flows are never stored (doctrine 2026-12-16).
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
        self.clock_ms = clock_ms
        self.state = "OK"
        self.dropped = 0
        self.duplicates = 0
        self.last_minute = None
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
        self._recover()
        return self

    def close(self):
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None

    def _log(self, event, **fields):
        line = canonical(dict(event=event, at_ms=self.clock_ms(), **fields)).encode() + b"\n"
        with open(self.ledger, "ab") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())

    def _recover(self):
        """Truncate a partial last line left by a crash (logged), and learn the last archived minute."""
        for path in sorted(self.minutes.glob("*.jsonl")):
            raw = path.read_bytes()
            if raw and not raw.endswith(b"\n"):
                keep = raw.rfind(b"\n") + 1
                with open(path, "r+b") as f:
                    f.truncate(keep)
                    f.flush()
                    os.fsync(f.fileno())
                self._log("TRUNCATED_PARTIAL_LINE", file=path.name, bytes_removed=len(raw) - keep)
        for path in sorted(self.minutes.iterdir(), reverse=True):
            m = _DAY.match(path.name)
            if not m:
                continue
            lines = self._lines(path)
            if lines:
                self.last_minute = json.loads(lines[-1])["minute_start_ms"]
                break

    @staticmethod
    def _lines(path):
        raw = path.read_bytes()
        if path.name.endswith(".gz"):
            raw = gzip.decompress(raw)
        return [x for x in raw.split(b"\n") if x]

    # ---- writing ---------------------------------------------------------------------------------
    def used_bytes(self):
        total = self.ledger.stat().st_size if self.ledger.exists() else 0
        for d in (self.minutes, self.reports):
            for p in d.iterdir():
                if p.is_file():
                    total += p.stat().st_size
        return total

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
        while self.used_bytes() + len(line) > self.cap:
            if not self._purge_oldest(day):
                self.state = "SATURATED"
                self.dropped += 1
                return False
        path = self.minutes / (day + ".jsonl")
        with open(path, "ab") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        self.last_minute = minute
        self.state = "OK"
        return True

    def seal_before(self, day):
        for path in sorted(self.minutes.glob("*.jsonl")):
            m = _DAY.match(path.name)
            if not m or m.group(1) >= day:
                continue
            raw = path.read_bytes()
            packed = gzip_bytes(raw)
            target = path.with_name(path.name + ".gz")
            write_atomic(target, packed)
            _fsync_dir(self.minutes)
            path.unlink()
            self._log("SEALED", day=m.group(1), sha256=hashlib.sha256(packed).hexdigest(), bytes=len(packed),
                      lines=raw.count(b"\n"), raw_sha256=hashlib.sha256(raw).hexdigest())

    def _sealed_days(self):
        return sorted(p for p in self.minutes.glob("*.jsonl.gz") if _DAY.match(p.name))

    def _remove(self, path, event):
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        path.unlink()
        self._log(event, file=path.name, sha256=sha)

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

    def _purge_oldest(self, today):
        sealed = [p for p in self._sealed_days() if _DAY.match(p.name).group(1) < today]
        if sealed:
            self._remove(sealed[0], "PURGED_CAP")
            return True
        reports = sorted(p for p in self.reports.iterdir() if _REPORT.match(p.name))
        if reports:
            self._remove(reports[0], "PURGED_CAP")
            return True
        return False

    def write_current(self, doc):
        write_atomic(self.base / "current.json", canonical(doc).encode())

    def status(self):
        return {"state": self.state, "dropped_minutes": self.dropped, "duplicate_minutes": self.duplicates,
                "cap_bytes": self.cap, "used_bytes": self.used_bytes(),
                "retention_days": {"minutes": self.minute_days, "reports": self.report_days}}
