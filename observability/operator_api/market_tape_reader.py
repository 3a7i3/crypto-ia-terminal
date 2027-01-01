"""EX-MKT-10 : vues du Marché tirées des heures publiées par ``observability.market_tape.collect``. GET seul.

Les règles de calcul sont dans ``observability.market_tape.views`` ; ce module choisit les fichiers, contrôle la
demande et garde les réponses d'une même minute close. Une panne reste une erreur, jamais une vue vide.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path

from observability.market_tape import follow, views
from observability.market_tape import orders as books
from observability.market_tape import past as archive
from observability.market_tape import shared
from observability.market_tape import traders as wallets
from observability.market_tape.cells import HOUR_MS, MINUTE_MS, SCHEMA, validate
from observability.market_tape.more import READERS
from observability.market_tape.views import DAY_MS, RATIOS, VENUES
from observability.market_tape.views import INTERVALS as COLLECTED
from observability.operator_api.bounded_file import read_regular_file
from observability.scanner_radar.contract import SYMBOL

INTERVALS = {**COLLECTED, "30m": (30, 48)}  # minutes, bougies ; 30 min : même contrat que Market Pulse
STATE_ENV, LIVE_ENV = "OPERATOR_MARKET_TAPE_DIR", "OPERATOR_MARKET_TAPE_LIVE_DIR"
_MINUTE = re.compile(rb'"minute":(\d+)')
COIN = re.compile(r"(xyz:)?[A-Za-z0-9]{1,16}")
MAX_BYTES = 8_000_000
SETTLE_MS = 20_000  # délai laissé aux exchanges et au collecteur avant de tenir une minute pour close
LATE_AFTER_MS = 60_000
CLOCK_TOLERANCE_MS = 60_000
FUTURE_HOUR_MS = 90 * MINUTE_MS
REFERENCE_ORDER = ("OKX", "BITGET", "GATE", "MEXC", "KUCOIN", "HTX", "COINBASE", "KRAKEN", "HYPERLIQUID")
LIQUIDATION_VENUES = tuple(name for name, reader in READERS.items() if reader.liquidations_published)
ACTIVITY_BARS = 20
RECENT = 300  # dernières exécutions, tous exchanges réunis
SAMPLE_EVERY_MS = 5 * MINUTE_MS
SAMPLE_TOLERANCE_MS = 10 * MINUTE_MS
SHARED_FRESH_MS = 10 * MINUTE_MS  # Binance et Bybit : un tour complet de Coinalyze dure quelques minutes
ZONE_SHARE = 0.0015  # hauteur d'une zone de levier, en part du prix
REAL_WITHIN_PCT = 15.0  # liquidations réelles montrées de chaque côté du prix
BOOK_BARS = {"1m": 120, "5m": 96, "15m": 96, "30m": 72, "1h": 72, "4h": 36}  # colonnes de la carte du carnet
BOOK_MINUTES = 12  # relevés lus par colonne, répartis dans la bougie
BOOK_ROWS = 130
EXITS = 150  # sorties de force montrées, les plus grosses
LONE_JUMP, LONE_RETURN = 0.10, 0.02  # un relevé seul à plus de 10 % de ses deux voisins, eux-mêmes à moins de 2 %
USUAL_DAYS_MS = 24 * 60 * MINUTE_MS  # historique minimal pour dire ce qui est habituel
QUIET_PCT = 0.1  # seuil de repli, en %, tant que l'historique est trop court
FUNDING_BASE = 0.03  # % par jour : taux de base courant des contrats perpétuels, soit 0,01 % toutes les huit heures
CACHE_SIZE = 48
WALL, WALL_MINUTES, WALL_WITHIN_PCT = 5, 5, 2.0  # murs retenus comme repères du footprint


class TapeUnavailable(Exception):
    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


def _bad() -> TapeUnavailable:
    return TapeUnavailable("TAPE_BAD_REQUEST", 400)


def _json(path: Path, absent: str = "TAPE_MISSING"):
    result = read_regular_file(path, MAX_BYTES)
    if result.error == "CHANGED_DURING_READ":
        result = read_regular_file(path, MAX_BYTES)
    if result.error is not None:
        raise TapeUnavailable(absent if result.error == "MISSING" else "TAPE_UNREADABLE")
    try:
        doc = json.loads(result.raw)
    except (ValueError, RecursionError):
        raise TapeUnavailable("TAPE_INVALID") from None
    if not isinstance(doc, dict):
        raise TapeUnavailable("TAPE_INVALID")
    return doc


def _folder(name: str) -> Path:
    value = os.environ.get(name, "").strip()
    if not value:
        raise TapeUnavailable("TAPE_NOT_CONFIGURED")
    return Path(value)


def _state(live: Path, now_ms: int) -> tuple[dict, bool]:
    """État publié par le collecteur, et vrai s'il est arrêté."""
    state = _json(live / "etat.json")
    written = state.get("written_ms")
    if state.get("schema") != "market-tape-state/1" or type(written) is not int:
        raise TapeUnavailable("TAPE_INVALID")
    if written - now_ms > CLOCK_TOLERANCE_MS:
        raise TapeUnavailable("TAPE_FUTURE")
    return state, now_ms - written > LATE_AFTER_MS


def _venue_state(state: dict, name: str) -> dict:
    """Un collecteur plus ancien ne connaît pas encore tous les exchanges : rien n'y est lu."""
    return state["venues"].get(name) or {"contracts": {}, "trades_ms": None, "derivatives_ms": None, "orders_ms": None, "error": None}


def state_shared(state: dict, name: str) -> dict:
    """Binance et Bybit, reçus par Coinalyze ; absents sans clé."""
    return state.get("shared", {}).get(name) or {"contracts": {}, "read_ms": None, "error": None}


def assets(now_ms: int) -> dict:
    """Cryptos lues en ce moment : les fixes, puis celles que le Radar a fait entrer, avec leur dernier rang."""
    state, late = _state(_folder(LIVE_ENV), now_ms)
    followed = state.get("followed", {})  # absent d'un collecteur plus ancien : cryptos fixes seulement
    rows = [{"symbol": name, "since_ms": row["since_ms"], "seen_ms": row["seen_ms"], "rank": row["rank"]} for name, row in followed.items()]
    return {
        "fixed": [name for name in state["symbols"] if name not in followed],
        "followed": sorted(rows, key=lambda row: (-row["seen_ms"], row["rank"])),
        "top": follow.TOP, "multiple": follow.MULTIPLE, "stay_ms": follow.STAY_MS, "late": late,
        "radar_read": state.get("radar_error") is None,
    }  # fmt: skip


class Request:
    """Une demande contrôlée, l'état du collecteur et l'heure du serveur."""

    def __init__(self, params: dict, now_ms: int):
        self.params, self.now = params, now_ms
        self.symbol = params.get("symbol", "")
        if SYMBOL.fullmatch(self.symbol) is None:
            raise _bad()
        self.disk, self.live = _folder(STATE_ENV), _folder(LIVE_ENV)
        self.state, self.late = _state(self.live, now_ms)
        self.symbols = self.state["symbols"]
        if self.symbol not in self.symbols:
            raise TapeUnavailable("TAPE_ASSET_NOT_COLLECTED", 404)
        self.listed = [name for name in VENUES if self.symbol in _venue_state(self.state, name)["contracts"]]
        self.shared = [name for name in shared.VENUES if self.symbol in state_shared(self.state, name)["contracts"]]
        # Un collecteur arrêté laisse ses dernières minutes visibles, à leur heure, avec ``late``.
        self.until = min(now_ms, self.state["written_ms"])
        self.minute = (self.until - SETTLE_MS) // MINUTE_MS * MINUTE_MS

    def choice(self, name: str, allowed, default):
        value = self.params.get(name, "") or default
        if value not in allowed:
            raise _bad()
        return value

    def number(self, name: str, default: float, low: float, high: float) -> float:
        try:
            value = float(self.params.get(name, "") or default)
        except ValueError:
            raise _bad() from None
        if not low <= value <= high:
            raise _bad()
        return value

    def hours(self, start: int, end: int) -> list[dict]:
        """Heures publiées entre deux instants ; une heure absente manque, elle ne vaut pas zéro."""
        out = []
        for at in range(start // HOUR_MS * HOUR_MS, end, HOUR_MS):
            paths = [self.disk / "heures" / self.symbol / f"{at}.json"]
            if at + FUTURE_HOUR_MS > self.now or at + FUTURE_HOUR_MS > self.until:
                paths.insert(0, self.live / f"{self.symbol}.{at}.json")
            for path in paths:
                try:
                    doc = _json(path)
                except TapeUnavailable as exc:
                    if exc.code == "TAPE_MISSING":
                        continue
                    raise
                try:
                    if doc.get("schema") != SCHEMA or doc["symbol"] != self.symbol or doc["hour_ms"] != at:
                        raise ValueError("identité")
                    out.append(validate(doc))
                except (ValueError, KeyError, TypeError, AttributeError):
                    raise TapeUnavailable("TAPE_INVALID") from None
                break
        if len({doc["tick"] for doc in out}) > 1:
            raise TapeUnavailable("TAPE_INVALID")
        return out

    def sources(self, docs: list[dict]) -> tuple[str, list[str]]:
        """Choix demandé et exchanges à additionner, y compris ceux qui n'ont pas répondu."""
        known = [name for name in VENUES if name in self.listed or any(name in doc["venues"] for doc in docs)]
        if not known:
            raise TapeUnavailable("TAPE_EMPTY")
        asked = self.choice("source", ("ALL", *VENUES), "ALL")
        if asked != "ALL" and asked not in known:
            raise TapeUnavailable("TAPE_VENUE_WITHOUT_ASSET", 404)
        return asked, known if asked == "ALL" else [asked]

    def head(self, docs: list[dict], asked: str, sources: list[str]) -> dict:
        found = [doc["hour_ms"] for doc in docs if doc["venues"]]
        since = min((span[0] for doc in docs for v in doc["venues"].values() for span in v["cover"][:1]), default=None)
        return {
            "symbol": self.symbol, "symbols": self.symbols, "source": asked, "sources": sources, "listed": self.listed,
            "reference": reference(sources), "until_ms": self.minute, "late": self.late,
            "since_ms": since if found else None,
        }  # fmt: skip


def reference(sources) -> str:
    return next(name for name in REFERENCE_ORDER if name in sources)


class Window:
    """Bougies closes d'un actif et tout ce qui a servi à les calculer."""

    def __init__(self, ask: Request, before: int = 0, day: bool = False, rows: int | None = 8, fit: int = 0):
        self.interval = ask.choice("interval", INTERVALS, "5m")
        length, self.count = INTERVALS[self.interval]
        self.step = length * MINUTE_MS
        self.end = ask.minute // self.step * self.step
        self.total = self.count + before
        self.start = self.end - self.total * self.step
        self.load_from = self.start // DAY_MS * DAY_MS if day else self.start
        hour = ask.minute - HOUR_MS
        self.docs = ask.hours(min(self.load_from, hour), ask.minute)
        if not self.docs:
            raise TapeUnavailable("TAPE_EMPTY")
        self.asked, self.sources = ask.sources(self.docs)
        self.reference = reference(self.sources)
        self.tick = self.docs[-1]["tick"]
        self.spans = {name: views.covers(self.docs, name) for name in self.sources}
        self.all = views.minutes(self.docs, self.sources, self.load_from, self.end)
        self.found = [minute for minute in self.all if minute.at >= self.start]
        self.last_hour = views.minutes(self.docs, self.sources, hour, ask.minute)
        self.group = 1
        if fit:
            self.group = views.grouping(self._reach(fit) or self.tick * rows, self.tick, rows - 1)  # une tranche entamée à chaque bout
        elif rows:
            spread = [(m.h - m.l) for m in self._outline() if m.h > m.l]
            self.group = views.grouping(views.middle(spread) or self.tick * rows, self.tick, rows)
        self.price_step = self.tick * self.group
        self.bars = views.bars(self.found, self.spans, self.reference, self.start, self.step, self.total, self.group)

    def _outline(self):
        """Hauteur de chaque bougie, avant de choisir le regroupement des prix."""
        spans: dict[int, views.Minute] = {}
        for minute in self.found:
            if minute.venue != self.reference:
                continue
            held = spans.setdefault((minute.at - self.start) // self.step, views.Minute(0, "", [0, 0, math.inf, 0, 0, (), ()]))
            held.h, held.l = max(held.h, minute.h), min(held.l, minute.l)
        return spans.values()

    def _reach(self, fit: int) -> float:
        """Du plus bas au plus haut échangés sur les ``fit`` dernières bougies, tous exchanges retenus."""
        ranks = [cell[0] for minute in self.found if minute.at >= self.end - fit * self.step for cell in minute.cells]
        return (max(ranks) - min(ranks) + 1) * self.tick if ranks else 0.0

    def head(self, ask: Request) -> dict:
        return {**ask.head(self.docs, self.asked, self.sources), "interval": self.interval, "step_ms": self.step,
                "start_ms": self.start, "end_ms": self.end}  # fmt: skip


COUNTED = ("buy", "sell", "delta", "count", "max", "min", "cvd")


def _plain(bar: dict, *without: str) -> dict:
    # Rien lu et lecture incomplète : la quantité est inconnue, elle ne vaut pas zéro.
    if bar["gaps"] and not bar["levels"]:
        return {key: None if key in COUNTED else value for key, value in bar.items() if key not in without}
    return {
        key: round(value) if key in ("buy", "sell", "delta", "max", "min", "cvd") else value
        for key, value in bar.items()
        if key not in without
    }


def _cells(rows) -> list:
    return [[y, round(sell), round(buy)] for y, sell, buy in rows]


# ── Vues ─────────────────────────────────────────────────────────────────────
def live(ask: Request) -> dict:
    """Dernières exécutions et état de chaque source. Relue toutes les quelques secondes."""
    doc = _json(ask.live / f"{ask.symbol}.json")
    asked = ask.choice("source", ("ALL", *VENUES), "ALL")
    # Au-delà des 300 dernières, le fichier garde la suite des exchanges lents : utile à eux seuls, trouée pour l'ensemble.
    recent = doc["recent"][-RECENT:] if asked == "ALL" else [row for row in doc["recent"] if row[1] == asked]
    sources = [name for name in VENUES if name in ask.listed]
    first = reference(sources) if asked == "ALL" and sources else asked
    last = next((row for row in reversed(recent) if row[1] == first), None)
    return {
        "symbol": ask.symbol, "source": asked, "late": ask.late, "reference": first, "written_ms": doc["written_ms"],
        "price": None if last is None else {"value": last[2], "venue": last[1], "at_ms": last[0]},
        "recent": recent[::-1], "per_second": _pace(recent),
        "venues": [
            {
                "venue": name, "listed": name in ask.listed, "contract": _venue_state(ask.state, name)["contracts"].get(ask.symbol),
                "trades_ms": max((row[0] for row in doc["recent"] if row[1] == name), default=None),
                "read_ms": _venue_state(ask.state, name)["trades_ms"],
                "derivatives_ms": _venue_state(ask.state, name)["derivatives_ms"],
            }
            for name in VENUES
        ],
    }  # fmt: skip


def _pace(recent: list[list]) -> float | None:
    """Transactions par seconde sur la dernière minute lue ; moins si les 300 gardées ne la couvrent pas."""
    kept = [row[0] for row in recent if row[0] > recent[-1][0] - MINUTE_MS]
    seconds = MINUTE_MS / 1000 if len(kept) < len(recent) else (kept[-1] - kept[0]) / 1000 if kept else 0
    return round(len(kept) / seconds, 2) if seconds >= 1 else None


def _largest(found: list[views.Minute], count: int) -> list[list]:
    rows = [[at, minute.venue, price, usdt, side] for minute in found for at, price, usdt, side in minute.big]
    return sorted(rows, key=lambda row: -row[3])[:count]


def micro(ask: Request) -> dict:
    window = Window(ask, rows=None)
    zones = views.strong_zones(window.last_hour, window.tick)
    return {
        **window.head(ask),
        "bars": [_plain(bar, "levels", "poc", "max", "min") for bar in window.bars],
        "flow": views.flow(window.last_hour, window.spans, window.reference, ask.minute),
        "zones": {**zones, "gaps": views.missing(window.spans, ask.minute - HOUR_MS, ask.minute)},
        "largest": _largest(window.last_hour, 60),
    }


def executions(ask: Request) -> dict:
    """Plus grosses exécutions gardées d'une bougie : cinq par minute et par exchange, pas toutes les transactions."""
    start, end, floor = ask.number("from", 0, 0, 1e14), ask.number("to", 0, 0, 1e14), ask.number("min_usd", 0, 0, 1e9)
    if start % MINUTE_MS or end % MINUTE_MS or not 0 < end - start <= 4 * HOUR_MS or end > ask.now:
        raise _bad()
    docs = ask.hours(int(start), int(end))
    asked, sources = ask.sources(docs)
    found = views.minutes(docs, sources, int(start), int(end))
    spans = {name: views.covers(docs, name) for name in sources}
    return {
        **ask.head(docs, asked, sources), "start_ms": int(start), "end_ms": int(end),
        "buy": round(sum(cell[1] for m in found for cell in m.cells)), "sell": round(sum(cell[2] for m in found for cell in m.cells)),
        "count": sum(minute.count for minute in found), "gaps": views.missing(spans, int(start), int(end)),
        "largest": _largest(found, 60),
        # Grosses exécutions, de la plus récente à la plus ancienne : même limite de cinq par minute et par exchange.
        "latest": sorted((row for row in _largest(found, len(found) * 5) if row[3] >= floor), key=lambda row: -row[0])[:60] if floor else [],
    }  # fmt: skip


def _activity(bars: list[dict]) -> dict | None:
    """Volume de la dernière bougie contre la médiane des vingt d'avant : agitation, pas sens. ``None`` dès qu'il en manque une."""
    held = bars[-ACTIVITY_BARS - 1 :]
    if len(held) <= ACTIVITY_BARS or any(bar["gaps"] or bar["buy"] is None or bar["sell"] is None for bar in held):
        return None
    *before, last = (bar["buy"] + bar["sell"] for bar in held)
    usual = views.middle(before)
    return {"relative_volume": round(last / usual, 3), "bars": ACTIVITY_BARS} if usual > 0 else None


def _published(doc: dict, sources) -> list[str]:
    """Exchanges dont les liquidations sont lues ; Binance et Bybit, seulement une fois reçues."""
    return [name for name in sources if name in LIQUIDATION_VENUES or name in shared.VENUES and name in doc["liquidations_since"]]


def _with_liquidations(bars: list[dict], doc: dict, sources, step: int) -> tuple[list[str], dict, list]:
    """Ajoute longs et shorts sortis de force pendant chaque bougie ; rend qui publie, depuis quand, et les sorties."""
    published = _published(doc, sources)
    since, until = {name: doc["liquidations_since"].get(name) for name in published}, doc.get("liquidations_until", {})
    forced = [row for row in doc["liquidations"] if row[1] in published and bars[0]["at"] <= row[0] < bars[-1]["at"] + step]
    holes = [hole for hole in doc.get("liquidations_holes", []) if hole[0] in published]
    for bar in bars:
        inside = [row for row in forced if bar["at"] <= row[0] < bar["at"] + step]
        bar["long_liq"] = round(sum(row[4] for row in inside if row[2]))
        bar["short_liq"] = round(sum(row[4] for row in inside if not row[2]))
        bar["liq_known"] = bool(published) and all(at is not None and at <= bar["at"] for at in since.values())
        bar["liq_known"] = bar["liq_known"] and all(until.get(name, bar["at"] + step) >= bar["at"] + step for name in published)
        bar["liq_known"] = bar["liq_known"] and not any(start < bar["at"] + step and end > bar["at"] for _, start, end in holes)
    return published, since, forced


def _with_positions(bars: list[dict]) -> None:
    """Lecture usuelle des positions ouvertes, déduite du sens de la bougie : une convention, pas un fait publié.

    Positions en hausse : nouveaux longs si le prix monte, nouveaux shorts s'il baisse. En baisse : shorts rachetés si
    le prix monte, longs sortis s'il baisse. ``net_longs`` et ``net_shorts`` cumulent depuis la première bougie ; une
    variation inconnue ou un prix immobile n'y entre pas.
    """
    longs = shorts = 0
    for bar in bars:
        change, bar["oi_kind"], bar["net_longs"], bar["net_shorts"] = bar["oi_delta"], None, None, None
        if change is None:
            continue
        if change and bar["c"] != bar["o"]:
            up = bar["c"] > bar["o"]
            bar["oi_kind"] = ("new_longs" if up else "new_shorts") if change > 0 else ("short_cover" if up else "long_exit")
            if bar["oi_kind"] in ("new_longs", "long_exit"):
                longs += change
            else:
                shorts += change
        bar["net_longs"], bar["net_shorts"] = longs, shorts


def footprint(ask: Request) -> dict:
    ratio = ask.number("ratio", 3, 1.5, 4)
    if ratio not in RATIOS:
        raise _bad()
    # ``fit`` : l'écran dit combien de bougies il montre ; elles tiennent alors ensemble en ``rows`` prix.
    fit = int(ask.number("fit", 0, 0, 48))
    # ``end`` : même instant qu'une autre vue, dans le passé gardé. Sans lui, la fenêtre finit à la dernière minute close.
    end = int(ask.number("end", 0, 0, 1e14))
    if end:
        ask.minute = min(ask.minute, end // MINUTE_MS * MINUTE_MS)
    window = Window(ask, day=True, rows=int(ask.number("rows", 12, 6, 120)) if fit else 8, fit=fit)
    bars, step = window.bars, window.price_step
    views.with_cumulative(window.all, bars, window.step)
    views.with_vwap(window.all, bars, window.step, window.tick)
    marks = views.readings(bars, step, ratio)
    held = [bar for bar in bars if bar["levels"]]
    total: dict[int, list[float]] = {}
    for bar in held:
        for y, sell, buy in bar["levels"]:
            row = total.setdefault(y, [0.0, 0.0])
            row[0], row[1] = row[0] + sell, row[1] + buy
    rows = [[y, sell + buy, buy] for y, (sell, buy) in sorted(total.items())]
    area, average = views.value_area([row[:2] for row in rows]), sum(row[1] for row in rows) / len(rows) if rows else 0
    published = _derivatives(ask)
    liquidated, _, _ = _with_liquidations(bars, published, window.sources, window.step)
    oi = _held_series(published, window.sources, [bar["at"] + window.step for bar in bars])
    for bar, before, after in zip(bars, [None, *oi["quantity"]], oi["quantity"]):
        # En quantité puis au prix de la bougie : un simple mouvement de prix ne crée pas de position.
        # Une bougie plus courte que l'écart entre deux relevés n'a pas de variation à elle.
        known = window.step >= SAMPLE_EVERY_MS and before is not None and after is not None and bar["c"] is not None
        bar["oi_delta"] = round((after - before) * bar["c"]) if known else None
    _with_positions(bars)
    midnight = max(window.end - 1, 0) // DAY_MS * DAY_MS
    out = []
    for bar in bars:
        out.append({**_plain(bar, "big"), "levels": _cells(bar["levels"])})
    return {
        **window.head(ask), "price_step": step, "group": window.group, "ratio": ratio, "bars": out, "readings": marks,
        "activity": _activity(bars),
        "profile": [[y, round(volume), round(buy)] for y, volume, buy in rows], "area": area,
        "profile_delta": round(sum(2 * buy - volume for _, volume, buy in rows)) if rows else None,
        "nodes": {"high": [row[0] for row in rows if row[1] >= 1.5 * average], "low": [row[0] for row in rows if row[1] <= 0.5 * average]},
        "day": {"from_ms": midnight, "gaps": views.missing(window.spans, midnight, window.end)},
        "landmarks": _landmarks(marks, held[-1]["c"] if held else None, step,
                                _wall_marks(ask, window.sources, step), _liquidation_marks(ask, step)),
        "oi_sources": oi["sources"], "liq_sources": liquidated,
    }  # fmt: skip


def _landmarks(marks: dict, price, step: float, *others: dict[int, str]) -> dict:
    """Prix le plus souvent désigné par les lectures, de chaque côté du dernier prix ; à égalité, le plus proche."""
    found: dict[int, set] = {}
    for kind in ("unfinished", "naked_poc"):
        for item in marks[kind]:
            found.setdefault(item["level"], set()).add(kind)
    for zone in marks["zones"]:
        if zone["until"] is None:
            found.setdefault(zone["high"] if zone["side"] == "buy" else zone["low"], set()).add("zone")
    for other in others:
        for level, kind in other.items():
            found.setdefault(level, set()).add(kind)
    if price is None:
        return {"above": None, "below": None}
    at = math.floor(price / step + 1e-9)

    def best(side: int):
        rows = [(y, kinds) for y, kinds in found.items() if side * (y - at) > 0]
        if not rows:
            return None
        y, kinds = min(rows, key=lambda row: (-len(row[1]), abs(row[0] - at)))
        return {"level": y, "why": sorted(kinds), "distance_pct": ((y + 0.5) * step / price - 1) * 100}

    return {"above": best(1), "below": best(-1)}


def _shape(area: dict | None, rows: list) -> str | None:
    """Forme usuelle : prix le plus fréquenté dans le tiers haut (« P »), le tiers bas (« b ») ou au milieu (« D »)."""
    if area is None or len(rows) < 3:
        return None
    place = (area["poc"] - rows[0][0]) / (rows[-1][0] - rows[0][0])
    return "P" if place > 2 / 3 else "b" if place < 1 / 3 else "D"


def _with_open_poc(columns: list[dict]) -> None:
    """``poc_open`` : aucun bloc suivant n'est repassé par ce prix. Inconnu pour le dernier, et si un bloc suivant a un trou."""
    for i, column in enumerate(columns):
        later = columns[i + 1 :]
        seen = column["area"] and any(row[0] == column["area"]["poc"] for other in later for row in other["rows"])
        column["poc_open"] = None if not column["area"] or not later else False if seen else None if any(c["gaps"] for c in later) else True


def profile(ask: Request) -> dict:
    """Une colonne par plage : séances du jour, bougies d'un intervalle, ou heures choisies (UTC)."""
    kind = ask.choice("kind", ("volume", "tpo", "delta"), "volume")
    scope = ask.choice("range", ("sessions", "bars", "fixed"), "sessions")
    end, today = ask.minute, ask.minute // DAY_MS * DAY_MS
    columns: list[tuple[str, int, int]] = []
    if kind == "tpo":
        block = end // (12 * HOUR_MS) * 12 * HOUR_MS
        columns = [("", block - q * 12 * HOUR_MS, min(end, block - (q - 1) * 12 * HOUR_MS)) for q in (3, 2, 1, 0)]
    elif scope == "sessions":
        for name, first, last in views.SESSIONS:
            at = today + first * HOUR_MS
            if at + 30 * MINUTE_MS > end:
                at -= DAY_MS
            columns.append((name, at, min(end, at + (last - first) * HOUR_MS)))
    elif scope == "bars":
        length, count = INTERVALS[ask.choice("interval", INTERVALS, "5m")]
        last = end // (length * MINUTE_MS) * length * MINUTE_MS
        columns = [("", last - count * length * MINUTE_MS, last)]
    else:
        first, last = int(ask.number("from", 8, 0, 23)), int(ask.number("to", 12, 1, 24))
        if last <= first:
            raise _bad()
        shift = DAY_MS if today + last * HOUR_MS > end else 0
        columns = [("", today + first * HOUR_MS - shift, today + last * HOUR_MS - shift)]
    columns = [column for column in columns if column[2] > column[1]]
    docs = ask.hours(min(column[1] for column in columns), end)
    if not docs:
        raise TapeUnavailable("TAPE_EMPTY")
    asked, sources = ask.sources(docs)
    first = reference(sources)
    spans = {name: views.covers(docs, name) for name in sources}
    tick = docs[-1]["tick"]
    sets = [views.minutes(docs, sources, start, stop) for _, start, stop in columns]
    prices = [(m.l, m.h) for found in sets for m in found]
    if not prices:
        raise TapeUnavailable("TAPE_EMPTY")
    group = views.grouping(max(h for _, h in prices) - min(low for low, _ in prices), tick, int(ask.number("rows", 44, 6, 120)))
    step, out = tick * group, []
    for (name, start, stop), found in zip(columns, sets):
        first_hour = None
        if kind == "tpo":
            touched: dict[int, int] = {}
            own = [minute for minute in found if minute.venue == first]
            for at in range(start, stop, 30 * MINUTE_MS):
                part = [minute for minute in own if at <= minute.at < at + 30 * MINUTE_MS]
                if part:
                    low, high = min(m.l for m in part), max(m.h for m in part)
                    for y in range(math.floor(low / step + 1e-9), math.floor(high / step + 1e-9) + 1):
                        touched[y] = touched.get(y, 0) + 1
            opening = [minute for minute in own if minute.at < start + HOUR_MS]
            if opening and views.is_covered(spans[first], start, min(stop, start + HOUR_MS)):
                first_hour = [min(m.l for m in opening), max(m.h for m in opening)]
            rows = [[y, 0, 0, count] for y, count in sorted(touched.items())]
        else:
            rows = [[y, sell, buy, sell + buy] for y, sell, buy in views.profile_rows(found, group)]
        total = sum(row[3] for row in rows)
        average = total / len(rows) if rows else 0
        out.append({
            "name": name, "start_ms": start, "end_ms": stop,
            "running": scope == "sessions" and kind != "tpo" and stop == end or kind == "tpo" and stop == end,
            "rows": [[y, round(sell), round(buy), round(amount)] for y, sell, buy, amount in rows],
            "area": (area := views.value_area([[row[0], row[3]] for row in rows])), "total": round(total),
            "shape": _shape(area, rows) if kind == "tpo" else None,
            "delta": round(sum(row[2] - row[1] for row in rows)), "first_hour": first_hour,
            "high_nodes": sum(row[3] >= 1.5 * average for row in rows), "low_nodes": sum(row[3] <= 0.5 * average for row in rows),
            "gaps": views.missing({first: spans[first]} if kind == "tpo" else spans, start, stop),
        })  # fmt: skip
    if kind == "tpo":
        _with_open_poc(out)
    return {**ask.head(docs, asked, sources), "kind": kind, "range": scope, "price_step": step, "columns": out}


def _derivatives(ask: Request) -> dict:
    empty = {"samples": [], "liquidations": [], "liquidations_since": {}}
    try:
        doc = _json(ask.disk / "derives" / f"{ask.symbol}.json")
    except TapeUnavailable as exc:
        if exc.code == "TAPE_MISSING":
            return empty
        raise
    if doc.get("schema") != "market-tape-derivatives/1" or doc.get("symbol") != ask.symbol:
        raise TapeUnavailable("TAPE_INVALID")
    return {**doc, "samples": _carried(_without_lone_values(doc["samples"]))}


def _carried(samples: list) -> list:
    """Garde la dernière quantité de Binance et de Bybit dans les relevés récents que Coinalyze n'a pas encore complétés.

    Sans cela, ces deux exchanges entreraient et sortiraient du total à chaque tour. Au-delà de dix minutes : inconnu."""
    out, last = list(samples), samples[-1][0] if samples else 0
    for name in shared.VENUES:
        k = next((k for k in range(len(out) - 1, -1, -1) if name in out[k][1]), None)
        if k is None or last - out[k][0] > SAMPLE_TOLERANCE_MS:
            continue
        price, usdt, rate = out[k][1][name]
        for j in range(k + 1, len(out)):
            at, row = out[j]
            if (now := shared.price_of(row)) and price and usdt is not None:
                out[j] = [at, {**row, name: [now, usdt / price * now, rate]}]
    return out


def _without_lone_values(samples: list) -> list:
    """Quantité aberrante d'un seul relevé : inconnue à cet instant. Le fichier garde la valeur publiée.

    HTX a ainsi répondu une fois 1 305 BTC entre deux relevés à 1 654 et 1 659 ; son historique officiel disait 1 656.
    """

    def quantity(row: dict, name: str) -> float | None:
        price, usdt = row.get(name, (None, None))[:2]
        return usdt / price if price and usdt is not None else None

    kept = list(samples)
    for k in range(1, len(samples) - 1):
        before, (at, row), after = kept[k - 1], samples[k], samples[k + 1]
        if after[0] - before[0] > 2 * SAMPLE_TOLERANCE_MS:
            continue
        for name in row:
            old, value, new = (quantity(item, name) for item in (before[1], row, after[1]))
            if not old or value is None or not new or abs(new / old - 1) > LONE_RETURN:
                continue
            if min(abs(value / old - 1), abs(value / new - 1)) > LONE_JUMP:
                kept[k] = [at, {**kept[k][1], name: [row[name][0], None, *row[name][2:]]}]
    return kept


def _held_series(doc: dict, sources, instants: list[int]) -> dict:
    """Positions ouvertes à chaque instant, sur les exchanges présents au premier et au dernier relevé ; sinon ``None``.

    Un exchange lu depuis peu n'entre pas dans une variation qui commence avant lui : ``sources`` nomme ceux qui comptent."""
    samples = doc["samples"]

    def read(row: dict) -> list[str]:
        return [name for name in sources if name in row and row[name][0] and row[name][1] is not None]

    kept = read(samples[-1][1]) if samples else []
    inside = next((row for at, row in samples if instants and at > instants[0] - SAMPLE_TOLERANCE_MS), None)
    if inside is not None:
        kept = [name for name in kept if name in read(inside)]
    usdt, quantity, at = [], [], 0
    for instant in instants:
        while at < len(samples) and samples[at][0] <= instant:
            at += 1
        slot, row = samples[at - 1] if at else (0, {})
        known = kept and instant - slot <= SAMPLE_TOLERANCE_MS and all(
            name in row and row[name][0] and row[name][1] is not None for name in kept
        )  # fmt: skip
        usdt.append(sum(row[name][1] for name in kept) if known else None)
        quantity.append(sum(row[name][1] / row[name][0] for name in kept) if known else None)
    return {"sources": kept, "usdt": usdt, "quantity": quantity}


def _change(series: list) -> float | None:
    before, after = series[0], series[-1]
    return (after / before - 1) * 100 if before and after is not None else None


def _usual(doc: dict, sources, length: int) -> dict:
    """Variation habituelle du prix et des positions sur une même durée : médiane, sans le signe, de tout l'historique."""
    samples = doc["samples"]
    if not samples or samples[-1][0] - samples[0][0] < max(USUAL_DAYS_MS, 3 * length):
        return {"oi": None, "price": None}
    ends = [row[0] for row in samples if row[0] - length >= samples[0][0]]
    after, before = (_held_series(doc, sources, instants) for instants in (ends, [at - length for at in ends]))
    oi = [abs(b / a - 1) * 100 for a, b in zip(before["quantity"], after["quantity"]) if a and b is not None]
    name = reference(sources)
    prices = {row[0]: row[1][name][0] for row in samples if name in row[1] and row[1][name][0]}
    price = [abs(prices[at] / prices[at - length] - 1) * 100 for at in ends if at in prices and at - length in prices]
    return {"oi": views.middle(oi), "price": views.middle(price)}


def _reading(price, oi, usual: dict) -> dict | None:
    """Sens du prix et des positions. Un mouvement plus petit que la moitié de l'habituel est « calme »."""
    if price is None or oi is None:
        return None

    def way(value: float, common: float | None) -> int:
        return 0 if abs(value) < (common / 2 if common else QUIET_PCT) else 1 if value > 0 else -1

    return {"price": way(price, usual["price"]), "oi": way(oi, usual["oi"])}


def _funding_level(per_day) -> str | None:
    if per_day is None:
        return None
    size = abs(per_day) / FUNDING_BASE
    return "tiny" if size < 1 / 3 else "usual" if size <= 1.5 else "raised" if size < 3 else "high"


def _flow_of(bar: dict) -> dict:
    held = _plain(bar, "levels")
    return {"delta": held["delta"], "cvd": held["cvd"]}


def _levers(ask: Request, window: Window, price: float) -> dict:
    """Zones de levier estimées, et liquidations réelles des adresses lues sur Hyperliquid."""
    step, real = views.nice_step(price * ZONE_SHARE), {}
    doc, asset = _traders(ask), ask.symbol.removesuffix("_USDT")
    read = doc is not None and asset in doc["marks"]
    for row in wallets.listed(doc, asset) if read else ():
        if row["side"] is None or row["distance_pct"] is None or abs(row["distance_pct"]) > REAL_WITHIN_PCT:
            continue
        held = real.setdefault((row["side"], math.floor(row["liquidation"] / step + 1e-9)), [0.0, 0, 0.0])
        held[0], held[1], held[2] = held[0] + row["usd"], held[1] + 1, held[2] + row["usd"] * row["leverage"]
    return {
        "step": step, "zones": views.lever_zones(window.bars, step),
        "real": [[side, y * step, (y + 1) * step, round(usd), count, round(weighted / usd, 1)]
                 for (side, y), (usd, count, weighted) in sorted(real.items(), key=lambda item: -item[1][0]) if usd > 0],
        "real_read_ms": doc["read_ms"] if read else None,
    }  # fmt: skip


def derivatives(ask: Request) -> dict:
    length, count = INTERVALS[ask.choice("interval", INTERVALS, "5m")]
    window = Window(ask, before=min(count, 48 * 60 // length), rows=None, day=True)
    views.with_cumulative(window.all, window.bars, window.step)
    warm = window.total - window.count
    bars = window.bars[warm:]
    doc = _derivatives(ask)
    # Tous exchanges réunis : Binance et Bybit s'ajoutent aux positions, au coût et aux liquidations, pas aux transactions.
    sources = [*window.sources, *(ask.shared if window.asked == "ALL" else ())]
    ends = [bar["at"] + window.step for bar in bars]
    held = _held_series(doc, sources, [bars[0]["at"], *ends])
    latest = _json(ask.live / f"{ask.symbol}.json")["latest"]
    now = doc["samples"][-1][0] if doc["samples"] else ask.minute
    changes = {
        str(hours): _change(_held_series(doc, sources, [now - hours * HOUR_MS, now])["quantity"]) for hours in (1, 4, 24)
    }
    venues = []
    for name in sources:
        row = latest.get(name)
        fresh = row is not None and ask.until - row[0] <= (SHARED_FRESH_MS if name in shared.VENUES else 5 * MINUTE_MS)
        _, price, oi, rate, hours, due = row if fresh else [None] * 6
        day = _held_series(doc, [name], [now - DAY_MS, now])["quantity"]
        daily = views.per_day(rate, hours)
        venues.append({
            "venue": name, "read_ms": row[0] if fresh else None, "price": price, "oi_usdt": oi, "oi_day_pct": _change(day),
            "rate_pct": rate, "rate_kind": _rate_kind(name, rate, hours), "hours": hours, "next_ms": due, "per_day_pct": daily,
            "liquidations": bool(_published(doc, [name])),
        })  # fmt: skip
    totals = [row["oi_usdt"] for row in venues]
    published, since, forced = _with_liquidations(bars, doc, sources, window.step)
    priced = [bar for bar in bars if bar["o"] is not None]
    history = []
    for row in doc["samples"][:: -1][:: 8 * 12][:6]:  # un relevé toutes les huit heures, du plus récent au plus ancien
        history.append([row[0], {name: value[2] for name, value in row[1].items() if name in sources}])
    flows = []
    for before, after, usdt in zip(held["quantity"], held["quantity"][1:], held["usdt"][1:]):
        flows.append(round((after - before) * usdt / after) if before is not None and after else None)
    price_change = (priced[-1]["c"] / priced[0]["o"] - 1) * 100 if priced else None
    oi_change, usual = _change(held["quantity"]), _usual(doc, sources, window.count * window.step)
    funding = views.middle(row["per_day_pct"] for row in venues)
    return {
        **window.head(ask),
        "reading": _reading(price_change, oi_change, usual), "usual_pct": usual,
        "bars": [
            {**{key: bar[key] for key in ("at", "o", "h", "l", "c", "gaps", "long_liq", "short_liq", "liq_known")}, **_flow_of(bar), "oi_usdt": oi, "oi_flow": flow}
            for bar, oi, flow in zip(bars, held["usdt"][1:], flows)
        ],
        "oi": {"sources": held["sources"], "usdt": sum(v for v in totals if v is not None) if any(totals) else None,
               "missing": [row["venue"] for row in venues if row["oi_usdt"] is None],
               "window_pct": oi_change, "changes_pct": changes, "sampled_ms": now if doc["samples"] else None},
        "price_change_pct": price_change, "venues": venues,
        "funding": {"per_day_pct": funding, "level": _funding_level(funding), "base_pct": FUNDING_BASE, "history": history,
                    "basis": "EXTRAPOLATED"},
        "liquidations": {
            "venues": published, "since_ms": since, "long": sum(bar["long_liq"] for bar in bars),
            "short": sum(bar["short_liq"] for bar in bars), "known": all(bar["liq_known"] for bar in bars),
            "largest": sorted((row for row in forced if row[3] is not None), key=lambda row: -row[4])[:8],
        },
        "levers": _levers(ask, window, priced[-1]["c"]) if priced else None,
        "hypotheses": {"shares": {str(k): v for k, v in views.LEVERAGE.items()}, "maintenance": views.MAINTENANCE},
    }  # fmt: skip


PAST_MINUTES = 480  # à une minute, bougies tirées des heures lues : huit heures


def _past_rows(ask: Request, step: int) -> tuple[str | None, list[list]]:
    """Exchange des bougies et périodes closes du passé public, réunies à la durée demandée."""
    try:
        doc = _json(ask.disk / "passe" / f"{ask.symbol}.json")
    except TapeUnavailable as exc:
        if exc.code == "TAPE_MISSING":
            return None, []  # pas encore lu : rien n'est affirmé
        raise
    archive.validate(doc, ask.symbol)
    name = "fine" if step < HOUR_MS else "coarse"
    return doc["price_venue"], archive.grouped(doc[name], step, archive.SERIES[name][0] * 1000)


def history(ask: Request) -> dict:
    """Bougies closes de tout l'historique gardé. ``wide`` : tous les exchanges lus ; sinon OKX et Gate seulement.

    Chaque ligne : ``[début, o, h, l, c, positions, ouvert ou fermé, longs sortis, shorts sortis, wide, volume]``. Le volume,
    en USDT, est celui de l'exchange des bougies seul ; ``None`` à une minute (le ruban lu le donne déjà) ou s'il n'est pas lu."""
    interval = ask.choice("interval", INTERVALS, "5m")
    step = INTERVALS[interval][0] * MINUTE_MS
    asked = ask.choice("source", ("ALL", *VENUES), "ALL")
    sources = [*ask.listed, *ask.shared] if asked == "ALL" else [asked]
    if step < SAMPLE_EVERY_MS:
        window = Window(ask, before=PAST_MINUTES - INTERVALS[interval][1], rows=None)
        venue = window.reference
        rows = [[bar["at"], *(bar[key] for key in "ohlc"), None, None, None, None, None] for bar in window.bars]
        rows = rows[next((i for i, row in enumerate(rows) if row[1] is not None), len(rows)) :]
    else:
        venue, rows = _past_rows(ask, step)
        rows = [row for row in rows if row[0] + step <= ask.minute]
    doc = _derivatives(ask)
    held = _held_series(doc, sources, [at for row in rows for at in (row[0], row[0] + step)])
    published = _published(doc, sources)
    since, until = [doc["liquidations_since"].get(name) for name in published], doc.get("liquidations_until", {})
    forced: dict[int, list[float]] = {}
    for at_ms, name, long, _, usdt in doc["liquidations"]:
        if name in published:
            forced.setdefault(at_ms // step * step, [0.0, 0.0])[0 if long else 1] += usdt
    public = [column - 5 for name, column in archive.POSITIONS.items() if name in sources]
    out, before = [], None
    for i, (at, o, h, low, c, *positions, long, short, volume) in enumerate(rows):
        start, end = held["quantity"][2 * i], held["quantity"][2 * i + 1]
        wide = start is not None and end is not None
        if wide:
            usdt, flow = held["usdt"][2 * i + 1], (end - start) * held["usdt"][2 * i + 1] / end if end else None
            counted = bool(published) and all(value is not None and value <= at for value in since)
            counted = counted and all(until.get(name, at + step) >= at + step for name in published)
            long, short = forced.get(at, [0.0, 0.0]) if counted else (None, None)
        else:
            usdt = sum(positions[k] for k in public) * c if public and c and all(positions[k] is not None for k in public) else None
            joined = usdt is not None and before is not None and before[0] == at - step and all(before[1][k] is not None for k in public)
            flow = sum(positions[k] - before[1][k] for k in public) * c if joined else None
            if "GATE" not in sources:
                long = short = None
        before = (at, positions)
        numbers = (None if value is None else round(value) for value in (usdt, flow, long, short))
        out.append([at, o, h, low, c, *numbers, wide, None if volume is None else round(volume)])
    return {"symbol": ask.symbol, "source": asked, "interval": interval, "step_ms": step, "price_venue": venue,
            "past_sources": [name for name in archive.POSITIONS if name in sources], "bars": out}  # fmt: skip



def venues(ask: Request) -> dict:
    """Exchanges comparés à la même minute close, et coût d'un écart de financement."""
    capital, fee = ask.number("capital", 10_000, 1, 1e9), ask.number("fee", 4, 0, 1000)
    slip, days = ask.number("slip", 2, 0, 1000), ask.number("days", 7, 1, 365)
    docs = ask.hours(ask.minute - HOUR_MS, ask.minute)
    if not docs:
        raise TapeUnavailable("TAPE_EMPTY")
    asked, sources = ask.sources(docs)
    known = [name for name in VENUES if name in sources]
    found = views.minutes(docs, known, ask.minute - HOUR_MS, ask.minute)
    spans = {name: views.covers(docs, name) for name in known}
    latest = _json(ask.live / f"{ask.symbol}.json")["latest"]
    rows = []
    for name in known:
        own = [minute for minute in found if minute.venue == name]
        row = latest.get(name)
        fresh = row is not None and ask.until - row[0] <= 5 * MINUTE_MS
        gap = views.missing({name: spans[name]}, ask.minute - HOUR_MS, ask.minute)
        # Dernier prix échangé avant la même minute close ; plus vieux que deux minutes, il ne se compare pas.
        price = own[-1].c if own and ask.minute - own[-1].at <= 2 * MINUTE_MS else None
        rows.append({
            "venue": name, "contract": _venue_state(ask.state, name)["contracts"].get(ask.symbol), "price": price,
            "volume": round(sum(c[1] + c[2] for m in own for c in m.cells)) if own else None, "complete": not gap,
            "oi_usdt": row[2] if fresh else None, "rate_pct": row[3] if fresh else None, "hours": row[4] if fresh else None,
            "rate_kind": _rate_kind(name, row[3], row[4]) if fresh else None,
            "per_day_pct": views.per_day(row[3], row[4]) if fresh else None,
        })  # fmt: skip
    whole = [row for row in rows if row["complete"] and row["volume"]]
    total = sum(row["volume"] for row in whole)
    middle, low = views.middle(row["price"] for row in rows), min((r["price"] for r in rows if r["price"]), default=None)
    for row in rows:
        row["share_pct"] = 100 * row["volume"] / total if row in whole else None
        row["from_low_bp"] = (row["price"] / low - 1) * 10_000 if row["price"] else None
        row["from_middle_bp"] = (row["price"] / middle - 1) * 10_000 if row["price"] else None
    rates = [(row["venue"], row["per_day_pct"]) for row in rows if row["per_day_pct"] is not None]
    cost = 4 * capital * (fee + slip) / 10_000
    pairs = []
    for i, first in enumerate(rates):
        for second in rates[i + 1 :]:
            long, short = sorted((first, second), key=lambda item: item[1])
            gross = (short[1] - long[1]) / 100 * days * capital
            pairs.append({"long": long[0], "short": short[0], "per_day_bp": (short[1] - long[1]) * 100, "gross": gross, "net": gross - cost})
    pairs.sort(key=lambda pair: -pair["net"])
    return {
        **ask.head(docs, asked, sources), "rows": rows,
        "carry": {"capital": capital, "fee": fee, "slip": slip, "days": days, "cost": cost, "pairs": pairs},
    }  # fmt: skip


def _orders(ask: Request, name: str) -> dict | None:
    """Carnets publiés par le collecteur ; ``None`` tant qu'il n'y en a pas."""
    try:
        doc = _json(ask.live / f"{name}-{ask.symbol}.json")
    except TapeUnavailable as exc:
        if exc.code == "TAPE_MISSING":
            return None
        raise
    if doc.get("schema") != books.SCHEMA or doc.get("symbol") != ask.symbol or not doc["unit"] > 0:
        raise TapeUnavailable("TAPE_INVALID")
    return doc


def _current_books(ask: Request) -> tuple[dict | None, dict]:
    """Carnets encore frais, par exchange. Un relevé plus vieux qu'une minute n'est plus un carnet actuel."""
    doc = _orders(ask, "carnet")
    if doc is None or ask.now - doc["written_ms"] > LATE_AFTER_MS:
        return doc, {}
    return doc, {name: row for name, row in doc["venues"].items() if ask.now - row["at"] <= 2 * LATE_AFTER_MS}


_columns: OrderedDict = OrderedDict()  # colonnes closes de la carte, au pas du carnet
_columns_lock = threading.Lock()


def _book_lines(ask: Request, start: int, end: int, every: int) -> list[dict]:
    """Relevés d'une bougie, un toutes les ``every`` minutes ; une minute absente n'a pas été lue."""
    out = []
    for hour in range(start // HOUR_MS * HOUR_MS, end, HOUR_MS):
        path = ask.disk / "carnets" / ask.symbol / f"{hour}.jsonl"
        for packed in (False, True, False):  # compressé entre deux essais : le second le trouve
            found = read_regular_file(path.with_suffix(".jsonl.gz") if packed else path, 4 * MAX_BYTES)
            if found.error is None:
                break
        else:
            continue
        try:
            raw = gzip.decompress(found.raw) if packed else found.raw
        except (OSError, EOFError):
            raise TapeUnavailable("TAPE_INVALID") from None
        for text in raw.splitlines():
            # ``minute`` est lu sans ouvrir la ligne : une sur ``every`` suffit.
            mark = _MINUTE.search(text[:200])
            if mark is None or not start <= (at := int(mark[1])) < end or at // MINUTE_MS % every:
                continue
            try:
                line = json.loads(text)
            except ValueError:
                continue  # ligne coupée par un arrêt brutal
            if line.get("schema") == books.SCHEMA and line.get("symbol") == ask.symbol:
                out.append(line)
    return out


def _book_column(ask: Request, sources: list[str], unit: float, at: int, step: int) -> dict | None:
    key = (str(ask.disk), ask.symbol, tuple(sources), unit, at, step)
    with _columns_lock:
        if key in _columns:
            _columns.move_to_end(key)
            return _columns[key]
    lines = _book_lines(ask, at, at + step, max(1, step // MINUTE_MS // BOOK_MINUTES))
    found = books.average([line for line in lines if line["unit"] == unit], sources)
    if ask.until >= at + step + 2 * MINUTE_MS:  # le dernier relevé d'une bougie à peine close peut encore arriver
        with _columns_lock:
            _columns[key] = found
            while len(_columns) > 1_200:
                _columns.popitem(last=False)
    return found


def _rate_kind(name: str, rate: float | None, hours: int | None) -> str | None:
    """Ce qu'est le taux lu. Aucun n'est un coût payé : cela dépend des règlements traversés par une position.

    ``PREDICTED`` : période en cours, il bouge jusqu'au règlement. ``SETTLED`` : dernier taux réglé, rendu par Coinalyze.
    ``OBSERVED`` : ni l'un ni l'autre n'est prouvé (période inconnue) ; moyenne des huit dernières heures
    (Deribit) ; ou taux de l'heure en cours, que Kraken publie à côté de sa prévision."""
    if rate is None:
        return None
    if name in shared.VENUES:
        return "SETTLED" if hours else "OBSERVED"
    return "OBSERVED" if name in ("COINBASE", "KRAKEN") else "PREDICTED"


def _funding_curve(doc: dict, latest: dict, sources, ends: list[int]) -> list:
    """``[médiane, plus bas, exchange, plus haut, exchange]`` en % par jour, à la fin de chaque bougie : taux extrapolés, pas des coûts payés.

    La durée de la période est celle publiée maintenant ; un exchange qui ne la publie pas n'entre pas dans la courbe."""
    samples, out, at = doc["samples"], [], 0
    for end in ends:
        while at < len(samples) and samples[at][0] <= end:
            at += 1
        slot, row = samples[at - 1] if at else (0, {})
        rates = []
        if end - slot <= SAMPLE_TOLERANCE_MS:
            for name in sources:
                value = views.per_day(row[name][2], latest[name][4]) if name in row and name in latest else None
                if value is not None:
                    rates.append((value, name))
        out.append([views.middle(value for value, _ in rates), *min(rates), *max(rates)] if rates else None)
    return out


def bookmap(ask: Request) -> dict:
    """Carte du carnet : ordres en attente de tous les exchanges réunis, par bougie et par prix.

    ``columns`` : ``[début, premier rang, achats, ventes, exchanges]`` ou ``null`` sans relevé ; rang × ``price_step`` = bas
    du niveau. Chaque exchange ne publie qu'une partie de son carnet : ``exchanges`` compte ceux qui montraient ce prix."""
    interval = ask.choice("interval", INTERVALS, "5m")
    step = INTERVALS[interval][0] * MINUTE_MS
    asked = ask.choice("source", ("ALL", *VENUES), "ALL")
    if asked != "ALL" and asked not in ask.listed:
        raise TapeUnavailable("TAPE_VENUE_WITHOUT_ASSET", 404)
    sources = ask.listed if asked == "ALL" else [asked]
    live, fresh = _current_books(ask)
    if live is None:
        raise TapeUnavailable("TAPE_ORDERS_MISSING")
    unit, end = live["unit"], ask.minute // step * step
    starts = [end - k * step for k in range(BOOK_BARS[interval], 0, -1)]
    found = [_book_column(ask, sources, unit, at, step) for at in starts]
    current = books.average([{"venues": fresh}], sources) if fresh else None
    known = [book for book in (*found, current) if book is not None]
    spread = max(b["first"] + len(b["buy"]) for b in known) - min(b["first"] for b in known) if known else 1
    group = views.grouping(spread * unit, unit, BOOK_ROWS)
    doc = _derivatives(ask)
    latest = _json(ask.live / f"{ask.symbol}.json")["latest"]
    published = [name for name in sources if name in LIQUIDATION_VENUES]  # Coinalyze donne des totaux, sans prix
    exits = [row for row in doc["liquidations"] if row[1] in published and starts[0] <= row[0]]
    paying = [*sources, *(ask.shared if asked == "ALL" else ())]
    return {
        "symbol": ask.symbol, "source": asked, "sources": sources, "interval": interval, "step_ms": step, "late": ask.late,
        "start_ms": starts[0], "end_ms": end, "price_step": unit * group, "group": group,
        "columns": [None if book is None else [at, *books.column(book, group)] for at, book in zip(starts, found)],
        "now": None if current is None else [live["written_ms"], *books.column(current, group)],
        "read": sorted({name for book in known for name in book["venues"]}, key=VENUES.index),
        "exits": sorted(sorted(exits, key=lambda row: -row[4])[:EXITS]), "exits_total": len(exits), "exits_venues": published,
        "funding": _funding_curve(doc, latest, paying, [at + step for at in starts]),
        "funding_venues": [name for name in paying if name in latest and views.per_day(latest[name][3], latest[name][4]) is not None],
    }  # fmt: skip


def _wall_marks(ask: Request, sources, step: float) -> dict[int, str]:
    """Murs présents depuis au moins cinq relevés, à moins de 2 % du prix, au niveau de prix du footprint."""
    doc, found = _current_books(ask)
    held = _orders(ask, "carnets") if found else None
    if not held or held["unit"] != doc["unit"]:
        return {}
    found = {name: row for name, row in found.items() if name in sources}
    return {
        math.floor(wall["level"] * doc["unit"] / step + 1e-9): "wall"
        for wall in books.walls(found, held["minutes"], WALL, doc["unit"])
        if wall["minutes"] >= WALL_MINUTES and abs(wall["distance_pct"]) <= WALL_WITHIN_PCT
    }


def _liquidation_marks(ask: Request, step: float) -> dict[int, str]:
    """De chaque côté du prix, à moins de 2 %, le niveau où le plus d'argent serait liquidé parmi les adresses lues."""
    doc = _traders(ask)
    asset = ask.symbol.removesuffix("_USDT")
    if doc is None or asset not in doc["marks"]:
        return {}
    sides: dict[int, dict[int, float]] = {1: {}, -1: {}}
    for row in wallets.listed(doc, asset):
        if row["distance_pct"] is not None and abs(row["distance_pct"]) <= WALL_WITHIN_PCT:
            held, y = sides[1 if row["distance_pct"] > 0 else -1], math.floor(row["liquidation"] / step + 1e-9)
            held[y] = held.get(y, 0.0) + row["usd"]
    return {max(held, key=held.__getitem__): "liquidation" for held in sides.values() if held}


def orders(ask: Request) -> dict:
    """Carnet actuel par niveau de prix, une heure de relevés à la minute, et murs."""
    group, strength = int(ask.number("step", 1, 1, 100_000)), ask.number("strength", 5, 2, 50)
    count = int(ask.number("levels", 0, 0, 40))  # prix montrés de chaque côté : le regroupement s'y adapte
    doc, found = _current_books(ask)
    if doc is None:
        raise TapeUnavailable("TAPE_ORDERS_MISSING")
    asked = ask.choice("source", ("ALL", *VENUES), "ALL")
    if asked != "ALL" and asked not in ask.listed:
        raise TapeUnavailable("TAPE_VENUE_WITHOUT_ASSET", 404)
    sources = ask.listed if asked == "ALL" else [asked]
    found = {name: found[name] for name in sources if name in found}
    unit, held = doc["unit"], _orders(ask, "carnets") or {"minutes": [], "unit": doc["unit"]}
    minutes = held["minutes"] if held["unit"] == unit else []
    middle = views.middle([(row["bid"] + row["ask"]) / 2 for row in found.values()])
    if count and middle is not None:
        group = books.readable(found, middle, unit, count)
    bands = []
    for i, share in enumerate(books.BANDS_PCT):
        counted = [name for name, row in found.items() if row["bands"][i]]
        buy, sell = (sum(found[name]["bands"][i][side] for name in counted) for side in (0, 1))
        bands.append({
            "pct": share, "buy": buy, "sell": sell, "venues": counted,
            "buy_pct": 100 * buy / (buy + sell) if buy + sell else None,
        })  # fmt: skip
    history = []
    for at, past, price in minutes:
        kept = {name: past[name] for name in sources if name in past}
        history.append([at, price if kept else None, [row[:3] for row in books.rows(kept, group)]])
    first = found.get(reference(sources))
    full = [band for band in bands if len(band["venues"]) == len(found) and band["buy_pct"] is not None]
    rows = books.rows(found, group)
    return {
        "symbol": ask.symbol, "symbols": ask.symbols, "source": asked, "sources": sources, "listed": ask.listed,
        "spread": None if first is None else {
            "venue": reference(sources), "price": first["ask"] - first["bid"],
            "bps": (first["ask"] - first["bid"]) / (first["ask"] + first["bid"]) * 2e4,
        },
        "balance": {"pct": full[-1]["pct"], "buy_pct": full[-1]["buy_pct"]} if full else None,
        "depth": [] if middle is None else books.depth(rows, math.floor(middle / (unit * group) + 1e-9)),
        "reference": reference(sources), "until_ms": ask.until, "price_step": unit * group, "unit": unit, "middle": middle,
        "read": [{"venue": name, "at_ms": row["at"], "bid": row["bid"], "ask": row["ask"],
                  "low": row["first"] * unit, "high": (row["first"] + len(row["buy"])) * unit} for name, row in found.items()],
        "missing": [name for name in sources if name not in found],
        "rows": rows, "bands": bands, "minutes": history, "strength": strength,
        "walls": books.walls(found, minutes, strength, unit)[:24],
    }  # fmt: skip


def _traders(ask: Request) -> dict | None:
    try:
        doc = _json(ask.live / "traders.json")
    except TapeUnavailable as exc:
        if exc.code == "TAPE_MISSING":
            return None
        raise
    if doc.get("schema") != wallets.SCHEMA:
        raise TapeUnavailable("TAPE_INVALID")
    return doc


def _trader_flows(ask: Request) -> dict | None:
    """Mouvements additionnés par le collecteur ; ``None`` tant qu'il n'en a pas écrit."""
    try:
        doc = _json(ask.disk / "adresses" / f"{ask.symbol}.json")
    except TapeUnavailable as exc:
        if exc.code == "TAPE_MISSING":
            return None
        raise
    if doc.get("schema") != wallets.FLOW_SCHEMA or doc.get("symbol") != ask.symbol:
        raise TapeUnavailable("TAPE_INVALID")
    return doc


def _kept_from(doc: dict) -> float:
    """Plus petite position qui fait garder une adresse : la limite du collecteur, ou plus quand sa liste est pleine."""
    largest = [max(row["usd"] for coin, row in account["positions"].items() if coin in doc["marks"]) for account in doc["accounts"].values()]
    return max(doc["smallest_usd"], min(largest)) if len(largest) >= wallets.KEPT else doc["smallest_usd"]


def traders(ask: Request) -> dict:
    """Positions publiques d'adresses Hyperliquid sur un actif. Les filtres ne touchent que ``rows`` : les totaux portent
    toujours sur toutes les adresses lues."""
    doc, asset = _traders(ask), ask.symbol.removesuffix("_USDT")
    if doc is None:
        raise TapeUnavailable("TAPE_TRADERS_MISSING")
    if asset not in doc["marks"]:
        raise TapeUnavailable("TAPE_TRADERS_NOT_READ", 404)
    side = ask.choice("side", ("all", "long", "short"), "all")
    event = ask.choice("event", ("all", "open", "increase", "reduce", "flip", "close"), "all")
    who = ask.choice("who", ("all", "winners", "losers", "slow", "fast"), "all")
    address = ask.params.get("address", "").lower()
    if any(letter not in "0123456789abcdefx" for letter in address):
        raise _bad()
    lowest = {name: ask.number(f"min_{name}", 0, 0, 1e15) for name in ("usd", "quantity", "leverage")}
    pnl = [ask.number(name, default, -1e15, 1e15) for name, default in (("min_pnl", -1e15), ("max_pnl", 1e15))]
    near = ask.number("max_distance", 1e9, 0, 1e9)
    mark, everyone = doc["marks"][asset], wallets.listed(doc, asset)

    def belongs(row: dict) -> bool:
        if who in ("slow", "fast"):
            return row["fast"] is (who == "fast")
        month = (row["record"] or {}).get("month") or 0
        return who == "all" or (month > 0 if who == "winners" else month < 0)

    def kept(row: dict) -> bool:
        return (
            address in row["address"] and side in ("all", row["side"])
            and (event == "all" or bool(row["event"]) and row["event"][0] == event) and belongs(row)
            and row["usd"] >= lowest["usd"] and abs(row["quantity"]) >= lowest["quantity"] and row["leverage"] >= lowest["leverage"]
            and (row["pnl"] is None or pnl[0] <= row["pnl"] <= pnl[1])
            and (near >= 1e9 or row["distance_pct"] is not None and abs(row["distance_pct"]) <= near)
        )  # fmt: skip

    found = [row for row in everyone if kept(row)]
    held = [row for row in everyone if row["side"]]
    window = Window(ask, rows=None)
    prices = [(bar["h"], bar["l"]) for bar in window.bars if bar["h"] is not None]
    chart = None
    if prices:
        high, low = max(h for h, _ in prices), min(low for _, low in prices)
        room = (high - low or high * 0.001) * 0.35
        high, low = high + room, low - room
        chart = {"low": low, "high": high, **wallets.entries(held, low, high, 32)}
    camps, whole = wallets.split(held), mark.get("oi_usd")
    flows = wallets.flows(_trader_flows(ask), window.step, ask.now)
    return {
        **window.head(ask), "bars": [_plain(bar, "levels", "poc", "max", "min", "big") for bar in window.bars],
        "price": mark["price"], "max_leverage": mark["max_leverage"], "maintenance_pct": 50 / mark["max_leverage"],
        "read_ms": doc["read_ms"], "collected_since_ms": doc["since_ms"],
        "stale": ask.now - doc["read_ms"] > 5 * LATE_AFTER_MS, "smallest_usd": _kept_from(doc),
        "oldest_ms": min((row["read_ms"] for row in held), default=None), "read_accounts": len(doc["accounts"]),
        "accounts": len(everyone), "rows": found, "entries": chart,
        "fragile": sorted((row for row in held if row["distance_pct"] is not None and abs(row["distance_pct"]) <= 5),
                          key=lambda row: abs(row["distance_pct"]))[:5],
        "zones": {side: wallets.zones(held, side, mark["price"]) for side in ("long", "short")},
        "bands": wallets.bands(held, mark["price"]), "unliquidated": sum(row["distance_pct"] is None for row in held),
        "held": len(held), "camps": camps, "groups": wallets.groups(held), "near": wallets.within(held, 5), "fast_from": wallets.FAST,
        "open_interest_usd": whole, "read_pct": {side: 100 * camps[side]["usd"] / whole if whole else None for side in ("long", "short")},
        "flows": flows, "signals": wallets.signals(held, flows and flows["spans"]),
    }  # fmt: skip


def _wallet_chart(ask: Request, coin: str) -> dict | None:
    """Bougies d'une heure d'Hyperliquid, l'exchange de ces positions ; ``None`` : pas encore lues."""
    try:
        doc = _json(ask.disk / "bougies" / f"{coin.replace(':', '_')}.json")
    except TapeUnavailable as exc:
        if exc.code == "TAPE_MISSING":
            return None
        raise
    if doc.get("schema") != wallets.CHART_SCHEMA or doc.get("coin") != coin:
        raise TapeUnavailable("TAPE_INVALID")
    return {"coin": coin, "at": doc["at"], "step_ms": HOUR_MS, "bars": doc["rows"]}


def signals_history(ask: Request) -> dict:
    """Historique des constats d'une crypto, une ligne par cinq minutes (``days`` : 1 à 7). Un trou reste un trou."""
    asset, count = ask.symbol.removesuffix("_USDT"), int(ask.number("days", 1, 1, 7))
    today, rows = ask.now // DAY_MS * DAY_MS, []
    for day in range(today - count * DAY_MS, today + DAY_MS, DAY_MS):
        try:
            lines = (ask.disk / "adresses" / f"signaux-{day}.jsonl").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            continue
        except OSError:
            raise TapeUnavailable("TAPE_UNREADABLE") from None
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:  # dernière ligne en cours d'écriture
                continue
            if row["asset"] == asset and row["at"] > ask.now - count * DAY_MS:
                rows.append(row)
    return {"symbol": ask.symbol, "rows": rows}


def portfolio(ask: Request) -> dict:
    """Un portefeuille public lu par le collecteur, sur toutes ses cryptos."""
    doc, address = _traders(ask), ask.params.get("address", "").lower()
    if wallets.ADDRESS.fullmatch(address) is None:
        raise _bad()
    if doc is None:
        raise TapeUnavailable("TAPE_TRADERS_MISSING")
    if address not in doc["accounts"]:
        raise TapeUnavailable("TAPE_ADDRESS_NOT_READ", 404)
    try:
        details = _json(ask.live / "portefeuilles.json")
    except TapeUnavailable as exc:
        if exc.code != "TAPE_MISSING":
            raise
        details = {"accounts": {}}
    found = wallets.portfolio(doc, address, details["accounts"].get(address, {}), ask.now)
    if coin := ask.params.get("coin"):
        if COIN.fullmatch(coin) is None:
            raise _bad()
        found["chart"] = _wallet_chart(ask, coin)
    return {"symbol": ask.symbol, **found, "stale": ask.now - doc["read_ms"] > 5 * LATE_AFTER_MS}


def signals(ask: Request) -> dict:
    """La lecture courte pour un agent : les constats seuls, d'une crypto ou d'un portefeuille (``address``)."""
    if ask.params.get("address"):
        found = portfolio(ask)
        return {key: found[key] for key in ("symbol", "address", "read_ms", "stale", "signals", "alerts")}
    found = traders(ask)
    short = ("address", "side", "usd", "liquidation", "distance_pct")
    return {
        **{key: found[key] for key in ("symbol", "price", "read_ms", "stale", "signals", "read_pct")},
        "alerts": [{key: row[key] for key in short} for row in found["fragile"]],
    }  # fmt: skip


# Changent plusieurs fois par minute : pas de cache.
LIVE_VIEWS = {"live": live, "orders": orders, "traders": traders, "portfolio": portfolio, "signals": signals, "signals-history": signals_history}
VIEWS = {
    **LIVE_VIEWS, "micro": micro, "executions": executions, "footprint": footprint, "profile": profile,
    "derivatives": derivatives, "bookmap": bookmap, "history": history, "venues": venues,
}  # fmt: skip
PARAMS = ("symbol", "source", "interval", "ratio", "kind", "range", "from", "to", "capital", "fee", "slip", "days",
          "step", "strength", "side", "event", "who", "address", "coin", "min_usd", "min_quantity", "min_leverage", "min_pnl", "max_pnl", "max_distance", "fit", "rows", "levels", "end")  # fmt: skip
_cache: OrderedDict = OrderedDict()
_lock = threading.Lock()  # un calcul à la fois : l'API partage deux processeurs avec le reste du serveur


def read(view: str, params: dict, now_ms: int | None = None) -> dict:
    if view not in (*VIEWS, "assets") or (view == "assets" and params) or any(name not in PARAMS or len(value) > 42 for name, value in params.items()):
        raise _bad()
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    try:
        if view == "assets":
            return {"schema": "market-tape-assets/1", **assets(now), "served_ms": now}
        ask = Request(params, now)
        if view == "live":
            body = live(ask)
        elif view in LIVE_VIEWS:
            with _lock:
                body = LIVE_VIEWS[view](ask)
        else:
            key = (view, str(ask.live), ask.minute, tuple(ask.listed), tuple(sorted(params.items())))
            with _lock:
                body = _cache.get(key)
                if body is None:
                    body = _cache[key] = VIEWS[view](ask)
                    while len(_cache) > CACHE_SIZE:
                        _cache.popitem(last=False)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, ZeroDivisionError):
        raise TapeUnavailable("TAPE_INVALID") from None
    return {"schema": f"market-tape-{view}/1", **body, "late": ask.late, "served_ms": now}
