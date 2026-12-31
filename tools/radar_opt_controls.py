"""RADAR-OPT-01 : contrôle tournant et preuves de R3, situations provoquées. Le code étudié n'est pas modifié : seulement observé.

    python tools/radar_opt_controls.py DOSSIER_DU_CODE DOSSIER_DES_ESSAIS SORTIE.jsonl

``observe`` note, pour chaque actif, ce qui s'est vraiment passé : choisi, comparé, refait en entier, sauté.
"""

import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

CODE, TESTS, OUTPUT = sys.argv[1], sys.argv[2], Path(sys.argv[3])
sys.path[:0] = [CODE]
sys.path.append(TESTS)
from radar_opt01_scenarios import COINS, HOUR, minutes  # noqa: E402
from radar_opt01_world import Radar, World  # noqa: E402

from observability.scanner_radar import bars_index, collect  # noqa: E402

SEEN: list = []
_full, _refresh = bars_index.Incremental._full, bars_index.Incremental.refresh


def full(self, client, market, path, raw, read_ms, fresh, ready):
    out = _full(self, client, market, path, raw, read_ms, fresh, ready)
    SEEN.append(("compared" if ready is not None else "full_rebuild", market.symbol))
    return out


def refresh(self, client, market, path, now_ms):
    try:
        _refresh(self, client, market, path, now_ms)
    except Exception:
        SEEN.append(("failed", market.symbol))
        raise


bars_index.Incremental._full, bars_index.Incremental.refresh = full, refresh


def one(world, radar, at, markets=COINS) -> dict:
    """Une passe : ce que dit le journal, et ce qui s'est passé."""
    SEEN.clear()
    world.now_ms = int(at * 1000)
    journal = radar.notes / "incremental.jsonl"
    before = journal.read_bytes() if journal.is_file() else b""
    error = None
    try:
        out = radar.step(markets)["out"]
    except BaseException as exc:
        out, error = None, repr(exc)
    after = journal.read_bytes() if journal.is_file() else b""
    lines = after[len(before) :].decode(errors="replace").splitlines()
    quick = radar.quick
    selected = [s[:-5] for s in (quick.turn or [])] if quick else []
    happened = {kind: sorted(s[:-5] for k, s in SEEN if k == kind) for kind in ("compared", "full_rebuild", "failed")}
    told = None
    if lines:
        try:
            told = json.loads(lines[-1])
        except ValueError:
            told = {"verdict": "ligne illisible"}
    return {
        "journal_checked": [s[:-5] for s in told["checked"]] if told and "checked" in told else None, "journal_verdict": told and told["verdict"],
        "selected": selected, **happened, "skipped": sorted(set(selected) - set(happened["compared"]) - set(happened["full_rebuild"])),
        "divergent": [s[:-5] for s in quick.divergent] if quick else [], "out": out, "error": error,
    }  # fmt: skip


def world_of(folder: Path, check: int = 2):
    world = World(7)
    radar = Radar(world, folder, check)
    for at in minutes(HOUR + 60, 2):
        one(world, radar, at)
    return world, radar


CASES = {}


def case(function):
    CASES[function.__name__] = function
    return function


# ── Contrôle tournant ───────────────────────────────────────────────────────


@case
def ordinaire(folder):
    world, radar = world_of(folder)
    return [one(world, radar, at) for at in minutes(HOUR + 200, 6)]


@case
def classement_change(folder):
    """T3 sort du classement chaque fois que son tour arrive."""
    world, radar = world_of(folder)
    rows = []
    for at in minutes(HOUR + 200, 12):
        cursor = json.loads((radar.live / ".controle").read_bytes())["after"]
        names = sorted(f"{c}_USDT" for c, _ in COINS)
        following = ([s for s in names if s > cursor] + [s for s in names if s <= cursor])[:2]
        rows.append(one(world, radar, at, [m for m in COINS if m[0] != "T3" or "T3_USDT" not in following]))
    return rows


@case
def actif_en_panne_a_son_tour(folder):
    """T3 ne répond pas à chacun de ses tours, et répond le reste du temps."""
    world, radar = world_of(folder)
    rows = []
    for at in minutes(HOUR + 200, 12):
        cursor = json.loads((radar.live / ".controle").read_bytes())["after"]
        world.answers = {("GATE", "T3"): "down"} if cursor in ("T1_USDT", "T2_USDT") else {}
        rows.append(one(world, radar, at))
    return rows


@case
def tout_en_panne(folder):
    world, radar = world_of(folder)
    world.answers = {(v, c): "down" for c, v in COINS}
    rows = [one(world, radar, at) for at in minutes(HOUR + 200, 3)]
    world.answers = {}
    return rows + [one(world, radar, at) for at in minutes(HOUR + 400, 3)]


@case
def index_absent(folder):
    world, radar = world_of(folder)
    (radar.live / ".T2_USDT.index").unlink()
    return [one(world, radar, at) for at in minutes(HOUR + 200, 3)]


@case
def reconstruction_a_chaque_tour(folder):
    """Une réponse corrigée force le calcul complet de T3 chaque fois que vient son tour."""
    world, radar = world_of(folder)
    rows = []
    for at in minutes(HOUR + 200, 9):
        cursor = json.loads((radar.live / ".controle").read_bytes())["after"]
        if cursor == "T1_USDT":
            (radar.live / ".T3_USDT.index").unlink(missing_ok=True)
        rows.append(one(world, radar, at))
    return rows


@case
def curseur_impossible_a_ecrire(folder):
    world, radar = world_of(folder)
    (radar.live / ".controle").unlink()
    (radar.live / ".controle").mkdir()
    return [one(world, radar, at) for at in minutes(HOUR + 200, 6)]


@case
def mort_avant_finish(folder):
    """Le processus meurt après les bougies, avant ``finish``, à chaque passe."""
    world, radar = world_of(folder)
    plain, rows = bars_index.Incremental.finish, []
    bars_index.Incremental.finish = lambda self, live, now: None
    for at in minutes(HOUR + 200, 6):
        rows.append(one(world, radar, at))
    bars_index.Incremental.finish = plain
    return rows


# ── Preuves ─────────────────────────────────────────────────────────────────


def wrong(symbols=("T2_USDT",)):
    plain = bars_index.build

    def build(raw, body, *args):
        new, index = plain(raw, body, *args)
        return (new.replace(b'"PERP"', b'"SWAP"') if body["symbol"] in symbols else new), index

    bars_index.build = build


@case
def divergence_journal_plein(folder):
    world, radar = world_of(folder, 6)
    bars_index.MAX_NOTES = 0
    rows = [one(world, radar, HOUR + 200)]
    wrong()
    return rows + [one(world, radar, HOUR + 260)]


@case
def divergence_disque_plein(folder):
    """Vrai système de fichiers plein : tmpfs de 100 Ko, rempli après l'ouverture de la passe."""
    small = folder / "petit"
    small.mkdir()
    subprocess.run(["mount", "-t", "tmpfs", "-o", "size=100k", "tmpfs", str(small)], check=True)
    try:
        world, radar = world_of(folder, 6)
        radar.notes = small
        try:
            with (small / "bouchon").open("wb") as stream:
                stream.write(b"x" * 200_000)
        except OSError:
            pass
        wrong()
        return [one(world, radar, HOUR + 200)]
    finally:
        subprocess.run(["umount", str(small)], check=True)


@case
def divergence_permission_retiree(folder):
    """Droits retirés entre l'ouverture de la passe et la divergence. Compte ordinaire : l'administrateur passerait outre."""
    world, radar = world_of(folder, 6)
    for root, names, files in os.walk(folder):
        for name in [root, *(os.path.join(root, n) for n in names + files)]:
            os.chown(name, 65534, 65534)
    os.setresgid(65534, 65534, 65534)
    os.setresuid(65534, 65534, 65534)
    (radar.notes / "incremental.jsonl").chmod(0o400)
    wrong()
    plain = bars_index.Incremental.start

    def start(self, *args):
        plain(self, *args)
        self.notes.chmod(0o500)

    bars_index.Incremental.start = start
    rows = [one(world, radar, HOUR + 200)]
    radar.notes.chmod(0o700)
    return rows


@case
def divergence_ecriture_coupee(folder):
    """La ligne du journal est coupée après 40 octets, puis une passe saine suit."""
    world, radar = world_of(folder, 6)
    plain_build = bars_index.build
    wrong()
    rows = [one(world, radar, HOUR + 200)]
    path = radar.notes / "incremental.jsonl"
    raw = path.read_bytes()
    path.write_bytes(raw[: raw[:-1].rindex(b"\n") + 41])
    bars_index.build = plain_build
    rows.append(one(world, radar, HOUR + 260))
    readable = []
    for line in path.read_bytes().splitlines():
        try:
            readable.append(json.loads(line)["verdict"])
        except ValueError:
            readable.append("illisible")
    rows[-1]["journal_entier"] = readable
    return rows


@case
def divergence_dossier_disparu(folder):
    world, radar = world_of(folder, 6)
    wrong()
    plain = bars_index.Incremental.start

    def start(self, *args):
        plain(self, *args)
        self.notes.rename(self.notes.with_name("parti"))

    bars_index.Incremental.start = start
    return [one(world, radar, HOUR + 200)]


@case
def plus_de_vingt_preuves(folder):
    world, radar = world_of(folder, 6)
    for i in range(20):
        (radar.notes / f"divergence-ANCIEN{i}.avant").write_bytes(b"")
    wrong()
    rows = [one(world, radar, HOUR + 200)]
    rows[0]["preuves_de_T2"] = len(list(radar.notes.glob("divergence-T2*")))
    return rows


@case
def divergence_puis_publication_refusee(folder):
    world, radar = world_of(folder, 6)
    wrong()
    plain = os.replace

    def replace(a, b):
        if str(b).endswith("T2_USDT.json"):
            raise OSError("refusé")
        plain(a, b)

    os.replace = replace
    rows = [one(world, radar, HOUR + 200)]
    os.replace = plain
    rows[0]["preuves_de_T2"] = len(list(radar.notes.glob("divergence-T2*")))
    return rows


@case
def divergence_puis_mort(folder):
    """Le processus meurt entre la divergence et ``finish``."""
    world, radar = world_of(folder, 6)
    wrong()
    child = os.fork()
    if child == 0:
        bars_index.Incremental.finish = lambda self, live, now: os._exit(77)
        one(world, radar, HOUR + 200)
        os._exit(1)
    code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    lines = [json.loads(x)["verdict"] for x in (radar.notes / "incremental.jsonl").read_text().splitlines()]
    return [{"code": code, "journal_entier": lines, "preuves_de_T2": len(list(radar.notes.glob("divergence-T2*")))}]


@case
def curseur_et_divergence(folder):
    world, radar = world_of(folder, 6)
    (radar.live / ".controle").unlink()
    (radar.live / ".controle").mkdir()
    wrong()
    return [one(world, radar, HOUR + 200)]


def main() -> None:
    if len(sys.argv) > 4:
        rows = CASES[sys.argv[4]](Path(sys.argv[5]))
        with OUTPUT.open("a") as stream:
            for i, row in enumerate(rows):
                stream.write(json.dumps({"case": sys.argv[4], "passe": i, **row}, ensure_ascii=False) + "\n")
        return
    collect.encode({})
    for name in CASES:  # un processus par situation : les altérations ne se mélangent pas
        with tempfile.TemporaryDirectory() as folder:
            os.chmod(folder, 0o755)
            work = Path(folder) / "essai"
            work.mkdir()
            OUTPUT.touch()
            OUTPUT.chmod(0o666)
            done = subprocess.run([sys.executable, "-B", __file__, CODE, TESTS, str(OUTPUT), name, str(work)], capture_output=True, text=True)
            print(name, done.returncode, done.stderr[-400:])
    print(Counter(json.loads(x)["case"] for x in OUTPUT.open()))


if __name__ == "__main__":
    main()
