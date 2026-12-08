"""DATA-04: capacity of one VM (CPU, memory, disks, filesystems), read-only.

Reads /proc and /sys only, never opens a data file and never follows a link.
Writes one bounded document (schema cat.host-capacity/1) atomically into a
directory dedicated to this publisher. The host id and its role are declared
by the operator (VM names and hostnames differ), never inferred.

Usage: python3 -I observability/host_capacity.py --host agents --role agents --out DIR
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "cat.host-capacity/1"
MAX_INT = 2**53 - 1
MAX_ITEMS = 32
REAL_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "vfat", "zfs", "f2fs"}
SKIP_DISK = re.compile(r"^(loop|ram|zram|sr|fd|dm-|md)\d*")
HOST_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
ROLES = {"operator", "agents", "laboratory"}
DISK_NAME = re.compile(r"^[a-z0-9]{1,32}$")
MOUNT = re.compile(r"^/[A-Za-z0-9._/-]{0,127}$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def memory(meminfo: str) -> dict:
    values = {}
    for line in meminfo.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            values[key] = int(rest.split()[0]) * 1024
    return {"total_bytes": values["MemTotal"], "available_bytes": values["MemAvailable"]}


def mounts(text: str) -> list[tuple[str, str, str]]:
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2] in REAL_FS:
            mount = parts[1].replace("\\040", " ")
            if MOUNT.fullmatch(mount) and not mount.startswith("/sys/") and not mount.startswith("/snap/"):
                rows.append((parts[0], mount, parts[2]))
    return rows


def disks(sys_block: Path, mounted_devices: set[str]) -> list[dict]:
    rows = []
    for entry in sorted(sys_block.iterdir()):
        name = entry.name
        if SKIP_DISK.match(name) or not DISK_NAME.fullmatch(name):
            continue
        size = int((entry / "size").read_text().strip()) * 512
        parts = {p.name for p in entry.iterdir() if p.name.startswith(name) and (p / "partition").exists()}
        used = {name, *parts} & mounted_devices
        rows.append({"name": name, "size_bytes": size, "mounted": bool(used)})
    return rows[:MAX_ITEMS]


def collect(host: str, role: str, *, proc=Path("/proc"), sys_block=Path("/sys/block"),
            statvfs=os.statvfs, cpu_count=os.cpu_count, now=utc_now) -> dict:
    table = mounts((proc / "mounts").read_text())
    devices = {Path(dev).name for dev, _, _ in table if dev.startswith("/dev/")}
    filesystems, seen = [], set()
    for dev, mount, fstype in table:
        # A bind mount repeats its device: count each device once, at its first mount.
        if dev in seen or len(filesystems) >= MAX_ITEMS:
            continue
        seen.add(dev)
        st = statvfs(mount)
        total = st.f_blocks * st.f_frsize
        filesystems.append({"mount": mount, "fstype": fstype, "total_bytes": total,
                            "used_bytes": (st.f_blocks - st.f_bfree) * st.f_frsize,
                            "available_bytes": st.f_bavail * st.f_frsize})
    return {"schema": SCHEMA, "host": host, "role": role, "observed_at": now(),
            "cpu_count": cpu_count() or 0, "memory": memory((proc / "meminfo").read_text()),
            "disks": disks(sys_block, devices), "filesystems": filesystems}


def _uint(value) -> bool:
    return type(value) is int and 0 <= value <= MAX_INT


def _stamp(value) -> bool:
    if type(value) is not str or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return True


def valid(doc) -> bool:
    keys = {"schema", "host", "role", "observed_at", "cpu_count", "memory", "disks", "filesystems"}
    if type(doc) is not dict or set(doc) != keys or doc["schema"] != SCHEMA:
        return False
    if type(doc["host"]) is not str or not HOST_ID.fullmatch(doc["host"]) or doc["role"] not in ROLES:
        return False
    if not _stamp(doc["observed_at"]) or not _uint(doc["cpu_count"]) or not 0 < doc["cpu_count"] <= 1024:
        return False
    mem = doc["memory"]
    if (type(mem) is not dict or set(mem) != {"total_bytes", "available_bytes"}
            or not all(map(_uint, mem.values())) or not 0 < mem["total_bytes"]
            or mem["available_bytes"] > mem["total_bytes"]):
        return False
    disks_, fss = doc["disks"], doc["filesystems"]
    if type(disks_) is not list or type(fss) is not list or len(disks_) > MAX_ITEMS or len(fss) > MAX_ITEMS:
        return False
    for d in disks_:
        if (type(d) is not dict or set(d) != {"name", "size_bytes", "mounted"} or type(d["name"]) is not str
                or not DISK_NAME.fullmatch(d["name"]) or not _uint(d["size_bytes"]) or type(d["mounted"]) is not bool):
            return False
    for f in fss:
        if (type(f) is not dict or set(f) != {"mount", "fstype", "total_bytes", "used_bytes", "available_bytes"}
                or type(f["mount"]) is not str or not MOUNT.fullmatch(f["mount"]) or f["fstype"] not in REAL_FS
                or not all(_uint(f[k]) for k in ("total_bytes", "used_bytes", "available_bytes"))
                or f["used_bytes"] + f["available_bytes"] > f["total_bytes"]):
            return False
    return len({d["name"] for d in disks_}) == len(disks_) and len({f["mount"] for f in fss}) == len(fss)


def write(doc: dict, out_dir: Path) -> Path:
    target = out_dir / f"{doc['host']}.json"
    with tempfile.NamedTemporaryFile("w", dir=out_dir, suffix=".partial", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), 0o644)
            json.dump(doc, stream, sort_keys=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--role", required=True, choices=sorted(ROLES))
    parser.add_argument("--out", type=Path, required=True, help="directory dedicated to this publisher")
    args = parser.parse_args(argv)
    if not HOST_ID.fullmatch(args.host):
        parser.error("invalid host id")
    doc = collect(args.host, args.role)
    if not valid(doc):
        parser.error("invalid capacity document")
    print(write(doc, args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
