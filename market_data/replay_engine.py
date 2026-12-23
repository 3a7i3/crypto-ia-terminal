"""
market_data/replay_engine.py — Moteur de replay microstructure.

ReplayEngine rejoue des evenements enregistres (JSONL), dans l'ordre du fichier,
et calcule les metriques de flux.

Pipeline de replay :
  JSONL file -> MarketEvent stream -> MetricsComputer -> FlowSnapshot

Usage :
    engine = ReplayEngine("data/btcusdt_20240101.jsonl")
    for snapshot in engine.replay():
        print(snapshot.delta_1m, snapshot.book_imbalance)
    print(engine.stats.fates, engine.tail)

Format JSONL attendu :
  Chaque ligne = JSON d'un MarketEvent.as_dict()
  {"schema_version": 2, "event_type": "trade", "exchange": "binance",
   "symbol": "BTCUSDT", "timestamp_ms": 1704067200000, "data": {...}}
  Sans schema_version, la ligne est lue comme version 1 : utilisable, mais ses
  resultats ne sont pas qualifies.

Garanties :
  - chaque ligne lue recoit un sort et la somme des sorts egale les lignes lues ;
  - un etat par place, symbole, produit, cotation et session ;
  - une sortie a l'instant T n'utilise que ce qui etait connu a T ;
  - chaque appel a replay() repart de zero.
"""

from __future__ import annotations

import json
import math
import time
from collections import Counter, OrderedDict, deque
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterator, Optional

from market_data.metrics.coverage import LOSS, NOT_COVERED, CoverageTracker
from market_data.metrics.flow import (
    AbsorptionEvent,
    AbsorptionTracker,
    CumulativeDeltaTracker,
    FlowSnapshot,
    FlowWindow,
    PersistenceTracker,
    SweepDetector,
    SweepEvent,
    WallLifecycle,
)
from market_data.metrics.orderbook import book_pressure
from market_data.models import (
    SCHEMA_VERSION,
    MarketEvent,
    NormalizedCandle,
    NormalizedCoverage,
    NormalizedLiquidityEvent,
    NormalizedOrderBook,
    NormalizedTrade,
    normalize_side,
)

MAX_BOOK_AGE_MS = 5_000  # au-dela, le carnet ne decrit plus l'instant
EVENT_TTL_MS = 60_000  # duree d'affichage d'une detection
ID_MEMORY = 50_000  # identifiants retenus par etat pour les doublons
_BOOK_MEMORY = 64
_FLAG_MEMORY_MS = 300_000  # plus longue fenetre publiee

ACCEPTED = "ACCEPTED"
ACCEPTED_LEGACY = "ACCEPTED_LEGACY"
_USED = (ACCEPTED, ACCEPTED_LEGACY)

_KEY_FIELDS = ("product_type", "quote", "settle", "session_id")
_TRADE_FIELDS = (
    "raw_qty",
    "raw_unit",
    "conversion",
    "contract_size",
    "contract_source",
    "contract_fetched_at_ms",
    "side_basis",
    "self_trade",
    "self_trade_raw",
    "granularity",
    "subscription_mode",
    "received_ms",
    "batch_seq",
    "batch_index",
    "order_flag",
    *_KEY_FIELDS,
)
_BOOK_FIELDS = (
    "status",
    "first_version",
    "last_version",
    "epoch",
    "guaranteed_levels",
    "received_ms",
    *_KEY_FIELDS,
)


class LineRefusal(ValueError):
    """Ligne refusee ; le message est le sort attribue."""


@dataclass
class ReplayStats:
    total_events: int = 0  # evenements utilises
    trade_count: int = 0
    orderbook_count: int = 0
    candle_count: int = 0
    liquidity_count: int = 0
    coverage_count: int = 0
    absorptions: int = 0
    sweeps: int = 0
    wall_closures: int = 0
    duration_ms: float = 0.0
    first_ts_ms: int = 0
    last_ts_ms: int = 0
    lines: int = 0
    fates: Counter = field(default_factory=Counter)  # sort -> nombre de lignes
    unidentified_trades: int = 0  # sans identifiant : unicite inconnue
    id_memory_evicted: int = 0  # au-dela, un doublon ancien n'est plus vu

    @property
    def events_per_second(self) -> float:
        if self.duration_ms <= 0:
            return 0.0
        return self.total_events / (self.duration_ms / 1000.0)


# ----------------------------------------------------------------------
# Lecture stricte d'une ligne
# ----------------------------------------------------------------------


def _refuse_constant(name: str) -> float:
    raise LineRefusal("NON_FINITE")


def _number(value: object, *, positive: bool = False) -> float:
    if value is None or isinstance(value, bool):
        raise LineRefusal("INVALID_FIELD")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise LineRefusal("INVALID_FIELD") from None
    if not math.isfinite(number):
        raise LineRefusal("NON_FINITE")
    if number < 0 or (positive and number == 0):
        raise LineRefusal("INVALID_FIELD")
    return number


def _optional(value: object) -> Optional[float]:
    return None if value is None else _number(value)


def _time(value: object) -> Optional[int]:
    if value is None:
        return None
    number = _number(value)
    if number != int(number):
        raise LineRefusal("INVALID_FIELD")
    return int(value) if isinstance(value, int) else int(number)


def _levels(value: object, *, descending: bool) -> list[tuple[float, float]]:
    if not isinstance(value, list):
        raise LineRefusal("INVALID_FIELD")
    levels = []
    for level in value:
        if not isinstance(level, (list, tuple)) or len(level) < 2:
            raise LineRefusal("INVALID_FIELD")
        levels.append((_number(level[0], positive=True), _number(level[1])))
    for (before, _), (after, _) in zip(levels, levels[1:]):
        if (after >= before) if descending else (after <= before):
            raise LineRefusal("INVALID_FIELD")
    return levels


def _known(data: dict, names: tuple) -> dict:
    return {name: data[name] for name in names if name in data}


class _Session:
    """Etat des metriques d'un marche dans une session."""

    def __init__(self, engine: "ReplayEngine") -> None:
        self.cvd = CumulativeDeltaTracker([60_000, 300_000])
        self.absorption = AbsorptionTracker(
            window_ms=engine.absorption_window_ms,
            min_volume_usd=engine.absorption_min_vol_usd,
        )
        self.sweep = SweepDetector(min_volume_usd=engine.sweep_min_vol_usd)
        self.persistence = PersistenceTracker(min_wall_usd=engine.wall_min_usd)
        self.coverage = CoverageTracker()
        self.books: deque[NormalizedOrderBook] = deque(maxlen=_BOOK_MEMORY)
        self.book_block = ""
        self.clock: Optional[int] = None  # heure de la derniere transaction
        self.last_snapshot_ms: Optional[int] = None
        self.last_absorption: Optional[AbsorptionEvent] = None
        self.last_sweep: Optional[SweepEvent] = None
        self.windows: list[FlowWindow] = []
        self.closures: list[WallLifecycle] = []
        self.ids: OrderedDict[str, tuple] = OrderedDict()
        self.flags: dict[str, Optional[int]] = {}
        self.side_basis = ""
        self.excluded: dict[str, dict] = {}

    def flag(self, reason: str) -> None:
        self.flags[reason] = self.clock

    def exclude(self, fate: str, trade: NormalizedTrade) -> None:
        """Garde le volume d'une transaction qui n'entre dans aucune fenetre."""
        cell = self.excluded.setdefault(fate, {"trades": 0, "base": {}, "raw": {}})
        cell["trades"] += 1
        for name, value in (("base", trade.size), ("raw", trade.raw_qty)):
            if value is not None:
                sums = cell[name]
                sums[trade.side] = sums.get(trade.side, Decimal(0)) + Decimal(
                    str(value)
                )
        self.flag(f"{fate}_TRADES")

    def active_flags(self, now: int) -> list[str]:
        """Anomalies qui touchent encore une fenetre publiee."""
        for reason, seen in self.flags.items():
            if seen is None:
                self.flags[reason] = now
        return sorted(
            r for r, seen in self.flags.items() if seen > now - _FLAG_MEMORY_MS
        )


class ReplayEngine:
    """
    Replay d'un fichier JSONL d'evenements de marche.

    Le moteur maintient l'etat des metriques (CVD, absorption, sweep, murs)
    et emet des FlowSnapshot a chaque interval configurable. Les seuils de
    detection n'ont pas de valeur par defaut : non fournis, les detecteurs
    correspondants sont desactives et les mesures descriptives continuent.
    """

    def __init__(
        self,
        source: str | Path,
        symbol: str = "",
        snapshot_interval_ms: int = 1_000,  # emettre un snapshot toutes les Xms
        absorption_window_ms: int = 5_000,
        sweep_min_vol_usd: Optional[float] = None,
        wall_min_usd: Optional[float] = None,
        absorption_min_vol_usd: Optional[float] = None,
        max_book_age_ms: int = MAX_BOOK_AGE_MS,
        event_ttl_ms: int = EVENT_TTL_MS,
    ) -> None:
        self.source = Path(source)
        self.symbol = symbol
        self.snapshot_interval_ms = snapshot_interval_ms
        self.absorption_window_ms = absorption_window_ms
        self.absorption_min_vol_usd = absorption_min_vol_usd
        self.sweep_min_vol_usd = sweep_min_vol_usd
        self.wall_min_usd = wall_min_usd
        self.max_book_age_ms = max_book_age_ms
        self.event_ttl_ms = event_ttl_ms
        self._sessions: dict[tuple, _Session] = {}
        self._unreadable = False
        self.stats = ReplayStats()
        self.tail: list[dict] = []  # fin de fichier, une entree par etat

    # ------------------------------------------------------------------
    # Chargement JSONL
    # ------------------------------------------------------------------

    def _iter_lines(self) -> Iterator[tuple[Optional[MarketEvent], str]]:
        """Rend (evenement, sort) pour chaque ligne du fichier."""
        with open(self.source, "rb") as f:
            for line in f:
                try:
                    yield self._parse(line)
                except LineRefusal as exc:
                    yield None, str(exc)

    def _parse(self, line: bytes) -> tuple[MarketEvent, str]:
        if not line.strip():
            raise LineRefusal("BLANK")
        try:
            raw = json.loads(line, parse_constant=_refuse_constant)
        except LineRefusal:
            raise
        except (ValueError, RecursionError):
            raise LineRefusal("INVALID_JSON") from None
        if not isinstance(raw, dict):
            raise LineRefusal("NOT_AN_OBJECT")
        version = raw.get("schema_version", 1)
        if version not in (1, SCHEMA_VERSION) or isinstance(version, bool):
            raise LineRefusal("UNSUPPORTED_SCHEMA")
        event = self._deserialize(raw)
        return event, ACCEPTED if version == SCHEMA_VERSION else ACCEPTED_LEGACY

    def _deserialize(self, raw: dict) -> MarketEvent:
        """Reconstruit un MarketEvent depuis un dict JSON, ou refuse la ligne."""
        etype = raw.get("event_type")
        exch = raw.get("exchange", "")
        sym = raw.get("symbol") or self.symbol
        ts = _time(raw.get("timestamp_ms"))
        d = raw.get("data")
        if (
            not isinstance(d, dict)
            or not isinstance(exch, str)
            or not isinstance(sym, str)
        ):
            raise LineRefusal("INVALID_FIELD")
        if any(not isinstance(d.get(name, ""), str) for name in _KEY_FIELDS):
            raise LineRefusal("INVALID_FIELD")
        head = {"exchange": exch, "symbol": sym, "timestamp_ms": ts}

        if etype == "trade":
            refused = str(d.get("conversion", "")).startswith("REFUSED")
            size = d.get("size")
            trade = NormalizedTrade(
                **head,
                price=_number(d.get("price"), positive=True),
                size=None if refused and size is None else _number(size, positive=True),
                side=normalize_side(d.get("side")),
                trade_id=str(d.get("trade_id") or ""),
                is_liquidation=bool(d.get("is_liquidation", False)),
                **_known(d, _TRADE_FIELDS),
            )
            trade.received_ms = _time(trade.received_ms)
            _check_conversion(trade)
            return MarketEvent.from_trade(trade)

        if etype == "orderbook":
            book = NormalizedOrderBook(
                **head,
                bids=_levels(d.get("bids", []), descending=True),
                asks=_levels(d.get("asks", []), descending=False),
                sequence=_time(d.get("sequence", 0)) or 0,
                is_snapshot=bool(d.get("is_snapshot", True)),
                **_known(d, _BOOK_FIELDS),
            )
            book.received_ms = _time(book.received_ms)
            if book.bids and book.asks and book.bids[0][0] >= book.asks[0][0]:
                raise LineRefusal("CROSSED_BOOK")
            return MarketEvent.from_orderbook(book)

        if etype == "candle":
            candle = NormalizedCandle(
                **head,
                timeframe=d.get("timeframe", "1m"),
                open=_number(d.get("open"), positive=True),
                high=_number(d.get("high"), positive=True),
                low=_number(d.get("low"), positive=True),
                close=_number(d.get("close"), positive=True),
                volume=_optional(d.get("volume")),
                buy_volume=_optional(d.get("buy_volume")),
                sell_volume=_optional(d.get("sell_volume")),
                trade_count=int(_number(d.get("trade_count", 0))),
                is_closed=d.get("is_closed"),
                **_known(d, ("raw_volume", "raw_unit", "conversion")),
            )
            return MarketEvent.from_candle(candle)

        if etype == "liquidity":
            event = NormalizedLiquidityEvent(
                **head,
                event_type=d.get("event_type", "liquidation"),
                side=normalize_side(d.get("side")),
                price=_number(d.get("price"), positive=True),
                size=_number(d.get("size"), positive=True),
            )
            return MarketEvent.from_liquidity(event)

        if etype == "coverage":
            fact = NormalizedCoverage(
                **head,
                kind=str(d.get("kind", "")),
                channel=str(d.get("channel", "")),
                reason=str(d.get("reason", "")),
                received_ms=_time(d.get("received_ms")),
                **_known(d, _KEY_FIELDS),
            )
            return MarketEvent.from_coverage(fact)

        raise LineRefusal("UNSUPPORTED_TYPE")

    # ------------------------------------------------------------------
    # Replay principal
    # ------------------------------------------------------------------

    def replay(
        self,
        on_event: Optional[Callable[[MarketEvent], None]] = None,
    ) -> Iterator[FlowSnapshot]:
        """
        Rejoue tous les evenements et emet des FlowSnapshot periodiques.

        on_event : callback optionnel appele pour chaque evenement utilise.
        Yields   : FlowSnapshot a chaque snapshot_interval_ms.

        En fin de fichier, ``tail`` decrit ce qui restait ouvert.
        """
        t0 = time.monotonic()
        self.stats = ReplayStats()
        self._sessions = {}
        self._unreadable = False
        self.tail = []

        for event, fate in self._iter_lines():
            self.stats.lines += 1
            snapshot = None
            if event is None:
                if fate != "BLANK":
                    self._unreadable = True
                    # Impossible de savoir a quel marche la ligne appartenait.
                    for session in self._sessions.values():
                        session.flag("UNREADABLE_LINES")
            else:
                fate, snapshot = self._process(event, fate)
            self.stats.fates[fate] += 1
            if fate not in _USED:
                continue
            self.stats.total_events += 1
            if event.timestamp_ms is not None:
                if self.stats.first_ts_ms == 0:
                    self.stats.first_ts_ms = event.timestamp_ms
                self.stats.last_ts_ms = event.timestamp_ms
            if snapshot:
                yield snapshot
            if on_event:
                on_event(event)

        self.tail = [
            self._build_tail(key, session) for key, session in self._sessions.items()
        ]
        self.stats.duration_ms = (time.monotonic() - t0) * 1000.0
        if self.stats.first_ts_ms and self.stats.last_ts_ms:
            self.stats.duration_ms = float(
                self.stats.last_ts_ms - self.stats.first_ts_ms
            )

    def _session(self, data: object) -> _Session:
        key = tuple(
            getattr(data, name, "") for name in ("exchange", "symbol", *_KEY_FIELDS)
        )
        if key not in self._sessions:
            self._sessions[key] = _Session(self)
            if self._unreadable:
                self._sessions[key].flag("UNREADABLE_LINES")
        return self._sessions[key]

    def _process(
        self, event: MarketEvent, fate: str
    ) -> tuple[str, Optional[FlowSnapshot]]:
        """Applique un evenement lisible ; rend son sort definitif."""
        if event.event_type == "trade":
            return self._process_trade(event.data, fate)
        if event.event_type == "orderbook":
            return self._process_book(event.data, fate), None
        if event.event_type == "candle":
            self.stats.candle_count += 1
        elif event.event_type == "liquidity":
            self.stats.liquidity_count += 1
        else:
            self._process_coverage(event.data)
        return fate, None

    def _process_coverage(self, fact: NormalizedCoverage) -> None:
        self.stats.coverage_count += 1
        session = self._session(fact)
        session.coverage.on_fact(fact)
        if fact.kind == "LOSS":
            session.flag(LOSS)
        elif fact.kind == "DISCONNECTED" and fact.channel != "orderbook":
            session.flag(NOT_COVERED)
        if fact.kind == "BOOK_SYNCED":
            session.book_block = ""
        elif fact.kind == "BOOK_BROKEN" or (
            fact.kind == "DISCONNECTED" and fact.channel == "orderbook"
        ):
            self._block_book(session, fact.timestamp_ms, fact.reason or fact.kind)

    def _block_book(self, session: _Session, ts: Optional[int], reason: str) -> None:
        session.books.clear()
        session.book_block = f"BLOCKED:{reason}"
        self._close_walls(
            session, session.persistence.break_sequence(ts, "SEQUENCE_LOSS")
        )

    def _close_walls(self, session: _Session, closed: list[WallLifecycle]) -> None:
        self.stats.wall_closures += len(closed)
        session.closures.extend(closed)

    def _process_book(self, book: NormalizedOrderBook, fate: str) -> str:
        session = self._session(book)
        if book.timestamp_ms is None:
            return "UNTIMED"
        last = session.books[-1] if session.books else None
        if last is not None and book.last_version is not None:
            if book.epoch == last.epoch and last.last_version is not None:
                if book.last_version == last.last_version:
                    same = (book.bids, book.asks) == (last.bids, last.asks)
                    if same:
                        return "DUPLICATE"
                    self._block_book(session, book.timestamp_ms, "VERSION_CONFLICT")
                    return "CONFLICT"
                if book.last_version < last.last_version:
                    return "LATE"
        elif last is not None and book.timestamp_ms < last.timestamp_ms:
            return "LATE"
        if not book.is_usable:
            reason = book.status if book.is_snapshot else "NOT_A_FULL_BOOK"
            self._block_book(session, book.timestamp_ms, reason)
        else:
            session.book_block = ""
            session.books.append(book)
            self._close_walls(session, session.persistence.update(book))
        self.stats.orderbook_count += 1
        return fate

    def _process_trade(
        self, trade: NormalizedTrade, fate: str
    ) -> tuple[str, Optional[FlowSnapshot]]:
        """Traite un trade et emet un snapshot si l'interval est depasse."""
        session = self._session(trade)
        if trade.trade_id:
            payload = (
                trade.timestamp_ms,
                trade.price,
                trade.size,
                trade.raw_qty,
                trade.side,
            )
            known = session.ids.get(trade.trade_id)
            if known is not None:
                if known == payload:
                    return "DUPLICATE", None
                session.flag("CONFLICTING_TRADES")
                return "CONFLICT", None
            session.ids[trade.trade_id] = payload
            if len(session.ids) > ID_MEMORY:
                session.ids.popitem(last=False)
                self.stats.id_memory_evicted += 1
        else:
            self.stats.unidentified_trades += 1
        ts = trade.timestamp_ms
        for refused, reason in (
            (ts is None, "UNTIMED"),
            (trade.size is None, "UNCONVERTED"),
            (
                ts is not None and session.clock is not None and ts < session.clock,
                "LATE",
            ),
        ):
            if refused:
                session.exclude(reason, trade)
                return reason, None

        self.stats.trade_count += 1
        session.clock = ts
        session.side_basis = trade.side_basis or "UNKNOWN"
        if fate == ACCEPTED_LEGACY:
            session.flag("LEGACY_SCHEMA")
        if trade.conversion == "DEGRADED":
            session.flag("CONVERSION_DEGRADED")
        session.coverage.on_trade(ts)
        session.cvd.update(trade)
        session.persistence.on_trade(trade)

        absorption = session.absorption.update(trade)
        for window in session.absorption.closed_windows:
            window.coverage = session.coverage.status(
                window.start_ms, window.end_ms, window.n_trades
            )
            session.windows.append(window)
        if absorption:
            session.last_absorption = absorption
            self.stats.absorptions += 1

        sweep = session.sweep.update(trade)
        if sweep:
            session.last_sweep = sweep
            self.stats.sweeps += 1

        # Emettre snapshot
        if (
            session.last_snapshot_ms is None
            or ts - session.last_snapshot_ms >= self.snapshot_interval_ms
        ):
            session.last_snapshot_ms = ts
            return fate, self._build_snapshot(session, trade)
        return fate, None

    def _book_at(
        self, session: _Session, ts: int, received: Optional[int]
    ) -> tuple[Optional[NormalizedOrderBook], str, Optional[int]]:
        """Dernier carnet anterieur a ``ts`` et deja recu, avec son statut."""
        if session.book_block:
            return None, session.book_block, None
        for book in reversed(session.books):
            if book.timestamp_ms > ts:
                continue
            if None not in (received, book.received_ms) and book.received_ms > received:
                continue
            age = ts - book.timestamp_ms
            if age > self.max_book_age_ms:
                return None, "STALE", age
            if not book.bids or not book.asks:
                return None, "ONE_SIDED", age
            return book, book.status, age
        return None, "NOT_YET_KNOWN" if session.books else "NO_BOOK", None

    def _build_snapshot(
        self, session: _Session, trade: NormalizedTrade
    ) -> FlowSnapshot:
        ts = trade.timestamp_ms
        cvd = session.cvd.snapshot()
        book, status, age = self._book_at(session, ts, trade.received_ms)
        # L'age court depuis la fin de l'evenement : le savoir tard, faute de
        # transaction pour clore la fenetre, ne le rend pas recent.
        absorption, sweep = session.last_absorption, session.last_sweep
        if absorption and ts - absorption.end_ms > self.event_ttl_ms:
            session.last_absorption = None
        if sweep and ts - sweep.timestamp_ms > self.event_ttl_ms:
            session.last_sweep = None
        walls = session.persistence
        off = bool(walls.disabled_reason)
        windows, session.windows = session.windows, []
        closures, session.closures = session.closures, []
        reservations = ["TRADE_EXHAUSTIVENESS_NOT_ATTESTED"]
        if session.side_basis != "ATTESTED":
            reservations.append("SIDE_CONVENTION_NOT_ATTESTED")
        return FlowSnapshot(
            timestamp_ms=ts,
            symbol=trade.symbol,
            delta_1m=cvd["delta_1m"],
            delta_5m=cvd["delta_5m"],
            delta_pct_1m=cvd["delta_pct_1m"],
            book_imbalance=book.imbalance(5) if book else None,
            book_pressure_imbalance=(
                book_pressure(book, 0.5)["imbalance"] if book else None
            ),
            spread_bps=book.spread_bps if book else None,
            last_absorption=session.last_absorption,
            last_sweep=session.last_sweep,
            active_wall_count=None if off else walls.active_wall_count,
            exchange=trade.exchange,
            product_type=trade.product_type,
            quote=trade.quote,
            session_id=trade.session_id,
            volume_1m=session.cvd.windows[60_000].sums.as_dict(),
            volume_5m=session.cvd.windows[300_000].sums.as_dict(),
            pending_wall_count=None if off else walls.pending_wall_count,
            book_status=status,
            book_age_ms=age,
            coverage=session.coverage.as_dict(ts),
            windows=windows,
            wall_closures=closures,
            detectors=self._detectors(session),
            side_basis=session.side_basis,
            quality_flags=session.active_flags(ts),
            reservations=reservations,
        )

    def _detectors(self, session: _Session) -> dict:
        """Reglages reellement appliques, et motif d'un detecteur desactive."""
        absorption, sweep, walls = (
            session.absorption,
            session.sweep,
            session.persistence,
        )
        return {
            "absorption": {
                "status": absorption.disabled_reason or "ENABLED",
                "window_ms": absorption.window_ms,
                "min_volume_usd": absorption.min_volume_usd,
                "max_excursion_bps": absorption.max_price_move_bps,
            },
            "sweep": {
                "status": sweep.disabled_reason or "ENABLED",
                "min_volume_usd": sweep.min_volume_usd,
                "min_move_bps": sweep.min_move_bps,
                "max_duration_ms": sweep.max_duration_ms,
            },
            "walls": {
                "status": walls.disabled_reason or "ENABLED",
                "min_wall_usd": walls.min_wall_usd,
                "price_tolerance_bps": walls.price_tolerance_bps,
                "max_gap_ms": walls.max_gap_ms,
            },
        }

    def _build_tail(self, key: tuple, session: _Session) -> dict:
        """Ce qui restait ouvert : fenetre partielle, totaux, volumes ecartes."""
        partial = session.absorption.flush()
        if partial is not None:
            partial.coverage = session.coverage.status(
                partial.start_ms, partial.last_trade_ms, partial.n_trades
            )
            session.windows.append(partial)
        names = ("exchange", "symbol", *_KEY_FIELDS)
        excluded = {
            fate: {
                "trades": cell["trades"],
                "base": {s: format(v, "f") for s, v in cell["base"].items()},
                "raw": {s: format(v, "f") for s, v in cell["raw"].items()},
            }
            for fate, cell in session.excluded.items()
        }
        return {
            "record": "tail",
            **dict(zip(names, key)),
            "timestamp_ms": session.clock,
            "session_volume": session.cvd.session.as_dict(),
            "excluded_volume": excluded,
            "windows": [w.as_dict() for w in session.windows],
            "wall_closures": [vars(w) for w in session.closures],
            "coverage": session.coverage.as_dict(session.clock),
            "detectors": self._detectors(session),
        }

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def snapshots_to_jsonl(
        self, output: str | Path, on_event: Optional[Callable] = None
    ) -> ReplayStats:
        """
        Replay complet en ecrivant les snapshots dans un fichier JSONL.

        Les dernieres lignes, marquees ``"record": "tail"``, decrivent la fin du
        fichier : fenetres partielles, totaux et volumes ecartes.
        """
        out = Path(output)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            for snap in self.replay(on_event):
                f.write(json.dumps(snap.as_dict()) + "\n")
            for tail in self.tail:
                f.write(json.dumps(tail) + "\n")
        return self.stats


def _check_conversion(trade: NormalizedTrade) -> None:
    """La quantite enregistree doit valoir brut x multiplicateur, une seule fois."""
    if trade.size is None or trade.raw_qty is None or trade.contract_size is None:
        return
    try:
        expected = Decimal(str(trade.raw_qty)) * Decimal(str(trade.contract_size))
    except InvalidOperation:
        raise LineRefusal("INVALID_FIELD") from None
    if float(expected) != trade.size:
        raise LineRefusal("CONVERSION_MISMATCH")
