"""Fixture SYNTHÉTIQUE déterministe du jeu v2 (DOGE, 9 plateformes, 5 unités de temps).

Aucune valeur réelle : les identifiants de plateformes sont ceux de perp_depth.py,
les prix sont inventés. Elle sert aux tests et à la recette de l'écran tant que les
bougies réelles ne sont pas collectées ; elle ne constitue jamais une preuve runtime.
Usage : python -m observability.signals_indicators.synthetic_v2 OUT.json
"""
from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

from observability.signals_indicators.multi import INPUT_SCHEMA_V2, TIMEFRAMES_V2_MS

AS_OF_MS = 1_797_120_005_000  # 2026-12-12T23:20:05Z
N_BARS = 60
# plateforme : (exchange, kind, contrat, échelle de prix, oscillation, flux, carnet frais)
PLAN = {
    "okx_perp": ("okx", "perp", "DOGE/USDT:USDT", "1.0000", 0, True, True),
    "bitget_perp": ("bitget", "perp", "DOGE/USDT:USDT", "1.0002", 3, True, True),
    "gate_perp": ("gate", "perp", "DOGE/USDT:USDT", "0.9998", 5, True, True),
    "htx_perp": ("htx", "perp", "DOGE/USDT:USDT", "1.0004", 7, False, True),
    "kucoinfutures_perp": ("kucoinfutures", "perp", "DOGE/USDT:USDT", "1.0001", 9, False, False),
    "mexc_perp": ("mexc", "perp", "DOGE_USDT", "0.9999", 11, True, True),
    "bitfinex_perp": ("bitfinex", "perp", "DOGE/USDT:USDT", "1.0010", 13, False, True),
    "binanceusdm_perp": ("binanceusdm", "perp", "DOGE/USDT:USDT", None, 0, False, False),
    "mexc_spot": ("mexc", "spot", "DOGEUSDT", "0.9997", 17, True, True),
}


def _d(x: Decimal, q: str = "0.000001") -> str:
    return format(x.quantize(Decimal(q)), "f")


def _bars(tf_ms: int, scale: Decimal, wiggle: int, flow: bool, n: int = N_BARS):
    last_open = AS_OF_MS - AS_OF_MS % tf_ms - tf_ms
    first = last_open - (n - 1) * tf_ms
    out, prev = [], None
    for i in range(n + 1):
        k = i + tf_ms // 300_000  # trajectoire différente selon l'unité de temps
        mid = (Decimal("0.0476") + Decimal(((k * 37 + wiggle) % 23) - 11) * Decimal("0.00002")
               + Decimal(i) * Decimal("0.000004")) * scale
        o = prev if prev is not None else mid
        c = mid
        h = max(o, c) + Decimal(1 + (k * 7) % 5) * Decimal("0.00001")
        low = min(o, c) - Decimal(1 + (k * 11) % 5) * Decimal("0.00001")
        v = Decimal(1_000_000 + (k * 5_303) % 900_000)
        bar = {"open_ms": first + i * tf_ms, "o": _d(o), "h": _d(h), "l": _d(low), "c": _d(c), "v": _d(v, "1")}
        if flow:
            buy = (v * Decimal(45 + (k * 13) % 11) / 100).quantize(Decimal("1"))
            bar["buy_v"], bar["sell_v"] = _d(buy, "1"), _d(v - buy, "1")
        out.append(bar)
        prev = c
    return out[:-1], out[-1]


def _book(mid: Decimal, at_ms: int, skew: int) -> dict:
    tick = Decimal("0.00001")
    bids = [[_d(mid - tick * (i + 1)), _d(Decimal(100_000 * (1 + (i + skew) % 4)), "1")] for i in range(12)]
    asks = [[_d(mid + tick * (i + 1)), _d(Decimal(100_000 * (1 + (i * 3 + skew) % 5)), "1")] for i in range(12)]
    return {"at_ms": at_ms, "bids": bids, "asks": asks}


def reference_input_v2() -> dict:
    venues = {}
    for vid, (exchange, kind, inst, scale, wig, flow, fresh) in PLAN.items():
        entry = {"exchange": exchange, "kind": kind, "instrument": inst, "quote": "USDT"}
        if scale is None:
            venues[vid] = {**entry, "listed": False}
            continue
        sc = Decimal(scale)
        tfs = {}
        for tf, ms in TIMEFRAMES_V2_MS.items():
            bars, forming = _bars(ms, sc, wig, flow)
            if vid == "bitfinex_perp" and tf == "5m":
                bars = bars[:-2]  # deux barres closes manquantes : STALE_BARS
            tfs[tf] = {"bars": bars, "forming": forming}
        mid = Decimal(tfs["5m"]["bars"][-1]["c"])
        entry.update(listed=True, timeframes=tfs,
                     book=_book(mid, AS_OF_MS - (2_000 if fresh else 45_000), wig))
        if kind == "perp":
            entry["oi"] = [{"at_ms": AS_OF_MS - 600_000, "value": str(50_000_000 + wig * 1_000)},
                           {"at_ms": AS_OF_MS - 300_000, "value": str(50_100_000 + wig * 3_000)}]
            entry["funding"] = [{"at_ms": AS_OF_MS - 4_000, "value": _d(Decimal("0.0001") - Decimal(wig) / 1_000_000, "0.0000001")}]
        venues[vid] = entry
    return {"schema": INPUT_SCHEMA_V2, "fixture": "SYNTHETIC", "base": "DOGE",
            "as_of_ms": AS_OF_MS, "venues": venues}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m observability.signals_indicators.synthetic_v2 OUT.json", file=sys.stderr)
        return 2
    Path(argv[0]).write_text(json.dumps(reference_input_v2(), indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
