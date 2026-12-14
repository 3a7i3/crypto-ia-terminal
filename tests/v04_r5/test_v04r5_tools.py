"""V04-R5 · tests des outils hors ligne (sonde /proc, garde attribuée, audit d'instantanés, banc CPU)."""
import json

import pytest

from research.v04_r5 import cpu_bench, events_audit, guard, proc_probe, snapshot_audit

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


def _hist(rows):
    return events_audit.historic_counter([{"load": r["load1"], "links": {"l": "OK"}} for r in rows])


def test_proposed_policy_names_top_measured_consumer_not_a_cause():
    """Séquence SYNTHÉTIQUE. La politique proposée nomme le plus gros consommateur mesuré ; ce n'est pas
    une attribution causale (contre-revue, point 3)."""
    loads = [3.1, 3.3, 3.6, 3.8, 4.0, 4.2, 4.4, 4.64]
    rows = [_row(load, 0.88, other=2.5) for load in loads]
    assert _hist(rows)["stopped_at"] == 7
    r = guard.evaluate(rows, BUDGET)
    assert r["action"] == "STOP_CANDIDATE" and r["stopped_at_index"] == 7
    assert r["stop_reasons"] == ["HOST_PRESSURE"] and r["stop_top_consumers"] == ["other"]
    assert r["attributed"] is True


def test_same_raw_load_means_different_things_on_different_core_counts():
    rows8 = [_row(4.64, 0.88, cpu=8)] * 8
    assert _hist(rows8)["stopped_at"] == 7                       # la règle historique s'arrête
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


# --- snapshot_audit (politiques nommées, révision A-R1) ----------------------------------------

REF = '["book/1","okx","BTC/USDT:USDT","' + "a" * 32 + '",1,1,null]'


def _ok(received, exchange=None, ref=REF):
    return {"status": "ok", "received_ms": received, "exchange_ms": exchange, "bid": 1.0, "ask": 1.1,
            "spread_bp": 5.0, "buy": 1.0, "sell": 1.0, "book_ref": ref}


def test_r4_policy_matches_reviewer_counterexamples():
    """Contre-revue point 2 : reçu 7 000 ou 10 001, référence 10 000 → plus jamais OK tous les deux."""
    d = snapshot_audit.derive_r4
    assert d(_ok(7000), "BTC", "okx", 10_000, 10_000) == "stale"
    assert d(_ok(10_001), "BTC", "okx", 10_000, 10_001) == "future"
    assert d(_ok(9000, exchange=7999), "BTC", "okx", 10_000, 10_000) == "stale"      # horloge source
    assert d(_ok(9000, exchange=9001), "BTC", "okx", 10_000, 10_000) == "future"
    assert d(_ok(9000), "BTC", "okx", 10_000, 10_000) == "ok"
    assert d(_ok(9000, ref=None), "BTC", "okx", 10_000, 10_000) == "unverified"
    assert d(_ok(9000), "BTC", "okx", 10_000, None) == "AGE_UNKNOWN"                # âge non recalculable


def test_main_ui_policy_shows_prices_of_a_stale_book():
    d = snapshot_audit.derive_main_ui
    assert d(_ok(1000), "BTC", "okx", 0, 30_000) == "depth_masked_prices_shown"
    assert d(_ok(50_000), "BTC", "okx", 0, 30_000) == "shown"                        # futur ramené à 0 s


def test_audit_never_crashes_on_event_lines_and_keeps_unknown_age():
    lines = ['[0,1,"start"]\n', json.dumps({"published_ms": 5, "assets": {"BTC": {"okx": _ok(4)}}}) + "\n",
             json.dumps({"captured_ms": 10_000, "http_status": 200,
                         "body": {"published_ms": 9_999, "assets": {"BTC": {"okx": _ok(9_500)}}}}) + "\n",
             json.dumps({"captured_ms": 10_000, "http_status": 503, "body": None}) + "\n"]
    r = snapshot_audit.audit(lines)
    assert r["malformed_lines"] == 1
    assert r["pairs"]["BTC/okx"] == {"AGE_UNKNOWN": 1, "ok": 1}
    assert r["http_status"] == {"200": 1, "503": 1, "raw": 1}


def test_r4_mirror_matches_candidate_health_when_available():
    """Test différentiel contre health.py du candidat, s'il est fourni localement (V04_HEALTH_DIR).
    Ignoré en CI : le code du laboratoire n'est pas versionné dans le dépôt."""
    import os
    import sys
    folder = os.environ.get("V04_HEALTH_DIR")
    if not folder:
        pytest.skip("V04_HEALTH_DIR non défini")
    sys.path.insert(0, folder)
    try:
        import health
    finally:
        sys.path.remove(folder)
    rows = [None, {"status": "TimeoutError"}, {"status": "bad name"}, _ok(7000), _ok(10_001), _ok(9000),
            _ok(9000, 7999), _ok(9000, 9001), _ok(9000, 0), _ok(9000, ref=None), _ok(True),
            dict(_ok(9000), bid=2.0), dict(_ok(9000), buy=-1.0), dict(_ok(9000), sell=None)]
    for row in rows:
        expected = health._row(row, "BTC", "okx", 10_000, 10_000)["status"]
        assert snapshot_audit.derive_r4(row, "BTC", "okx", 10_000, 10_000) == expected, row


# --- cpu_bench ----------------------------------------------------------------------------------

def test_queue_model_is_monotonic_in_utilisation():
    low = cpu_bench.lindley_late_fraction(0.001, 500, late_s=0.05, n=20_000)
    high = cpu_bench.lindley_late_fraction(0.001, 990, late_s=0.05, n=20_000)
    assert low["late_fraction"] <= high["late_fraction"]
    assert low["utilisation"] == 0.5
