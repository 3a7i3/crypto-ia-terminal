"""Calcul pur de Market Pulse (contrat ``market-pulse/1``, docs/contracts/MKT_PULSE_01.md).

Ni réseau, ni fichier, ni rendu, ni décision. L'indice vaut ``I(t) = 100 × Σ w_i × P_i(t) / P_i(t0)`` où ``P_i(t)``
est la clôture de la minute qui finit à ``t``. Les poids sont fixés avant ``t0`` et ne changent pas avant l'ancrage
suivant. Une clôture absente rend l'indice inconnu : ni interpolation, ni poids redistribués sur les survivants.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

SCHEMA = "market-pulse/1"
MINUTE_S, DAY_S, WEEK_S = 60, 86_400, 604_800
QUARTER_S = 900
STEP_S = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600}
WEIGHTS = ("equal", "volume")
HUNDRED, ZERO = Decimal(100), Decimal(0)


@dataclass(frozen=True)
class Instrument:
    asset: str
    venue: str
    contract: str

    @property
    def symbol(self) -> str:
        return f"{self.asset}_USDT"


@dataclass(frozen=True)
class Basket:
    """Panier versionné. Une nouvelle version ne prend effet qu'à un ancrage, jamais au milieu d'une base."""

    id: str
    version: int
    defined_s: int
    instruments: tuple[Instrument, ...]


BASKET = Basket(
    "CAT-PULSE-8",
    1,
    1_798_840_800,  # 2027-01-01 22:00 UTC : une base ancrée avant cette heure est rétrospective, et le dit
    (
        Instrument("BTC", "OKX", "BTC-USDT-SWAP"),
        Instrument("ETH", "OKX", "ETH-USDT-SWAP"),
        Instrument("SOL", "MEXC", "SOL_USDT"),
        Instrument("DOGE", "OKX", "DOGE-USDT-SWAP"),
        Instrument("LINK", "GATE", "LINK_USDT"),
        Instrument("XRP", "GATE", "XRP_USDT"),
        Instrument("ADA", "OKX", "ADA-USDT-SWAP"),
        Instrument("AVAX", "GATE", "AVAX_USDT"),
    ),
)


def anchor_of(at_s: int) -> int:
    """Lundi 00:00 UTC de la semaine qui contient ``at_s`` (le 1er janvier 1970 était un jeudi)."""
    monday = 4 * DAY_S
    return (at_s - monday) // WEEK_S * WEEK_S + monday


@dataclass(frozen=True)
class Base:
    """Prix de départ et poids d'un ancrage ; ``missing`` : pourquoi un instrument n'en a pas."""

    at_s: int
    prices: dict[str, Decimal]
    weights: dict[str, Decimal]
    missing: dict[str, str]

    @property
    def usable(self) -> bool:
        return not self.missing


def base_of(
    assets, at_s: int, mode: str, starts: dict[str, Decimal | None], volumes: dict[str, Decimal | None]
) -> Base:
    """``volumes`` : montant échangé AVANT l'ancrage seulement ; ``None`` s'il n'est pas connu en entier."""
    if mode not in WEIGHTS:
        raise ValueError("mode de pondération")
    missing = {asset: "ANCHOR_MISSING" for asset in assets if starts.get(asset) is None}
    if mode == "equal":
        weights = {asset: Decimal(1) / len(assets) for asset in assets}
    else:
        missing |= {a: "WEIGHT_UNKNOWN" for a in assets if volumes.get(a) is None and a not in missing}
        total = sum((volumes.get(asset) or ZERO for asset in assets), ZERO)
        if not missing and total <= 0:
            missing = {asset: "WEIGHT_UNKNOWN" for asset in assets}
        weights = {} if missing else {asset: volumes[asset] / total for asset in assets}
    return Base(at_s, {a: p for a, p in starts.items() if p is not None}, weights, missing)


def level(base: Base, assets, closes: dict[str, dict[int, tuple]], at_s: int) -> Decimal | None:
    """Indice à ``at_s`` ; ``None`` dès qu'une seule clôture ou la base manque."""
    if not base.usable:
        return None
    total = ZERO
    for asset in assets:
        found = closes[asset].get(at_s - MINUTE_S)
        if found is None:
            return None
        total += base.weights[asset] * found[0] / base.prices[asset]
    return HUNDRED * total


def bar(
    base: Base, assets, closes: dict[str, dict[int, tuple]], start_s: int, step_s: int, faults: dict[str, str]
) -> dict:
    """Une bougie close ``[start, start + step)`` : ``step/60 + 1`` clôtures synchrones, ``step/60`` volumes neufs.

    ``closes[actif][ouverture]`` = (clôture, montant USDT). ``faults`` : panne connue d'une source, pour le motif.
    """
    end_s = start_s + step_s
    minutes = range(start_s, end_s, MINUTE_S)
    contributions: dict[str, Decimal | None] = {}
    volumes: dict[str, Decimal | None] = {}
    reasons: dict[str, str] = {}
    partial = ZERO
    up = down = flat = 0
    for asset in assets:
        rows = closes[asset]
        first, last = rows.get(start_s - MINUTE_S), rows.get(end_s - MINUTE_S)
        held = [rows[at][1] for at in minutes if at in rows]
        partial += sum(held, ZERO)
        whole = len(held) == len(minutes)
        volumes[asset] = sum(held, ZERO) if whole else None
        if not whole or first is None:
            reasons[asset] = faults.get(asset, "MINUTE_MISSING")
        if first is None or last is None:
            contributions[asset] = None
            continue
        move = last[0] - first[0]
        up, down, flat = up + (move > 0), down + (move < 0), flat + (move == 0)
        contributions[asset] = (
            HUNDRED * base.weights[asset] * move / base.prices[asset]
            if base.usable
            else None
        )
    for asset, why in base.missing.items():
        reasons.setdefault(asset, why)
    levels = [level(base, assets, closes, at) for at in range(start_s, end_s + 1, MINUTE_S)]
    known = None not in levels
    complete = all(value is not None for value in volumes.values())
    total = sum(volumes.values(), ZERO) if complete else None
    largest = sorted((a for a in assets if volumes[a] is not None), key=lambda a: -volumes[a])[:3] if complete else []
    return {
        "start_s": start_s,
        "end_s": end_s,
        "base_s": base.at_s,
        "state": "COMPLETE" if known and complete else "INCOMPLETE",
        # Extrêmes des instants synchrones, pas ceux des transactions. À 1 min, seules les deux bornes sont connues.
        "ohlc": (levels[0], max(levels), min(levels), levels[-1]) if known else None,
        "volume": total,
        "volume_read": partial,
        "contributions": contributions,
        "volumes": volumes,
        "up": up,
        "down": down,
        "flat": flat,
        "unknown": len(assets) - up - down - flat,
        "top3": largest,
        "top3_share": sum((volumes[a] for a in largest), ZERO) / total if total else None,
        "usable": len(assets) - len(reasons),
        "reasons": reasons,
    }


def leader(contributions: dict[str, Decimal | None]) -> str | None:
    """Plus forte contribution en valeur absolue. Inconnue si une seule manque : l'absente pourrait être la plus forte."""
    if not contributions or None in contributions.values():
        return None
    first = max(contributions, key=lambda asset: abs(contributions[asset]))
    return first if contributions[first] else None
