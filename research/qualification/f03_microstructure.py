"""F03 : pression, agressivité, réaction du prix, absorption, épuisement et balayage, en grandeurs continues.

Usage : ``python -m research.qualification.f03_microstructure CARNETS BTC_USDT DEBUT_MS FIN_MS`` (copie de l'historique).

Toutes les fenêtres sont disjointes et à l'heure de l'exchange. Une fenêtre sans carnet frais à ses deux bouts, ou dont une
transaction peut manquer, n'existe pas : elle ne vaut pas zéro. Aucune de ces grandeurs n'annonce la suite.
"""

from __future__ import annotations

import json
import sys
from bisect import bisect_left
from pathlib import Path
from typing import NamedTuple

import numpy as np

from . import stats
from .flux import AsOf, Flow, flows, middle

WINDOWS_S = (5, 10, 30, 60)
PUSHES = 0.8  # part des secondes d'une fenêtre dont la pression doit être connue
BLOCK_S = 300  # mémoire supposée d'une minute agitée ; à revoir sur 14 jours
SWEPT = 2  # prix différents, dans la même milliseconde et le même sens
DRAWS = 1999  # 54 essais corrigés : avec 499 tirages, aucun ne pourrait passer sous 5 %


class Window(NamedTuple):
    start_ms: int
    move_bps: float
    bought: float
    sold: float
    count: int
    push: float | None  # pression au meilleur prix, en USDT

    @property
    def delta(self) -> float:
        return self.bought - self.sold


def windows(flow: Flow, start_ms: int, end_ms: int, seconds: int, late_ms: int = 0) -> list[Window | None]:
    """``None`` : fenêtre refusée. ``late_ms`` décale volontairement les carnets, pour mesurer l'effet d'un retard."""
    step, books = seconds * 1000, AsOf(flow.fresh())
    times = [row[1] for row in flow.fills]
    pushes = [(row[3], row[8]) for row in books.rows]
    at = [row[0] for row in pushes]
    out: list[Window | None] = []
    for start in range(start_ms, end_ms - step + 1, step):
        first, last = books.at(start - late_ms), books.at(start + step - late_ms)
        if first is None or last is None or not flow.trades.known(start, start + step):
            out.append(None)
            continue
        fills = flow.fills[bisect_left(times, start) : bisect_left(times, start + step)]
        held = pushes[bisect_left(at, start) : bisect_left(at, start + step)]
        out.append(Window(
            start, (middle(last) / middle(first) - 1) * 1e4, sum(f[4] for f in fills if f[5]), sum(f[4] for f in fills if not f[5]),
            sum(f[6] for f in fills), float(sum(p for _, p in held)) if len(held) >= PUSHES * seconds else None,
        ))  # fmt: skip
    return out


def aggressiveness(window: Window | None) -> dict:
    """(A − V) / (A + V), toujours avec le volume et le nombre : le rapport seul ne dit pas s'il repose sur deux ordres."""
    if window is None:
        return {"share": None, "usdt": None, "count": None}
    volume = window.bought + window.sold
    return {"share": window.delta / volume if volume else None, "usdt": volume, "count": window.count}


def response(found: list[Window | None], seconds: int, of: str = "delta") -> dict:
    """Variation du milieu, en points de base, par million d'USDT de volume net ou de pression. Même fenêtre : ce n'est pas une prévision."""
    kept = [w for w in found if w is not None and (of == "delta" or w.push is not None)]
    x = [(w.delta if of == "delta" else w.push) / 1e6 for w in kept]
    y = [w.move_bps for w in kept]
    fit = stats.blocks([x, y], stats.slope, max(1, BLOCK_S // seconds), 500) if kept else {"value": None, "low": None, "high": None}
    link = stats.correlation(x, y)
    return {
        "windows": len(kept), "refused": len(found) - len(kept), "bps_per_million": fit["value"], "low": fit["low"], "high": fit["high"],
        "correlation": link, "p_shift": stats.shifted(x, y, stats.correlation, max(1, BLOCK_S // seconds), DRAWS) if link is not None else None,
    }  # fmt: skip


def absorption(found: list[Window | None], seconds: int) -> dict:
    """Le prix bouge-t-il moins que le volume net ne le laisse attendre ? Rapport continu, sans étiquette ni seuil.

    ``left`` : déplacement dans le sens du volume net, divisé par le déplacement attendu d'après la pente de la même série. Sous zéro,
    le prix est allé contre le volume. ``p_shift`` compare la part de fenêtres contraires au hasard, volumes et prix gardés."""
    kept = [w for w in found if w is not None and w.delta]
    x, y = np.array([w.delta for w in kept]), np.array([w.move_bps for w in kept])
    fit = stats.slope(x, y) if kept else None
    if not fit:
        return {"windows": len(kept), "left_p50": None, "against": None, "against_large": None, "p_shift": None}
    left, large = y / (fit * x), np.abs(x) >= np.quantile(np.abs(x), 0.9)

    def against(a, b) -> float:
        big = np.abs(a) >= np.quantile(np.abs(a), 0.9)
        return float((np.sign(a[big]) * np.sign(b[big]) < 0).mean()) - 0.5

    return {
        "windows": len(kept), "left_p50": float(np.median(left)), "against": float((left < 0).mean()),
        "against_large": float((left[large] < 0).mean()), "p_shift": stats.shifted(x, y, against, max(1, BLOCK_S // seconds), DRAWS),
    }  # fmt: skip


def exhaustion(found: list[Window | None]) -> dict:
    """Définition préenregistrée le 2026-12-28, avant toute lecture : voir ``docs/contracts/F03_MICROSTRUCTURE.md``.

    Trois fenêtres de suite dans le même sens, volume net croissant, déplacement décroissant. On compte si la quatrième repart
    en sens contraire, contre la même question posée après toute autre série de trois fenêtres dans le même sens."""
    seen, others = [], []
    for a, b, c, after in zip(found, found[1:], found[2:], found[3:]):
        if None in (a, b, c, after) or not after.move_bps:
            continue
        sign = np.sign(a.move_bps)
        if not sign or np.sign(b.move_bps) != sign or np.sign(c.move_bps) != sign:
            continue
        flows_, moves = [sign * w.delta for w in (a, b, c)], [abs(w.move_bps) for w in (a, b, c)]
        tired = 0 < flows_[0] < flows_[1] < flows_[2] and moves[0] > moves[1] > moves[2]
        (seen if tired else others).append(np.sign(after.move_bps) != sign)
    return {
        "events": len(seen), "reversed": float(np.mean(seen)) if seen else None,
        "others": len(others), "others_reversed": float(np.mean(others)) if others else None,
    }  # fmt: skip


def sweeps(flow: Flow) -> dict:
    """Exécutions de la même milliseconde et du même sens, à plusieurs prix, rapportées au carnet frais d'avant.

    ``depth_share`` : montant mangé sur tout le côté connu du carnet précédent. La milliseconde commune ne prouve pas un ordre unique."""
    books, groups = AsOf(flow.fresh()), {}
    for row in flow.fills:
        groups.setdefault((row[1], row[5]), []).append(row)
    whole = swept = 0.0
    count, shares, unknown = 0, [], 0
    for (at, buy), rows in groups.items():
        usdt = sum(row[4] for row in rows)
        whole += usdt
        if len({row[3] for row in rows}) < SWEPT:
            continue
        count, swept = count + 1, swept + usdt
        book = books.at(at - 1)
        side = sum(book[12] if buy else book[11]) if book else 0
        if side:
            shares.append(usdt / side)
        else:
            unknown += 1
    return {
        "sweeps": count, "volume_share": swept / whole if whole else None, "no_book": unknown,
        "depth_share_p50": float(np.median(shares)) if shares else None, "depth_share_p99": float(np.quantile(shares, 0.99)) if shares else None,
    }  # fmt: skip


def report(root: Path, symbol: str, start_ms: int, end_ms: int) -> dict:
    _, found = flows(root, symbol, start_ms, end_ms)
    out, tests = {}, {}
    for venue, flow in sorted(found.items()):
        cut = {s: windows(flow, start_ms, end_ms, s) for s in WINDOWS_S}
        late = {ms: response(windows(flow, start_ms, end_ms, 10, ms), 10)["correlation"] for ms in (500, 1000, 2000)}
        out[venue] = {
            "response": {s: response(rows, s) for s, rows in cut.items()}, "pressure": {s: response(rows, s, "push") for s, rows in cut.items()},
            "late_book_correlation_10s": late, "absorption_10s": absorption(cut[10], 10), "exhaustion_30s": exhaustion(cut[30]),
            "sweeps": sweeps(flow),
        }  # fmt: skip
        tests |= {f"{venue}/{kind}/{s}": out[venue][kind][s]["p_shift"] for kind in ("response", "pressure") for s in WINDOWS_S}
        tests[f"{venue}/absorption/10"] = out[venue]["absorption_10s"]["p_shift"]
    return {"schema": "f03-microstructure/1", "symbol": symbol, "start_ms": start_ms, "end_ms": end_ms, "venues": out, "p_holm": stats.holm(tests)}


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])), ensure_ascii=False, indent=1))
