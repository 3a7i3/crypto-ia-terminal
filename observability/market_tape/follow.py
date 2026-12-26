"""Cryptos suivies parce que le Radar les classe en tête. Calcul pur : ni réseau, ni ordre, ni décision.

Une crypto entre quand elle est dans les ``TOP`` premières d'un quart d'heure clos, à ``MULTIPLE`` fois son volume
habituel ou plus. Elle sort ``STAY_MS`` après son dernier quart d'heure en tête. Si le Radar s'arrête, la liste reste
telle quelle : un relevé absent ne dit pas qu'une crypto est redevenue calme.
"""

from __future__ import annotations

from observability.scanner_radar.contract import SYMBOL

SCHEMA = "market-tape-followed/1"
TOP, MULTIPLE = 10, 2.0
STAY_MS = 3_600_000
MOST = 30  # au-delà, la crypto sortie de la tête depuis le plus longtemps laisse sa place
OLD_MS = 45 * 60_000  # un classement plus ancien n'ajoute personne


def leaders(doc: dict) -> dict[str, int]:
    """``{actif: rang}`` des premières cryptos du classement publié."""
    rows = [
        row for row in doc["rows"] if type(row["rank"]) is int and row["rank"] <= TOP and row["multiple"] >= MULTIPLE
    ]
    return {row["symbol"].removesuffix("_USDT"): row["rank"] for row in rows if SYMBOL.fullmatch(row["symbol"])}


def update(held: dict[str, dict], doc: dict, fixed, at_ms: int) -> dict[str, dict]:
    """Liste après lecture d'un classement ; la même quand son quart d'heure est déjà pris en compte ou trop ancien."""
    end = doc["window"]["end_ms"]
    if (
        type(end) is not int
        or end <= max((row["window_ms"] for row in held.values()), default=0)
        or at_ms - end > OLD_MS
    ):
        return held
    found = {asset: rank for asset, rank in leaders(doc).items() if asset not in fixed}
    kept = {
        asset: {**row, "window_ms": end}
        for asset, row in held.items()
        if asset in found or end - row["seen_ms"] < STAY_MS
    }
    for asset, rank in found.items():
        since = kept.get(asset, {}).get("since_ms", at_ms)
        kept[asset] = {"since_ms": since, "seen_ms": end, "rank": rank, "window_ms": end}
    order = sorted(kept, key=lambda asset: (-kept[asset]["seen_ms"], kept[asset]["rank"]))
    return {asset: kept[asset] for asset in order[:MOST]}


def restore(doc: dict) -> dict[str, dict]:
    if doc["schema"] != SCHEMA:
        raise ValueError("followed.schema")
    out = {}
    for asset, row in doc["assets"].items():
        if SYMBOL.fullmatch(f"{asset}_USDT") is None or any(
            type(row[name]) is not int for name in ("since_ms", "seen_ms", "rank", "window_ms")
        ):
            raise ValueError("followed.asset")
        out[asset] = {name: row[name] for name in ("since_ms", "seen_ms", "rank", "window_ms")}
    return dict(list(out.items())[:MOST])
