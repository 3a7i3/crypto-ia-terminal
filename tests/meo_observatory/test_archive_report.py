"""Archive bounds (A09), daily report (A10), sampler end to end (A13 partial), CLI."""
import gzip
import json

import pytest

from observability.meo_observatory import archive as arc
from observability.meo_observatory import report as rep
from observability.meo_observatory import sampler
from observability.meo_observatory import source as src
from observability.meo_observatory.__main__ import main
from observability.meo_observatory.timing import Observatory
from tests.meo_observatory.helpers import hist_doc

DAY0 = 1_765_929_600_000          # 2025-12-17 00:00:00 UTC


def record(minute, nature="SYNTHETIC"):
    o = Observatory(src.HISTORICAL, nature)
    o.ingest(src.classify(hist_doc(minute + 500), src.HISTORICAL), minute + 600, 0)
    return o.record()


def ledger(base):
    return [json.loads(x) for x in (base / "ledger.jsonl").read_text().splitlines()]


def test_days_are_sealed_deterministically_and_purged_after_seven(tmp_path):
    a = arc.Archive(tmp_path, clock_ms=lambda: 0).open()
    for d in range(10):
        assert a.append(record(DAY0 + d * 86_400_000))
    names = sorted(p.name for p in (tmp_path / "minutes").iterdir())
    assert names[-1] == "20251226.jsonl"
    assert names[0] == "20251219.jsonl.gz" and len(names) == 8       # 7 sealed days + open day
    events = [e["event"] for e in ledger(tmp_path)]
    assert events.count("SEALED") == 9 and events.count("PURGED") == 2
    sealed = (tmp_path / "minutes" / "20251225.jsonl.gz").read_bytes()
    assert sealed == arc.gzip_bytes(gzip.decompress(sealed))           # mtime 0: same bytes on replay
    a.close()


def test_a09_cap_purges_oldest_then_saturates_visibly(tmp_path):
    a = arc.Archive(tmp_path, clock_ms=lambda: 0).open()
    for d in range(3):
        a.append(record(DAY0 + d * 86_400_000))
    a.cap = a.used_bytes() + 500                     # the next day cannot fit without purging
    a.append(record(DAY0 + 3 * 86_400_000))
    assert "PURGED_CAP" in [e["event"] for e in ledger(tmp_path)]
    assert a.used_bytes() <= a.cap
    stored = sum(a.append(record(DAY0 + 3 * 86_400_000 + k * 60_000)) for k in range(1, 50))
    assert a.state == "SATURATED" and a.dropped == 49 - stored and a.dropped > 0
    assert a.used_bytes() <= a.cap
    a.close()


def test_duplicate_minute_and_partial_line_recovery(tmp_path):
    a = arc.Archive(tmp_path, clock_ms=lambda: 0).open()
    assert a.append(record(DAY0)) and not a.append(record(DAY0))
    assert a.duplicates == 1
    a.close()
    with open(tmp_path / "minutes" / "20251217.jsonl", "ab") as f:
        f.write(b'{"schema":"meo-obs')                                    # crash in the middle of a line
    b = arc.Archive(tmp_path, clock_ms=lambda: 0).open()
    assert (tmp_path / "minutes" / "20251217.jsonl").read_bytes().endswith(b"}\n")
    assert ledger(tmp_path)[-1]["event"] == "TRUNCATED_PARTIAL_LINE"
    assert b.last_minute == DAY0 and not b.append(record(DAY0))
    with pytest.raises(SystemExit):
        arc.Archive(tmp_path).open()                                       # second writer refused
    b.close()


def test_a10_report_lists_missing_minutes_and_never_fills_them():
    recs = [record(DAY0 + k * 60_000) for k in range(1440) if not 600 <= k < 630]
    r = rep.build("20251217", recs)
    assert r["minutes"]["recorded"] == 1410
    assert r["minutes"]["not_recorded"] == [{"from": "10:00", "to": "10:29", "minutes": 30,
                                            "cause": "NOT_RECORDED_CAUSE_UNKNOWN"}]
    assert r["decision_use"] is False and r["venues"]["okx"]["breaks"] is None
    md = rep.markdown(r)
    assert "1410 / 1440" in md and "10:00–10:29 (30)" in md and "pas une latence réseau" in md
    with pytest.raises(ValueError):
        rep.build("20251217", recs[:2] + [record(DAY0 + 2 * 60_000, "OBSERVATION")])      # MIXED_NATURE
    with pytest.raises(ValueError):
        rep.build("20251217", recs[:2] + recs[:1])


def test_sampler_end_to_end_and_cli_report(tmp_path):
    books = tmp_path / "books.json"
    books.write_bytes(hist_doc(DAY0 + 500))
    clock = {"wall": DAY0 + 600}

    def tick(_seconds):
        clock["wall"] += 20_000                     # each period is 20 s of wall time: minutes close quickly
        books.write_bytes(hist_doc(clock["wall"] - 100))

    base = tmp_path / "obs"
    assert sampler.run(books, src.HISTORICAL, base, "SYNTHETIC", seconds=12, period=0.0,
                       wall_ms=lambda: clock["wall"], mono_ms=lambda: clock["wall"], sleep=tick) == 0
    cur = json.loads((base / "current.json").read_text())
    assert cur["lock_guarantee"] == "NONE" and cur["process"]["stopping"] is True
    lines = (base / "minutes" / "20251217.jsonl").read_text().splitlines()
    # reads at 0.6, 20.6 … 220.6 s: minutes 0–3 touched, minute 3 still open at stop -> abandoned
    assert len(lines) == 3
    assert json.loads(lines[1])["reads"] == {"attempted": 3, "clock_regressions": 0, "clock_steps": 0,
                                              "states": {"OK": 3}}
    assert cur["process"]["abandoned_minute_start_ms"] == DAY0 + 180_000
    assert main(["report", "--base", str(base), "--day", "20251217"]) == 0
    md = (base / "reports" / "20251217.md").read_text()
    assert "Minutes enregistrées : **3 / 1440**" in md
    assert main(["report", "--base", str(base), "--day", "20251201"]) == 3
