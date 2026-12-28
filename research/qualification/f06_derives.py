"""F06 : positions, financement et écart à l'indice, relus et comparés aux chiffres officiels.

Usage : ``python -m research.qualification.f06_derives DOSSIER_DERIVES BTC_USDT`` (copie du dossier ``derives``). Le dernier
relevé est comparé à une lecture publique faite maintenant : il doit dater de quelques minutes. Aucune clé.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from observability.market_tape.collect import Client, Pace
from observability.market_tape.sources import READERS, Doubt, Snapshot
from observability.scanner_radar.venues import VENUES

NEAR = 0.01  # critère du plan du 2026-12-28 : rapport entre 0,99 et 1,01
OLD_MS = 15 * 60_000
SETTLED = {  # chemin de l'historique réglé, champ de l'heure et du taux ; l'heure de Gate est en secondes
    "MEXC": ("funding_rate/history?symbol={}&page_num=1&page_size=50", "settleTime", "fundingRate"),
    "OKX": ("public/funding-rate-history?instId={}&limit=50", "fundingTime", "realizedRate"),
    "BITGET": ("history-fund-rate?symbol={}&productType=usdt-futures&pageSize=50", "fundingTime", "fundingRate"),
    "GATE": ("funding_rate?contract={}&limit=50", "t", "r"),
    "KUCOIN": ("contract/funding-rates?symbol={}&from={}&to={}", "timepoint", "fundingRate"),
    "HTX": ("linear-swap-api/v1/swap_historical_funding_rate?contract_code={}&page_size=50", "funding_time", "funding_rate"),
}  # fmt: skip


def quantity(row: list | None) -> float | None:
    """Positions en crypto. Le montant en USDT bouge avec le prix sans qu'aucune position ne change."""
    return row[1] / row[0] if row and row[0] and row[1] is not None else None


def compare(row: list | None, now: Snapshot | None, age_ms: int) -> dict:
    """Quantité relevée contre quantité officielle. Trop de temps entre les deux : aucun verdict."""
    held = quantity(row)
    there = quantity([now.price, now.oi_usdt]) if now else None
    if held is None or not there or age_ms > OLD_MS:
        return {"rapport": None, "verdict": "NON COMPARABLE"}
    ratio = held / there
    return {"rapport": round(ratio, 5), "verdict": "ÉGAL" if abs(ratio - 1) <= NEAR else "ÉCART"}


def change(samples: list, venue: str, hours: int, slack_ms: int = 10 * 60_000) -> dict:
    """Variation en quantité et en USDT. ``trompeur`` : les deux n'ont pas le même sens."""
    rows = [(at, row[venue]) for at, row in samples if quantity(row.get(venue)) is not None]
    if not rows:
        return {"quantite_pct": None, "usdt_pct": None, "trompeur": None}
    end, last = rows[-1]
    start = end - hours * 3_600_000
    first = next((row for at, row in reversed(rows) if start - slack_ms <= at <= start), None)
    if first is None or not quantity(first) or not first[1]:
        return {"quantite_pct": None, "usdt_pct": None, "trompeur": None}
    many, usd = (100 * (now / before - 1) for now, before in ((quantity(last), quantity(first)), (last[1], first[1])))
    return {"quantite_pct": round(many, 4), "usdt_pct": round(usd, 4), "trompeur": many * usd < 0}


def basis(mark: float | None, index: float | None) -> float | None:
    """Prix de marque contre l'indice du même exchange, en points de base. Ce n'est pas un prix comptant échangeable."""
    return round((mark / index - 1) * 10_000, 3) if mark and index else None


def replayed(samples: list, venue: str = "HTX") -> dict:
    """Ce que le refus à la source aurait écarté de l'historique. Un relevé toutes les cinq minutes, au lieu d'une."""
    guard, refused, read = Doubt(), [], 0
    for at, row in samples:
        if quantity(row.get(venue)) is None:
            continue
        read += 1
        _, why = guard.check(at, Snapshot(row[venue][0], row[venue][1], None, None, None))
        if why:
            refused.append([at, *why])
    return {"releves": read, "refuses": len(refused), "detail": refused}


def settled(client, venue: str, contract: str, now_ms: int) -> list[tuple[int, float]]:
    """``[(heure du règlement, taux en %)]`` publiés après coup, du plus ancien au plus récent."""
    path, at, rate = SETTLED[venue]
    data = client.data(path.format(contract, now_ms - 10 * 86_400_000, now_ms))
    rows = data if isinstance(data, list) else data.get("resultList") or data.get("data") or []
    scale = 1000 if venue == "GATE" else 1
    return sorted((int(row[at]) * scale, float(row[rate]) * 100) for row in rows if row.get(rate) not in (None, ""))


def predicted(samples: list, venue: str, rates: list[tuple[int, float]], within_ms: int = 15 * 60_000) -> dict:
    """Dernier taux prévu avant chaque règlement contre le taux réglé, en points de pourcentage."""
    gaps = []
    for at, rate in rates:
        before = [row[venue][2] for slot, row in samples if at - within_ms <= slot < at and venue in row and row[venue][2] is not None]
        if before:
            gaps.append(abs(before[-1] - rate))
    return {"reglements": len(gaps), "ecart_max": round(max(gaps), 6) if gaps else None}


def report(folder: Path, symbol: str, now_ms: int, client_of=lambda name: Client(VENUES[name], Pace(0.25))) -> dict:
    doc = json.loads((folder / f"{symbol}.json").read_bytes())
    samples, out = doc["samples"], {}
    slot, last = samples[-1]
    for venue in VENUES:
        client = client_of(venue)
        items = [item for item in client.venue.contracts(client)[0] if item.asset == symbol.removesuffix("_USDT")]
        item = min(items, key=lambda found: found.per)
        now = READERS[venue].snapshots(client, {item.asset: item})[item.asset]
        out[venue] = {
            "positions": compare(last.get(venue), now, now_ms - slot), "variation_24h": change(samples, venue, 24),
            "ecart_indice_pb": basis(now.mark or now.price, now.index), "marque": "publiée" if now.mark else "dernier prix",
            "taux_prevu_pct": now.rate_pct, "taux_regle_pct": now.settled_pct, "periode_h": now.hours,
            "prevu_contre_regle": predicted(samples, venue, settled(client, venue, item.contract, now_ms)),
        }  # fmt: skip
    guard = replayed(samples)
    return {"schema": "f06-derives/1", "symbol": symbol, "slot_ms": slot, "venues": out, "htx_refuses": [guard["refuses"], guard["releves"]]}


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1]), sys.argv[2], time.time_ns() // 1_000_000), ensure_ascii=False, indent=1, sort_keys=True))
