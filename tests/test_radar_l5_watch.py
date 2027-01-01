"""Capture L5 : aucune anomalie technique ne donne OK, et la capture complète le donne. Aucun réseau, aucune production."""

import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parent))
from radar_l5_cases import CASES, EDGES, WORLDS, build, world  # noqa: E402
from radar_l5_world import LEAVES, QUIET, Clock, Radar, read, record, save, seal, watch  # noqa: E402


@pytest.fixture(scope="module")
def whole(tmp_path_factory):
    folder = tmp_path_factory.mktemp("complete")
    return folder / "capture", record(folder)


@pytest.fixture(scope="module")
def rows(whole):
    return read(whole[0])


def test_the_real_tool_gives_a_capture_that_passes(whole, tmp_path):
    found = watch.check(whole[0], tmp_path / "rejeu", published=whole[1])
    assert found["verdict"] == "OK" and found["surveillance_doubts"] == found["matter_doubts"] == {}
    assert found["versions"] == whole[1] and (found["entries"], found["exits"], found["venue_changes"]) == (1, 1, 1)
    assert found["observed_h"] >= 26 and found["turns"] == 4681 and found["initial"] == 5
    assert len(list((tmp_path / "rejeu" / "depart").iterdir())) == 5 and json.loads((tmp_path / "rejeu" / "verdict.json").read_text()) == found


@pytest.mark.parametrize("name", CASES)
def test_falsification(rows, whole, tmp_path, name):
    _, expected, why = CASES[name]
    published = whole[1] * 2 if name == "publications manquantes" else whole[1]
    found = watch.check(build(name, rows, tmp_path / "x"), published=published)
    assert found["verdict"] == expected, found
    assert not why or why in {**found["surveillance_doubts"], **found["matter_doubts"]}, found


@pytest.mark.parametrize("name", EDGES)
def test_the_gap_of_one_asset_is_measured_to_the_millisecond(rows, whole, tmp_path, name):
    _, expected, _, count, late, seconds = EDGES[name]
    found = watch.check(build(name, rows, tmp_path / "x"), published=whole[1])
    hole = found["asset_interruptions_longest"][0]
    assert found["longest_asset_observation_gap_s"] == seconds == found["asset_unobserved_total_s"] and found["longest_gap_s"] == 20.0
    assert found["asset_observation_gaps_over_120s"] == (expected != "OK") and found["assets_affected"] == (["CALME_USDT"] if expected != "OK" else [])
    assert found["first_failed_observation"]["turn"] - 1 == found["last_valid_observation"]["turn"] == found["recovery_observation"]["turn"] - count - 1
    assert found["recovery_observation"]["at"] - found["last_valid_observation"]["at"] == pytest.approx(seconds, abs=1e-5)
    assert hole["closed_by"] == "lecture valide" and found["unresolved_gaps_at_end"] == []


@pytest.mark.parametrize("name", WORLDS)
def test_the_real_tool_refused_a_reading(rows, tmp_path, name):
    _, expected, why, settings = WORLDS[name]
    published = world(tmp_path, settings, rows)
    found = watch.check(tmp_path / "capture", published=published)
    assert found["verdict"] == expected, found
    assert set(found["surveillance_doubts"]) <= {why, "actif non observé trop longtemps", *(["univers attendu mal couvert"] if "jamais lu" in name else [])} and (not why or why in found["surveillance_doubts"]), found
    assert found["longest_gap_s"] == 20.0 and bool(found["asset_interruptions"]) == ("unreadable" in settings)
    if "jamais lu" in name:
        assert found["last_valid_observation"] is None and found["recovery_observation"] is None
        assert [hole["asset"] for hole in found["unresolved_gaps_at_end"]] == ["ENTRE_USDT"]
    if "trois actifs" in name:
        assert found["assets_affected"] == ["A_USDT", "B_USDT", "CHANGE_USDT"] and found["asset_observation_gaps_over_120s"] == 3


def test_an_old_content_or_an_asset_out_of_the_ranking_is_not_a_gap(whole):
    found = watch.check(whole[0], published=whole[1])
    assert found["oldest_content_age_s"] > 93_000 and found["longest_out_of_ranking_s"] > 7000
    assert found["longest_asset_observation_gap_s"] == 20.0 and found["asset_interruptions"] == found["asset_unobserved_total_s"] == 0


def test_every_interval_against_a_plain_recount(rows, tmp_path):
    """Lectures manquées au hasard : le plus long intervalle et le nombre de violations, recomptés autrement."""
    draw = random.Random(6)
    start = next(i for i, r in enumerate(rows) if r.get("turn") == 0 and r.get("last"))
    for case in range(40):
        kept = json.loads(json.dumps(rows[: start + 150]))
        turns = [r for r in kept if r.get("last")]
        times, seen = {}, {s: [] for s in ("A_USDT", "B_USDT", QUIET, LEAVES)}
        for number, row in enumerate(turns):
            _shift = draw.choice([0, 0, 0, 5, 15])
            for later in kept[kept.index(row) :]:
                later["at"], later["mono"] = round(later["at"] + _shift, 3), round(later["mono"] + _shift, 3)
            times[number] = row["at"]
        lost = {s: draw.random() for s in seen}
        down = dict.fromkeys(seen, False)
        for number, row in enumerate(turns):
            for symbol in seen:
                down[symbol] = number > 0 and symbol not in row["files"] and draw.random() < (0.85 if down[symbol] else lost[symbol] * 0.2)
                if down[symbol]:
                    row["missed"][symbol] = "x"
                else:
                    seen[symbol].append(times[number])
        gaps = [round(b - a, 3) for at in seen.values() for a, b in zip(at, at[1:])]
        open_ = {s: round(times[len(turns) - 1] - at[-1], 3) for s, at in seen.items() if at[-1] != times[len(turns) - 1]}
        gaps += [*open_.values(), *(round(b - a, 3) for a, b in zip(times.values(), list(times.values())[1:]))]
        found = watch.check(save(tmp_path / str(case), seal(kept)), published=1)
        assert found["longest_asset_observation_gap_s"] == max(gaps), case
        assert {h["asset"] for h in found["unresolved_gaps_at_end"]} == set(open_)
        over = {s for s, at in seen.items() if any(round(b - a, 3) > 120 for a, b in zip(at, at[1:]))} | set(open_)
        assert set(found["assets_affected"]) == over


def test_no_line_can_vanish(rows, whole, tmp_path):
    """Une ligne quelconque retirée, tout le reste refait : jamais OK."""
    for i, place in enumerate([0, 1, 2, 777, 2345, len(rows) - 2, len(rows) - 1]):
        kept = json.loads(json.dumps(rows[:place] + rows[place + 1 :]))
        assert watch.check(save(tmp_path / str(i), seal(kept)), published=whole[1])["verdict"] == "NON_CONCLUANT", place


def test_a_silent_market_is_not_a_blind_watch(tmp_path):
    published = record(tmp_path, still=True)
    found = watch.check(tmp_path / "capture", published=published)
    assert published == 0 and found["surveillance"] == "PROUVÉE" and found["surveillance_doubts"] == {}
    assert found["verdict"] == "NON_CONCLUANT" and set(found["matter_doubts"]) == {"aucune version publiée pendant la capture", "événement attendu absent"}


def test_one_silent_asset_changes_nothing(rows):
    told = [r for r in rows if QUIET in r["files"]]
    assert all(r["files"][QUIET]["again"] or r.get("first") for r in told) and len(told) >= 13  # copies entières de contrôle


def test_never_ok_without_the_count_of_the_production(whole):
    found = watch.check(whole[0])
    assert found["verdict"] == "NON_CONCLUANT" and set(found["matter_doubts"]) == {"nombre de publications de la production non fourni"}


@pytest.fixture
def small(tmp_path, monkeypatch):
    radar = Radar(tmp_path)
    (tmp_path / "capture").mkdir()
    monkeypatch.setattr(watch, "time", Clock(radar))
    monkeypatch.setattr(watch.os, "nice", lambda by: 0)
    monkeypatch.setattr(watch, "FREE_BYTES", 0)
    monkeypatch.setattr(watch, "memory", lambda path, key: 4_000_000 if "meminfo" in path else 80_000)
    return radar, watch.Watch(radar.live, tmp_path / "capture", 26, 20, radar.ranking)


def verdict(tool):
    found = watch.check(tool.output, published=1)
    assert found["verdict"] == "NON_CONCLUANT"
    return found


def test_the_watch_stops_at_once_when_a_ranked_asset_has_no_file(small):
    radar, tool = small
    (radar.live / f"{LEAVES}.json").unlink()
    assert tool.run() == "état initial incomplet" and tool.turns == 1
    assert "état initial incomplet" in verdict(tool)["surveillance_doubts"]


@pytest.mark.parametrize("raw", [None, b"{", b"{}", b'{"rows":[{}]}'])
def test_the_watch_needs_a_ranking(small, raw):
    radar, tool = small
    radar.ranking.unlink() if raw is None else radar.ranking.write_bytes(raw)
    assert tool.run() == "état initial incomplet" and "classement illisible" in verdict(tool)["surveillance_doubts"]


@pytest.mark.parametrize(
    "why, name, value",
    [("mémoire de la capture", "MEMORY_KB", 10), ("mémoire de la machine", "FREE_MEMORY_KB", 1 << 50), ("taille de la capture", "OUTPUT_BYTES", 10),
     ("disque", "FREE_BYTES", 1 << 60), ("processeur", "CPU_SHARE", 0.0001)],
)  # fmt: skip
def test_every_automatic_stop(small, monkeypatch, why, name, value):
    with monkeypatch.context() as tight:
        tight.setattr(watch, name, value)
        assert small[1].run() == why
    assert "arrêt avant la durée" in verdict(small[1])["surveillance_doubts"]


def test_a_stop_by_hand(small):
    (small[1].output / "STOP").touch()
    assert small[1].run() == "demande"
    verdict(small[1])


def test_a_write_error_ends_the_watch(small, monkeypatch):
    def fail(number):
        if small[1].number > 20:
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(watch.os, "fsync", fail)
    with pytest.raises(OSError):
        small[1].run()
    assert "sans fin" in verdict(small[1])["surveillance_doubts"]


def test_a_file_that_cannot_be_read_is_named(small, monkeypatch):
    radar, tool = small
    plain = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: (_ for _ in ()).throw(PermissionError()) if p.name == "B_USDT.json" else plain(p))
    tool.turn()
    monkeypatch.undo()
    last = read(tool.output)[-1]
    assert last["missed"] == {"B_USDT": "PermissionError"} and last["seen"] == 5


@pytest.mark.parametrize("value", [None, "x", True, -1, [], {}, 1e999])
@pytest.mark.parametrize("key", ["at", "mono", "turn", "seen", "state", "missed", "gone", "files", "passe", "cpu_s", "rss_kb"])
def test_any_field_of_a_wrong_shape(rows, tmp_path, key, value):
    if value in ([], {}) and not value and type(value) in (list, dict) and key in ("missed", "gone", "files"):
        pytest.skip("valeur normale d'un tour sans changement")
    kept = json.loads(json.dumps(rows[:40]))
    kept[20][key] = value
    found = watch.check(save(tmp_path / "x", seal(kept, numbers=key != "passe")), published=1)
    assert found["verdict"] == "NON_CONCLUANT" and set(found["surveillance_doubts"]) - {"sans fin", "durée observée trop courte", "trop peu de tours"}


def test_the_command(whole, tmp_path):
    tool = str(Path(watch.__file__))
    done = [
        subprocess.run([sys.executable, tool, "check", *more], capture_output=True, text=True)
        for more in ([str(whole[0]), "--published", str(whole[1])], [str(whole[0])], [str(tmp_path / "absent")])
    ]
    assert [d.returncode for d in done] == [0, 3, 3] and all(json.loads(d.stdout) for d in done)


def test_the_study_by_asset_sees_what_the_global_count_hides(tmp_path):
    """Étude, mission 4 : cinq heures perdues pour un actif, cinq heures en double pour un autre. M1 ne voit rien ; le verdict n'est pas changé ici."""
    import radar_l5_counts

    published = record(tmp_path, lost=("A_USDT", 8, 13), extra=("B_USDT", 14, 19))
    assert watch.check(tmp_path / "capture", published=published)["versions"] == published
    found = radar_l5_counts.compare(tmp_path / "capture", json.loads((tmp_path / "passes.json").read_text()))
    assert found["manquantes par actif"] == {"A_USDT": 300} and found["en trop par actif"] == {"B_USDT": 300} and found["compensées dans M1"] == 300


def test_the_study_finds_nothing_in_a_healthy_capture(whole):
    import radar_l5_counts

    found = radar_l5_counts.compare(whole[0], json.loads((whole[0].parent / "passes.json").read_text()))
    assert (found["manquantes"], found["en trop"], found["vues"]) == (0, 0, whole[1])
