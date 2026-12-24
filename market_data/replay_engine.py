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

Deux modes :
  - CAUSAL (defaut) : le fichier est dans l'ordre de reception d'origine ;
  - RETROSPECTIVE : relu par heure source, apres coup, jamais dit causal.

Garanties :
  - chaque ligne lue recoit un sort et la somme des sorts egale les lignes lues ;
  - un etat par place, symbole, produit, cotation et session ;
  - une sortie a l'instant T n'utilise que ce qui etait connu a T ;
  - chaque appel a replay() repart de zero.
"""

from __future__ import annotations

import json
import math
import sys
import time
from collections import Counter, OrderedDict, deque
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterator, Optional

from market_data.exact import (
    EXACT,
    exact_decimal,
    exact_text,
    is_lossless,
    parse_json_float,
)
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
    COVERAGE_KINDS,
    SCHEMA_VERSION,
    MarketEvent,
    NormalizedCandle,
    NormalizedCoverage,
    NormalizedLiquidityEvent,
    NormalizedOrderBook,
    NormalizedTrade,
    normalize_side,
)
from market_data.quality import (
    CAUSAL_REASONS,
    ORDER_BROKEN,
    DoubtLog,
    book_doubts,
    disqualifying,
    family,
    is_contradictory,
    overall,
    same_contract_size,
    trade_doubts,
    trade_fingerprint,
    unavailable,
)

MAX_BOOK_AGE_MS = 5_000  # au-dela, le carnet ne decrit plus l'instant
EVENT_TTL_MS = 60_000  # duree d'affichage d'une detection
ID_MEMORY = 50_000  # identifiants retenus par etat pour les doublons
_PENDING_BOOKS = 2_048  # carnets recus, pas encore anterieurs a une transaction
MAX_INTEGER = 2**63 - 1
MAX_TIME_MS = 10**14  # au-dela, ce n'est pas une heure en millisecondes
_MINUTE_MS = 60_000
_DELIVERED = frozenset({"windows", "wall_closures"})  # elements d'un lot
_LONGEST_MS = 300_000  # plus longue fenetre publiee

# Defauts de la collecte : ils touchent toutes les mesures, carnet compris. Les
# autres motifs du journal ne touchent que les mesures de transactions.
_SESSION_WIDE = frozenset(
    {
        "UNREADABLE_LINES",
        "CONFLICTING_TRADES",
        "CONVERSION_CONTRADICTION",
        "LEGACY_SCHEMA",
        "PENDING_BOOKS_DROPPED",
        LOSS,
        NOT_COVERED,
        ORDER_BROKEN,
    }
)

# CAUSAL : le fichier est dans l'ordre de reception ; une sortie n'utilise que ce
# qui etait recu et anterieur. RETROSPECTIVE : reconstruction par heure source,
# apres coup ; elle ne dit rien de ce qui etait connu a l'instant T.
CAUSAL, RETROSPECTIVE = "CAUSAL", "RETROSPECTIVE"

ACCEPTED = "ACCEPTED"
ACCEPTED_LEGACY = "ACCEPTED_LEGACY"
_USED = (ACCEPTED, ACCEPTED_LEGACY)

_SEEN = ""  # au moins un element rendu, douteux ou non

_KEY_FIELDS = ("product_type", "quote", "settle", "session_id")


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


def _decimal(value: object) -> Decimal:
    """Nombre exact d'un champ, ou refus de la ligne."""
    if value is None or isinstance(value, bool):
        raise LineRefusal("INVALID_FIELD")
    exact = exact_decimal(value)
    if exact is None:
        try:
            finite = math.isfinite(float(Decimal(str(value))))
        except (InvalidOperation, ValueError):
            raise LineRefusal("INVALID_FIELD") from None
        raise LineRefusal("PRECISION_OUT_OF_CONTRACT" if finite else "NON_FINITE")
    return exact


def _number(value: object, *, positive: bool = False) -> float:
    if type(value) is float and math.isfinite(value):
        number = value
    else:
        number = float(_decimal(value))
    if number < 0 or (positive and number == 0):
        raise LineRefusal("INVALID_FIELD")
    return number


def _optional(value: object) -> Optional[float]:
    return None if value is None else _number(value)


def _count(value: object) -> int:
    """Entier positif ou nul ; ni booleen, ni texte, ni fraction."""
    if type(value) is not int or not 0 <= value <= MAX_INTEGER:
        raise LineRefusal("INVALID_FIELD")
    return value


def _optional_count(value: object) -> Optional[int]:
    return None if value is None else _count(value)


def _time(value: object) -> Optional[int]:
    if type(value) is float and value.is_integer():  # ancien format
        value = int(value)
    if value is None:
        return None
    if _count(value) > MAX_TIME_MS:
        raise LineRefusal("INVALID_FIELD")
    return value


def _flag(value: object) -> bool:
    if type(value) is not bool:
        raise LineRefusal("INVALID_FIELD")
    return value


def _optional_flag(value: object) -> Optional[bool]:
    return None if value is None else _flag(value)


def _string(value: object) -> str:
    if not isinstance(value, str):
        raise LineRefusal("INVALID_FIELD")
    return sys.intern(value)


def _optional_string(value: object) -> Optional[str]:
    return None if value is None else _string(value)


def _one_of(*allowed: str) -> Callable[[object], str]:
    def check(value: object) -> str:
        if _string(value) not in allowed:
            raise LineRefusal("INVALID_FIELD")
        return value

    return check


def _conversion(value: object) -> str:
    if _string(value) in ("", "OK", "DEGRADED") or value.startswith("REFUSED:"):
        return value
    raise LineRefusal("INVALID_FIELD")


def _quantity_text(value: object) -> Optional[str]:
    """Texte decimal d'une quantite positive, tel que recu."""
    if value is None:
        return None
    exact = _decimal(value)
    if exact < 0:
        raise LineRefusal("INVALID_FIELD")
    return value if isinstance(value, str) else exact_text(exact)


def _levels(value: object, *, descending: bool) -> tuple[list, bool]:
    """Niveaux tries, et vrai si une quantite est arrondie par le flottant."""
    if not isinstance(value, list):
        raise LineRefusal("INVALID_FIELD")
    levels, lossy = [], False
    for level in value:
        if not isinstance(level, (list, tuple)) or len(level) < 2:
            raise LineRefusal("INVALID_FIELD")
        price, size = _number(level[0], positive=True), _number(level[1])
        if type(level[0]) is not float and not is_lossless(price, _decimal(level[0])):
            # Deux prix distincts pourraient devenir le meme niveau.
            raise LineRefusal("PRICE_PRECISION_LOSS")
        if type(level[1]) is not float and not is_lossless(size, _decimal(level[1])):
            lossy = True
        levels.append((price, size))
    for (before, _), (after, _) in zip(levels, levels[1:]):
        if (after >= before) if descending else (after <= before):
            raise LineRefusal("INVALID_FIELD")
    return levels, lossy


# Champs facultatifs de chaque type : tout nom present est controle avant usage.
_KEY_SCHEMA = {name: _string for name in _KEY_FIELDS}
_UNIT_SCHEMA = {
    "conversion": _conversion,
    "contract_size": _quantity_text,
    "contract_source": _string,
    "contract_fetched_at_ms": _time,
}
_TRADE_SCHEMA = {
    **_KEY_SCHEMA,
    **_UNIT_SCHEMA,
    "raw_qty": _quantity_text,
    "raw_unit": _one_of("", "contracts", "base"),
    "side_basis": _one_of("", "ATTESTED", "UNATTESTED", "UNKNOWN"),
    "self_trade": _optional_flag,
    "self_trade_raw": _optional_string,
    "granularity": _one_of("unknown", "individual", "aggregated"),
    "subscription_mode": _string,
    "received_ms": _time,
    "batch_seq": _optional_count,
    "batch_index": _optional_count,
    "order_flag": _string,
    "is_liquidation": _flag,
    "price_text": _quantity_text,
    "size_text": _quantity_text,
}
_BOOK_SCHEMA = {
    **_KEY_SCHEMA,
    **_UNIT_SCHEMA,
    "status": _string,
    "is_snapshot": _flag,
    "first_version": _optional_count,
    "last_version": _optional_count,
    "epoch": _count,
    "guaranteed_levels": _optional_count,
    "received_ms": _time,
    "precision": _one_of("", "EXACT", "LOSSY"),
}
_CANDLE_SCHEMA = {
    "timeframe": _string,
    "is_closed": _optional_flag,
    "raw_volume": _quantity_text,
    "raw_unit": _string,
    "conversion": _conversion,
}
_COVERAGE_SCHEMA = {
    **_KEY_SCHEMA,
    "kind": _one_of(*COVERAGE_KINDS),
    "channel": _one_of("", "trade", "orderbook"),
    "reason": _string,
    "received_ms": _time,
}
# Repetes dans ``data`` par as_dict() : ils doivent dire la meme chose.
_REPEATED = ("exchange", "symbol", "timestamp_ms")


def _checked(data: dict, schema: dict) -> dict:
    return {name: check(data[name]) for name, check in schema.items() if name in data}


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
        # Une seule horloge de connaissance pour toutes les mesures du carnet :
        # un carnet attend dans ``pending`` et ne devient ``book`` que lorsqu'une
        # transaction le rend anterieur et recu.
        self.last_book: Optional[NormalizedOrderBook] = None  # dernier recu
        self.pending: deque[NormalizedOrderBook] = deque()
        # Carnets de conversion contradictoire : jamais lus, mais leur absence
        # compte des l'instant ou ils auraient ete admis.
        self.refused: list[NormalizedOrderBook] = []
        self.book: Optional[NormalizedOrderBook] = None
        self.book_doubts: tuple[str, ...] = ()  # du carnet admis, ``book``
        self.contract_size: Optional[NormalizedOrderBook] = None  # dernier connu
        self.book_block = ""
        self.broken_epoch = 0  # epoque rompue : elle ne redevient jamais valide
        self.received: Optional[int] = None  # derniere reception de la session
        self.clock: Optional[int] = None  # heure de la derniere transaction
        self.last_snapshot_ms: Optional[int] = None
        self.last_absorption: Optional[AbsorptionEvent] = None
        self.last_sweep: Optional[SweepEvent] = None
        self.windows: list[FlowWindow] = []
        self.closures: list[WallLifecycle] = []  # connues, a publier
        self.closing: list[WallLifecycle] = []  # detectees apres ``clock``
        self.ids: OrderedDict[str, bytes] = OrderedDict()
        self.log = DoubtLog()  # transactions et collecte, notes a l'arrivee
        # Doutes sans heure source, en attente de la prochaine transaction comptee.
        self.undated: set[str] = set()
        # Fenetres et fermetures rendues : leurs doutes durent autant que la plus
        # longue fenetre, pour que le verdict ne depende pas de la cadence.
        self.item_log = {"windows": DoubtLog(), "wall_closures": DoubtLog()}
        self.anomalies: Counter = Counter()  # total du fichier, sans expiration
        self.side_basis = ""
        self.excluded: dict[str, dict] = {}

    def note(self, *reasons: str, ts: Optional[int] = None) -> None:
        """Inscrit un doute, date au plus tard de ce qu'il peut toucher."""
        known = [t for t in (ts, self.clock) if t is not None]
        self.log.note(reasons, max(known, default=None))
        self.anomalies.update(reasons)

    def note_undated(self, *reasons: str) -> None:
        """
        Transactions manquantes, sans heure source : elles ont pu avoir lieu jusqu'a
        la prochaine comptee. Le doute agit tout de suite, puis date aussi d'elle.
        """
        self.note(*reasons)
        self.undated.update(reasons)

    def refuse(self, reason: str, trade: NormalizedTrade) -> None:
        if trade.timestamp_ms is None:
            self.note_undated(reason)
        else:
            self.note(reason, ts=trade.timestamp_ms)

    def resume(self, ts: int) -> None:
        """Une transaction comptee date, une fois, les doutes qui l'attendaient."""
        self.log.note(self.undated, ts)
        self.undated.clear()

    def on_reception(self, received: Optional[int]) -> None:
        if received is None:
            return
        if self.received is not None and received < self.received:
            self.note(ORDER_BROKEN)
        self.received = max(received, self.received or 0)

    def exclude(self, fate: str, trade: NormalizedTrade) -> None:
        """Garde le volume d'une transaction qui n'entre dans aucune fenetre."""
        cell = self.excluded.setdefault(fate, {"trades": 0, "base": {}, "raw": {}})
        cell["trades"] += 1
        for name, value in (("base", trade.size_exact), ("raw", trade.raw_qty)):
            if value is not None:
                sums = cell[name]
                sums[trade.side] = EXACT.add(
                    sums.get(trade.side, Decimal(0)), Decimal(value)
                )
        self.refuse(f"{fate}_TRADES", trade)

    def reveal_closures(self) -> None:
        """Une fermeture n'est connue qu'a partir de l'instant qui la revele."""
        later = []
        for wall in self.closing:
            detected = wall.detected_at_ms or 0
            if detected > self.clock:
                later.append(wall)
                continue
            self.closures.append(wall)
            self.item_log["wall_closures"].note([_SEEN, *wall.doubts], detected)
        self.closing = later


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
        mode: str = CAUSAL,
    ) -> None:
        if mode not in (CAUSAL, RETROSPECTIVE):
            raise ValueError(f"UNKNOWN_REPLAY_MODE: {mode}")
        self.mode = mode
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
            raw = json.loads(
                line, parse_constant=_refuse_constant, parse_float=parse_json_float
            )
        except LineRefusal:
            raise
        except (ValueError, RecursionError):
            raise LineRefusal("INVALID_JSON") from None
        if not isinstance(raw, dict):
            raise LineRefusal("NOT_AN_OBJECT")
        version = raw.get("schema_version", 1)
        if type(version) is not int or version not in (1, SCHEMA_VERSION):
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
        head = {"exchange": exch, "symbol": sym, "timestamp_ms": ts}
        for name in _REPEATED:
            if name in d and name in raw and d[name] != raw[name]:
                raise LineRefusal("HEADER_MISMATCH")

        if etype == "trade":
            return MarketEvent.from_trade(_read_trade(head, d))

        if etype == "orderbook":
            return MarketEvent.from_orderbook(_read_book(head, d))

        if etype == "candle":
            candle = NormalizedCandle(
                **head,
                open=_number(d.get("open"), positive=True),
                high=_number(d.get("high"), positive=True),
                low=_number(d.get("low"), positive=True),
                close=_number(d.get("close"), positive=True),
                volume=_optional(d.get("volume")),
                buy_volume=_optional(d.get("buy_volume")),
                sell_volume=_optional(d.get("sell_volume")),
                trade_count=_count(d.get("trade_count", 0)),
                **{"timeframe": "1m", **_checked(d, _CANDLE_SCHEMA)},
            )
            return MarketEvent.from_candle(candle)

        if etype == "liquidity":
            event = NormalizedLiquidityEvent(
                **head,
                event_type=_string(d.get("event_type", "liquidation")),
                side=normalize_side(_optional_string(d.get("side"))),
                price=_number(d.get("price"), positive=True),
                size=_number(d.get("size"), positive=True),
            )
            return MarketEvent.from_liquidity(event)

        if etype == "coverage":
            if "kind" not in d:
                raise LineRefusal("INVALID_FIELD")
            fact = NormalizedCoverage(**head, **_checked(d, _COVERAGE_SCHEMA))
            return MarketEvent.from_coverage(fact)

        raise LineRefusal("UNSUPPORTED_TYPE")

    def _iter_events(self) -> Iterator[tuple[Optional[MarketEvent], str]]:
        """Ordre du fichier, ou ordre des heures source en mode retrospectif."""
        if self.mode == CAUSAL:
            yield from self._iter_lines()
            return
        # Tout le fichier est lu : une reconstruction connait la suite.
        rows, last = [], 0
        for event, fate in self._iter_lines():
            if event is not None and event.timestamp_ms is not None:
                last = event.timestamp_ms
            is_trade = event is not None and event.event_type == "trade"
            rows.append((last, is_trade, event, fate))
        rows.sort(key=lambda row: row[:2])  # tri stable
        for _, _, event, fate in rows:
            yield event, fate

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

        for event, fate in self._iter_events():
            self.stats.lines += 1
            snapshot = None
            if event is None:
                if fate != "BLANK":
                    self._unreadable = True
                    # Impossible de savoir a quel marche la ligne appartenait.
                    for session in self._sessions.values():
                        session.note_undated("UNREADABLE_LINES")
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
                self._sessions[key].note("UNREADABLE_LINES")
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
            session.note_undated(LOSS)
        elif fact.kind == "DISCONNECTED" and fact.channel != "orderbook":
            session.note_undated(NOT_COVERED)
        if fact.kind == "BOOK_SYNCED":
            session.book_block = ""
        elif fact.kind == "BOOK_BROKEN" or (
            fact.kind == "DISCONNECTED" and fact.channel == "orderbook"
        ):
            self._block_book(session, fact.timestamp_ms, fact.reason or fact.kind)

    def _block_book(self, session: _Session, ts: Optional[int], reason: str) -> None:
        """Rupture : rien de ce qui la precede ne peut plus servir."""
        if session.last_book is not None:
            session.broken_epoch = max(session.broken_epoch, session.last_book.epoch)
        session.last_book = session.book = None
        session.book_doubts = ()
        session.pending.clear()
        session.refused.clear()
        session.book_block = f"BLOCKED:{reason}"
        self._close_walls(
            session, session.persistence.break_sequence(ts, "SEQUENCE_LOSS")
        )

    def _close_walls(self, session: _Session, closed: list[WallLifecycle]) -> None:
        self.stats.wall_closures += len(closed)
        for wall in closed:
            # Son destin repose sur les transactions vues pendant sa vie.
            doubts = session.log.since(wall.first_seen_ms)
            wall.doubts = sorted(doubts.union(wall.doubts))
        session.closing.extend(closed)

    def _process_book(self, book: NormalizedOrderBook, fate: str) -> str:
        """Controle un carnet a sa reception ; son usage attend _advance_books."""
        session = self._session(book)
        session.on_reception(book.received_ms)
        if book.timestamp_ms is None:
            return "UNTIMED"
        if is_contradictory(book):
            session.refused.append(book)
            if len(session.refused) > _PENDING_BOOKS:
                session.refused.pop(0)
                session.note("PENDING_BOOKS_DROPPED")
            return "CONVERSION_CONTRADICTION"
        if book.epoch and book.epoch <= session.broken_epoch:
            return "BROKEN_EPOCH"
        last = session.last_book
        if last is not None:
            if book.epoch < last.epoch or book.timestamp_ms < last.timestamp_ms:
                return "LATE"
            if (
                book.epoch == last.epoch
                and book.last_version is not None
                and last.last_version is not None
            ):
                if book.last_version == last.last_version:
                    if _book_facts(book) == _book_facts(last):
                        return "DUPLICATE"
                    self._block_book(session, book.timestamp_ms, "VERSION_CONFLICT")
                    return "CONFLICT"
                if book.last_version < last.last_version:
                    return "LATE"
        if not book.is_usable:
            session.last_book = book
            reason = book.status if book.is_snapshot else "NOT_A_FULL_BOOK"
            self._block_book(session, book.timestamp_ms, reason)
        else:
            session.last_book = book
            session.pending.append(book)
            if len(session.pending) > _PENDING_BOOKS:
                # Sans transaction pour les dater, on ne garde pas tout : les
                # murs perdent leur continuite et le disent.
                session.pending.popleft()
                session.note("PENDING_BOOKS_DROPPED")
                self._close_walls(
                    session,
                    session.persistence.break_sequence(
                        session.clock, "PENDING_BOOKS_DROPPED"
                    ),
                )
        self.stats.orderbook_count += 1
        return fate

    def _advance_books(self, session: _Session, trade: NormalizedTrade) -> None:
        """Rend utilisables les carnets anterieurs a la transaction et deja recus."""
        missing = [b for b in session.refused if self._is_admissible(b, trade)]
        if missing:
            session.refused = [b for b in session.refused if b not in missing]
            session.anomalies["BOOK_CONVERSION_CONTRADICTION"] += len(missing)
            session.persistence.add_doubt("BOOK_CONVERSION_CONTRADICTION")
        while session.pending and self._is_admissible(session.pending[0], trade):
            book = session.pending[0]
            session.book = session.pending.popleft()
            session.book_block = ""  # la rupture dure jusqu'a un carnet utilisable
            session.book_doubts = doubts = book_doubts(book)
            session.anomalies.update(doubts)
            before = session.contract_size
            if before is not None and not same_contract_size(before, book):
                self._close_walls(
                    session,
                    session.persistence.break_sequence(
                        book.timestamp_ms, "CONTRACT_SIZE_CHANGED"
                    ),
                )
            if book.contract_size is not None:
                session.contract_size = book
            if book.precision == "LOSSY":
                # Un seuil pourrait basculer sur un arrondi : aucun mur.
                closed = session.persistence.break_sequence(
                    book.timestamp_ms, "BOOK_PRECISION_LOSS"
                )
            else:
                closed = session.persistence.update(book, doubts)
            self._close_walls(session, closed)
        if missing:
            session.persistence.add_doubt("BOOK_CONVERSION_CONTRADICTION")
            latest = max(b.timestamp_ms for b in missing)
            if session.book is not None and latest >= session.book.timestamp_ms:
                session.book_doubts += ("BOOK_CONVERSION_CONTRADICTION",)

    def _is_admissible(self, book: NormalizedOrderBook, trade: NormalizedTrade) -> bool:
        """Anterieur a la transaction chez la source, et deja recu."""
        return book.timestamp_ms <= trade.timestamp_ms and self._was_received(
            book, trade
        )

    def _was_received(self, book: NormalizedOrderBook, trade: NormalizedTrade) -> bool:
        if self.mode == RETROSPECTIVE or None in (book.received_ms, trade.received_ms):
            return True  # reception inconnue : dit par ``assessment.causality``
        return book.received_ms <= trade.received_ms

    def _process_trade(
        self, trade: NormalizedTrade, fate: str
    ) -> tuple[str, Optional[FlowSnapshot]]:
        """Traite un trade et emet un snapshot si l'interval est depasse."""
        session = self._session(trade)
        session.on_reception(trade.received_ms)
        if is_contradictory(trade):
            session.refuse("CONVERSION_CONTRADICTION", trade)
            return "CONVERSION_CONTRADICTION", None
        if trade.trade_id:
            payload = trade_fingerprint(trade)
            known = session.ids.get(trade.trade_id)
            if known is not None:
                if known == payload:
                    return "DUPLICATE", None
                session.refuse("CONFLICTING_TRADES", trade)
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
        if session.clock is None:
            session.log.settle(ts)
        session.resume(ts)
        session.clock = ts
        session.side_basis = trade.side_basis or "UNKNOWN"
        session.coverage.on_trade(ts)
        session.cvd.update(trade)
        self._advance_books(session, trade)
        session.reveal_closures()
        session.persistence.on_trade(trade)

        absorption = session.absorption.update(trade)
        for window in session.absorption.closed_windows:
            window.coverage = session.coverage.status(
                window.start_ms, window.end_ms, window.n_trades
            )
            window.doubts = sorted(session.log.since(window.start_ms))
            session.windows.append(window)
            session.item_log["windows"].note([_SEEN, *window.doubts], ts)
        # Apres les fenetres closes et les murs fermes, qui la precedent.
        doubts = trade_doubts(trade)
        if fate == ACCEPTED_LEGACY:
            doubts += ("LEGACY_SCHEMA",)
        if doubts:
            session.note(*doubts, ts=ts)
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
        self, session: _Session, trade: NormalizedTrade
    ) -> tuple[Optional[NormalizedOrderBook], str, Optional[int]]:
        """Dernier carnet anterieur a la transaction et deja recu, avec son statut."""
        if session.book_block:
            return None, session.book_block, None
        book = session.book
        if book is None:
            return None, "NOT_YET_KNOWN" if session.pending else "NO_BOOK", None
        if not self._was_received(book, trade):
            return None, "NOT_YET_KNOWN", None
        age = trade.timestamp_ms - book.timestamp_ms
        if age > self.max_book_age_ms:
            return None, "STALE", age
        if not book.bids or not book.asks:
            return None, "ONE_SIDED", age
        return book, book.status, age

    def _families(
        self,
        session: _Session,
        trade: NormalizedTrade,
        book: Optional[NormalizedOrderBook],
        status: str,
        wall_status: str,
    ) -> dict[str, dict]:
        """
        Statut de chaque famille publiee, selon les donnees qu'elle utilise et
        aussi longtemps qu'elle les utilise. La cadence n'y entre pas.
        """
        ts, log = trade.timestamp_ms, session.log
        absorption, sweep = session.absorption, session.sweep
        walls = session.persistence
        found: dict[str, set[str]] = {
            "trades_1m": log.since(ts - _MINUTE_MS + 1),
            "trades_5m": log.since(ts - _LONGEST_MS + 1),
        }
        missing: dict[str, str] = {}
        if absorption.disabled_reason and sweep.disabled_reason:
            missing["detectors"] = absorption.disabled_reason
        else:
            # Une detection, ou son absence, parle de toute sa duree d'affichage.
            span = max(absorption.window_ms, int(sweep.max_duration_ms))
            found["detectors"] = log.since(ts - self.event_ttl_ms - span)
        wide = found["trades_5m"] & _SESSION_WIDE
        if book is None:
            missing["book"] = status
        else:
            found["book"] = wide.union(session.book_doubts)
            if trade.received_ms is None:
                # Rien ne dit que ce carnet etait connu a cette coupure.
                found["book"].add("TRADE_RECEPTION_UNKNOWN")
        if wall_status:
            missing["walls"] = wall_status
        else:
            found["walls"] = found["book"] | walls.doubts
            if walls.oldest_wall_ms is not None:
                found["walls"] |= log.since(walls.oldest_wall_ms) & _SESSION_WIDE
        for name, items in (
            ("windows", session.windows),
            ("wall_closures", session.closures),
        ):
            # Tout element rendu compte, meme si la cadence depasse cinq minutes.
            recent = session.item_log[name].since(ts - _LONGEST_MS + 1)
            for item in items:
                recent.update((_SEEN, *item.doubts))
            if _SEEN in recent:
                found[name] = recent - {_SEEN}
            else:
                missing[name] = "NONE_RECENT"
        if self.mode == RETROSPECTIVE:
            # Rien n'y etait connu a l'instant T : aucun motif causal a trier.
            found = {
                name: (reasons - CAUSAL_REASONS) | {RETROSPECTIVE}
                for name, reasons in found.items()
            }
        return {
            **{name: family(reasons) for name, reasons in found.items()},
            **{name: unavailable(reason) for name, reason in missing.items()},
        }

    @staticmethod
    def _cut_verdict(families: dict[str, dict]) -> dict:
        """Verdict des seules mesures a la coupure, sans les elements livres."""
        cut = overall({n: f for n, f in families.items() if n not in _DELIVERED})
        return {name: cut[name] for name in ("scope", "causality", "scientific")}

    def _build_snapshot(
        self, session: _Session, trade: NormalizedTrade
    ) -> FlowSnapshot:
        ts = trade.timestamp_ms
        cvd = session.cvd.snapshot()
        book, status, age = self._book_at(session, trade)
        # L'age court depuis la fin de l'evenement : le savoir tard, faute de
        # transaction pour clore la fenetre, ne le rend pas recent.
        absorption, sweep = session.last_absorption, session.last_sweep
        if absorption and ts - absorption.end_ms > self.event_ttl_ms:
            session.last_absorption = None
        if sweep and ts - sweep.timestamp_ms > self.event_ttl_ms:
            session.last_sweep = None
        walls = session.persistence
        # Pas de carnet utilisable : aucun nombre de murs, avec le motif.
        wall_status = walls.disabled_reason or ("" if book else status)
        if not wall_status and book.precision == "LOSSY":
            wall_status = "BOOK_PRECISION_LOSS"
        off = bool(wall_status)
        families = self._families(session, trade, book, status, wall_status)
        assessment = {
            "structure": status,
            "conversion": {
                "trades": trade.conversion or "UNKNOWN",
                "book": (book.conversion or "UNKNOWN") if book else None,
            },
            "precision": {"book": (book.precision or "UNKNOWN") if book else None},
            **overall(families),
            "cut": self._cut_verdict(families),
        }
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
            quality_flags=disqualifying(families),
            wall_status=wall_status or "OBSERVED",
            book_version=book.last_version if book else None,
            book_epoch=book.epoch if book else None,
            book_timestamp_ms=book.timestamp_ms if book else None,
            replay_mode=self.mode,
            assessment=assessment,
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
            partial.doubts = sorted(session.log.since(partial.start_ms))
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
            "wall_closures": [vars(w) for w in session.closures + session.closing],
            "coverage": session.coverage.as_dict(session.clock),
            "detectors": self._detectors(session),
            "replay_mode": self.mode,
            "anomalies": dict(session.anomalies),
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


def _exact_field(d: dict, name: str, text: Optional[str]) -> Optional[str]:
    """
    Texte exact d'un nombre. Le texte joint fait foi et doit correspondre au
    nombre ; sans texte, un nombre que le flottant arrondirait devient le texte.
    """
    exact = _decimal(d[name])
    if text is not None:
        if float(Decimal(text)) != float(exact):
            raise LineRefusal("PRECISION_MISMATCH")
        return text
    return None if is_lossless(float(exact), exact) else exact_text(exact)


def _read_trade(head: dict, d: dict) -> NormalizedTrade:
    known = _checked(d, _TRADE_SCHEMA)
    size = d.get("size")
    refused = known.get("conversion", "").startswith("REFUSED")
    trade_id = d.get("trade_id")
    if trade_id is None:
        trade_id = ""
    elif not isinstance(trade_id, str):
        trade_id = str(_count(trade_id))
    trade = NormalizedTrade(
        **head,
        price=_number(d.get("price"), positive=True),
        size=None if refused and size is None else _number(size, positive=True),
        side=normalize_side(_optional_string(d.get("side"))),
        trade_id=trade_id,
        **known,
    )
    trade.price_text = _exact_field(d, "price", trade.price_text)
    if trade.size is None:
        trade.size_text = None
        return trade
    trade.size_text = _exact_field(d, "size", trade.size_text)
    if trade.raw_qty is None or trade.contract_size is None:
        return trade
    # La quantite enregistree doit valoir brut x multiplicateur, une seule fois.
    expected = EXACT.multiply(Decimal(trade.raw_qty), Decimal(trade.contract_size))
    if trade.size_text is None:
        if float(expected) != trade.size:
            raise LineRefusal("CONVERSION_MISMATCH")
        trade.size_text = exact_text(expected)
    elif Decimal(trade.size_text) != expected:
        raise LineRefusal("CONVERSION_MISMATCH")
    return trade


def _read_book(head: dict, d: dict) -> NormalizedOrderBook:
    known = _checked(d, _BOOK_SCHEMA)
    bids, lossy_bids = _levels(d.get("bids", []), descending=True)
    asks, lossy_asks = _levels(d.get("asks", []), descending=False)
    if lossy_bids or lossy_asks:
        known["precision"] = "LOSSY"
    book = NormalizedOrderBook(
        **head,
        bids=bids,
        asks=asks,
        sequence=_count(d.get("sequence", 0)),
        **known,
    )
    versions = (book.first_version, book.last_version)
    if None not in versions and versions[0] > versions[1]:
        raise LineRefusal("INVALID_FIELD")
    if bids and asks and bids[0][0] >= asks[0][0]:
        raise LineRefusal("CROSSED_BOOK")
    return book


def _book_facts(book: NormalizedOrderBook) -> tuple:
    """Tout ce qu'un carnet dit du marche, hors reception."""
    return (
        book.timestamp_ms,
        book.bids,
        book.asks,
        book.status,
        book.is_snapshot,
        book.first_version,
        book.guaranteed_levels,
        book.conversion,
        book.contract_size,
        book.contract_source,
        book.precision,
    )
