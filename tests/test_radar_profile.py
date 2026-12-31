"""RADAR-PROFILE-01 : la mesure compte juste, reste éteinte par défaut et ne change rien au Radar. Aucun réseau."""

import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from pathlib import Path

import pytest

from observability.scanner_radar import bars, bars_collect, collect, profiling, venues
from tests.test_scanner_radar import NOW, World

SECRET = "CLE-TRES-SECRETE"
STEP = profiling.CADENCE_S * 10**9


def lines(path) -> list:
    return [json.loads(line) for line in path.read_text().splitlines()]


def run(tmp_path, monkeypatch, *more, world=None):
    world = world or World(tmp_path, OKX={"BTC": 480_000, "ETH": 700_000}, MEXC={"BTC": 480_000})
    monkeypatch.setattr(collect.time, "time_ns", lambda: NOW * 1_000_000)
    return collect.main(["--output", str(tmp_path / "radar.json"), *more], clients=world.clients())


@pytest.fixture
def journal(tmp_path):
    return tmp_path / "mesure.jsonl"


@pytest.fixture
def measured(journal):
    """Mesure ouverte sans passe : ``measured()`` rend la ligne en cours."""
    with profiling.session(journal) as active:
        active.acquired()
        yield active


def op(record, name, **where):
    found = [o for o in profiling.operations(record) if o["phase_name"] == name and all(o[k] == v for k, v in where.items())]
    assert len(found) == 1, name
    return found[0]


def step(record, name):
    return next(s for s in record["stages"] if s["phase_name"] == name)


# 1 et 4 ── Phases mesurées, phases non exécutées ─────────────────────────────


def test_every_executed_stage_is_timed_and_the_others_stay_unknown(tmp_path, monkeypatch, journal):
    assert run(tmp_path, monkeypatch, "--profile", str(journal)) == 0
    (record,) = lines(journal)
    assert [s["phase_name"] for s in record["stages"]] == list(profiling.STAGES)
    ran = {s["phase_name"] for s in record["stages"] if s["call_count"]}
    assert ran == {"load_previous", "candles_followed", "volumes_load", "venues_read", "volumes_write", "assets", "prices",
                   "publication", "validate", "radar_write"}  # fmt: skip
    for item in record["stages"]:
        if item["phase_name"] in ran:
            assert item["wall_time_ns"] > 0 and item["process_cpu_time_ns"] >= 0
        else:  # inconnu, jamais zéro
            assert item["wall_time_ns"] is None and item["process_cpu_time_ns"] is None and item["bytes_processed"] is None
    assert sum(s["wall_time_ns"] or 0 for s in record["stages"]) <= record["wall_time_ns"]
    assert sum(s["process_cpu_time_ns"] or 0 for s in record["stages"]) + record["cpu_outside_stages_ns"] == record["process_cpu_time_ns"]


def test_a_price_only_pass_does_not_invent_the_quarter_stages(tmp_path, monkeypatch, journal):
    world = World(tmp_path, OKX={"BTC": 480_000})
    for _ in range(2):
        run(tmp_path, monkeypatch, "--profile", str(journal), world=world)
    first, second = lines(journal)
    assert step(first, "venues_read")["call_count"] == 1 and step(second, "venues_read")["call_count"] == 0
    assert step(second, "venues_read")["wall_time_ns"] is None and step(second, "prices")["call_count"] == 1


# 2 ── CPU et temps mur ──────────────────────────────────────────────────────


def test_waiting_costs_wall_time_and_computing_costs_cpu(measured):
    with profiling.stage("prices"):
        with profiling.span("wait.pacing"):
            time.sleep(0.05)
    with profiling.stage("validate"):
        with profiling.span("json.decode"):
            end = time.thread_time_ns() + 30_000_000
            while time.thread_time_ns() < end:
                pass
    record = measured.record()
    wait, work = op(record, "wait.pacing"), op(record, "json.decode")
    assert wait["wall_time_ns"] >= 50_000_000 > 10_000_000 > wait["thread_cpu_time_ns"]
    assert work["thread_cpu_time_ns"] >= 30_000_000
    assert step(record, "prices")["process_cpu_time_ns"] < 25_000_000 <= step(record, "validate")["process_cpu_time_ns"]


def test_nested_operations_and_threads_are_never_counted_twice(measured):
    def busy(ns):
        end = time.thread_time_ns() + ns
        while time.thread_time_ns() < end:
            pass

    def work(_):
        with profiling.span("candles.asset", "OKX"):
            busy(10_000_000)
            with profiling.span("json.decode"):
                busy(20_000_000)

    with profiling.stage("candles_followed"), ThreadPoolExecutor(4) as pool:
        list(pool.map(work, range(4)))
    record = measured.record()
    outer, inner = op(record, "candles.asset"), op(record, "json.decode")
    assert inner["exchange"] == "OKX" and inner["stage"] == "candles_followed"  # transmis par l'opération qui l'entoure
    assert outer["call_count"] == inner["call_count"] == 4
    assert 40_000_000 <= outer["thread_cpu_time_ns"] < 80_000_000 <= inner["thread_cpu_time_ns"]
    assert outer["process_cpu_time_ns"] is None  # le CPU du processus n'a pas de sens dans un fil
    total = outer["thread_cpu_time_ns"] + inner["thread_cpu_time_ns"]
    assert total <= step(record, "candles_followed")["process_cpu_time_ns"] * 1.01


# 3 et 6 ── Erreurs et compteurs ─────────────────────────────────────────────


def test_errors_are_counted_and_the_original_goes_through(measured):
    error = urllib.error.HTTPError("https://x/?k=" + SECRET, 429, SECRET, {}, None)

    def get(url):
        raise error

    client = collect.Client(venues.VENUES["OKX"], get=get, clock=lambda: 0.0, sleep=lambda _: None)
    with profiling.stage("prices"), pytest.raises(urllib.error.HTTPError) as caught:
        client.data("x")
    assert caught.value is error
    record = measured.record()
    request = op(record, "http.request")
    assert (request["call_count"], request["success_count"], request["failure_count"]) == (2, 0, 2)  # une reprise
    assert record["requests"] == {"OKX": {"sent": 2, "valid": 0, "failed": 2, "failures": {"HTTPError:429": 2}}}
    assert step(record, "prices")["failure_count"] == 0  # l'erreur a été reçue dans l'étape, pas par elle


def test_the_stage_that_fails_keeps_its_time_and_its_error(measured):
    with pytest.raises(ZeroDivisionError):
        with profiling.stage("signals"):
            1 / 0
    found = step(measured.record(), "signals")
    assert found["failure_count"] == 1 and found["failures"] == {"ZeroDivisionError": 1} and found["wall_time_ns"] > 0


def test_counters_match_the_published_ranking(tmp_path, monkeypatch, journal):
    world = World(tmp_path, OKX={"BTC": 480_000, "ETH": 700_000}, MEXC={"BTC": 480_000})
    world.venues["OKX"].down = {"BTC"}
    assert run(tmp_path, monkeypatch, "--profile", str(journal), world=world) == 0
    (record,), doc = lines(journal), json.loads((tmp_path / "radar.json").read_text())
    counts = record["counts"]
    ranked = sum(r["status"] == "RANKED" for r in doc["rows"])
    assert (counts["assets_examined"], counts["assets_ranked"], counts["assets_excluded"]) == (3, ranked, 3 - ranked)
    assert counts["contracts_examined"] == sum(v["contracts"] for v in doc["venues"]) == 7
    assert counts["contracts_read"] == 6
    contracts = [o for o in profiling.operations(record) if o["phase_name"] == "volumes.contract"]
    assert sum(o["items_processed"] for o in contracts) == step(record, "venues_read")["items_processed"] == 7
    assert op(record, "volumes.contract", exchange="OKX")["failures"] == {"NO_RESULT": 1}
    for item in profiling.operations(record) + record["stages"]:
        assert item["success_count"] + item["failure_count"] == item["call_count"]
    assert op(record, "write.json", stage="radar_write")["bytes_processed"] == (tmp_path / "radar.json").stat().st_size
    assert record["publication_wall_time_ns"] == step(record, "radar_write")["wall_time_ns"] > 0


def test_http_and_json_are_separate_and_count_real_bytes(measured, monkeypatch):
    class Opener:
        def open(self, request, timeout):
            return io.BytesIO(b'{"code":"0","data":[1.5]}')

    monkeypatch.setattr(collect, "_OPENER", Opener())
    client = collect.Client(venues.VENUES["OKX"], clock=lambda: 0.0, sleep=lambda _: None)
    assert client.data("x") == [D("1.5")]
    record = measured.record()
    for name in ("http.transport", "json.decode"):
        assert (op(record, name)["bytes_processed"], op(record, name)["exchange"]) == (25, "OKX")
    assert op(record, "http.request")["bytes_processed"] is None  # non mesuré ici


# 5 ── Passe interrompue ─────────────────────────────────────────────────────


def test_a_failed_pass_and_a_broken_pass_say_so(tmp_path, monkeypatch, journal):
    def refuse(error):
        def broken(*_):
            raise error

        monkeypatch.setattr(collect, "run_pass", broken)

    refuse(collect.PassFailed("panne"))
    assert run(tmp_path, monkeypatch, "--profile", str(journal)) == 1
    refuse(ZeroDivisionError())
    with pytest.raises(ZeroDivisionError):
        run(tmp_path, monkeypatch, "--profile", str(journal))
    refuse(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, monkeypatch, "--profile", str(journal))
    found = lines(journal)
    assert [(r["status"], r["error"], r["exit_code"]) for r in found] == [
        ("FAILED", None, 1), ("ERROR", "ZeroDivisionError", None), ("INTERRUPTED", "KeyboardInterrupt", None),
    ]  # fmt: skip
    assert all(v is None for r in found for v in r["counts"].values())  # rien de publié : comptes inconnus
    assert all(r["timing"]["published_utc"] is None and r["publication_wall_time_ns"] is None for r in found)
    assert profiling._active is None and not (tmp_path / ".mesure.jsonl.encours").exists()


def test_a_killed_pass_is_declared_by_the_next_one(tmp_path, monkeypatch, journal):
    code = (
        "import sys, time; from pathlib import Path; from observability.scanner_radar import profiling;"
        "s = profiling.session(Path(sys.argv[1])); s.__enter__().acquired(); print('ouverte', flush=True); time.sleep(60)"
    )
    child = subprocess.Popen([sys.executable, "-c", code, str(journal)], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline() == "ouverte\n"
    finally:
        child.send_signal(signal.SIGKILL)
        child.wait()
        child.stdout.close()
    assert not journal.exists()
    run(tmp_path, monkeypatch, "--profile", str(journal))
    killed, after = lines(journal)
    assert (killed["status"], killed["error"]) == ("INTERRUPTED", "KILLED")
    assert killed["wall_time_ns"] is None and killed["end_utc"] is None and killed["start_utc"]
    assert after["status"] == "OK" and killed["pass_id"] != after["pass_id"]


def test_a_skipped_pass_does_not_touch_the_running_one(tmp_path, monkeypatch, journal):
    mark = tmp_path / ".mesure.jsonl.encours"
    mark.write_text("en cours")
    held = collect._lock(tmp_path / ".radar.json.lock")
    try:
        assert run(tmp_path, monkeypatch, "--profile", str(journal)) == 0
    finally:
        os.close(held)
    assert [r["status"] for r in lines(journal)] == ["SKIPPED"] and mark.read_text() == "en cours"


# 7 ── Journal ───────────────────────────────────────────────────────────────


def test_the_journal_is_versioned_and_has_one_line_per_pass(tmp_path, monkeypatch, journal):
    world = World(tmp_path, OKX={"BTC": 480_000})
    for _ in range(3):
        run(tmp_path, monkeypatch, "--profile", str(journal), world=world)
    found = lines(journal)
    assert len(found) == 3 and {r["schema"] for r in found} == {"market-radar-profile/1"}
    assert len({r["pass_id"] for r in found}) == 3
    folder = Path(profiling.__file__).parent
    digest = hashlib.sha256()
    for path in sorted(folder.glob("*.py")):
        digest.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    assert {r["code"]["source_sha256"] for r in found} == {digest.hexdigest()}
    assert found[0]["start_utc"].endswith("Z") and found[0]["timing"]["start_gap_ns"] is None


def test_a_full_journal_stops_growing_and_loses_nothing(tmp_path, monkeypatch, capsys, journal):
    journal.write_text('{"ancien":1}\n')
    monkeypatch.setattr(profiling, "MAX_BYTES", 100)
    assert run(tmp_path, monkeypatch, "--profile", str(journal)) == 0
    assert journal.read_text() == '{"ancien":1}\n' and "RADAR_PROFILE_FAILED" in capsys.readouterr().err


def test_a_torn_last_line_stays_alone(tmp_path, monkeypatch, journal):
    journal.write_text('{"coupee":')
    run(tmp_path, monkeypatch, "--profile", str(journal))
    first, second = journal.read_text().splitlines()
    assert first == '{"coupee":' and json.loads(second)["status"] == "OK"


@pytest.mark.parametrize("value", ["/x/radar.json", "/x/.cache.jsonl", "BTC_USDT.json"])
def test_the_journal_can_never_be_a_radar_file(value):
    with pytest.raises(SystemExit):
        collect.main(["--output", "/x/radar.json", "--profile", value])


def test_a_broken_journal_never_stops_the_radar(tmp_path, monkeypatch, capsys):
    assert run(tmp_path, monkeypatch, "--profile", str(tmp_path / "absent" / "mesure.jsonl")) == 0
    assert (tmp_path / "radar.json").exists() and "RADAR_PROFILE_FAILED" in capsys.readouterr().err


@pytest.mark.parametrize("start, late", [(20, 0), (21, 1), (51, 31), (19, 59)])
def test_the_planned_time_is_the_last_one_before_the_start(start, late):
    base = 1_798_713_600 * 10**9
    at = base + start * 10**9
    assert at - profiling.planned(at) == late * 10**9


def test_delays_separate_a_late_start_from_a_long_pass(journal):
    with profiling.session(journal) as active:
        slot = 1_798_713_620 * 10**9
        active.start_ns, active.previous_ns = slot + 31 * 10**9, slot - 2 * STEP
        active.published_ns = slot + 80 * 10**9
        timing = active._timing(slot + 90 * 10**9)
    assert timing["start_delay_ns"] == 31 * 10**9 and timing["missed_slots"] == 1
    assert timing["start_gap_ns"] == 151 * 10**9 and timing["gap_vs_cadence_ns"] == 91 * 10**9
    assert timing["publication_delay_ns"] == 80 * 10**9 and timing["end_vs_next_slot_ns"] == 30 * 10**9


def test_the_kernel_counters_of_the_service_are_read_or_unknown(tmp_path, monkeypatch, journal):
    folder = tmp_path / "groupe"
    own = Path("/proc/self/cgroup").read_text().splitlines()
    here = next((line[3:] for line in own if line.startswith("0::")), None)
    monkeypatch.setattr(profiling, "_CGROUP", folder)
    assert profiling._kernel() == {}
    if here is None:
        pytest.skip("groupes v2 absents")
    target = folder / here.lstrip("/")
    target.mkdir(parents=True)
    (target / "cpu.stat").write_text("usage_usec 9\nnr_periods 678\nnr_throttled 305\nthrottled_usec 6955710\n")
    (target / "cpu.pressure").write_text("some avg10=0.00 avg60=0.00 avg300=0.00 total=12\nfull avg10=0.00 total=3\n")
    assert profiling._kernel() == {"periods": 678, "throttled_periods": 305, "throttled_ns": 6_955_710_000, "pressure_some_ns": 12_000}
    with profiling.session(journal):
        pass
    assert lines(journal)[0]["kernel"] == {"periods": 0, "throttled_periods": 0, "throttled_ns": 0, "pressure_some_ns": 0}


# 8 ── Rien de sensible ──────────────────────────────────────────────────────


def test_neither_address_nor_answer_nor_message_is_kept(tmp_path, monkeypatch, journal):
    world = World(tmp_path, OKX={"BTC": 480_000})

    def leak(*_, **__):
        raise OSError(f"https://x/?apiKey={SECRET}")

    monkeypatch.setattr(world.venues["GATE"], "prices", leak)
    monkeypatch.setenv("API_KEY", SECRET)
    assert run(tmp_path, monkeypatch, "--profile", str(journal), world=world) == 0
    raw = journal.read_text()
    assert SECRET not in raw and "http://" not in raw and "https://" not in raw and str(tmp_path) not in raw
    assert "BTC" not in raw  # aucun détail par crypto


# 9 et 10 ── Éteinte, et sorties identiques ──────────────────────────────────


def test_off_by_default_nothing_is_measured_or_written(tmp_path, monkeypatch):
    monkeypatch.setattr(profiling, "_Run", lambda *_: pytest.fail("mesure ouverte"))
    assert run(tmp_path, monkeypatch) == 0
    assert not list(tmp_path.glob("*.jsonl")) and not list(tmp_path.glob("*.encours"))
    assert profiling.span("x") is profiling.stage("y") is profiling.current()
    unit = Path("deploy/market_radar/cat-market-radar.service").read_text(encoding="utf-8")
    assert "--profile" not in unit


def test_the_published_files_are_the_same_with_and_without_measure(tmp_path, monkeypatch, capsys):
    seen = []
    for name, more in (("sans", []), ("avec", ["--profile", str(tmp_path / "mesure.jsonl")])):
        folder = tmp_path / name
        folder.mkdir()
        world = World(folder, OKX={"BTC": 480_000, "ETH": 700_000}, MEXC={"BTC": 480_000})
        world.venues["OKX"].down = {"ETH"}
        codes = []
        for _ in range(2):  # passe complète avec panne, puis reprise
            codes.append(run(folder, monkeypatch, *more, world=world))
            world.venues["OKX"].down = set()
        seen.append((codes, (folder / "radar.json").read_bytes(), (folder / "volumes.json").read_bytes(), capsys.readouterr().out))
    assert seen[0] == seen[1]


def test_the_candles_are_the_same_and_each_phase_is_counted(tmp_path, journal):
    now = NOW // 60_000 * 60_000 + 30_000
    bar = (D(2), D(3), D(1), D(2), D(10))

    class Source:
        wide_minutes = False

        def minutes(self, client, contract, per, step, start, read_s):
            size = tuple([*bar[:4], bar[4] * step / 60])
            return {at: size for at in range(-(-start // step) * step, read_s // step * step + 1, step)}

        def clock(self, client):
            return now

    class One:
        venue = Source()

    market = bars_collect.Market("BTC_USDT", "MEXC", "BTC_USDT", 1)

    def publish(folder):
        for _ in range(2):  # première lecture, puis suite du fichier
            done = bars_collect.publish({"MEXC": One()}, folder, {market}, collect.write, 2, 60_000, lambda: now)
            assert done == {"written": 1, "failed": []}
        return (folder / "BTC_USDT.json").read_bytes()

    for name in ("sans", "avec"):
        (tmp_path / name).mkdir()
    plain = publish(tmp_path / "sans")
    with profiling.session(journal) as active, profiling.stage("candles_followed"):
        assert publish(tmp_path / "avec") == plain
        record = active.record()
    for name in ("candles.asset", "candles.load", "candles.aggregate", "candles.format", "candles.validate", "write.json", "write.disk"):
        assert (op(record, name)["call_count"], op(record, name)["exchange"]) == (2, "MEXC"), name
    assert op(record, "candles.load")["failure_count"] == 1  # pas encore de fichier au premier tour
    assert op(record, "normalise.minutes")["items_processed"] > bars.KEEP["1m"]


def test_concurrent_threads_lose_no_count(measured):
    def many():
        for _ in range(2_000):
            with profiling.span("json.decode", "OKX") as item:
                item.add(1, 3)

    threads = [threading.Thread(target=many) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    found = op(measured.record(), "json.decode")
    assert (found["call_count"], found["items_processed"], found["bytes_processed"]) == (24_000, 24_000, 72_000)
