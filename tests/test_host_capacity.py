"""DATA-04: per-VM capacity publisher, strict schema, reader and GET-only route."""
import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from observability import host_capacity as hc
from observability.operator_api import app as api_app
from observability.operator_api import host_capacity_reader as reader

ROUTE = "/api/operator/v1/hosts"
STAMP = "2026-12-08T14:00:00Z"
NOW = 1796738400.0  # 2026-12-08T14:00:00Z


def fake_machine(tmp_path):
    import tempfile
    base = Path(tempfile.mkdtemp(dir=tmp_path))
    proc, block = base / "proc", base / "block"
    proc.mkdir()
    (proc / "meminfo").write_text("MemTotal: 8000000 kB\nMemFree: 1 kB\nMemAvailable: 6000000 kB\n")
    (proc / "mounts").write_text(
        "/dev/sda1 / ext4 rw 0 0\n/dev/sda1 /var/lib/bind ext4 rw 0 0\nproc /proc proc rw 0 0\n/dev/sda15 /boot/efi vfat rw 0 0\n"
        "/dev/loop0 /snap/core22/1 squashfs ro 0 0\ntmpfs /run tmpfs rw 0 0\n")
    for name, sectors, parts in (("sda", 83886080, ("sda1", "sda15")), ("sdb", 20971520, ()), ("loop0", 10, ())):
        d = block / name
        d.mkdir(parents=True)
        (d / "size").write_text(f"{sectors}\n")
        for p in parts:
            (d / p).mkdir()
            (d / p / "partition").write_text("1\n")
    stat = SimpleNamespace(f_blocks=1000, f_bfree=400, f_bavail=350, f_frsize=4096)
    return {"proc": proc, "sys_block": block, "statvfs": lambda _m: stat, "cpu_count": lambda: 4, "now": lambda: STAMP}


def sample(tmp_path, host="agents", role="agents"):
    return hc.collect(host, role, **fake_machine(tmp_path))


def test_collect_reads_cpu_memory_disks_and_real_filesystems(tmp_path):
    doc = sample(tmp_path)
    assert hc.valid(doc)
    assert doc["cpu_count"] == 4
    assert doc["memory"] == {"total_bytes": 8_192_000_000, "available_bytes": 6_144_000_000}
    assert doc["disks"] == [{"name": "sda", "size_bytes": 42_949_672_960, "mounted": True},
                            {"name": "sdb", "size_bytes": 10_737_418_240, "mounted": False}]
    assert [f["mount"] for f in doc["filesystems"]] == ["/", "/boot/efi"]
    assert doc["filesystems"][0] == {"mount": "/", "fstype": "ext4", "total_bytes": 4_096_000,
                                     "used_bytes": 2_457_600, "available_bytes": 1_433_600}


@pytest.mark.parametrize("mutate", [
    lambda d: d.pop("cpu_count"),
    lambda d: d.update(host="Agents VM"),
    lambda d: d.update(role="trading"),
    lambda d: d.update(observed_at="2026-12-08 14:00"),
    lambda d: d["memory"].update(available_bytes=d["memory"]["total_bytes"] + 1),
    lambda d: d["disks"].append(dict(d["disks"][0])),
    lambda d: d["disks"][0].update(mounted="yes"),
    lambda d: d["filesystems"][0].update(used_bytes=10**12),
    lambda d: d["filesystems"][0].update(fstype="tmpfs"),
    lambda d: d["filesystems"][0].update(mount="relative"),
    lambda d: d.update(extra=1),
])
def test_invalid_documents_are_refused(tmp_path, mutate):
    doc = copy.deepcopy(sample(tmp_path))
    mutate(doc)
    assert not hc.valid(doc)


def test_write_is_atomic_and_named_by_host(tmp_path):
    doc = sample(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    target = hc.write(doc, out)
    assert target == out / "agents.json"
    assert json.loads(target.read_text()) == doc
    assert [p.name for p in out.iterdir()] == ["agents.json"]


@pytest.fixture
def configured(tmp_path, monkeypatch):
    pub = tmp_path / "pub"
    pub.mkdir()
    monkeypatch.setenv("OPERATOR_HOST_CAPACITY_FILES",
                       f"cat-operators={pub}/cat-operators.json,agents={pub}/agents.json")
    return pub


def test_every_expected_host_is_listed_even_when_missing(tmp_path, configured):
    hc.write(sample(tmp_path), configured)
    doc, error = reader.read_hosts(now_fn=lambda: NOW + 30)
    assert error is None
    by = {h["host"]: h for h in doc["hosts"]}
    assert [h["host"] for h in doc["hosts"]] == ["cat-operators", "agents"]
    assert by["cat-operators"] == {"host": "cat-operators", "status": "MISSING", "age_s": None, "snapshot": None}
    assert by["agents"]["status"] == "FRESH" and by["agents"]["age_s"] == 30
    assert [f["usage_alert"] for f in by["agents"]["snapshot"]["filesystems"]] == [False, False]


def test_stale_invalid_future_and_alert_states(tmp_path, configured):
    doc = sample(tmp_path)
    doc["filesystems"][0]["used_bytes"] = 3_400_000
    doc["filesystems"][0]["available_bytes"] = 600_000
    hc.write(doc, configured)
    other = sample(tmp_path, host="agents")  # wrong host inside cat-operators.json
    (configured / "cat-operators.json").write_text(json.dumps(other))
    rows = {h["host"]: h for h in reader.read_hosts(now_fn=lambda: NOW + 901)[0]["hosts"]}
    assert rows["agents"]["status"] == "STALE"
    assert rows["agents"]["snapshot"]["filesystems"][0]["usage_alert"] is True
    assert rows["cat-operators"]["status"] == "INVALID"
    rows = {h["host"]: h for h in reader.read_hosts(now_fn=lambda: NOW - 3600)[0]["hosts"]}
    assert rows["agents"]["status"] == "FUTURE_TIMESTAMP"


@pytest.mark.parametrize("value", ["", "agents=relative.json", "BAD HOST=/x.json", "a=/x,a=/y"])
def test_bad_configuration_is_not_configured(monkeypatch, value):
    monkeypatch.setenv("OPERATOR_HOST_CAPACITY_FILES", value)
    assert reader.read_hosts() == (None, "HOST_CAPACITY_NOT_CONFIGURED")


def test_route_is_get_only_and_reading_does_not_write(tmp_path, configured):
    hc.write(sample(tmp_path), configured)
    before = sorted((p.name, p.stat().st_mtime_ns) for p in configured.iterdir())
    client = TestClient(api_app.app)
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(ROUTE).status_code == 405
    res = client.get(ROUTE)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert res.json()["schema"] == "cat.operator.host-capacities/1"
    assert sorted((p.name, p.stat().st_mtime_ns) for p in configured.iterdir()) == before


def test_route_without_configuration_is_503(monkeypatch):
    monkeypatch.delenv("OPERATOR_HOST_CAPACITY_FILES", raising=False)
    res = TestClient(api_app.app).get(ROUTE)
    assert res.status_code == 503 and res.json() == {"error_code": "HOST_CAPACITY_NOT_CONFIGURED"}


def test_publisher_runs_on_this_machine(tmp_path):
    assert hc.main(["--host", "ci-runner", "--role", "laboratory", "--out", str(tmp_path)]) == 0
    assert hc.valid(json.loads((tmp_path / "ci-runner.json").read_text()))
    assert not os.path.islink(tmp_path / "ci-runner.json")


def test_service_command_runs_in_isolated_mode(tmp_path):
    """The unit runs the file with -I (no PYTHONPATH, no cwd on sys.path): it must stay stdlib-only."""
    import subprocess
    import sys
    root = Path(__file__).resolve().parents[1]
    unit = (root / "deploy/host_capacity/cat-host-capacity.service").read_text()
    assert "ExecStart=/usr/bin/python3 -I observability/host_capacity.py " in unit
    assert "-m observability" not in unit and "PYTHONPATH" not in unit
    out = subprocess.run([sys.executable, "-I", "observability/host_capacity.py", "--host", "ci-runner",
                          "--role", "laboratory", "--out", str(tmp_path)], cwd=root, capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    assert hc.valid(json.loads((tmp_path / "ci-runner.json").read_text()))
