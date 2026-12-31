"""RADAR-OPT-01 : contrat scientifique du calcul incrémental. Sans réseau.

Les scénarios tournent aussi sur R0 (0e8a490a), dont les empreintes sont figées : voir ``radar_opt01_scenarios.py``.
"""

import copy
import http.client
import itertools
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parent))
from radar_opt01_scenarios import COINS, HOUR, SCENARIOS, digest, minutes, play, run  # noqa: E402
from radar_opt01_world import Radar, World  # noqa: E402

GOLDEN = Path(__file__).parent / "fixtures" / "radar_opt01_r0.json"
@pytest.fixture(scope="module")
def golden():
    return json.loads(GOLDEN.read_text())


@pytest.mark.parametrize("name", SCENARIOS)
def test_same_as_r0(name, golden, tmp_path):
    """Résultat, demandes dans l'ordre et octets, éteint puis allumé."""
    assert digest(play(name, tmp_path / "off")[0]) == golden[name]
    steps, radar = play(name, tmp_path / "on", check=0)
    assert digest(steps) == golden[name]
    counts = [json.loads(line)["counts"] for line in (radar.notes / "incremental.jsonl").read_text().splitlines()]
    assert sum(c.get("raccourci", 0) for c in counts) > 0, "le raccourci n'a jamais servi : essai vide"


def test_scenarios_do_what_they_say(tmp_path):
    """Les accidents se voient bien dans les fichiers ou les demandes."""
    steps, _ = play("corrected", tmp_path / "a")
    assert len(steps[2]["urls"]["OKX"]) > 5 and len(steps[2]["urls"]["GATE"]) == 1
    assert steps[2]["out"]["failed"] == []
    steps, _ = play("silent", tmp_path / "b")
    failed = [bool(s["out"]["failed"]) for s in steps]
    assert failed[0] is False and failed[-1] is True
    steps, _ = play("answers", tmp_path / "c")
    assert any(s["out"]["failed"] for s in steps) and steps[-1]["out"]["failed"] == []


# ── Index ───────────────────────────────────────────────────────────────────

pytest.importorskip("observability.scanner_radar.bars_index", reason="R0 : pas d'index")
from observability.scanner_radar import bars, bars_collect, bars_index, collect  # noqa: E402


@pytest.fixture(scope="module")
def ready(tmp_path_factory):
    """Trois passes, avec un trou, puis l'état et le résultat de la suivante selon le calcul complet."""
    folder, world = tmp_path_factory.mktemp("pret"), World(7)
    for coin, venue in COINS:
        world.lost[venue, coin, HOUR - 7200] = 10**12
    radar = Radar(world, folder, check=0)
    run(world, radar, minutes(HOUR + 240, 3))
    plain = folder / "complet"
    shutil.copytree(radar.live, plain / "live", ignore=shutil.ignore_patterns(".*"))
    return radar.live, run(world, Radar(world, plain), [HOUR + 440])[0], world


def after(ready, folder, spoil=None, check=0, times=(HOUR + 440,)):
    """Passe suivante depuis une copie de l'état, ``spoil`` l'ayant abîmée."""
    live, _, world = ready
    shutil.copytree(live, folder / "live")
    radar = Radar(world, folder, check)
    if spoil:
        for path in sorted(radar.live.glob("*_USDT.json")):
            spoil(path)
    return run(world, radar, times)[-1], radar


def read_index(path):
    return bars_index.unseal(bars_index.index_path(path).read_bytes())


def test_an_intact_index_is_used_and_is_the_one_a_full_pass_would_write(ready, tmp_path):
    step, radar = after(ready, tmp_path)
    assert step == ready[1] and radar.quick.counts == {"raccourci": 6}
    for path in radar.live.glob("*_USDT.json"):
        raw = path.read_bytes()
        assert read_index(path) == bars_index.describe(raw, json.loads(raw), bars_index.rules())


def _mutations(body):
    """Chaque champ faussé, l'index étant ensuite rescellé : son empreinte et celle du fichier restent justes."""
    for key, value in {"format": 2, "rules": "0" * 64, "symbol": "X_USDT", "venue": "GATE2", "contract": "X", "size": 1}.items():
        yield key, {**body, key: value}
    for delta in (-60_000, 1, 10**9):
        yield f"read_ms {delta}", {**body, "read_ms": body["read_ms"] + delta}
    for name, part in body["series"].items():
        step = bars.STEP_S[name]
        for key, value in part.items():
            changes = [value + d for d in (-step, -1, 1, step, 10**7)] if key != "holes" else _holes(value, part, step)
            for change in changes:
                bad = copy.deepcopy(body)
                bad["series"][name][key] = change
                yield f"{name}.{key} {str(change)[:40]}", bad
        for keys in (("rows", "closed_rows"), ("at", "end"), ("last", "closed_last"), ("rows", "holes")):
            bad = copy.deepcopy(body)
            for key in keys:
                if key == "holes":
                    bad["series"][name][key] = [*part["holes"], part["first"] + 5 * step]
                else:
                    bad["series"][name][key] += -1 if key in ("rows", "closed_rows") else step
            yield f"{name} {keys}", bad


def _holes(value, part, step):
    inside = part["first"] + 7 * step
    return [[*value, inside], [inside], value[1:] + [inside] if value else [inside, inside], [part["first"]], [part["last"]], [inside + 1], value * 2 or [0]]


def test_every_wrong_field_is_noticed_even_with_right_digests(ready):
    live, _, world = ready
    version, seen = bars_index.rules(), 0
    for coin, venue in (COINS[0], COINS[4]):
        path = live / f"{coin}_USDT.json"
        raw, body, market = path.read_bytes(), read_index(path), Radar(world, live.parent).market(coin, venue)
        bars_index.verify(raw, body, version, market, path.stem, body["read_ms"] + 60_000)
        for what, bad in _mutations(body):
            with pytest.raises(bars_index.Doubt):
                bars_index.verify(raw, bars_index.unseal(bars_index.seal(bad)), version, market, path.stem, body["read_ms"] + 60_000)
                pytest.fail(f"accepté : {what}")
            seen += 1
    assert seen > 200


def _reseal(change):
    def spoil(path):
        body = read_index(path)
        change(body)
        bars_index.index_path(path).write_bytes(bars_index.seal(body))

    return spoil


def _flip(path):
    raw = bytearray(bars_index.index_path(path).read_bytes())
    raw[len(raw) // 2] ^= 1
    bars_index.index_path(path).write_bytes(raw)


def _candle(change):
    return lambda path: path.write_bytes(change(path.read_bytes()))


def _index(change):
    return lambda path: bars_index.index_path(path).write_bytes(change(bars_index.index_path(path).read_bytes()))


SPOILS = {
    "absent": lambda p: bars_index.index_path(p).unlink(),
    "vide": _index(lambda raw: b""),
    "coupé": _index(lambda raw: raw[:200]),
    "octet changé": _flip,
    "trop grand": _index(lambda raw: raw + b" " * bars_index.MAX_INDEX),
    "dossier": lambda p: (bars_index.index_path(p).unlink(), bars_index.index_path(p).mkdir()),
    "positions": _reseal(lambda b: b["series"]["1m"].update(closed=b["series"]["1m"]["closed"] - 60)),
    "trous": _reseal(lambda b: b["series"]["1m"].update(holes=[] if b["series"]["1m"]["holes"] else [b["series"]["1m"]["first"] + 60])),
    "compteurs": _reseal(lambda b: b["series"]["15m"].update(rows=b["series"]["15m"]["rows"] - 1)),
    "autre code": _reseal(lambda b: b.update(rules="0" * 64)),
    "nombre illisible": _reseal(lambda b: b["series"]["1m"].update(at="8")),
    "liste": _index(lambda raw: bars_index.seal([])),
}


@pytest.mark.parametrize("name", SPOILS)
def test_a_doubtful_index_gives_the_full_result(ready, tmp_path, name):
    step, radar = after(ready, tmp_path, SPOILS[name])
    assert step == ready[1]
    assert "raccourci" not in radar.quick.counts and radar.quick.counts["complet"] == 6


FILES = {
    "coupé": lambda raw: raw[:50_000],
    "vide": lambda raw: b"",
    "autre format": lambda raw: raw.replace(b"market-candles/2", b"market-candles/9"),
    "minute ancienne": lambda raw: _tamper(raw, 500),
    "minute récente": lambda raw: _tamper(raw, -4),
    "pas du JSON": lambda raw: b"\xff" * 900,
    "trop grand": lambda raw: raw + b" " * bars.MAX_BYTES,
}


def _tamper(raw, position):
    doc = json.loads(raw)
    doc["series"]["1m"][position][5] = "123456789"
    return collect.encode(doc)


@pytest.mark.parametrize("name", FILES)
def test_a_changed_candle_file_is_treated_as_r0_does(ready, tmp_path, name):
    """Le fichier change après l'index : même suite que sans index, refus compris."""
    step, radar = after(ready, tmp_path / "on", _candle(FILES[name]))
    plain, _ = after(ready, tmp_path / "off", _candle(FILES[name]), check=None)
    assert step == plain and "raccourci" not in radar.quick.counts


def test_a_missing_candle_file_and_orphans(ready, tmp_path):
    step, radar = after(ready, tmp_path / "on", lambda p: p.unlink())
    plain, _ = after(ready, tmp_path / "off", lambda p: p.unlink(), check=None)
    assert step == plain
    (radar.live / "T0_USDT.json").unlink()
    run(ready[2], radar, [HOUR + 500], COINS[1:])
    assert not (radar.live / ".T0_USDT.index").exists() and (radar.live / ".T1_USDT.index").exists()


def test_a_change_of_code_outdates_every_index(ready, tmp_path, monkeypatch):
    monkeypatch.setattr(bars_index, "rules", lambda: "f" * 64)
    step, radar = after(ready, tmp_path)
    assert step == ready[1] and radar.quick.why == {"version": 6}


# ── Écritures impossibles et interruptions ──────────────────────────────────


def test_an_index_that_cannot_be_written_never_cancels_a_publication(ready, tmp_path, monkeypatch):
    plain = collect.store

    def store(path, raw, limit=None):
        if path.name.startswith("."):
            raise OSError("disque plein")
        plain(path, raw, limit)

    monkeypatch.setattr(collect, "store", store)
    step, radar = after(ready, tmp_path)
    assert step == ready[1] and radar.quick.counts["index non écrit"] == 6
    monkeypatch.undo()
    following = run(ready[2], radar, [HOUR + 500])[0]
    assert radar.quick.why == {"empreinte du fichier": 6} and following["out"] == {"written": 6, "failed": []}


def test_a_candle_file_that_cannot_be_written_is_the_same_failure(ready, tmp_path, monkeypatch):
    plain = os.replace

    def replace(a, b):
        if str(b).endswith("T1_USDT.json"):
            raise OSError("refusé")
        plain(a, b)

    monkeypatch.setattr(os, "replace", replace)
    step, radar = after(ready, tmp_path / "on")
    full, _ = after(ready, tmp_path / "off", check=None)
    assert step == full and step["out"]["failed"] == ["T1_USDT"]
    assert not list(radar.live.glob(".radar-*"))


def test_without_a_place_for_proofs_everything_is_computed_in_full(ready, tmp_path):
    shutil.copytree(ready[0], tmp_path / "live")
    radar = Radar(ready[2], tmp_path, 0)
    radar.notes.rmdir()
    radar.notes = tmp_path / "absent"
    assert run(ready[2], radar, [HOUR + 440])[0] == ready[1]
    assert radar.quick.why == {"raccourci indisponible": 6}


STOPS = {
    "avant le fichier": ("mkstemp", 1),
    "pendant le fichier temporaire": ("fsync", 1),
    "avant de remplacer le fichier": ("replace", 1),
    "fichier remplacé, avant l'index": ("mkstemp", 2),
    "pendant l'index temporaire": ("fsync", 2),
    "avant de remplacer l'index": ("replace", 2),
    "index remplacé": ("replaced", 2),
    "au milieu des instruments": ("replaced", 5),
    "au milieu, entre fichier et index": ("replaced", 7),
}


@pytest.mark.parametrize("name", STOPS)
def test_a_killed_pass_resumes_like_r0(ready, tmp_path, name):
    """Le processus meurt vraiment à l'étape dite. La suite doit être celle du calcul complet sur les mêmes fichiers."""
    where, count = STOPS[name]
    shutil.copytree(ready[0], tmp_path / "on" / "live")
    child = os.fork()
    if child == 0:
        turns = itertools.count(1)

        def dying(real, last):
            def call(*args, **kwargs):
                turn = next(turns)
                if turn == count and not last:
                    if where == "fsync":
                        os.ftruncate(args[0], 1000)
                    os._exit(77)
                out = real(*args, **kwargs)
                if turn == count:
                    os._exit(77)
                return out

            return call

        module, attr = (collect.tempfile, "mkstemp") if where == "mkstemp" else (os, "replace" if where == "replaced" else where)
        setattr(module, attr, dying(getattr(module, attr), where == "replaced"))
        try:
            run(ready[2], Radar(ready[2], tmp_path / "on", 0), [HOUR + 440], COINS)
        finally:
            os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 77
    live = tmp_path / "on" / "live"
    for path in live.glob("*_USDT.json"):
        bars.validate(json.loads(path.read_bytes()))  # jamais de fichier à moitié écrit
    shutil.copytree(live, tmp_path / "off" / "live", ignore=shutil.ignore_patterns(".*"))
    times = [HOUR + 440, HOUR + 500, HOUR + 560]
    radar = Radar(ready[2], tmp_path / "on", 0)
    assert run(ready[2], radar, times) == run(ready[2], Radar(ready[2], tmp_path / "off"), times)
    assert radar.quick.counts == {"raccourci": 6}


def test_an_answer_cut_on_the_way_stops_the_pass_as_before(ready, tmp_path, monkeypatch):
    """RADAR-NET-01 : ``IncompleteRead`` arrête toute la passe, avec ou sans raccourci. Rien n'est changé ici."""
    plain = World.get

    def cut(self, url):
        if "T3_USDT" in url:
            raise http.client.IncompleteRead(b"", 5)
        return plain(self, url)

    monkeypatch.setattr(World, "get", cut)
    left = []
    for name, check in (("on", 0), ("off", None)):
        shutil.copytree(ready[0], tmp_path / name / "live")
        radar = Radar(ready[2], tmp_path / name, check)
        with pytest.raises(http.client.IncompleteRead):
            run(ready[2], radar, [HOUR + 440])
        left.append((radar.prints(), radar.world.urls))
    assert left[0] == left[1]


# ── Contrôle tournant ───────────────────────────────────────────────────────


def test_four_by_four_every_asset_in_turn(ready, tmp_path):
    live, _, world = ready
    shutil.copytree(live, tmp_path / "live")
    radar, turns = Radar(world, tmp_path, 4), []
    for at in minutes(HOUR + 420, 6):
        step = run(world, radar, [at])[0]
        turns.append([s[:2] for s in radar.quick.turn])
        assert sum(map(len, step["urls"].values())) == 7  # l'heure et une demande par actif : aucun appel de plus
        assert radar.quick.counts == {"raccourci": 6, "contrôlé": 4}
    assert turns[:3] == [["T0", "T1", "T2", "T3"], ["T4", "T5", "T0", "T1"], ["T2", "T3", "T4", "T5"]] and turns[3:] == turns[:3]


def test_a_divergence_is_replaced_kept_and_declared(ready, tmp_path, monkeypatch):
    plain = bars_index.build

    def wrong(raw, body, *args):
        new, index = plain(raw, body, *args)
        return new.replace(b'"PERP"', b'"SWAP"') if body["symbol"] == "T2_USDT" else new, index

    monkeypatch.setattr(bars_index, "build", wrong)
    step, radar = after(ready, tmp_path, check=6)
    assert step == ready[1] and radar.quick.divergent == ["T2_USDT"]
    assert not (radar.live / ".T2_USDT.index").exists() and (radar.notes / "T2_USDT.dernier-index").exists()
    kept = {p.suffix: p.read_bytes() for p in radar.notes.glob("divergence-T2_USDT-*")}
    assert set(kept) == {".avant", ".raccourci", ".complet"} and kept[".complet"] == (radar.live / "T2_USDT.json").read_bytes()
    assert b"SWAP" in kept[".raccourci"]
    note = json.loads((radar.notes / "incremental.jsonl").read_text().splitlines()[-1])
    assert (note["verdict"], note["divergent"]) == ("FAIL", ["T2_USDT"])


def test_a_full_journal_still_takes_a_divergence(tmp_path, monkeypatch):
    monkeypatch.setattr(bars_index, "MAX_NOTES", 0)
    (tmp_path / "incremental.jsonl").write_text("")
    for divergent, lines in (([], 0), (["T1_USDT"], 1)):
        quick = bars_index.Incremental(tmp_path, collect.encode, collect.store)
        quick.divergent += divergent
        quick.finish(tmp_path, 1)
        assert len((tmp_path / "incremental.jsonl").read_text().splitlines()) == lines


def test_a_refusal_of_the_full_computation_wins(ready, tmp_path, monkeypatch):
    monkeypatch.setattr(bars_collect, "read_at", lambda *a: (_ for _ in ()).throw(bars.SourceInvalid("refus")))
    step, radar = after(ready, tmp_path, check=6)
    assert step["out"] == {"written": 0, "failed": [f"{c}_USDT" for c, _ in COINS]} and len(radar.quick.divergent) == 6


# ── Commande ────────────────────────────────────────────────────────────────


def test_the_option_is_off_by_default_and_says_nothing_in_the_summary(tmp_path, monkeypatch, capsys):
    made, doc = [], {"rows": [], "window": {"end_ms": 1}, "coverage": {}, "venues": []}
    monkeypatch.setattr(collect, "run_pass", lambda c, p, s: (doc, {}))
    monkeypatch.setattr(collect, "load", lambda path: None)
    real = bars_index.Incremental
    monkeypatch.setattr(bars_index, "Incremental", lambda *a: made.append(a) or real(*a))
    args = ["--output", str(tmp_path / "radar.json"), "--candles", str(tmp_path)]
    assert collect.main(args, clients={}) == 0 and made == []
    before = capsys.readouterr()
    notes = tmp_path / "notes"
    notes.mkdir()
    assert collect.main([*args, "--incremental", str(notes)], clients={}) == 0 and len(made) == 1
    assert capsys.readouterr() == before and (notes / "incremental.jsonl").exists()


def test_a_divergence_is_declared_even_when_the_pass_fails(tmp_path, monkeypatch):
    def broken(*_):
        raise collect.PassFailed("prix illisibles")

    monkeypatch.setattr(collect, "run_pass", broken)
    monkeypatch.setattr(collect, "load", lambda path: None)
    notes = tmp_path / "notes"
    notes.mkdir()
    args = ["--output", str(tmp_path / "radar.json"), "--candles", str(tmp_path), "--incremental", str(notes)]
    assert collect.main(args, clients={}) == 1 and (notes / "incremental.jsonl").exists()


def test_installed_units_do_not_turn_it_on():
    root = Path(__file__).resolve().parents[1] / "deploy"
    assert not [p for p in root.rglob("*") if p.is_file() and b"--incremental" in p.read_bytes()]
