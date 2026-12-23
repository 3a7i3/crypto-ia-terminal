"""
trade_analysis/lmi_engine.py — Moteur Live Market Interaction (LMI).

Orchestrateur principal qui combine les 4 dimensions d'observation :
  1. FlowAnalyzer      — flux d'ordres agressifs
  2. LiquidityTracker  — dynamique de liquidite du book
  3. ResistanceMeter   — resistance / fragilite du marche
  4. classify_state    — classification en etat structurel

Produit un PressureField a chaque intervalle configurable.

Modes d'utilisation :
  - Live : via stream WebSocket (MultiExchangeStream)
  - Replay : via fichiers JSONL (ReplayEngine)
  - Snapshot : via REST (fetch_all)

Strictement passif (ADR-0007) — aucune influence sur les decisions.
"""

from __future__ import annotations

from collections import deque
from typing import AsyncGenerator, Callable, Iterator, Optional

from market_data.exact import is_lossless
from market_data.models import (
    MarketEvent,
    NormalizedCoverage,
    NormalizedOrderBook,
    NormalizedTrade,
    market_identity,
)
from trade_analysis.flow_analyzer import FlowAnalyzer
from trade_analysis.liquidity_tracker import LiquidityTracker
from trade_analysis.market_state import classify_state
from trade_analysis.models import (
    AggressiveFlow,
    LiquidityDynamics,
    MarketResistance,
    MarketStateLabel,
    PressureField,
)
from trade_analysis.recorder import LMIRecorder
from trade_analysis.resistance_meter import ResistanceMeter

# Au-dela, la derniere mesure du carnet n'est plus celle du moment.
MAX_LIQUIDITY_AGE_MS = 5_000
_MEASURES = 512  # mesures gardees pour un repli, toutes plus jeunes que 5 s


class LMIEngine:
    """
    Moteur d'observation Live Market Interaction.

    Consomme des MarketEvent (trades + orderbook) et produit
    des PressureField decrivant l'etat du marche.

    Usage live :
        engine = LMIEngine(symbol="BTCUSDT")
        stream = MultiExchangeStream()
        async for pf in engine.run_live(stream):
            print(pf.state, pf.flow.pressure_ratio)

    Usage synchrone :
        engine = LMIEngine(symbol="BTCUSDT")
        for event in events:
            pf = engine.process_event(event)
            if pf:
                print(pf.state)
    """

    def __init__(
        self,
        symbol: str = "",
        flow_window_ms: int = 10_000,
        resistance_window_ms: int = 10_000,
        large_order_usd: float = 50_000.0,
        snapshot_interval_ms: int = 2_000,
        book_levels: int = 20,
        record: bool = False,
        record_dir: str | None = None,
    ) -> None:
        self.symbol = symbol
        self.snapshot_interval_ms = snapshot_interval_ms

        self._flow = FlowAnalyzer(
            window_ms=flow_window_ms,
            large_order_usd=large_order_usd,
            snapshot_interval_ms=snapshot_interval_ms,
        )
        self._liquidity = LiquidityTracker(levels=book_levels)
        self._resistance = ResistanceMeter(
            window_ms=resistance_window_ms,
            snapshot_interval_ms=snapshot_interval_ms,
        )

        self._skipped_trades: int = 0
        self._last_flow: Optional[AggressiveFlow] = None
        # Mesures de la continuite en cours, de la plus ancienne a la plus recente.
        self._measures: deque[LiquidityDynamics] = deque(maxlen=_MEASURES)
        self._no_liquidity = "NO_BOOK"  # motif quand aucune mesure n'existe
        self._book: Optional[NormalizedOrderBook] = None  # dernier carnet accepte
        self._broken: Optional[tuple] = None  # (marche, epoque) rompus
        self._last_trade: Optional[NormalizedTrade] = None
        self._field_trade: Optional[NormalizedTrade] = None  # celle du dernier flux
        self._doubts: dict[str, int] = {}  # motif -> derniere heure concernee
        self._received: Optional[int] = None
        self._disorder_ms: Optional[int] = None
        self._last_resistance: Optional[MarketResistance] = None
        self._reference_price: Optional[float] = None
        self._current_price: Optional[float] = None

        self._recorder: Optional[LMIRecorder] = None
        if record:
            self._recorder = LMIRecorder(output_dir=record_dir)

        self._on_field: list[Callable[[PressureField], None]] = []
        self._on_break: list[Callable[[str], None]] = []
        self._event_count: int = 0

    def on_field(self, callback: Callable[[PressureField], None]) -> None:
        self._on_field.append(callback)

    def on_break(self, callback: Callable[[str], None]) -> None:
        """Appele des que la liquidite devient inutilisable, avec le motif."""
        self._on_break.append(callback)

    def process_event(self, event: MarketEvent) -> Optional[PressureField]:
        self._event_count += 1

        if event.event_type == "trade":
            return self._on_trade(event.data)
        elif event.event_type == "orderbook":
            self._on_book(event.data)
        elif event.event_type == "coverage":
            self._on_coverage(event.data)
        return None

    def _on_trade(self, trade: NormalizedTrade) -> Optional[PressureField]:
        if trade.timestamp_ms is None or trade.size is None:
            # Heure source ou conversion inconnue : comptee, jamais inventee.
            self._skipped_trades += 1
            return None
        if self._last_trade is not None and (
            market_identity(self._last_trade) != market_identity(trade)
        ):
            self._new_market()
        self._last_trade = trade
        self._on_reception(trade.received_ms, trade.timestamp_ms)
        # Garder la derniere mesure anterieure : son age dit pourquoi elle ne
        # sert plus.
        oldest = trade.timestamp_ms - MAX_LIQUIDITY_AGE_MS
        while len(self._measures) > 1 and self._measures[1].timestamp_ms < oldest:
            self._measures.popleft()
        if trade.conversion == "DEGRADED":
            self._doubts["TRADE_CONVERSION_DEGRADED"] = trade.timestamp_ms
        if not (
            is_lossless(trade.price, trade.price_exact)
            and is_lossless(trade.size, trade.size_exact)
        ):
            self._doubts["TRADE_PRECISION_LOSS"] = trade.timestamp_ms
        self._current_price = trade.price
        if self._reference_price is None:
            self._reference_price = trade.price

        self._liquidity.on_trade(trade)

        flow = self._flow.update(trade)
        if flow:
            self._last_flow = flow
            self._field_trade = trade

        resistance = self._resistance.update(trade)
        if resistance:
            self._last_resistance = resistance

        # Les trades seuls (flow + resistance) suffisent a emettre un champ :
        # la liquidite (orderbook) est un enrichissement optionnel. Sinon
        # l'observatoire ne produirait rien tant que le book n'a pas parle.
        if flow and self._last_resistance:
            return self._build_field(trade)
        return None

    def _on_reception(self, received: Optional[int], ts: int) -> None:
        """Des donnees fournies hors de leur ordre de reception le disent."""
        if received is None:
            return
        if self._received is not None and received < self._received:
            self._disorder_ms = ts
        self._received = max(received, self._received or 0)

    def _new_market(self) -> None:
        """Autre marche ou autre session : aucune fenetre ne traverse la limite."""
        window = self._flow
        self._flow = FlowAnalyzer(
            window_ms=window.window_ms,
            large_order_usd=window.large_order_usd,
            snapshot_interval_ms=window.snapshot_interval_ms,
        )
        self._resistance = ResistanceMeter(
            window_ms=self._resistance.window_ms,
            snapshot_interval_ms=self._resistance.snapshot_interval_ms,
        )
        self._liquidity.forget_trades()
        self._last_flow = self._last_resistance = self._field_trade = None
        self._reference_price = None
        self._doubts.clear()

    def _invalidate(self, reason: str) -> None:
        """Rupture : la mesure, son historique et le carnet precedent tombent."""
        had_measure = bool(self._measures)
        self._measures.clear()
        self._liquidity.reset()
        self._no_liquidity = reason
        if had_measure:
            for callback in self._on_break:
                callback(reason)

    def _on_coverage(self, fact: NormalizedCoverage) -> None:
        if fact.symbol != self.symbol and self.symbol:
            return
        known = self._book or self._last_trade
        if known and fact.session_id and known.session_id:
            if fact.session_id != known.session_id:
                return  # fait d'une autre session
        if fact.channel == "orderbook" and fact.kind in ("BOOK_BROKEN", "DISCONNECTED"):
            if self._book is not None:
                self._broken = (market_identity(self._book), self._book.epoch)
            self._book = None
            self._invalidate(f"{fact.kind}:{fact.reason}" if fact.reason else fact.kind)
        elif fact.channel == "trade" and fact.kind in ("LOSS", "DISCONNECTED"):
            if self._last_trade is not None:
                self._doubts[f"TRADE_{fact.kind}"] = self._last_trade.timestamp_ms

    def _on_book(self, book: NormalizedOrderBook) -> None:
        refusal = self._liquidity.refusal(book)
        if refusal:
            self._book = None
            self._invalidate(refusal)
            return
        self._on_reception(book.received_ms, book.timestamp_ms)
        identity = market_identity(book)
        if self._broken is not None and book.epoch and self._broken[0] == identity:
            if book.epoch <= self._broken[1]:
                return  # epoque rompue : aucune resurrection
        before = self._book
        if before is not None:
            if market_identity(before) == identity and book.epoch < before.epoch:
                return  # une epoque passee ne revient pas
            if market_identity(before) != identity or before.epoch != book.epoch:
                self._invalidate("NEW_CONTINUITY")
            elif book.timestamp_ms < before.timestamp_ms or (
                None not in (book.last_version, before.last_version)
                and book.last_version <= before.last_version
            ):
                return  # en retard ou deja vu : la mesure en cours reste
        self._book = book
        measure = self._liquidity.on_book(book)
        if measure is None:
            self._no_liquidity = "ONLY_ONE_BOOK"
            return
        self._measures.append(measure)

    def _liquidity_at(
        self, trade: NormalizedTrade
    ) -> tuple[Optional[LiquidityDynamics], str, str]:
        """
        (mesure, statut, motif) : la derniere mesure du meme marche, anterieure a
        la transaction, disponible a sa reception et agee d'au plus 5 s.
        """
        if not self._measures:
            return None, "UNAVAILABLE", self._no_liquidity
        reason = "NOT_YET_KNOWN"
        for rank, measure in enumerate(reversed(self._measures)):
            if measure.identity != market_identity(trade):
                return None, "UNAVAILABLE", "OTHER_MARKET_OR_SESSION"
            age = trade.timestamp_ms - measure.timestamp_ms
            if age < 0:
                continue
            if (
                None not in (measure.available_ms, trade.received_ms)
                and measure.available_ms > trade.received_ms
            ):
                continue
            if age > MAX_LIQUIDITY_AGE_MS:
                reason = "STALE"
                break
            return measure, "FALLBACK" if rank else "CURRENT", ""
        return None, "UNAVAILABLE", reason

    def _doubts_at(self, ts: int) -> list[str]:
        """Doutes sur les transactions encore presentes dans une fenetre."""
        horizon = max(self._flow.window_ms, self._resistance.window_ms)
        return sorted(r for r, seen in self._doubts.items() if seen >= ts - horizon)

    def _classify(
        self, trade: NormalizedTrade, price_change: float
    ) -> tuple[Optional[LiquidityDynamics], dict, tuple]:
        """Seul chemin vers un etat : champ emis et ``last_state`` le partagent."""
        liq, status, reason = self._liquidity_at(trade)
        doubts = self._doubts_at(trade.timestamp_ms)
        result = classify_state(
            self._last_flow, liq, self._last_resistance, price_change
        )
        blocking = {"TRADE_CONVERSION_DEGRADED", "TRADE_PRECISION_LOSS"}
        if blocking & set(doubts):
            # Les seuils sont en USD : aucun etat sur des montants douteux.
            result = (None, None, result[2])
        conversion = trade.conversion or "UNKNOWN"
        if "TRADE_CONVERSION_DEGRADED" in doubts:
            conversion = "DEGRADED"
        if liq is not None and (liq.conversion or "UNKNOWN") != "OK":
            doubts.append("BOOK_CONVERSION_UNKNOWN")
        if liq is None:
            attested = trade.received_ms is not None
        else:
            attested = None not in (trade.received_ms, liq.available_ms)
        horizon = trade.timestamp_ms - self._flow.window_ms
        if self._disorder_ms is not None and self._disorder_ms >= horizon:
            attested = False
        if doubts:
            scientific = "NOT_QUALIFIED"
        elif not attested or conversion != "OK":
            scientific = "DESCRIPTIVE_ONLY"
        else:
            scientific = "QUALIFIED_WITH_RESERVATIONS"
        details = {
            "liquidity_status": status,
            "liquidity_reason": reason,
            "liquidity_age_ms": (
                None if liq is None else trade.timestamp_ms - liq.timestamp_ms
            ),
            "assessment": {
                "structure": "VALID" if liq is not None else reason,
                "conversion": {
                    "trades": conversion,
                    "book": None if liq is None else liq.conversion or "UNKNOWN",
                },
                "causality": "ATTESTED" if attested else "NOT_ATTESTED",
                "scientific": scientific,
                "reasons": doubts,
            },
        }
        return liq, details, result

    def _build_field(self, trade: NormalizedTrade) -> PressureField:
        ts, symbol = trade.timestamp_ms, trade.symbol
        price = self._current_price or 0.0
        ref = self._reference_price or price
        price_change = (price - ref) / ref * 10_000.0 if ref > 0 else 0.0

        flow = self._last_flow
        res = self._last_resistance
        liq, details, (state, confidence, components) = self._classify(
            trade, price_change
        )

        pf = PressureField(
            timestamp_ms=ts,
            symbol=symbol or self.symbol,
            price=price,
            price_change_bps=price_change,
            flow=flow,
            liquidity=liq,
            resistance=res,
            state=state,
            state_confidence=confidence,
            state_components=components,
            **details,
        )

        for cb in self._on_field:
            cb(pf)

        if self._recorder:
            self._recorder.record(pf)

        self._reference_price = price
        return pf

    # ------------------------------------------------------------------
    # Live streaming
    # ------------------------------------------------------------------

    async def run_live(
        self,
        stream,
        event_types: Optional[list[str]] = None,
    ) -> AsyncGenerator[PressureField, None]:
        """
        Consomme un MultiExchangeStream et yield des PressureField.
        """
        types = list(event_types or ["trade", "orderbook"])
        if "orderbook" in types and "coverage" not in types:
            types.append("coverage")  # sans elle, une rupture passerait inapercue
        async for event in stream.stream_live(self.symbol, types):
            pf = self.process_event(event)
            if pf:
                yield pf

    # ------------------------------------------------------------------
    # Replay synchrone
    # ------------------------------------------------------------------

    def replay_events(
        self,
        events: Iterator[MarketEvent],
    ) -> Iterator[PressureField]:
        for event in events:
            pf = self.process_event(event)
            if pf:
                yield pf

    # ------------------------------------------------------------------
    # Stats & lifecycle
    # ------------------------------------------------------------------

    @property
    def skipped_trades(self) -> int:
        """Transactions sans heure source ou sans taille convertible."""
        return self._skipped_trades

    @property
    def event_count(self) -> int:
        return self._event_count

    @property
    def last_state(self) -> Optional[MarketStateLabel]:
        if self._field_trade is None or self._last_resistance is None:
            return None
        price = self._current_price or 0.0
        ref = self._reference_price or price
        pc = (price - ref) / ref * 10_000.0 if ref > 0 else 0.0
        return self._classify(self._field_trade, pc)[2][0]

    def close(self) -> None:
        if self._recorder:
            self._recorder.close()

    def __enter__(self) -> "LMIEngine":
        return self

    def __exit__(self, *args) -> None:
        self.close()
