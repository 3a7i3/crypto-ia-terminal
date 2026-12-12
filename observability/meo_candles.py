"""MEO-INST-01 I2 : bougies publiques réelles par plateforme -> cat.signals.input.v2 -> indicateurs v2.

Essai borné, lancé à la main, sans service : il fait une passe REST publique (aucune clé, aucune
écriture exchange) puis s'arrête. Il s'exécute dans l'environnement ccxt du laboratoire, le même
que perp_depth.py. Pour chaque actif, il écrit dans --out :

- input-<ACTIF>.json      : l'enveloppe cat.signals.input.v2 telle que reçue (nombres en chaînes) ;
- indicators-<ACTIF>.json : la publication cat.signals.indicators.v2 (consensus par indicateur) ;
- report.json             : la preuve de collecte, par plateforme, actif et unité de temps :
                            bougies reçues, closes, barre en cours, erreur éventuelle.

Les volumes sont recopiés tels que ccxt les publie (souvent en contrats sur un perp). Aucun
indicateur v2 n'en dépend en valeur absolue : le volume relatif et le VWAP sont des rapports
sur une même plateforme, et le CVD n'est jamais comparé. Le delta est NOT_AVAILABLE, parce
qu'une bougie OHLCV ne sépare pas acheteurs et vendeurs.

Le paquet signals_indicators reste en bibliothèque standard : c'est ce module qui importe ccxt,
et seulement au lancement (main), jamais à l'import.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from decimal import Decimal
from pathlib import Path

from observability.perp_depth import ASSETS, VENUES as PERP_VENUES
from observability.signals_indicators.multi import (
    INPUT_SCHEMA_V2,
    InputError,
    TIMEFRAMES_V2_MS,
    build_publication_v2,
)
from observability.signals_indicators.publish import dumps, write_atomic

SPOT_VENUES = ("kraken", "mexc", "okx", "gate", "bitget")
CLOSED_BARS = 60            # EMA 50 + pente, Fibonacci 50, MACD 34, ADX 28
FETCH_LIMIT = CLOSED_BARS + 2
BOOK_LIMIT = 20
# Profondeurs acceptées par certaines API (Bitfinex : 1, 25 ou 100) ; on ne garde ensuite que BOOK_LIMIT niveaux.
BOOK_FETCH_LIMIT = {"bitfinex": 25}
REPORT_SCHEMA = "meo-candles-report/1"
_MAX_DECIMALS = Decimal("1e-18")


def dec(x) -> str:
    """Nombre ccxt (float/int/str) -> décimale en chaîne sans exposant, acceptée par parse_decimal."""
    if isinstance(x, bool) or x is None:
        raise ValueError("nombre attendu")
    d = Decimal(repr(x)) if isinstance(x, float) else Decimal(str(x))
    if not d.is_finite():
        raise ValueError("nombre non fini")
    if d.as_tuple().exponent < -18:
        d = d.quantize(_MAX_DECIMALS)
    out = format(d, "f")
    return out.rstrip("0").rstrip(".") if "." in out else out


def split_bars(rows, tf_ms: int, as_of_ms: int):
    """Lignes OHLCV ccxt -> (barres closes, barre en cours | None), les CLOSED_BARS dernières."""
    bars = []
    for r in rows:
        open_ms = int(r[0])
        bars.append({"open_ms": open_ms, "o": dec(r[1]), "h": dec(r[2]), "l": dec(r[3]),
                     "c": dec(r[4]), "v": dec(r[5] if r[5] is not None else 0)})
    bars.sort(key=lambda b: b["open_ms"])
    closed = [b for b in bars if b["open_ms"] + tf_ms <= as_of_ms]
    forming = next((b for b in bars if b["open_ms"] <= as_of_ms < b["open_ms"] + tf_ms), None)
    return closed[-CLOSED_BARS:], forming


def symbol(asset: str, kind: str) -> str:
    return f"{asset}/USDT:USDT" if kind == "perp" else f"{asset}/USDT"


async def collect_venue(ex, exchange: str, kind: str, assets, clock):
    """Une plateforme : renvoie ({actif: entrée v2}, {actif: rapport}). clock() -> ms UTC."""
    entries, report = {}, {}
    try:
        await ex.load_markets()
    except Exception as err:  # la plateforme entière est indisponible : on le dit, sans valeur
        for a in assets:  # visible dans la publication : chaque unité de temps y sera SOURCE_MISSING
            entries[a] = {"exchange": exchange, "kind": kind, "instrument": symbol(a, kind), "quote": "USDT",
                          "listed": True, "timeframes": {}}
            report[a] = {"status": type(err).__name__}
        return entries, report
    for a in assets:
        sym = symbol(a, kind)
        m = ex.markets.get(sym)
        if not m or not m.get("active", True) or (kind == "perp" and not (m.get("swap") and m.get("linear"))):
            entries[a] = {"exchange": exchange, "kind": kind, "instrument": sym, "quote": "USDT", "listed": False}
            report[a] = {"status": "NOT_LISTED"}
            continue
        entry = {"exchange": exchange, "kind": kind, "instrument": m.get("id", sym), "quote": "USDT",
                 "listed": True, "timeframes": {}}
        rep = {"status": "ok", "contract_size": dec(m["contractSize"]) if m.get("contractSize") else None,
               "timeframes": {}}
        for tf, tf_ms in TIMEFRAMES_V2_MS.items():
            if tf not in getattr(ex, "timeframes", {}):
                rep["timeframes"][tf] = {"status": "TIMEFRAME_NOT_OFFERED"}
                continue
            try:
                rows = await ex.fetch_ohlcv(sym, tf, limit=FETCH_LIMIT)
                closed, forming = split_bars(rows, tf_ms, clock())
                entry["timeframes"][tf] = {"bars": closed, "forming": forming}
                rep["timeframes"][tf] = {"status": "ok", "received": len(rows), "closed": len(closed),
                                         "forming": forming is not None,
                                         "last_open_ms": closed[-1]["open_ms"] if closed else None}
            except Exception as err:
                rep["timeframes"][tf] = {"status": type(err).__name__}
        if kind == "perp":
            try:
                if not ex.has.get("fetchFundingRate"):
                    raise NotImplementedError
                fr = await ex.fetch_funding_rate(sym)
                # Heure de lecture : certaines plateformes datent le taux de la PROCHAINE échéance (futur).
                entry["funding"] = [{"at_ms": clock(), "value": dec(fr["fundingRate"])}]
                rep["funding"] = {"status": "ok", "exchange_ms": fr.get("timestamp")}
            except Exception as err:
                rep["funding"] = {"status": type(err).__name__}
        entries[a] = entry
        report[a] = rep
    return entries, report


async def snapshot_venue(ex, exchange: str, entries: dict, report: dict, clock) -> None:
    """Deuxième phase : les carnets, lus en dernier pour qu'ils aient moins de 10 s à la fin de la passe."""
    limit = BOOK_FETCH_LIMIT.get(exchange, BOOK_LIMIT)
    for a, entry in entries.items():
        if not entry.get("listed") or report[a].get("status") != "ok":
            continue
        try:
            book = await ex.fetch_order_book(symbol(a, entry["kind"]), limit=limit)
            at = book.get("timestamp") or clock()  # sans horodatage exchange : heure de réception
            entry["book"] = {"at_ms": int(at),
                             "bids": [[dec(p), dec(q)] for p, q, *_ in book["bids"][:BOOK_LIMIT]],
                             "asks": [[dec(p), dec(q)] for p, q, *_ in book["asks"][:BOOK_LIMIT]]}
            report[a]["book"] = {"status": "ok", "exchange_ms": book.get("timestamp"), "received_ms": clock()}
        except Exception as err:
            report[a]["book"] = {"status": type(err).__name__}


def venue_plan():
    return ([(f"{v}_perp", v, "perp") for v in PERP_VENUES]
            + [(f"{v}_spot", v, "spot") for v in SPOT_VENUES])


async def collect(assets, factory, clock):
    """factory(exchange_id, kind) -> objet ccxt asynchrone (ou faux objet en test).

    as_of = fin de la passe. Les carnets sont lus en dernière phase ; un carnet qui a plus de
    10 s à as_of est publié STALE_BOOK, jamais rajeuni."""
    plan = venue_plan()
    exs = {vid: factory(exchange, kind) for vid, exchange, kind in plan}
    started_ms = clock()
    try:
        # Phase 1 : marchés, bougies et funding de toutes les plateformes.
        bars = await asyncio.gather(*(collect_venue(exs[vid], exchange, kind, assets, clock)
                                      for vid, exchange, kind in plan))
        # Phase 2 : tous les carnets ensuite, puis as_of.
        await asyncio.gather(*(snapshot_venue(exs[vid], exchange, *bars[i], clock)
                               for i, (vid, exchange, _kind) in enumerate(plan)))
        as_of_ms = clock()
    finally:
        for ex in exs.values():
            close = getattr(ex, "close", None)
            if close:
                await close()
    results = [(vid, bars[i]) for i, (vid, _e, _k) in enumerate(plan)]
    inputs = {a: {"schema": INPUT_SCHEMA_V2, "base": a, "as_of_ms": as_of_ms, "venues": {}} for a in assets}
    report = {"schema": REPORT_SCHEMA, "nature": "REAL_PUBLIC_REST", "execution_authority": False,
              "started_ms": started_ms, "as_of_ms": as_of_ms, "venues": {}}
    for vid, (entries, rep) in results:
        report["venues"][vid] = rep
        for a, e in entries.items():
            inputs[a]["venues"][vid] = e
    return inputs, report


def ccxt_factory(exchange: str, kind: str):
    import ccxt.async_support as ccxt  # seulement au lancement, dans l'environnement du laboratoire
    options = {"defaultType": "swap" if kind == "perp" else "spot"}
    return getattr(ccxt, exchange)({"enableRateLimit": True, "options": options})


def write_run(out: Path, inputs: dict, report: dict, code_sha: str) -> dict:
    summary = {}
    for a, doc in inputs.items():
        write_atomic(out / f"input-{a}.json", (json.dumps(doc, indent=1) + "\n").encode())
        try:
            pub = build_publication_v2(doc, code_sha=code_sha)
            write_atomic(out / f"indicators-{a}.json", dumps(pub))
            summary[a] = pub["status"]
        except InputError as exc:
            summary[a] = f"INPUT_REFUSED: {exc}"
    report["publications"] = summary
    write_atomic(out / "report.json", (json.dumps(report, indent=1, sort_keys=True) + "\n").encode())
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="meo_candles", description="Essai borné : une passe REST publique.")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--assets", default=",".join(ASSETS))
    ap.add_argument("--code-sha", default="UNKNOWN")
    args = ap.parse_args(argv)
    assets = tuple(a.strip().upper() for a in args.assets.split(",") if a.strip())
    if not assets or not all(a.isalnum() for a in assets):
        print("meo_candles: --assets invalide", file=sys.stderr)
        return 2
    inputs, report = asyncio.run(collect(assets, ccxt_factory, lambda: time.time_ns() // 1_000_000))
    summary = write_run(args.out, inputs, report, args.code_sha)
    for vid, rep in sorted(report["venues"].items()):
        cells = []
        for a in assets:
            r = rep.get(a, {})
            tfs = r.get("timeframes", {})
            ok_tf = sum(1 for t in tfs.values() if t.get("status") == "ok")
            cells.append(f"{a}:{r.get('status')}" + (f" {ok_tf}/{len(TIMEFRAMES_V2_MS)}tf" if tfs else ""))
        print(f"{vid:20s} " + "  ".join(cells))
    print("publications:", json.dumps(summary, ensure_ascii=False))
    print(f"MEO-CANDLES-OK {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
