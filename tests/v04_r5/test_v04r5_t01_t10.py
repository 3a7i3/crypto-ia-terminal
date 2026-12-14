"""Mandat A §A4 · tests T01 à T10 sur l'analyseur `research.v04_r5.events_audit`.

Toutes les entrées sont SYNTHÉTIQUES. Le compteur reproduit la logique décrite par la contre-revue pour le
pilote R5 (lien dégradé OU charge > 3,0 strict, huit contrôles consécutifs) ; run.py historique (9e710b93…)
n'a pas été lu, la reproduction n'est donc pas vérifiée octet pour octet.
"""
import json

from research.v04_r5.events_audit import Event, analyse, audit_bytes, historic_counter, parse

OK7 = {f"l{i}": "OK" for i in range(7)}
ONE_LATE = {**OK7, "l6": "LATE"}


def chk(load, links=OK7):
    return {"load": load, "links": links}


def ev(seq):
    return [Event(i + 1, float(t), kind, data) for i, (t, kind, data) in enumerate(seq)]


def test_t01_seven_high_one_normal_seven_high_never_stops():
    checks = [chk(4.0)] * 7 + [chk(1.0)] + [chk(4.0)] * 7
    assert historic_counter(checks)["stopped_at"] is None


def test_t02_eight_high_with_seven_healthy_links_triggers_at_eighth_cause_unknown():
    r = historic_counter([chk(3.5 + i / 10) for i in range(8)])
    assert r == {"stopped_at": 7, "trigger": {"load": 8}, "cause": "UNKNOWN"}


def test_t03_exactly_threshold_link_and_combination():
    assert historic_counter([chk(3.0)] * 8)["stopped_at"] is None                    # borne stricte
    link = historic_counter([chk(3.0, ONE_LATE)] * 8)
    assert link["stopped_at"] == 7 and link["trigger"] == {"link": 8}
    both = historic_counter([chk(3.01, ONE_LATE)] * 8)
    assert both["trigger"] == {"load+link": 8}


def test_t04_stale_for_100_reads_then_ok_is_one_episode():
    seq = [(0, "start", {}), (0, "transition", {"pair": "DOGE/mexc", "state": "stale"})]
    seq += [(1 + i, "sample", {"http": 200, "health": "LATE"}) for i in range(100)]
    seq += [(101, "transition", {"pair": "DOGE/mexc", "state": "ok"}), (101, "sample", {"http": 200, "health": "OK"}),
            (102, "complete", {})]
    r = analyse(ev(seq), [], warmup_s=0)
    p = r["pairs"]["None|DOGE/mexc"]
    assert p["observations"] == {"ok": 1, "stale": 100}
    assert p["episodes"] == {"ok": 1, "stale": 1} and p["open_or_censored"] == 0


def _r51c_lines(n=5, end=True):
    lines = [[0.5, "begin", 1.0]]
    lines += [[1.0 + i, "pub", {"BTC/okx": ["ok", 100, 200], "BTC/binanceusdm": ["ExchangeNotAvailable", None, None]}]
              for i in range(n)]
    if end:
        lines.append([n + 2.0, "end", {}])
    return ("\n".join(json.dumps(x) for x in lines) + "\n").encode()


def test_t05_truncated_or_no_complete_is_incomplete_and_keeps_proven_counters():
    data = _r51c_lines(end=False)
    r = audit_bytes(data[:-15], "r51c", warmup_s=0)["result"]                        # dernière ligne coupée
    assert r["bounds"]["status"] == "INCOMPLETE" and r["verdicts"]["endurance"] == "NOT_QUALIFIED"
    assert {a["kind"] for a in r["anomalies"]} >= {"malformed", "truncated_last_line"}
    assert r["samples"]["total"] == 4                                                # prouvés seulement
    r = audit_bytes(_r51c_lines(end=False), "r51c", warmup_s=0)["result"]
    assert r["bounds"]["complete"] is False and r["anomalies"] == []


def test_t06_bad_hash_bad_line_or_decreasing_time_suspends_certification():
    good = _r51c_lines()
    r = audit_bytes(good, "r51c", expected_sha256="0" * 64, warmup_s=0)["result"]
    assert r["integrity"]["sha256_match"] is False and r["first_anomaly_line"] == 0
    assert r["verdicts"]["protection"] == "UNCERTIFIED" and r["samples"]["total"] == 0
    lines = good.split(b"\n")
    lines[3] = b"{not json"
    r = audit_bytes(b"\n".join(lines), "r51c", warmup_s=0)["result"]
    assert r["first_anomaly_line"] == 4 and r["samples"]["total"] == 2              # lignes 2–3 seules
    lines = good.split(b"\n")
    lines[3] = json.dumps([1.5, "pub", {"BTC/okx": ["ok", 1, 1]}]).encode()          # 1,5 < 3,0
    r = audit_bytes(b"\n".join(lines), "r51c", warmup_s=0)["result"]
    assert r["anomalies"][0] == {"line": 4, "kind": "time_decreasing", "detail": "1.5 < 2.0"}


def test_t07_late_then_stop_then_503_is_degraded_then_refused_never_endurance():
    seq = [(0, "start", {})] + [(i, "sample", {"http": 200, "health": "LATE"}) for i in range(1, 5)]
    seq += [(5, "stop", {"reason": "guard"}), (6, "sample", {"http": 503, "health": "DOWN"})]
    r = analyse(ev(seq), [], warmup_s=0)
    assert r["verdicts"]["publication"] == "DEGRADED_THEN_REFUSED"
    assert r["verdicts"]["endurance"] == "NOT_QUALIFIED" and r["verdicts"]["protection"] == "TRIGGERED"


def test_t08_second_read_same_canonical_result_and_hash():
    a, b = audit_bytes(_r51c_lines(), "r51c"), audit_bytes(_r51c_lines(), "r51c")
    assert a == b and len(a["result_sha256"]) == 64
    assert "generated_at" not in json.dumps(a)


def test_t09_phase_change_or_absent_pair_never_carries_state():
    seq = [(0, "start", {}), (0, "phase", {"phase": 1}), (0, "transition", {"pair": "BTC/okx", "state": "ok"}),
           (1, "sample", {"http": 200, "health": "LATE"}), (2, "phase", {"phase": 2}),
           (3, "sample", {"http": 200, "health": "LATE"})]
    r = analyse(ev(seq), [], warmup_s=0, universe=["BTC/okx", "SUI/gate"])
    assert r["pairs"]["1|BTC/okx"]["observations"] == {"ok": 1}
    assert r["pairs"]["2|BTC/okx"]["observations"] == {"UNKNOWN": 1}                # pas de report
    assert r["pairs"]["1|SUI/gate"]["observations"] == {"UNKNOWN": 1}               # couverture inconnue visible
    assert r["verdicts"]["data_quality"] == "INCOMPLETE_COVERAGE"


def test_t10_degraded_health_alternating_with_overload_uses_common_counter():
    """Contre-exemple de la contre-revue : l'ancienne legacy_r5_rule renvoyait None ; le pilote s'arrête."""
    checks = [chk(4.0) if i % 2 == 0 else chk(1.0, ONE_LATE) for i in range(8)]
    r = historic_counter(checks)
    assert r["stopped_at"] == 7 and r["trigger"] == {"link": 4, "load": 4}


def test_r5_envelope_adapter_reads_start_line_without_crashing():
    events, anomalies = parse(b'[0,1,"start"]\n[0.2,1,"sample",{}]\n', "r5")
    assert anomalies == [] and [e.kind for e in events] == ["phase", "start", "phase", "sample"]
