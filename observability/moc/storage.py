"""Local resource accounting shared by every synthetic partition."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .contracts import Refusal

MIB = 1024**2
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


@dataclass(frozen=True)
class Limits:
    storage_bytes: int = 512 * MIB
    reserve_bytes: int = 128 * MIB
    queue_items: int = 256
    queue_bytes: int = 16 * MIB
    quality_slots: int = 32
    read_bytes: int = 64 * MIB
    report_bytes: int = 32 * 1024
    wall_seconds: float = 30
    cpu_seconds: int = 10
    retries: int = 2

    def __post_init__(self):
        if not (0 < self.reserve_bytes < self.storage_bytes <= 512 * MIB
                and self.storage_bytes - self.reserve_bytes <= 384 * MIB
                and 0 <= self.quality_slots < self.queue_items <= 256
                and 0 < self.queue_bytes <= 16 * MIB and 0 < self.read_bytes <= 64 * MIB
                and 0 < self.report_bytes <= 32 * 1024 and 0 < self.wall_seconds <= 30
                and type(self.cpu_seconds) is int and 1 <= self.cpu_seconds <= 10
                and type(self.retries) is int and 0 <= self.retries <= 2):
            raise Refusal("INPUT_REFUSED", "LIMITS")


class ReadBudget:
    def __init__(self, maximum: int):
        self.maximum = maximum
        self.used = 0

    def check(self, size: int) -> None:
        if self.used + size > self.maximum:
            raise Refusal("BUDGET_EXCEEDED", "READ_BYTES")

    def charge(self, size: int) -> None:
        self.check(size)
        self.used += size


def read_at(directory: int, name: str, cap: int, budget: ReadBudget) -> bytes:
    """Read one stable regular file without following links or blocking on FIFOs."""
    if "/" in name or name in ("", ".", ".."):
        raise Refusal("INPUT_REFUSED", "FILE_NAME")
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    except FileNotFoundError:
        raise Refusal("PROOF_UNAVAILABLE", "FILE_MISSING") from None
    except OSError:
        raise Refusal("PROOF_CORRUPT", "FILE_OPEN") from None
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise Refusal("PROOF_CORRUPT", "NOT_REGULAR")
        if before.st_size > cap:
            raise Refusal("BUDGET_EXCEEDED", "ARTIFACT_BYTES")
        budget.check(before.st_size)
        parts = []
        left = before.st_size
        while left:
            block = os.read(fd, min(left, 65536))
            budget.charge(len(block))
            if not block:
                raise Refusal("PROOF_CORRUPT", "SHORT_READ")
            parts.append(block)
            left -= len(block)
        after = os.fstat(fd)
        if (before.st_size, before.st_ctime_ns) != (after.st_size, after.st_ctime_ns):
            raise Refusal("PROOF_CORRUPT", "FILE_CHANGED")
        return b"".join(parts)
    finally:
        os.close(fd)


def directory_fd(path: Path) -> int:
    """Open a canonical absolute directory by components, including the ancestors."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise Refusal("INPUT_REFUSED", "DIRECTORY_PATH")
    fd = os.open("/", DIR_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except OSError:
        os.close(fd)
        raise Refusal("PROOF_UNAVAILABLE", "DIRECTORY_UNAVAILABLE") from None


def allocation(path: Path) -> int:
    """Count allocated and logical bytes, including sparse files and directories."""
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise Refusal("INPUT_REFUSED", "VOLUME_SYMLINK")
    return max(info.st_size, info.st_blocks * 512)


class Volume:
    def __init__(self, root: Path, limits: Limits):
        self.root, self.limits = root, limits

    def used(self) -> int:
        total = allocation(self.root)
        for base, dirs, files in os.walk(self.root, followlinks=False):
            for name in dirs + files:
                total += allocation(Path(base) / name)
        return total

    def ceiling(self, *, critical: bool) -> int:
        return self.limits.storage_bytes - (0 if critical else self.limits.reserve_bytes)

    def check(self, extra: int = 0, *, critical: bool = False) -> None:
        if self.used() + extra > self.ceiling(critical=critical):
            raise Refusal("BUDGET_EXCEEDED", "STORAGE_RESERVE" if not critical else "STORAGE_MAX")
