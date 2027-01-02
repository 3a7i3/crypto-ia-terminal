"""SYS-TRIALS-02 L1 : le publicateur ne rend jamais de verdict et ne déduit un arrêt que d'une preuve."""

import importlib.util
import json
import os
import sqlite3
import sys
import types
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "research/experiments/publish_trials.py"
DUE = 1_799_020_800_000  # 2027-01-04T00:00:00Z
M = 60_000
DAY = 1440 * M


@pytest.fixture
def pub(monkeypatch, tmp_path):
    watch = types.SimpleNamespace(DAY=DAY, ROOT=tmp_path, M=M, now=lambda: DUE)
    monkeypatch.setitem(sys.modules, "watch08", watch)
    monkeypatch.setitem(sys.modules, "progress08", types.SimpleNamespace(status=None))
    spec = importlib.util.spec_from_file_location("publish_trials_l1", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sqlite3.connect(tmp_path / "hist.db").close()
    return module


def check8(monkeypatch, good):
    results = {i: {"passed": i < good} for i in range(7)}
    monkeypatch.setitem(
        sys.modules,
        "check8",
        types.SimpleNamespace(DISK=None, verify=lambda *_: results),
    )


def test_j8_waits_before_its_date(pub):
    out = pub.retention(DUE - 1)
    assert (out["phase"], out["proof"]) == ("waiting", None)


@pytest.mark.parametrize("good", [0, 6, 7])
def test_j8_never_passes_by_itself(pub, monkeypatch, good):
    check8(monkeypatch, good)
    for t in (DUE, DUE + 30 * DAY):
        out = pub.retention(t)
        assert out["phase"] == "review"
        assert out["evidence"][0] == f"{good} actifs sur 7 vérifiés à J+8."


@pytest.mark.parametrize(
    "code,service,phase",
    [
        (0, "active", "running"),
        (3, "inactive", "stale"),
        (4, None, "stale"),
        (1, None, "stale"),
    ],
)
def test_micro_says_stopped_only_when_systemd_does(
    pub, monkeypatch, tmp_path, code, service, phase
):
    start = DUE - 5 * 60 * M
    for name, at in (("plan.json", start), ("1.json", DUE - 10 * M)):
        (tmp_path / name).write_text("{}")
        os.utime(tmp_path / name, ns=(at * 1_000_000,) * 2)
    monkeypatch.setattr(pub, "Path", lambda _: tmp_path)
    monkeypatch.setattr(
        pub.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=code)
    )
    out = pub.micro(DUE)
    assert (out["phase"], out.get("service")) == (phase, service)


def test_no_row_is_published_as_passed_or_failed(pub, monkeypatch):
    check8(monkeypatch, 7)
    doc = pub.build()
    assert {r["phase"] for r in doc["rows"]}.isdisjoint({"passed", "failed"})
    json.dumps(doc, allow_nan=False)
