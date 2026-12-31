"""EX-MKT-14 : volume en plus, propagation, cycle de vie et état du marché, tirés des volumes déjà gardés.

Fonction pure, sans réseau : elle décrit le classement publié et n'alimente aucune décision.
"""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_left, insort
from decimal import Decimal
from pathlib import Path
from statistics import median

from observability.scanner_radar import volumes
from observability.scanner_radar.contract import REFERENCE_WINDOWS, SAME_HOUR_OFFSETS, USUAL_BOUND, VENUE_NAMES, WINDOW_MS
from observability.scanner_radar.profiling import span

SCHEMA = "market-signals/1"
NAME = "signaux.json"  # à côté du contexte
MAX_BYTES = 1_000_000
PHASES = ("NEW", "RISING", "STEADY", "FADING")
SPREADS = ("ONE", "SEVERAL", "ALL", "NONE", "UNKNOWN")
UNUSUAL = 2  # repère d'affichage : au moins deux fois le volume habituel ; ni seuil de décision, ni signal
VENUE_USUAL_USDT = 1_000  # sous ce volume habituel par quart d'heure, le multiple d'un exchange ne veut rien dire
DAY = 96
RISING, FADING = 1.25, 0.5


def multiples(amounts: list, count: int = DAY) -> list:
    """Multiples des ``count`` derniers quarts d'heure, du plus ancien au plus récent.

    Les volumes gardés couvrent sept jours avant le dernier quart d'heure : plus on recule, plus la référence est
    courte, sans descendre sous six jours sur les dernières 24 h. Même règle que ``compute.habit``.
    """
    first = max(1, len(amounts) - count)
    week: list = []
    holes = 0
    for value in amounts[max(0, first - REFERENCE_WINDOWS) : first]:
        holes += value is None
        if value is not None:
            insort(week, value)
    out: list = [None] * (count - (len(amounts) - first))
    for at in range(first, len(amounts)):
        same = [amounts[at - off] for off in SAME_HOUR_OFFSETS if at >= off]
        now = amounts[at]
        if holes or now is None or not same or None in same:
            out.append(None)
        else:
            half = len(week) // 2
            seven = week[half] if len(week) % 2 else (week[half - 1] + week[half]) / 2
            usual = min(max(median(same), seven / USUAL_BOUND), seven * USUAL_BOUND)
            out.append(now / usual if usual else None)
        # La semaine glisse d'un quart d'heure : l'arrivant entre, le plus ancien sort.
        holes += now is None
        if now is not None:
            insort(week, now)
        if at >= REFERENCE_WINDOWS:
            old = amounts[at - REFERENCE_WINDOWS]
            holes -= old is None
            if old is not None:
                week.pop(bisect_left(week, old))
    return out


def runs(history: list) -> list:
    """Suites de quarts d'heure inhabituels ``(premier, dernier)``, de la plus ancienne à la plus récente."""
    found: list = []
    for i, value in enumerate(history):
        if value is None or value < UNUSUAL:
            continue
        if found and found[-1][1] == i - 1:
            found[-1][1] = i
        else:
            found.append([i, i])
    return found


def phase(values: list) -> str:
    """``values`` : multiples de l'épisode en cours, du premier au dernier quart d'heure."""
    if len(values) == 1:
        return "NEW"
    if values[-1] >= values[-2] * RISING:
        return "RISING"
    return "FADING" if values[-1] <= max(values) * FADING else "STEADY"


def _episode(history: list, end_ms: int) -> dict | None:
    found = runs(history)
    if not found or found[-1][1] != len(history) - 1:
        return None
    first = found[-1][0]
    values = history[first:]
    top = max(range(len(values)), key=lambda i: values[i])
    return {
        "since_ms": end_ms - len(values) * WINDOW_MS,
        # Rien ne prouve le début si le quart d'heure d'avant est inconnu ou hors des 24 h.
        "since_known": first > 0 and history[first - 1] is not None,
        "quarters": len(values),
        "phase": phase(values),
        "peak": round(values[top], 2),
        "peak_ms": end_ms - (len(values) - 1 - top) * WINDOW_MS,
    }


def _venue(part: dict, amounts: list, end_ms: int) -> dict:
    volume, usual = Decimal(part["volume_usdt"]), Decimal(part["usual_usdt"])
    out = {"venue": part["venue"], "state": "TOO_SMALL", "multiple": None, "since_ms": None}
    if usual < VENUE_USUAL_USDT:
        return out
    out |= {"state": "QUIET", "multiple": round(float(volume / usual), 2)}
    if volume >= usual * UNUSUAL:
        past = multiples(amounts)[:-1]
        count = next((i for i, v in enumerate(reversed(past)) if v is None or v < UNUSUAL), len(past)) + 1
        out |= {"state": "ACTIVE", "since_ms": end_ms - count * WINDOW_MS}
    return out


def spread(venues: list) -> str:
    """Étendue de l'activité entre les exchanges au volume habituel suffisant."""
    judged = [v for v in venues if v["state"] != "TOO_SMALL"]
    active = [v for v in judged if v["state"] == "ACTIVE"]
    if len(judged) < 2:
        return "UNKNOWN"
    if not active:
        return "NONE"
    return "ONE" if len(active) == 1 else "ALL" if len(active) == len(judged) else "SEVERAL"


def basis(radar: dict) -> str:
    """Empreinte de ce qui est lu dans le classement : inchangée, il n'y a rien à recalculer."""
    seen = [[r["symbol"], r["multiple"], r["volume_usdt"], r["usual_usdt"], r["change_pct"], [v["volume_usdt"] for v in r["venues"]]]
            for r in radar["rows"] if r["status"] == "RANKED"]  # fmt: skip
    return hashlib.sha256(json.dumps([radar["window"]["end_ms"], seen]).encode()).hexdigest()


def publication(radar: dict, book: dict) -> dict:
    """``book`` : ``{exchange: {contrat: lecture}}``, tel que gardé dans volumes.json."""
    end_ms = radar["window"]["end_ms"]
    ranked = [row for row in radar["rows"] if row["status"] == "RANKED"]
    assets = {}
    for row in ranked:
        held = {}
        for part in row["venues"]:
            entry = book[part["venue"]][part["contract"]]
            if entry["start"] * 1000 != radar["window"]["start_ms"]:
                raise ValueError("volumes d'un autre quart d'heure")
            held[part["venue"]] = [None if v in (None, False) else float(v) for v in entry["amounts"]]
        total = [None if None in values else sum(values) for values in zip(*held.values())]
        # Le dernier quart d'heure est celui du classement publié, au chiffre près.
        history = [*multiples(total)[:-1], row["multiple"]]
        venues = [_venue(part, held[part["venue"]], end_ms) for part in row["venues"]]
        assets[row["symbol"]] = {
            "excess_usdt": format(Decimal(row["volume_usdt"]) - Decimal(row["usual_usdt"]), "f"),
            "spread": spread(venues),
            "venues": venues,
            "episode": _episode(history, end_ms),
            "episodes_24h": len(runs(history)),
            "history": [None if v is None else round(v, 2) for v in history],
        }
    by_excess = sorted(assets, key=lambda s: (-Decimal(assets[s]["excess_usdt"]), s))
    current = [r["symbol"] for r in ranked if assets[r["symbol"]]["episode"]]
    recent = sorted(current, key=lambda s: -assets[s]["episode"]["since_ms"])  # à égalité : ordre du classement
    for name, order in (("rank_excess", by_excess), ("rank_recent", recent)):
        for item in assets.values():
            item[name] = None
        for i, symbol in enumerate(order, 1):
            assets[symbol][name] = i
    changes = [row["change_pct"] for row in ranked]
    volume, usual = (sum(Decimal(r[name]) for r in ranked) for name in ("volume_usdt", "usual_usdt"))
    return {
        "schema": SCHEMA,
        "window_end_ms": end_ms,
        "basis": basis(radar),
        "unusual": UNUSUAL,
        "venue_usual_usdt": VENUE_USUAL_USDT,
        "market": {
            "ranked": len(ranked),
            "unusual": len(current),
            "new": sum(assets[s]["episode"]["phase"] == "NEW" for s in current),
            "up": sum(c is not None and c > 0 for c in changes),
            "down": sum(c is not None and c < 0 for c in changes),
            "flat": sum(c == 0 for c in changes),
            "unknown": sum(c is None for c in changes),
            "volume_usdt": format(volume, "f"),
            "usual_usdt": format(usual, "f"),
            "multiple": round(float(volume / usual), 2) if usual else None,
        },
        "assets": assets,
    }


def publish(folder: Path, radar: dict, store: Path, write) -> bool:
    """Écrit les signaux du classement ``radar`` ; ``False`` s'ils sont déjà à jour."""
    path = folder / NAME
    try:
        with span("signals.check"):
            if validate(json.loads(path.read_bytes()))["basis"] == basis(radar):
                return False
    except (OSError, ValueError):
        pass
    with span("signals.load_volumes"):
        book = volumes.load(store)
    with span("signals.compute") as op:
        op.add(len(radar["rows"]))
        doc = validate(publication(radar, book))
    write(path, doc, MAX_BYTES)
    return True


def _asset_ok(item: dict) -> bool:
    episode = item["episode"]
    return (
        set(item) == {"excess_usdt", "spread", "venues", "episode", "episodes_24h", "history", "rank_excess", "rank_recent"}
        and Decimal(item["excess_usdt"]).is_finite()
        and item["spread"] in SPREADS
        and len(item["history"]) == DAY
        and all(v is None or v >= 0 for v in item["history"])
        and type(item["rank_excess"]) is int
        and (item["rank_recent"] is None) == (episode is None)
        and (episode is None or (episode["phase"] in PHASES and 1 <= episode["quarters"] <= DAY))
        and all(
            v["venue"] in VENUE_NAMES
            and (v["multiple"] is None) == (v["state"] == "TOO_SMALL")
            and (v["since_ms"] is None) == (v["state"] != "ACTIVE")
            for v in item["venues"]
        )
    )


def validate(doc) -> dict:
    """Refuse toute publication incomplète : ni valeur manquante, ni rang en double."""
    try:
        assets = doc["assets"].values()
        ranks = [sorted(a[name] for a in assets if a[name] is not None) for name in ("rank_excess", "rank_recent")]
        ok = (
            set(doc) == {"schema", "window_end_ms", "basis", "unusual", "venue_usual_usdt", "market", "assets"}
            and doc["schema"] == SCHEMA
            and type(doc["window_end_ms"]) is int
            and all(_asset_ok(a) for a in assets)
            and doc["market"]["ranked"] == len(assets)
            and len(ranks[0]) == len(assets)
            and all(rank == list(range(1, len(rank) + 1)) for rank in ranks)
        )
    except (ArithmeticError, AttributeError, KeyError, TypeError) as exc:
        raise ValueError(f"signaux illisibles : {exc!r}") from exc
    if not ok:
        raise ValueError("signaux hors contrat")
    return doc
