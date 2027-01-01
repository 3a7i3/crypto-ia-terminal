"""RADAR-OPT-01 R3.1 : contrôle tournant, preuves et verdict. Aucun réseau. Le vrai code, des pannes provoquées."""

import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parent))
from radar_opt01_scenarios import COINS, HOUR, minutes, run  # noqa: E402
from radar_opt01_world import Radar, World  # noqa: E402

from observability.scanner_radar import bars_index, bars_proofs, collect  # noqa: E402

NAMES = [f"{coin}_USDT" for coin, _ in COINS]


@pytest.fixture(scope="module")
def state(tmp_path_factory):
    folder, world = tmp_path_factory.mktemp("pret"), World(7)
    run(world, Radar(world, folder, 2), minutes(HOUR + 60, 2))
    return folder, world


@pytest.fixture
def radar(state, tmp_path):
    for name in ("live", "notes"):
        shutil.copytree(state[0] / name, tmp_path / name)
    return Radar(state[1], tmp_path, 2)


def go(radar, count=1, markets=COINS, start=HOUR + 200):
    return run(radar.world, radar, minutes(start, count), markets)


def wrong(monkeypatch, symbol="T2_USDT"):
    plain = bars_index.build

    def build(raw, body, *args):
        new, index = plain(raw, body, *args)
        return new.replace(b'"PERP"', b'"SWAP"') if body["symbol"] == symbol else new, index

    monkeypatch.setattr(bars_index, "build", build)


def verdict(radar, passes=None, **more) -> dict:
    found = [line for line in lines(radar) if line["kind"] == "start"]
    return bars_proofs.judge(radar.notes, radar.live, len(found) if passes is None else passes, **more)


def lines(radar) -> list:
    out = []
    for path in bars_proofs.journals(radar.notes):
        for raw in path.read_bytes().split(b"\n"):
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue
    return out


def count_of(radar, symbol) -> int | None:
    return bars_index._unproven(radar.live, symbol)


def same_as_plain(radar, steps, start=HOUR + 200, markets=COINS, before=None):
    """Mêmes fichiers, résumé et demandes que le calcul complet parti du même état."""
    plain = Radar(radar.world, radar.live.parent / "complet")
    shutil.copytree(before, plain.live, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".*"))
    assert steps == run(radar.world, plain, minutes(start, len(steps)), markets)


# ── Traçabilité ─────────────────────────────────────────────────────────────


def test_every_list_says_what_happened(radar, state):
    (radar.live / ".T3_USDT.index").unlink()
    radar.world.answers = {("MEXC", "T0"): "down"}
    try:
        go(radar)
    finally:
        radar.world.answers = {}
    end = lines(radar)[-1]
    assert end["selected"] == ["T0_USDT", "T1_USDT"] or end["selected"]
    assert end["skipped"] == [s for s in end["selected"] if s == "T0_USDT"]
    assert end["full_rebuild"] == ["T3_USDT"] and end["divergent"] == []
    assert set(end["compared"]) == set(end["selected"]) - {"T0_USDT"}
    assert end["shortcut"] + len(end["compared"]) + len(end["full_rebuild"]) + 1 == len(COINS)


def test_nothing_published_is_not_a_proof(radar):
    radar.world.answers = {(venue, coin): "down" for coin, venue in COINS}
    try:
        go(radar)
    finally:
        radar.world.answers = {}
    end = lines(radar)[-1]
    assert end["verdict"] == "NON_CONCLUANT" and end["compared"] == [] and len(end["skipped"]) == 2


def test_a_quiet_period_is_ok_and_only_with_every_outside_check(radar):
    go(radar, 3)
    assert verdict(radar)["verdict"] == "OK"
    assert verdict(radar, rules=bars_index.rules())["verdict"] == "OK"
    assert verdict(radar, rules="0")["verdict"] == "NON_CONCLUANT"
    assert verdict(radar, passes=99)["verdict"] == "NON_CONCLUANT"
    assert bars_proofs.judge(radar.notes, radar.live)["verdict"] == "NON_CONCLUANT"
    assert bars_proofs.judge(radar.notes, None, 5)["verdict"] == "NON_CONCLUANT"


# ── Contrôle tournant ───────────────────────────────────────────────────────


class Witness:
    """Compte à part, sans lire l'index : ce qui a été publié, et ce qui l'a prouvé."""

    def __init__(self, monkeypatch):
        self.since, self.most, self.proof = Counter(), 0, set()
        full, refresh = bars_index.Incremental._full, bars_index.Incremental.refresh

        def full_(quick, client, market, *args):
            out = full(quick, client, market, *args)
            self.proof.add(market.symbol)
            return out

        def refresh_(quick, client, market, *args):
            self.proof.discard(market.symbol)
            refresh(quick, client, market, *args)
            self.since[market.symbol] = 0 if market.symbol in self.proof else self.since[market.symbol] + 1
            self.most = max(self.most, self.since[market.symbol])

        monkeypatch.setattr(bars_index.Incremental, "_full", full_)
        monkeypatch.setattr(bars_index.Incremental, "refresh", refresh_)


def test_the_limit_holds_without_any_comparison(radar, monkeypatch):
    """Aucun actif désigné : seule la borne protège."""
    monkeypatch.setattr(bars_proofs, "LIMIT", 5)
    for symbol in NAMES:
        (radar.live / f".{symbol}.index").unlink()
    witness, radar.check, seen = Witness(monkeypatch), 0, []
    for at in minutes(HOUR + 200, 14):
        run(radar.world, radar, [at])
        seen.append(radar.quick.why.get("preuve obligatoire", 0))
        assert {count_of(radar, s) for s in NAMES} == {witness.since["T0_USDT"]}
    assert witness.most == 5 and seen == [0] * 6 + [6] + [0] * 5 + [6] + [0]
    assert verdict(radar)["verdict"] == "NON_CONCLUANT"  # borné, mais jamais comparé


def test_the_real_limit_is_sixty_four(radar):
    path = radar.live / "T1_USDT.json"
    for count, why in ((63, None), (64, "preuve obligatoire")):
        index = bars_index.index_path(path)
        index.write_bytes(bars_index.seal({**bars_index.unseal(index.read_bytes()), "unproven": count}))
        radar.check = 0
        go(radar, 1, start=HOUR + 200 + 60 * (count - 63))
        assert count_of(radar, "T1_USDT") == (64 if why is None else 0) and radar.quick.why.get("preuve obligatoire") == (1 if why else None)
    with pytest.raises(bars_index.Doubt):
        bars_index.unseal(bars_index.seal({**bars_index.unseal(index.read_bytes()), "unproven": 65}))


def test_a_ranking_that_dodges_its_turn_is_still_checked(radar, monkeypatch):
    """T3 sort du classement chaque fois qu'il serait désigné : il revient avec un compteur plus haut, jamais à zéro."""
    monkeypatch.setattr(bars_proofs, "LIMIT", 6)
    witness, forced = Witness(monkeypatch), 0
    for at in minutes(HOUR + 200, 30):
        waiting = sorted((-(count_of(radar, s) or 0), s) for s in NAMES)[:2]
        away = "T3_USDT" in [s for _, s in waiting] and (count_of(radar, "T3_USDT") or 0) < 6 and at % 120 < 60
        before = count_of(radar, "T3_USDT")
        run(radar.world, radar, [at], [m for m in COINS if m[0] != "T3" or not away])
        if away:
            assert count_of(radar, "T3_USDT") == before
        forced += "T3_USDT" in {*radar.quick.compared, *radar.quick.rebuilt}
    assert witness.most <= 6 and forced >= 3


@pytest.mark.parametrize("down", [["T0"], ["T0", "T1", "T2"]])
def test_assets_that_always_fail_keep_their_count_and_block_nobody(radar, monkeypatch, down):
    """Ils gardent la priorité ; les autres sont au pire refaits en entier à la borne."""
    monkeypatch.setattr(bars_proofs, "LIMIT", 6)
    go(radar)
    witness = Witness(monkeypatch)
    radar.world.answers = {(venue, coin): "down" for coin, venue in COINS if coin in down}
    held = {s: count_of(radar, s) for s in NAMES if s[:2] in down}
    for symbol in held:  # au plus haut : ils occupent toutes les places
        index = bars_index.index_path(radar.live / f"{symbol}.json")
        index.write_bytes(bars_index.seal({**bars_index.unseal(index.read_bytes()), "unproven": 6}))
    proven = Counter()
    try:
        for at in minutes(HOUR + 300, 20):
            run(radar.world, radar, [at])
            proven.update({*radar.quick.compared, *radar.quick.rebuilt})
            assert all(count_of(radar, s) == 6 for s in held)
            assert set(lines(radar)[-1]["skipped"]) <= set(held)
    finally:
        radar.world.answers = {}
    assert witness.most <= 6 and all(proven[s] >= 2 for s in NAMES if s not in held) and not any(proven[s] for s in held)
    run(radar.world, radar, [HOUR + 300 + 20 * 60 + 20])
    assert set(held) <= radar.quick.rebuilt and all(count_of(radar, s) == 0 for s in held)


def test_an_asset_back_after_a_long_absence_is_rebuilt(radar):
    radar.check = 0
    go(radar, 2, [m for m in COINS if m[0] != "T3"])
    step = go(radar, 1, start=HOUR + 200 + 33 * 60)
    assert radar.quick.why == {"retour après absence": 6} and step[0]["out"]["written"] == 6


def test_no_index_or_an_old_cursor_changes_nothing(radar, state):
    (radar.live / ".controle").write_bytes(b'{"after": "T3_USDT"}')
    (radar.live / ".journal").unlink()
    for symbol in NAMES[:3]:
        (radar.live / f".{symbol}.index").unlink()
    same_as_plain(radar, go(radar, 2), before=state[0] / "live")
    assert verdict(radar)["verdict"] == "OK"


def test_death_before_the_end_of_every_pass_does_not_freeze_the_turn(radar, monkeypatch):
    monkeypatch.setattr(bars_index.Incremental, "finish", lambda self, live, now: None)
    seen = []
    for at in minutes(HOUR + 200, 3):
        run(radar.world, radar, [at])
        seen += radar.quick.turn
    assert sorted(seen) == NAMES and verdict(radar)["verdict"] == "NON_CONCLUANT"


# ── Preuves perdues ─────────────────────────────────────────────────────────


def full_disk(radar, monkeypatch, now=True):
    """Plus rien ne s'écrit à côté du journal, sauf si le disque est libéré."""
    plain = Path.open

    def opened(self, mode="r", *args, **kwargs):
        if self.parent == radar.notes and mode != "r":
            raise OSError(28, "No space left on device")
        return plain(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", opened)


def break_after_start(radar, monkeypatch, harm):
    plain = bars_index.Incremental.start

    def start(self, *args):
        plain(self, *args)
        harm()

    monkeypatch.setattr(bars_index.Incremental, "start", start)


def test_no_room_for_the_first_line_means_no_shortcut(radar, state, monkeypatch):
    full_disk(radar, monkeypatch)
    wrong(monkeypatch)
    same_as_plain(radar, go(radar, 2), before=state[0] / "live")
    assert radar.quick.why == {"raccourci indisponible": 6} and radar.quick.divergent == []


def _gone(radar, monkeypatch):
    return lambda: radar.notes.rename(radar.notes.with_name("parti"))


def _full(radar, monkeypatch):
    return lambda: full_disk(radar, monkeypatch)


def _shut(radar, monkeypatch):
    def harm():
        radar.notes.chmod(0o500)
        for path in radar.notes.iterdir():
            path.chmod(0o400)
        if os.geteuid() == 0:  # l'administrateur passerait outre
            full_disk(radar, monkeypatch)

    return harm


@pytest.mark.parametrize("harm", [_gone, _full, _shut])
def test_a_divergence_survives_the_loss_of_the_journal(radar, state, monkeypatch, harm):
    """La donnée est juste, la collecte continue, la marque reste, et plus aucun raccourci n'est pris."""
    radar.check = 6
    wrong(monkeypatch)
    with monkeypatch.context() as broken:
        break_after_start(radar, broken, harm(radar, broken))
        steps = go(radar)
    same_as_plain(radar, steps, before=state[0] / "live")
    radar.notes.chmod(0o700) if radar.notes.exists() else radar.notes.mkdir()
    for path in radar.notes.iterdir():
        path.chmod(0o600)
    assert radar.quick.divergent == ["T2_USDT"] and (radar.live / bars_proofs.LOST).exists()
    assert verdict(radar)["verdict"] == "FAIL"
    go(radar, 1, start=HOUR + 260)
    assert radar.quick.why == {"raccourci indisponible": 6} and verdict(radar)["verdict"] == "FAIL"
    (radar.live / bars_proofs.LOST).unlink()  # une personne l'a lue et retirée : le doute reste
    assert verdict(radar)["verdict"] in ("FAIL", "NON_CONCLUANT")


def test_a_divergence_then_death(radar, monkeypatch):
    radar.check = 6
    wrong(monkeypatch)
    child = os.fork()
    if child == 0:
        bars_index.Incremental.finish = lambda self, live, now: os._exit(77)
        go(radar)
        os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 77
    assert lines(radar)[-1]["kind"] == "divergence" and verdict(radar)["verdict"] == "FAIL"
    shutil.rmtree(radar.notes)  # même sans les fichiers de preuve, puis sans rien du tout
    radar.notes.mkdir()
    assert verdict(radar)["verdict"] == "NON_CONCLUANT"


def test_the_divergence_is_on_disk_before_the_publication(radar, monkeypatch):
    radar.check, plain, seen = 6, collect.store, []

    def store(path, raw, limit=None):
        if path.name == "T2_USDT.json":
            seen.append([line["kind"] for line in lines(radar)][-1])
            raise OSError("refusé")
        plain(path, raw, limit)

    monkeypatch.setattr(collect, "store", store)
    wrong(monkeypatch)
    old = (radar.live / "T2_USDT.json").read_bytes()
    step = go(radar)[0]
    assert seen == ["divergence"] and step["out"]["failed"] == ["T2_USDT"] and (radar.live / "T2_USDT.json").read_bytes() == old
    assert verdict(radar)["verdict"] == "FAIL" and not (radar.live / ".T2_USDT.index").exists()


def test_more_than_twenty_proofs_are_declared(radar, monkeypatch):
    for i in range(bars_proofs.MAX_PROOFS):
        (radar.notes / f"divergence-ANCIEN{i}.avant").write_bytes(b"")
    radar.check = 6
    wrong(monkeypatch)
    go(radar)
    told = [line for line in lines(radar) if line["kind"] == "divergence"]
    assert lines(radar)[-1]["proofs_dropped"] == 1 and len(told[0]["shortcut"]) == 64 and not list(radar.notes.glob("divergence-T2*"))


def test_a_full_journal_stops_the_shortcuts_not_the_work(radar, state, monkeypatch):
    size = sum(p.stat().st_size for p in bars_proofs.journals(radar.notes))
    monkeypatch.setattr(bars_proofs, "MAX_BYTES", size)
    steps = go(radar, 2)
    same_as_plain(radar, steps, before=state[0] / "live")
    assert radar.quick.why == {"raccourci indisponible": 6} and sum(p.stat().st_size for p in bars_proofs.journals(radar.notes)) == size
    assert verdict(radar)["verdict"] == "NON_CONCLUANT"


def test_a_journal_that_fills_during_the_pass_still_takes_the_divergence(radar, monkeypatch):
    radar.check = 6
    break_after_start(radar, monkeypatch, lambda: monkeypatch.setattr(bars_proofs, "MAX_BYTES", 0))
    wrong(monkeypatch)
    go(radar)
    assert [line["kind"] for line in lines(radar)][-3:] == ["start", "divergence", "end"] and verdict(radar)["verdict"] == "FAIL"


def _journal(radar):
    return bars_proofs.journals(radar.notes)[-1]


TAMPERS = {
    "coupée": lambda rows: [*rows[:-1], rows[-1][:40]],
    "coupée au milieu": lambda rows: [*rows[:3], rows[3][:40], *rows[4:]],
    "effacée": lambda rows: rows[:2] + rows[3:],
    "dernière effacée": lambda rows: rows[:-1],
    "passe entière effacée": lambda rows: rows[:2] + rows[4:],
    "début du journal effacé": lambda rows: rows[2:],
    "répétée": lambda rows: rows[:3] + rows[2:],
    "modifiée": lambda rows: [rows[0], rows[1].replace(b'"divergent":[]', b'"divergent": []'), *rows[2:]],
    "échangées": lambda rows: [rows[1], rows[0], *rows[2:]],
    "vide": lambda rows: [],
}


@pytest.mark.parametrize("name", TAMPERS)
def test_a_damaged_journal_is_never_ok(radar, name):
    go(radar, 2)
    passes = sum(line["kind"] == "start" for line in lines(radar))
    assert verdict(radar)["verdict"] == "OK"
    path = _journal(radar)
    rows = [row for row in path.read_bytes().split(b"\n") if row]
    path.write_bytes(b"".join(b"\n" + row + b"\n" for row in TAMPERS[name](rows)))
    assert verdict(radar, passes)["verdict"] == "NON_CONCLUANT"


def test_a_torn_line_spoils_neither_the_next_nor_a_known_divergence(radar, monkeypatch):
    with monkeypatch.context() as broken:
        radar.check = 6
        wrong(broken)
        go(radar)
    path = _journal(radar)
    path.write_bytes(path.read_bytes()[:-60])
    for proof in radar.notes.glob("divergence-*"):
        proof.unlink()
    go(radar, 1, start=HOUR + 260)
    found = verdict(radar)
    assert lines(radar)[-1]["verdict"] == "OK" and found["verdict"] == "FAIL" and any("illisible" in d for d in found["doubt"])


def test_a_proof_file_alone_is_a_fail(radar):
    go(radar)
    (radar.notes / "divergence-T1_USDT-0.avant").write_bytes(b"")
    assert verdict(radar)["verdict"] == "FAIL"


def test_a_journal_that_was_wiped_is_noticed(radar):
    shutil.rmtree(radar.notes)
    radar.notes.mkdir()
    go(radar)
    assert lines(radar)[0]["lost_before"] is True and lines(radar)[0]["n"] == 3 and verdict(radar)["verdict"] == "NON_CONCLUANT"


def test_the_command(radar, monkeypatch):
    go(radar)
    root = Path(bars_proofs.__file__).resolve().parents[2]
    call = [sys.executable, "-m", "observability.scanner_radar.bars_proofs", str(radar.notes), "--candles", str(radar.live)]
    done = [subprocess.run([*call, *more], cwd=root, capture_output=True, text=True) for more in (["--passes", "3"], [])]
    assert [d.returncode for d in done] == [0, 3] and json.loads(done[0].stdout)["verdict"] == "OK"
