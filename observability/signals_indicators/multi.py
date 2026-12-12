"""CAT-SIGNALS-01 jeu v2 : indicateurs par catégorie, N plateformes, 5 unités de temps.

Contrat : docs/contracts/SIGNALS_INDICATORS_V2.md. Le jeu v1 (4 marchés figés,
5m/1h) reste inchangé dans build.py ; ce module réutilise ses vérifications et
ses formules et n'en change aucune.

Chaque indicateur est défini une seule fois (CATEGORIES), puis calculé
séparément sur les bougies de chaque plateforme. Les écarts entre plateformes
sont calculés ici, jamais par l'écran. Règle (Mathieu, 2026-12-12 22:35Z) :
chaque indicateur est calculé sur chaque plateforme, et l'opérateur voit une
seule valeur par indicateur, le consensus = médiane des plateformes vérifiées
(toutes plateformes, puis par type spot / perp), avec l'écart de chaque
plateforme à ce consensus et la dispersion (max − min).

Fonction pure : même entrée -> mêmes octets. Aucune E/S, aucun réseau, aucune
horloge. Ne produit ni score, ni seuil de décision, ni verdict (ADR-0007).
"""
from __future__ import annotations

import re
from decimal import Decimal, localcontext
from typing import Optional, Sequence

from observability.signals_indicators import indicators as ind
from observability.signals_indicators.build import _cell, _raw_ok, canonical_sha256, iso
from observability.signals_indicators.contract import (
    BOOK_TOP_LEVELS,
    NOT_EVALUATED,
    NOT_LISTED,
    REJECTED,
    UNRESOLVED,
    VERIFIED,
    fmt,
    ok,
    unavailable,
)
from observability.signals_indicators.verify import (
    Rejected,
    coherence,
    verify_bars,
    verify_book,
    verify_series,
)

INPUT_SCHEMA_V2 = "cat.signals.input.v2"
OUTPUT_SCHEMA_V2 = "cat.signals.indicators.v2"
INDICATOR_SET_V2 = "v2"

TIMEFRAMES_V2_MS = {
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}
KINDS = ("spot", "perp")
# Groupes de consensus : toutes plateformes (valeur unique montrée à l'opérateur), puis par type.
GROUPS = ("all", "spot", "perp")
CONSENSUS_METHOD = "MEDIAN_OF_VERIFIED_VENUES"
MAX_VENUES = 16
_VENUE_RE = re.compile(r"[a-z][a-z0-9_]{1,31}")

# Périodes ajoutées par le jeu v2 (les autres viennent de contract.py).
ROC_PERIOD = 10
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
FIB_WINDOW = 50
FIB_LEVELS = (
    Decimal("0"), Decimal("23.6"), Decimal("38.2"), Decimal("50"),
    Decimal("61.8"), Decimal("78.6"), Decimal("100"),
)
# Au-delà d'une heure, une « session » de 00:00 UTC ne contient que 1 à 6 barres :
# la distance au VWAP de session n'y a pas de sens et n'est pas publiée.
VWAP_SESSION_TIMEFRAMES = ("5m", "15m", "1h")

# Catalogue des instruments : chaque indicateur appartient à une seule catégorie.
CATEGORIES = (
    {"id": "force", "label": "Force",
     "indicators": ("rsi_14", "adx_14", "di_plus_14", "di_minus_14")},
    {"id": "momentum", "label": "Momentum",
     "indicators": ("macd_pct", "macd_signal_pct", "macd_hist_pct",
                    "roc_10_pct", "ema20_slope_pct", "ema50_slope_pct")},
    {"id": "tendance", "label": "Tendance",
     "indicators": ("ema20_dist_pct", "ema50_dist_pct", "vwap_session_dist_pct")},
    {"id": "volatilite", "label": "Volatilité",
     "indicators": ("atr14_pct",)},
    {"id": "volume", "label": "Volume et flux",
     "indicators": ("volume_rel_20", "delta_pct_volume", "cvd_session")},
    {"id": "fibonacci", "label": "Fibonacci",
     "indicators": ("fib_position_pct", "fib_nearest_level", "fib_level_dist_pct",
                    "fib_range_pct", "fib_swing_high", "fib_swing_low")},
    {"id": "carnet", "label": "Carnet", "snapshot": True,
     "indicators": ("spread_bps", "imb_top10")},
    {"id": "derives", "label": "Dérivés", "snapshot": True, "kinds": ("perp",),
     "indicators": ("funding_rate", "oi_change_pct")},
)
BAR_INDICATORS_V2 = tuple(
    n for c in CATEGORIES if not c.get("snapshot") for n in c["indicators"])
SNAPSHOT_INDICATORS = tuple(
    n for c in CATEGORIES if c.get("snapshot") for n in c["indicators"])
# Publiés par plateforme, jamais comparés : en unités de prix ou d'actif de base.
NOT_COMPARED_V2 = ("cvd_session", "fib_swing_high", "fib_swing_low")


class InputError(ValueError):
    """L'enveloppe v2 elle-même est invalide : rien n'est publié."""


# ── Indicateurs ajoutés par le jeu v2 ──────────────────────────────────────

def roc_pct(bars: Sequence[dict], period: int = ROC_PERIOD):
    if len(bars) < period + 1:
        return ind._short(period + 1, len(bars))
    ref = bars[-1 - period]["c"]
    if ref == 0:
        return unavailable("ZERO_REFERENCE")
    return (bars[-1]["c"] - ref) / ref * ind.HUNDRED


def macd(bars: Sequence[dict], fast: int = MACD_FAST, slow: int = MACD_SLOW, signal: int = MACD_SIGNAL) -> dict:
    """MACD classique (EMA 12 − EMA 26, signal = EMA 9 du MACD, EMA amorcées par SMA),
    publié en % de la dernière clôture pour rester comparable d'une plateforme à l'autre."""
    names = ("macd_pct", "macd_signal_pct", "macd_hist_pct")
    closes = [b["c"] for b in bars]
    need = slow + signal - 1
    if len(closes) < need:
        miss = ind._short(need, len(closes))
        return {n: miss for n in names}
    ef, es = ind.ema_series(closes, fast), ind.ema_series(closes, slow)
    line = [f - s for f, s in zip(ef[slow - fast:], es)]
    sig = ind.ema_series(line, signal)
    close = closes[-1]
    if close == 0:
        zero = unavailable("ZERO_REFERENCE")
        return {n: zero for n in names}
    m, sg = line[-1], sig[-1]
    return {"macd_pct": m / close * ind.HUNDRED, "macd_signal_pct": sg / close * ind.HUNDRED,
            "macd_hist_pct": (m - sg) / close * ind.HUNDRED}


def fibonacci(bars: Sequence[dict], window: int = FIB_WINDOW) -> dict:
    """Définition v0 (à valider par l'opérateur).

    Swing = plus haut des `h` et plus bas des `l` des `window` dernières barres
    closes. Position = (clôture − bas) / (haut − bas) × 100 : 0 au plus bas,
    100 au plus haut, quelle que soit la direction du dernier mouvement.
    Niveau le plus proche parmi 0 / 23,6 / 38,2 / 50 / 61,8 / 78,6 / 100 %
    (mesuré depuis le bas ; égalité -> niveau le plus bas), et distance de la
    clôture au prix de ce niveau en % de la clôture.
    """
    names = ("fib_position_pct", "fib_nearest_level", "fib_level_dist_pct",
             "fib_range_pct", "fib_swing_high", "fib_swing_low")
    if len(bars) < window:
        miss = ind._short(window, len(bars))
        return {n: miss for n in names}
    win = bars[-window:]
    high = max(b["h"] for b in win)
    low = min(b["l"] for b in win)
    close = bars[-1]["c"]
    if high == low:
        flat = unavailable("FLAT_SERIES")
        return {**{n: flat for n in names}, "fib_swing_high": high, "fib_swing_low": low}
    span = high - low
    pos = (close - low) / span * ind.HUNDRED
    nearest = min(FIB_LEVELS, key=lambda lv: (abs(pos - lv), lv))
    level_price = low + span * nearest / ind.HUNDRED
    return {
        "fib_position_pct": pos,
        "fib_nearest_level": nearest,
        "fib_level_dist_pct": (close - level_price) / close * ind.HUNDRED,
        "fib_range_pct": span / low * ind.HUNDRED,
        "fib_swing_high": high,
        "fib_swing_low": low,
    }


def bar_indicators_v2(bars: Sequence[dict], tf: str) -> dict:
    v1 = ind.bar_indicators(bars)
    out = {n: v1[n] for n in v1}
    out["roc_10_pct"] = roc_pct(bars)
    out.update(macd(bars))
    if tf not in VWAP_SESSION_TIMEFRAMES:
        out["vwap_session_dist_pct"] = unavailable("NOT_DEFINED_FOR_TIMEFRAME")
    out.update(fibonacci(bars))
    return {n: out[n] for n in BAR_INDICATORS_V2}


# ── Enveloppe ──────────────────────────────────────────────────────────────

def _envelope(doc: object):
    if not isinstance(doc, dict) or doc.get("schema") != INPUT_SCHEMA_V2:
        raise InputError(f"schema {INPUT_SCHEMA_V2} attendu")
    base = doc.get("base")
    if not isinstance(base, str) or not base.isalnum():
        raise InputError("base invalide")
    as_of = doc.get("as_of_ms")
    if type(as_of) is not int or as_of <= 0:
        raise InputError("as_of_ms invalide")
    venues = doc.get("venues")
    if not isinstance(venues, dict) or not venues or len(venues) > MAX_VENUES:
        raise InputError(f"venues : objet de 1 à {MAX_VENUES} plateformes")
    for vid, raw in venues.items():
        if not isinstance(vid, str) or not _VENUE_RE.fullmatch(vid):
            raise InputError(f"identifiant de plateforme invalide : {vid!r}")
        if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
            raise InputError(f"{vid} : kind doit valoir spot ou perp")
        if not isinstance(raw.get("exchange"), str) or not _VENUE_RE.fullmatch(raw["exchange"]):
            raise InputError(f"{vid} : exchange invalide")
        tfs = raw.get("timeframes", {})
        if not isinstance(tfs, dict) or set(tfs) - set(TIMEFRAMES_V2_MS):
            raise InputError(f"{vid} : timeframes limitées à {tuple(TIMEFRAMES_V2_MS)}")
    return base, as_of, venues


# ── Calcul par plateforme ──────────────────────────────────────────────────

def _series(raw_tf: Optional[dict], tf: str, as_of: int):
    """Publie une unité de temps d'une plateforme ; renvoie aussi la dernière clôture."""
    if raw_tf is None:
        return {"check": UNRESOLVED, "reason": "SOURCE_MISSING"}, None
    if not isinstance(raw_tf, dict):
        return {"check": REJECTED, "reason": "INPUT_INVALID", "detail": "unité de temps non objet"}, None
    try:
        bars, forming = verify_bars(raw_tf.get("bars"), raw_tf.get("forming"), TIMEFRAMES_V2_MS[tf], as_of)
    except Rejected as exc:
        status = UNRESOLVED if exc.reason == "SOURCE_EMPTY" else REJECTED
        return {"check": status, "reason": exc.reason, "detail": exc.detail}, None
    closed = bar_indicators_v2(bars, tf)
    prov = bar_indicators_v2(bars + [forming], tf) if forming else None
    values = {n: {"closed": _cell(closed[n]),
                  "provisional": _cell(prov[n]) if prov else unavailable("NO_FORMING_BAR")}
              for n in BAR_INDICATORS_V2}
    return {
        "check": VERIFIED,
        "bars": {"count": len(bars), "first_open": iso(bars[0]["open_ms"]),
                 "last_open": iso(bars[-1]["open_ms"]),
                 "forming_open": iso(forming["open_ms"]) if forming else None},
        "last_close": fmt(bars[-1]["c"]),
        "values": values,
    }, bars[-1]["c"]


def _snapshot(raw: dict, kind: str, as_of: int) -> tuple[dict, dict]:
    values: dict = {}
    if raw.get("book") is None:
        book = {"check": UNRESOLVED, "reason": "SOURCE_MISSING"}
        for n in ("spread_bps", "imb_top10"):
            values[n] = {"snapshot": unavailable("BOOK_UNRESOLVED")}
    else:
        try:
            bids, asks, at_ms = verify_book(raw["book"], as_of)
            book = {"check": VERIFIED, "at": iso(at_ms)}
            for n, res in ind.book_indicators(bids, asks, BOOK_TOP_LEVELS).items():
                values[n] = {"snapshot": _cell(res), "at": iso(at_ms)}
        except Rejected as exc:
            book = {"check": REJECTED, "reason": exc.reason, "detail": exc.detail}
            for n in ("spread_bps", "imb_top10"):
                values[n] = {"snapshot": unavailable("BOOK_REJECTED")}
    if kind == "perp":
        try:
            values["oi_change_pct"] = {"snapshot": _cell(ind.oi_change_pct(verify_series(raw.get("oi"), "oi", as_of)))}
        except Rejected as exc:
            values["oi_change_pct"] = {"snapshot": unavailable(exc.reason)}
        try:
            values["funding_rate"] = {"snapshot": ok(verify_series(raw.get("funding"), "funding", as_of)[-1])}
        except Rejected as exc:
            values["funding_rate"] = {"snapshot": unavailable(exc.reason)}
    else:
        for n in ("oi_change_pct", "funding_rate"):
            values[n] = {"snapshot": unavailable("NOT_DEFINED_FOR_KIND")}
    return book, {n: values[n] for n in SNAPSHOT_INDICATORS}


# ── Écarts entre plateformes ───────────────────────────────────────────────

def _median(vals: list[Decimal]) -> Decimal:
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _compare(values: dict[str, Optional[Decimal]]) -> dict:
    present = {v: x for v, x in values.items() if x is not None}
    if len(present) < 2:
        return {**unavailable("FEWER_THAN_TWO_VENUES"), "venues_used": len(present)}
    med = _median(list(present.values()))
    return {
        "state": "OK",
        "value": fmt(med),
        "method": CONSENSUS_METHOD,
        "venues_used": len(present),
        "dispersion": fmt(max(present.values()) - min(present.values())),
        "vs_median": {v: (ok(present[v] - med) if v in present else unavailable("SIDE_MISSING"))
                      for v in values},
    }


def _consensus(cells: dict[str, dict], names: Sequence[str], key: str) -> dict:
    out = {}
    for n in names:
        if n in NOT_COMPARED_V2:
            continue
        out[n] = _compare({v: _raw_ok(c.get(n, {}).get(key, {})) if c is not None else None
                           for v, c in cells.items()})
    return out


# ── Publication ────────────────────────────────────────────────────────────

def build_publication_v2(doc: object, *, code_sha: str = "UNKNOWN") -> dict:
    with localcontext() as ctx:
        ctx.prec = 34
        base, as_of, raw_venues = _envelope(doc)
        order = sorted(raw_venues)
        venues: dict = {}
        series: dict = {tf: {} for tf in TIMEFRAMES_V2_MS}
        closes: dict = {tf: {} for tf in TIMEFRAMES_V2_MS}
        for vid in order:
            raw = raw_venues[vid]
            kind = raw["kind"]
            head = {"exchange": raw["exchange"], "kind": kind, "instrument": raw.get("instrument"), "quote": raw.get("quote"),
                    "inputs_sha256": canonical_sha256(raw)}
            if raw.get("listed") is False:
                venues[vid] = {**head, "check": NOT_LISTED}
                continue
            book, snap = _snapshot(raw, kind, as_of)
            venues[vid] = {**head, "check": VERIFIED, "book": book, "values": snap}
            for tf in TIMEFRAMES_V2_MS:
                pub, close = _series(raw.get("timeframes", {}).get(tf), tf, as_of)
                series[tf][vid] = pub
                if close is not None:
                    closes[tf][vid] = close

        timeframes: dict = {}
        failures: list = []
        for tf in TIMEFRAMES_V2_MS:
            coh_out = {}
            for kind in KINDS:
                group = {v: c for v, c in closes[tf].items() if venues[v]["kind"] == kind}
                state, rejected = coherence(group) if group else (NOT_EVALUATED, {})
                coh_out[kind] = state
                for v, reason in rejected.items():
                    if reason:
                        series[tf][v] = {"check": REJECTED, "reason": reason,
                                         "detail": "écart > seuil à la médiane des plateformes vérifiées"}
            consensus = {}
            for group in GROUPS:
                members = [v for v in order if group in ("all", venues[v]["kind"]) and v in series[tf]]
                if not members:
                    continue
                cells = {v: series[tf][v]["values"] if series[tf][v]["check"] == VERIFIED else None
                         for v in members}
                consensus[group] = _consensus(cells, BAR_INDICATORS_V2, "closed")
            timeframes[tf] = {"coherence": coh_out, "venues": series[tf], "consensus": consensus}
            failures += [{"venue": v, "timeframe": tf, "component": "bars", "check": p["check"],
                          "reason": p.get("reason")}
                         for v, p in series[tf].items() if p["check"] != VERIFIED]

        snapshot_consensus = {}
        for group in GROUPS:
            members = [v for v in order if group in ("all", venues[v]["kind"]) and venues[v]["check"] == VERIFIED]
            if group == "all":  # funding et OI n'existent que sur les perps : jamais mêlés aux spots
                names = ["spread_bps", "imb_top10"]
            else:
                names = [n for n in SNAPSHOT_INDICATORS
                         if group == "perp" or n not in ("oi_change_pct", "funding_rate")]
            if members:
                snapshot_consensus[group] = _consensus({v: venues[v]["values"] for v in members}, names, "snapshot")
        failures += [{"venue": v, "timeframe": None, "component": "book", "check": venues[v]["book"]["check"],
                      "reason": venues[v]["book"].get("reason")}
                     for v in order if venues[v]["check"] == VERIFIED and venues[v]["book"]["check"] != VERIFIED]

    listed = [v for v in order if venues[v]["check"] == VERIFIED]
    any_series = any(p["check"] == VERIFIED for tf in timeframes.values() for p in tf["venues"].values())
    status = "FAILED" if not any_series else ("PARTIAL" if failures else "COMPLETE")
    return {
        "schema": OUTPUT_SCHEMA_V2,
        "indicator_set": INDICATOR_SET_V2,
        "as_of": iso(as_of),
        "status": status,
        "provenance": {"code_sha": code_sha, "input_sha256": canonical_sha256(doc),
                       "fixture": doc.get("fixture")},
        "base": base,
        "categories": [{"id": c["id"], "label": c["label"], "indicators": list(c["indicators"]),
                        "scope": "snapshot" if c.get("snapshot") else "timeframe",
                        "kinds": list(c.get("kinds", KINDS))} for c in CATEGORIES],
        "not_compared": list(NOT_COMPARED_V2),
        "venues": venues,
        "venues_listed": len(listed),
        "timeframes": timeframes,
        "snapshot_consensus": snapshot_consensus,
        "failures": failures,
    }
