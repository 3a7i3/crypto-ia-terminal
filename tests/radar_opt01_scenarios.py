"""Scénarios du contrat RADAR-OPT-01, sans pytest ni réseau, pour tourner aussi sur R0 :

    python tests/radar_opt01_scenarios.py DOSSIER_R0 > tests/fixtures/radar_opt01_r0.json
"""

import hashlib
import json
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

sys.path.append(str(Path(__file__).parent))
from radar_opt01_world import START, VENUES, Radar, World  # noqa: E402

COINS = [(f"T{i}", venue) for i, venue in enumerate(VENUES)]
MIDNIGHT = START + 4 * 3600
HOUR = START + 3600


def run(world, radar, times, markets=COINS, before=None) -> list:
    out = []
    for i, at in enumerate(times):
        world.now_ms = int(at * 1000)
        followed = before(i, at) if before else None
        out.append(radar.step(markets if followed is None else followed))
    return out


# ── Scénarios : (heures de passe, accidents) ────────────────────────────────


def minutes(start, count, second=20):
    return [start + 60 * i + second for i in range(count)]


def quiet(world):
    return minutes(HOUR - 180, 8), None


def boundaries(world):
    """Frontières de 5 min, 15 min, 1 h et minuit UTC."""
    return minutes(HOUR - 60, 3) + minutes(MIDNIGHT - 120, 5) + minutes(MIDNIGHT + 240, 3) + minutes(MIDNIGHT + 840, 3), None


def settling(world):
    """Une bougie ouverte devient close 15 s après sa fin, à la milliseconde."""
    return [HOUR + s for s in (-1, 0, 5, 14.999, 15, 15.001, 59, 74.999, 75)], None


def corrected(world):
    """Dans le recouvrement : tout est relu. Plus ancienne : R0 ne la voit pas."""
    for coin, venue in COINS[:3]:
        world.changed[venue, coin, HOUR - 120] = (HOUR + 60, Decimal(5))
    for coin, venue in COINS[3:]:
        world.changed[venue, coin, HOUR - 1200] = (HOUR + 60, Decimal(5))
    return minutes(HOUR - 60, 6), None


def holes(world):
    """Trou apparu, persistant puis comblé ; trou déjà là à la première lecture ; plusieurs trous."""
    for i, (coin, venue) in enumerate(COINS):
        world.lost[venue, coin, HOUR + 60 * (i % 3)] = HOUR + 60 * 7 if i % 2 else 10**12
        world.lost[venue, coin, HOUR - 3600 - 60 * i] = HOUR + 60 * 5 if i % 3 else 10**12
        world.lost[venue, coin, HOUR + 180] = HOUR + 60 * 9
    return minutes(HOUR - 60, 12) + minutes(HOUR + 60 * 20, 2), None


def window(world):
    """Trous qui passent la minute d'il y a 24 h, puis la rétention de 25 h."""
    for i, (coin, venue) in enumerate(COINS):
        world.lost[venue, coin, HOUR - 86_400 + 60 * (2 + i % 2)] = 10**12
        world.lost[venue, coin, HOUR - 1499 * 60 + 60 * (3 + i)] = 10**12
    return minutes(HOUR, 6) + minutes(HOUR + 60 * 12, 6) + minutes(HOUR + 60 * 26, 6), None


def reference(world):
    """Changement d'exchange de référence, puis retour."""
    turned = [(coin, VENUES[(i + 1) % 6]) for i, (coin, _) in enumerate(COINS)]
    return minutes(HOUR, 7), lambda i, at: turned if i in (3, 4) else COINS


def away(world):
    """Sortie puis retour : fichier encore là, puis oublié."""
    times = minutes(HOUR, 3) + minutes(HOUR + 60 * 40, 2) + minutes(HOUR + 60 * 180, 2)
    return times, lambda i, at: COINS[:2] if i == 2 else COINS[3:] if i in (3, 4) else COINS


def clock(world):
    """Recul d'une minute et d'une heure, saut de 3 h, puis de 30 h."""
    return [HOUR + s for s in (20, 80, 20, 140, -3500, 200, 11_000, 11_060, 119_060, 119_120)], None


def answers(world):
    """Doublons, désordre, retard, réponse vide, coupée ou absente."""
    kinds = ["dup", "disorder", "late", "empty", "cut", "down"]

    def before(i, at):
        world.answers = {}
        if i in (2, 3, 5):
            world.answers = {(venue, coin): kinds[(n + i) % 6] for n, (coin, venue) in enumerate(COINS)}

    return minutes(HOUR - 120, 8), before


def silent(world):
    """Aucun échange pendant vingt minutes sur les exchanges qui se taisent (cas EIGEN_USDT)."""
    coin = ("T4", "KUCOIN")
    for at in range(HOUR, HOUR + 1200, 60):
        world.lost["KUCOIN", "T4", at] = 10**12
    return minutes(HOUR - 60, 14), lambda i, at: [coin]


SCENARIOS = {f.__name__: f for f in (quiet, boundaries, settling, corrected, holes, window, reference, away, clock, answers, silent)}


def play(name, folder, check=None) -> tuple:
    world = World(7)
    radar = Radar(world, folder, check)
    times, before = SCENARIOS[name](world)
    return run(world, radar, times, before=before), radar


def digest(steps) -> list:
    return [hashlib.sha256(json.dumps(step, sort_keys=True).encode()).hexdigest() for step in steps]


if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    found = {}
    for scenario in SCENARIOS:
        with tempfile.TemporaryDirectory() as folder:
            found[scenario] = digest(play(scenario, Path(folder))[0])
    print(json.dumps(found, indent=1))
