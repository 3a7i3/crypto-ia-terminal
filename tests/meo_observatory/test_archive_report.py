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
    a.budget["data"] = a.data_bytes() + 500          # the next day cannot fit without purging
    a.append(record(DAY0 + 3 * 86_400_000))
    assert "PURGED_CAP" in [e["event"] for e in ledger(tmp_path)]
    assert a.data_bytes() <= a.budget["data"]
    stored = sum(a.append(record(DAY0 + 3 * 86_400_000 + k * 60_000)) for k in range(1, 50))
    assert a.state == "SATURATED" and a.saturation == "DATA_BUDGET" and a.dropped == 49 - stored > 0
    assert a.data_bytes() <= a.budget["data"]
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


def test_gpt_i1_04_global_cap_holds_with_minutes_reports_and_ledger(tmp_path):
    from observability.meo_observatory.__main__ import write_report
    a = arc.Archive(tmp_path, cap_bytes=28_000, clock_ms=lambda: 0).open()
    stored = [a.append(record(DAY0 + k * 60_000)) for k in range(3)]
    rc = write_report(tmp_path, "20251217", cap_bytes=28_000)
    assert a.used_bytes() <= 28_000                     # GPT reproduced 37 024 > 28 000 at 55c8496
    if not all(stored):
        assert a.status()["state"] == "SATURATED" and a.dropped == stored.count(False)
    if rc != 0:
        assert not list((tmp_path / "reports").iterdir())
    a.close()


def test_report_budget_counts_existing_and_replaced_files(tmp_path):
    cap = 64 * 1024                                     # reports budget = 8 192 bytes
    assert arc.write_report_files(tmp_path, "d", {"20251217.json": b"x" * 3_000, "20251217.md": b"y" * 1_000}, cap)
    assert arc.write_report_files(tmp_path, "d", {"20251218.json": b"x" * 3_000}, cap)
    assert not arc.write_report_files(tmp_path, "d", {"20251219.json": b"x" * 3_000}, cap)
    assert arc.dir_bytes(tmp_path / "reports") <= arc.budgets(cap)["reports"]
    assert not (tmp_path / "reports" / "20251219.json").exists()


def test_report_cli_refuses_beyond_its_budget_and_writes_nothing(tmp_path):
    a = arc.Archive(tmp_path, clock_ms=lambda: 0).open()
    for k in range(3):
        a.append(record(DAY0 + k * 60_000))
    a.close()
    assert main(["report", "--base", str(tmp_path), "--day", "20251217", "--cap-mib", "1"]) == 0
    big = tmp_path / "reports" / "20251101.json"
    big.write_bytes(b"x" * (arc.budgets(1024 * 1024)["reports"] - 100))
    assert main(["report", "--base", str(tmp_path), "--day", "20251217", "--cap-mib", "1"]) == 3


def test_seal_that_does_not_fit_keeps_the_raw_day_and_saturates(tmp_path):
    t = {"now": 0}
    a = arc.Archive(tmp_path, clock_ms=lambda: t["now"]).open()
    for k in range(5):
        a.append(record(DAY0 + k * 60_000))
    a.budget["data"] = a.data_bytes() + 200             # no room for the gzip copy next to the raw day
    t["now"] = 1
    a.append(record(DAY0 + 86_400_000))
    assert (tmp_path / "minutes" / "20251217.jsonl").exists()
    assert not list((tmp_path / "minutes").glob("*.gz")) and not list((tmp_path / "minutes").glob(".*.tmp"))
    assert a.state == "SATURATED" and a.saturation in ("SEAL_BUDGET", "DATA_BUDGET")
    assert a.data_bytes() <= a.budget["data"]
    a.budget["data"] = 10**9                            # room again, but the retry waits an hour
    a.append(record(DAY0 + 86_400_000 + 60_000))
    assert not list((tmp_path / "minutes").glob("*.gz"))
    t["now"] = arc.SEAL_RETRY_MS + 2
    a.append(record(DAY0 + 86_400_000 + 120_000))
    assert (tmp_path / "minutes" / "20251217.jsonl.gz").exists()
    assert [json.loads(x)["minute_start_ms"] for x in arc.iter_lines(tmp_path / "minutes" / "20251217.jsonl.gz")] \
        == [DAY0 + k * 60_000 for k in range(5)]
    a.close()


def test_ledger_budget_blocks_purges_instead_of_losing_their_trace(tmp_path):
    a = arc.Archive(tmp_path, clock_ms=lambda: 0).open()
    for d in range(3):
        a.append(record(DAY0 + d * 86_400_000))
    a.budget["ledger"] = a.ledger.stat().st_size        # ledger full
    a.minute_days = 0                                   # everything sealed is now beyond retention
    a.append(record(DAY0 + 3 * 86_400_000))
    assert len(list((tmp_path / "minutes").glob("*.gz"))) == 2      # nothing deleted without trace
    assert a.state == "SATURATED" and a.saturation == "LEDGER_BUDGET" and a.unlogged >= 1
    a.close()


def test_gpt_i1_03_report_reads_one_record_at_a_time(tmp_path):
    from observability.meo_observatory.__main__ import load_day
    a = arc.Archive(tmp_path, clock_ms=lambda: 0).open()
    for k in range(3):
        a.append(record(DAY0 + k * 60_000))
    a.close()
    it = load_day(tmp_path, "20251217")
    assert iter(it) is it                               # a generator, not a list
    assert rep.build("20251217", it)["minutes"]["recorded"] == 3
