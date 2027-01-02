"""SYS-TRIALS-02 L3-0 : relevé de la machine. Un trou, un redémarrage ou un premier passage ne deviennent jamais 0."""
import json

import pytest

from observability import host_vitals as v
from observability.operator_api import host_vitals_reader as reader

T = 1_798_862_000_000
MIN = 60_000


def machine(tmp, busy=0, idle=1000, boot=1_798_000_000, rx=1000, tx=500, psi="some avg10=92.39 avg60=91.16 avg300=90.87 total=3"):
    (tmp / "net").mkdir(parents=True, exist_ok=True)
    (tmp / "pressure").mkdir(exist_ok=True)
    (tmp / "stat").write_text(f"cpu  {busy} 0 0 {idle} 0 0 0 0 50 0\ncpu0 1 1 1 1\nbtime {boot}\n")
    (tmp / "net/dev").write_text(f"Inter-| x\n face |bytes\n    lo: 9 0 0 0 0 0 0 0 9 0\n  ens4: {rx} 0 0 0 0 0 0 0 {tx} 0 0\n docker0: 7 0 0 0 0 0 0 0 7 0\n")
    (tmp / "meminfo").write_text("MemTotal:  8000 kB\nMemAvailable:  4000 kB\nHugePages_Total:  0\n")
    (tmp / "pressure/cpu").write_text(psi + "\n")
    return tmp


def group(root, unit, populated=1):
    folder = root / f"{unit}.service"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in {"cgroup.events": f"populated {populated}\nfrozen 0", "memory.stat": "anon 300\nfile 700", "memory.current": "1000",
                       "memory.max": "2000", "memory.events": "low 0\noom 1\noom_kill 1"}.items():
        (folder / name).write_text(text + "\n")


def run(tmp, previous, at, **state):
    return v.collect("m", previous, proc=machine(tmp / "proc", **state), groups=tmp / "groups", now_ms=at, synchronized=lambda: True)


def test_first_run_is_unknown_then_measured(tmp_path):
    first = run(tmp_path, None, T)
    assert v.valid(first) and first["points"] == [[T, None, 90.87, 4_096_000, None, None]]
    second = run(tmp_path, first, T + 5 * MIN, busy=300, idle=1100, rx=301_000, tx=30_500)
    assert second["points"][-1] == [T + 5 * MIN, 75.0, 90.87, 4_096_000, 1000, 100]
    assert len(second["points"]) == 2 and v.valid(second)


@pytest.mark.parametrize("gap,state", [(5 * MIN, {"boot": 1_798_000_500}), (40 * MIN, {}), (1000, {}), (5 * MIN, {"busy": 0, "idle": 900})])
def test_reboot_gap_or_counter_reset_is_unknown(tmp_path, gap, state):
    first = run(tmp_path, None, T)
    point = run(tmp_path, first, T + gap, **{"busy": 300, "idle": 1100, **state})["points"][-1]
    assert point[1] is None


def test_history_is_bounded_to_a_day(tmp_path):
    doc = run(tmp_path, None, T)
    doc["points"] = [[T - k * 5 * MIN, 1.0, 1.0, 1, 0, 0] for k in range(288, -1, -1)]
    later = run(tmp_path, doc, T + 5 * MIN)
    assert len(later["points"]) == 289 and later["points"][0][0] == T - 287 * 5 * MIN and v.valid(later)


def test_services(tmp_path):
    group(tmp_path / "groups", "cat-market-tape")
    group(tmp_path / "groups", "cat-trials", populated=0)
    first = run(tmp_path, None, T)
    rows = {row["unit"]: row for row in run(tmp_path, first, T + 5 * MIN)["services"]}
    assert rows["cat-market-tape"] == {"unit": "cat-market-tape", "continuous": True, "running": True, "down_since_ms": None,
                                       "own_bytes": 300, "total_bytes": 1000, "limit_bytes": 2000, "oom_kills": 1}
    assert rows["cat-trials"]["down_since_ms"] == T and not rows["cat-trials"]["running"]
    assert rows["cat-mdl-paper-tick"]["down_since_ms"] is None  # passage horaire : son absence est normale
    assert "cpu" not in json.dumps(list(rows.values()))  # essai en aveugle


def test_bad_previous_restarts_history(tmp_path):
    path = tmp_path / "x.json"
    for text in ("", "{", json.dumps({"schema": "cat.host-vitals/1"}), " " * (v.MAX_BYTES + 1)):
        path.write_text(text)
        assert v.load(path, "m") is None
    v.write(run(tmp_path, None, T), path)
    assert v.load(path, "m") and v.load(path, "autre") is None


def test_pressure_absent():
    assert v.pressure("") is None


def test_reader(tmp_path, monkeypatch):
    monkeypatch.delenv(reader.PATH_ENV, raising=False)
    assert reader.read_vitals(T)[1] == "HOST_VITALS_NOT_CONFIGURED"
    path = tmp_path / "m-vitals.json"
    monkeypatch.setenv(reader.PATH_ENV, str(path))
    assert reader.read_vitals(T)[1] == "HOST_VITALS_MISSING"
    path.write_text("{}")
    assert reader.read_vitals(T)[1] == "HOST_VITALS_INVALID"
    v.write(run(tmp_path, None, T), path)
    doc, error = reader.read_vitals(T + MIN)
    assert error is None and not doc["stale"] and "counters" not in doc
    assert reader.read_vitals(T + 16 * MIN)[0]["stale"]
    assert reader.read_vitals(T - 2 * MIN)[1] == "HOST_VITALS_FUTURE"
