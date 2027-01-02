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
ASSETS = ("ADA", "BTC", "DOGE", "ETH", "LINK", "SOL", "XRP")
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
    """``good`` : premiers actifs vérifiés. Rend la liste des relectures faites."""
    reads = []
    stub = types.SimpleNamespace(DISK=None, ASSETS=ASSETS, good=good)

    def verify(_db, _disk, t):
        reads.extend((a, t) for a in stub.ASSETS)
        return {
            a: {
                "passed": ASSETS.index(a) < stub.good,
                "replayed": 21,
                "present": 0 if ASSETS.index(a) < stub.good else 21,
                "failed": 0,
            }
            for a in stub.ASSETS
        }

    stub.verify = verify
    monkeypatch.setitem(sys.modules, "check8", stub)
    return stub, reads


def passes(pub, start, count):
    return [pub.retention(start + i * 30_000) for i in range(count)]


def test_j8_waits_before_its_date(pub):
    out = pub.retention(DUE - 1)
    assert (out["phase"], out["proof"]) == ("waiting", None)


@pytest.mark.parametrize("good", [0, 6, 7])
def test_j8_never_passes_by_itself(pub, monkeypatch, good):
    check8(monkeypatch, good)
    for start in (DUE, DUE + 30 * DAY):
        out = passes(pub, start, 7)[-1]
        assert out["phase"] == "review"
        assert out["evidence"][0] == f"{good} actifs sur 7 vérifiés à J+8."
        assert out["evidence"][-1] == "Verdict humain attendu."


def test_j8_reads_one_asset_per_pass_then_never_again(pub, monkeypatch):
    _, reads = check8(monkeypatch, 7)
    first = passes(pub, DUE, 7)
    assert [a for a, _ in reads] == list(ASSETS)
    assert [r["phase"] for r in first] == ["running"] * 6 + ["review"]
    assert first[0]["evidence"][0] == "Relecture en cours, actifs lus : 1 sur 7."
    later = passes(pub, DUE + DAY, 200)[-1]
    assert len(reads) == 7
    # La preuve garde l'heure de la lecture, jamais celle du passage.
    assert later["proof"] == first[-1]["proof"] == DUE + 6 * 30_000


def test_j8_retries_only_what_failed_and_once_an_hour(pub, monkeypatch):
    stub, reads = check8(monkeypatch, 5)
    passes(pub, DUE, 7)
    del reads[:]
    passes(pub, DUE + 7 * 30_000, 100)
    assert reads == []
    stub.good = 7
    out = passes(pub, DUE + 65 * M, 10)[-1]
    assert sorted(a for a, _ in reads) == list(ASSETS[5:])
    assert out["evidence"][0] == "7 actifs sur 7 vérifiés à J+8."


def test_j8_keeps_trying_after_an_unreadable_archive(pub, monkeypatch):
    stub, reads = check8(monkeypatch, 7)
    good, stub.verify = stub.verify, lambda *_: 1 / 0
    with pytest.raises(ZeroDivisionError):
        pub.retention(DUE)
    stub.verify = good
    assert passes(pub, DUE + M, 7)[-1]["phase"] == "review"
    assert len(reads) == 7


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
