"""V04-R5 · tests des outils hors ligne (sonde /proc, garde attribuée, audit d'instantanés, banc CPU)."""
import json

import pytest

from research.v04_r5 import cpu_bench, guard, proc_probe, snapshot_audit

STAT_A = "cpu  1000 0 500 8000 400 0 100 0 0 0\ncpu0 1 1 1 1\n"
STAT_B = "cpu  1600 0 700 8300 500 0 100 0 0 0\n"      # +800 occupé, +1200 total


def _pid_stat(utime, stime, threads=3, name="python3 (x) y"):
    fields = ["S"] + ["0"] * 10 + [str(utime), str(stime)] + ["0"] * 4 + [str(threads)] + ["0"] * 30
    return f"4242 ({name}) " + " ".join(fields)


# --- proc_probe ---------------------------------------------------------------------------------

def test_parse_pid_stat_survives_parentheses_in_name():
    t = proc_probe.parse_pid_stat(_pid_stat(120, 30, threads=7), "VmRSS:\t  51200 kB\n")
    assert (t.cpu_s, t.threads, t.rss_kib) == (150 / proc_probe.CLK_TCK, 7, 51200)


def test_cgroup_reading_counts_children():
    t = proc_probe.parse_cgroup("usage_usec 8800000\nuser_usec 1\n", "104857600\n")
    assert (t.cpu_s, t.rss_kib) == (8.8, 102400)


def test_parse_loadavg_and_host_stat():
    assert proc_probe.parse_loadavg("4.64 3.90 2.10 5/812 9999\n") == (4.64, 3.90, 2.10, 5, 812)
    h = proc_probe.parse_host_stat(STAT_A)
    assert (h.busy_ticks, h.total_ticks) == (1600, 10000)


def test_attribution_splits_host_into_labels_and_other():
    a, b = proc_probe.parse_host_stat(STAT_A), proc_probe.parse_host_stat(STAT_B)
    prev = {"prod": proc_probe.ProcTimes(1.0, None, 1), "cand": proc_probe.ProcTimes(1.0, None, 1)}
    cur = {"prod": proc_probe.ProcTimes(3.0, None, 1), "cand": proc_probe.ProcTimes(4.0, None, 1)}
    r = proc_probe.attribute(a, b, prev, cur, cpu_count=4, elapsed_s=10.0)
    assert r["host_busy_cores"] == pytest.approx(800 / 1200 * 4)
    assert r["labels_cores"] == {"prod": pytest.approx(0.2), "cand": pytest.approx(0.3)}
    assert r["other_cores"] == pytest.approx(800 / 1200 * 4 - 0.5)


def test_vanished_or_restarted_process_is_unknown_not_zero():
    a, b = proc_probe.parse_host_stat(STAT_A), proc_probe.parse_host_stat(STAT_B)
    prev = {"cand": proc_probe.ProcTimes(5.0, None, 1), "gone": proc_probe.ProcTimes(0.01, None, 1)}
    cur = {"cand": proc_probe.ProcTimes(0.2, None, 1), "gone": None}     # compteur revenu en arrière = relance
    r = proc_probe.attribute(a, b, prev, cur, cpu_count=4, elapsed_s=10.0)
    assert r["labels_cores"] == {"cand": None, "gone": None}
    assert r["other_cores"] is None


def test_sample_on_fake_proc_is_bounded_and_read_only(tmp_path):
    (tmp_path / "42").mkdir()
    stats = iter([STAT_A, STAT_B, STAT_B])
    pid_stats = iter([_pid_stat(10, 0), _pid_stat(60, 0)])

    class FakeProc:
        def __truediv__(self, name):
            return FakePath(name)

    class FakePath:
        def __init__(self, *parts):
            self.parts = parts

        def __truediv__(self, name):
            return FakePath(*self.parts, name)

        def read_text(self):
            if self.parts == ("stat",):
                return next(stats)
            if self.parts == ("loadavg",):
                return "4.64 3.0 2.0 3/100 1\n"
            if self.parts == ("42", "stat"):
                return next(pid_stats)
            raise OSError
    clock = iter([0.0, 5.0])
    rows = list(proc_probe.sample({"cand": 42}, 5.0, 1, proc=FakeProc(), sleep=lambda s: None,
                                  monotonic=lambda: next(clock), wall=lambda: 1.0, cpu_count=lambda: 4))
    assert len(rows) == 1
    row = rows[0]
    assert row["load1_per_core"] == pytest.approx(1.16)
    assert row["labels_cores"]["cand"] == pytest.approx(50 / proc_probe.CLK_TCK / 5.0)
    assert row["rss_kib"] == {"cand": None}
    with pytest.raises(ValueError):
        list(proc_probe.sample({}, 0.1, 1, proc=FakeProc()))


# --- guard --------------------------------------------------------------------------------------

BUDGET = guard.Budget(candidate_label="cand", candidate_max_cores=1.0, host_max_load_per_core=0.75)


def _row(load1, cand, other=0.5, cpu=4, prod_ok=True):
    return {"cpu_count": cpu, "load1": load1, "labels_cores": {"cand": cand, "prod": 0.3},
            "other_cores": other, "production_ok": prod_ok}


def test_r5_like_sequence_stops_with_named_cause():
    """Séquence SYNTHÉTIQUE inspirée de #690 (charge 3,1→4,64, candidat ≈0,88 cœur) ; sur 4 cœurs, l'arrêt
    nomme « other » comme plus gros consommateur au lieu de « origine non attribuée »."""
    loads = [3.1, 3.3, 3.6, 3.8, 4.0, 4.2, 4.4, 4.64]
    rows = [_row(load, 0.88, other=2.5) for load in loads]
    assert guard.legacy_r5_rule(rows) == 7
    r = guard.evaluate(rows, BUDGET)
    assert r["action"] == "STOP_CANDIDATE" and r["stopped_at_index"] == 7
    assert r["stop_reasons"] == ["HOST_PRESSURE"] and r["stop_top_consumers"] == ["other"]
    assert r["attributed"] is True


def test_same_raw_load_means_different_things_on_different_core_counts():
    rows8 = [_row(4.64, 0.88, cpu=8)] * 8
    assert guard.legacy_r5_rule(rows8) == 7                     # l'ancienne règle s'arrête
    assert guard.evaluate(rows8, BUDGET)["action"] == "CONTINUE"  # 0,58 par cœur < 0,75


def test_candidate_over_budget_and_unmeasured_count_as_breach():
    r = guard.evaluate([_row(1.0, 1.4)] * 8, BUDGET)
    assert r["stop_reasons"] == ["CANDIDATE_OVER_BUDGET"]
    r = guard.evaluate([_row(1.0, None)] * 8, BUDGET)
    assert r["stop_reasons"] == ["CANDIDATE_UNMEASURED"] and r["attributed"] is False


def test_production_degradation_stops_immediately_and_ok_resets_streak():
    rows = [_row(3.5, 0.9)] * 7 + [_row(1.0, 0.5)] + [_row(3.5, 0.9)] * 7
    assert guard.evaluate(rows, BUDGET)["action"] == "CONTINUE"
    r = guard.evaluate([_row(1.0, 0.5), _row(1.0, 0.5, prod_ok=False)], BUDGET)
    assert r["stopped_at_index"] == 1 and r["stop_reasons"] == ["PRODUCTION_DEGRADED"]


def test_there_is_no_restart_action():
    assert "RESTART" not in json.dumps(guard.REASONS)
    assert {guard.evaluate([_row(9, 2)] * 8, BUDGET)["action"]} <= {"STOP_CANDIDATE", "CONTINUE"}


# --- snapshot_audit -----------------------------------------------------------------------------

def _doc(t, mexc_age=100, binance="ExchangeNotAvailable", http=200):
    def ok(age):
        return {"status": "ok", "received_ms": t - age, "buy": 1.0, "sell": 1.0}
    body = {"published_ms": t, "assets": {"BTC": {"okx": ok(50), "mexc": ok(mexc_age),
                                                  "binanceusdm": {"status": binance}}}}
    return json.dumps({"captured_ms": t, "http_status": http, "body": body if http == 200 else None}) + "\n"


def test_audit_separates_http_availability_from_data_validity_and_counts_episodes():
    lines = [_doc(t) for t in range(0, 60_000, 1000)]                      # préchauffage exclu
    lines += [_doc(60_000 + i * 1000, mexc_age=30_000 if 10 <= i < 20 or 40 <= i < 45 else 100)
              for i in range(60)]
    lines += [_doc(120_000, http=503)]
    r = snapshot_audit.audit(lines)
    assert r["http_status"] == {"200": 120, "503": 1}
    assert r["records_after_warmup"] == 61
    assert r["never_ok_pairs"] == ["BTC/binanceusdm"]
    assert r["global_full_universe"] == {"NOT_OK": 61}                    # inatteignable avec Binance
    assert r["global_without_never_ok_pairs"] == {"OK": 45, "NOT_OK": 16}
    mexc = r["pairs"]["BTC/mexc"]
    assert mexc["samples"]["STALE"] == 15                                   # 15 répétitions…
    assert mexc["episodes"]["STALE"]["count"] == 2                          # …en 2 épisodes
    assert mexc["episodes"]["STALE"]["longest_ms"] == 9000
    assert r["pairs"]["BTC/okx"]["samples"]["UNREADABLE"] == 1
    assert r["universe_size"] == 3


def test_ok_without_parseable_age_is_never_fresh():
    assert snapshot_audit.derive({"status": "ok", "buy": 1, "sell": 1}, 1000, 10_000) == "STALE"
    assert snapshot_audit.derive({"status": "ok", "received_ms": 999, "buy": None, "sell": 1}, 1000, 10_000) == "NO_DEPTH"
    assert snapshot_audit.derive(None, 1000, 10_000) == "MISSING"


# --- cpu_bench ----------------------------------------------------------------------------------

def test_queue_model_is_monotonic_in_utilisation():
    low = cpu_bench.lindley_late_fraction(0.001, 500, late_s=0.05, n=20_000)
    high = cpu_bench.lindley_late_fraction(0.001, 990, late_s=0.05, n=20_000)
    assert low["late_fraction"] <= high["late_fraction"]
    assert low["utilisation"] == 0.5
