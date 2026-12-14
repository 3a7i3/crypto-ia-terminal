"""A-R2 · schéma réel du journal `events` du pilote R5 (run.py 9e710b93…), sur journaux SYNTHÉTIQUES.

Couvre : adaptateur r5, nombre de liens, alternance des motifs, frontières des budgets immédiats,
couverture des couples, lectures absentes, transitions, épisodes censurés, verdicts séparés et
concordance avec la seconde analyse indépendante (events_crosscheck)."""
import json

from research.v04_r5.events_audit import PILOT, audit_bytes, historic_counter, immediate_reasons, parse
from research.v04_r5.events_crosscheck import compare

OK7 = {k: "OK" for k in ("meo_btc", "meo_live", "meo_overview", "meo_states", "pilote_tick", "pilote_state", "disks")}
SAFE = {"mem_kib": 14_000_000, "free_b": 30 * 1024 ** 3, "size_b": 1_000_000}


class Journal:
    def __init__(self):
        self.lines, self.t = [], 0.0

    def emit(self, kind, *x, dt=0.0):
        self.t = round(self.t + dt, 3)
        self.lines.append([self.t, 1797235163.0 + self.t, kind, *x])
        return self

    def sample(self, http=200, health="LATE", notfresh=0, rss=100_000_000, pub=1, dt=1.0):
        return self.emit("sample", 1, http, health, "d", notfresh, 1.0, rss, pub if http == 200 else None, dt=dt)

    def guard(self, load=1.0, links=OK7, mem=14_000_000, free=30 * 1024 ** 3, size=1_000_000):
        return self.emit("guard", links, mem, free, load, size)

    def bytes(self):
        return ("\n".join(json.dumps(x, separators=(",", ":")) for x in self.lines) + "\n").encode()


def chk(load=1.0, links=OK7, **kw):
    return {"load": load, "links": links, **SAFE, "rss": 100, **kw}


# --- adaptateur -----------------------------------------------------------------------------

def test_adapter_reads_every_kind_of_the_real_schema_and_accepts_equal_times():
    j = Journal().emit("start").emit("launch", 1, 0, dt=0.275)
    j.emit("state", 1, "BTC/okx", "pending", None).sample(dt=0.0).guard()
    j.emit("state", 1, "BTC/okx", "ok", 0.275, dt=1).emit("stop", -15, 503)
    events, anomalies = parse(j.bytes(), "r5")
    assert anomalies == []
    assert [e.kind for e in events] == ["start", "phase", "launch", "transition", "sample", "guard", "transition", "stop"]


def test_adapter_rejects_wrong_field_count_and_old_envelope():
    _, anomalies = parse(b'[0,1,"start"]\n[0.1,1797235163.1,"sample",1,200]\n[0.2,1797235163.2,"state",1,"BTC/okx","ok"]\n', "r5")
    assert [a["line"] for a in anomalies] == [2, 3]
    assert all(a["kind"] == "malformed" for a in anomalies)


# --- garde : liens, motifs, budgets ------------------------------------------------------------

def test_link_count_differs_from_seven_is_bad_even_if_all_ok():
    six = dict(list(OK7.items())[:6])
    r = historic_counter([chk(links=six)] * 8)
    assert r["stopped_at"] == 7 and r["trigger"] == {"links_count": 8}
    r = historic_counter([chk(links={"api": "DOWN"})] * 8)            # health() en échec dans run.py
    assert r["trigger"] == {"links_count+link": 8}


def test_alternating_motives_accumulate_in_the_common_counter():
    late = {**OK7, "meo_live": "LATE"}
    seq = [chk(load=3.5), chk(links=late), chk(links=dict(list(OK7.items())[:6]))] * 3
    r = historic_counter(seq)
    assert r["stopped_at"] == 7 and r["trigger"] == {"link": 3, "links_count": 2, "load": 3}
    assert historic_counter(seq[:7] + [chk()] + seq[:7])["stopped_at"] is None


def test_immediate_budget_boundaries_are_strict_like_the_pilot():
    assert immediate_reasons(chk(mem_kib=PILOT["mem_available_kib_below"])) == []
    assert immediate_reasons(chk(mem_kib=PILOT["mem_available_kib_below"] - 1)) == ["memory"]
    assert immediate_reasons(chk(free_b=15 * 1024 ** 3)) == []
    assert immediate_reasons(chk(free_b=15 * 1024 ** 3 - 1)) == ["disk"]
    assert immediate_reasons(chk(size_b=160 * 1024 ** 2)) == []
    assert immediate_reasons(chk(size_b=160 * 1024 ** 2 + 1)) == ["files"]
    assert immediate_reasons(chk(rss=1100 * 1024 ** 2)) == []
    assert immediate_reasons(chk(rss=1100 * 1024 ** 2 + 1)) == ["rss"]
    r = historic_counter([chk(), chk(rss=1100 * 1024 ** 2 + 1)])
    assert r == {"stopped_at": 1, "rule": "immediate", "immediate": ["rss"], "trigger": {}, "max_streak": 0,
                 "cause": "UNKNOWN"}


def test_immediate_rss_is_the_last_sample_before_the_guard():
    j = Journal().emit("start").emit("launch", 1, 0)
    j.sample(rss=1100 * 1024 ** 2 + 1).guard()
    r = audit_bytes(j.bytes(), "r5", warmup_s=0)["result"]
    assert r["guard"]["rule"] == "immediate" and r["guard"]["immediate"] == ["rss"]


# --- couverture, transitions, épisodes, verdicts ----------------------------------------------------

def _trial(stop=True, complete=False, relaunch=False):
    j = Journal().emit("start").emit("launch", 1, 0, dt=0.275)
    j.emit("state", 1, "DOGE/mexc", "ok", None).emit("state", 1, "BTC/okx", "ok", None).sample(dt=0)
    for _ in range(3):
        j.sample()
    j.emit("state", 1, "DOGE/mexc", "stale", None, dt=1).sample(notfresh=1, dt=0)     # fin de préchauffage
    for _ in range(3):
        j.sample(notfresh=1)
    j.sample(http=503, health="DOWN", notfresh=0)                                      # aucune lecture
    j.sample(notfresh=1)
    j.emit("state", 1, "DOGE/mexc", "ok", j.t - 5, dt=1).sample(dt=0)
    for _ in range(8):
        j.guard(load=3.2).sample()
    if relaunch:
        j.emit("launch", 2, 0)
    if stop:
        j.emit("stop", -15, 503).sample(http=503, health="DOWN")
    if complete:
        j.emit("complete", 1, [1, 0])
    return j


def test_coverage_no_reading_is_never_a_repetition_and_notfresh_is_checked():
    r = audit_bytes(_trial().bytes(), "r5", warmup_s=5)["result"]
    doge = r["pairs"]["1|DOGE/mexc"]
    assert doge["observations"]["NO_READING"] == 2 and doge["observations"]["stale"] == 4
    assert r["consistency"]["notfresh_mismatch_samples"] == 0 and r["consistency"]["pairs_seen"] == 2
    bad = Journal().emit("start").emit("launch", 1, 0).emit("state", 1, "X/y", "stale", None).sample(notfresh=0)
    assert audit_bytes(bad.bytes(), "r5", warmup_s=0)["result"]["consistency"]["notfresh_mismatch_samples"] == 1


def test_transitions_durations_and_phase_reset():
    r = audit_bytes(_trial(relaunch=True).bytes(), "r5", warmup_s=5)["result"]
    assert r["consistency"]["transitions_without_change"] == 0
    assert r["nonok_closed_durations_s"]["count"] == 1
    j = Journal().emit("start").emit("launch", 1, 0).emit("state", 1, "BTC/okx", "ok", None).sample()
    j.emit("launch", 2, 0).sample()
    r = audit_bytes(j.bytes(), "r5", warmup_s=0)["result"]
    assert r["pairs"]["2|BTC/okx"]["observations"] == {"UNKNOWN": 1}                 # aucun report de phase
    assert r["verdicts"]["recovery"] == "OBSERVED"


def test_censored_episodes_at_window_start_reading_gap_and_open_end():
    r = audit_bytes(_trial().bytes(), "r5", warmup_s=5)["result"]
    assert r["segments"]["DOGE/mexc|stale"] == {"total": 2, "censored": 2}               # coupé par le 503
    # ok tronqué au début de fenêtre puis coupé par le 503 ; ok repris après le 503 ; 503 final ouvert
    assert r["pairs"]["1|BTC/okx"]["censored"] == {"NO_READING": 1, "ok": 2}


def test_separate_verdicts_for_stop_and_complete():
    stopped = audit_bytes(_trial().bytes(), "r5", warmup_s=5)["result"]
    assert stopped["verdicts"] == {"protection": "TRIGGERED", "data_quality": "INCOMPLETE_COVERAGE",
                                   "endurance": "NOT_QUALIFIED", "recovery": "NOT_OBSERVED",
                                   "publication": "DEGRADED_THEN_REFUSED"}
    assert stopped["guard"]["consistent_with_stop"] is True
    done = audit_bytes(_trial(stop=False, complete=True).bytes(), "r5", warmup_s=5)["result"]
    assert done["verdicts"]["endurance"] == "COMPLETE_UNQUALIFIED"
    assert done["guard"]["consistent_with_stop"] is False                               # garde atteinte, aucun stop


def test_independent_crosscheck_agrees_on_synthetic_journal():
    data = _trial().bytes()
    result = audit_bytes(data, "r5", warmup_s=60)["result"]
    assert compare(data, result)["identical"] is True
