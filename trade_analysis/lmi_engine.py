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
from dataclasses import dataclass, replace
from typing import AsyncGenerator, Callable, Iterator, Optional, Union

from market_data.models import (
    MarketEvent,
    NormalizedCoverage,
    NormalizedOrderBook,
    NormalizedTrade,
    market_identity,
)
from market_data.quality import (
    ORDER_BROKEN,
    DoubtLog,
    disqualifying,
    family,
    is_contradictory,
    overall,
    same_contract_size,
    trade_doubts,
    trade_fingerprint,
    unavailable,
)
from trade_analysis.flow_analyzer import FlowAnalyzer
from trade_analysis.liquidity_tracker import FORGOTTEN, LiquidityTracker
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
_WAITING_MARKETS = 64  # marches dont un refus attend l'ouverture
_MEASURES = 512  # mesures gardees pour un repli, toutes plus jeunes que 5 s

# Une execution connue a la publication manque dans la mesure de carnet publiee.
INCOMPLETE = "EXECUTIONS_AFTER_MEASURE"

# Montants faux ou manquants : les seuils sont en USD, donc aucun etat.
_NO_STATE = frozenset(
    {
        "CONVERSION_CONTRADICTION",
        FORGOTTEN,
        "LATE_TRADES",
        "TRADE_CONVERSION_DEGRADED",
        "TRADE_PRECISION_LOSS",
        "UNCONVERTED_TRADES",
    }
)
# Meme regle pour un carnet refuse a cause de ses quantites.
_BAD_BOOK = ("BOOK_CONVERSION_", "BOOK_PRECISION_LOSS")
# Defauts de la collecte : ils touchent aussi la liquidite. Une perte la touche
# par ses propres doutes, dates du carnet.
_WIDE = frozenset(
    {
        "CONFLICTING_TRADES",
        "UNTIMED_TRADES",  # peut appartenir a n'importe quel instant
        ORDER_BROKEN,
    }
)


@dataclass(frozen=True)
class _NoMeasure:
    """Carnet sans mesure : une fois admis, il remplace les mesures anterieures."""

    timestamp_ms: int
    available_ms: Optional[int]
    identity: tuple
    reason: str


def _may_be(lost: tuple, identity: tuple) -> bool:
    """Une perte peut toucher ce marche : rien de ce qu'on en sait ne l'exclut."""
    return all(a == b or not a or not b for a, b in zip(lost, identity))


def _state_family(families: dict[str, dict]) -> dict:
    """Un etat combine toutes les autres mesures publiees."""
    return family(
        {
            reason
            for name, f in families.items()
            if name != "state" and f["status"] != "UNAVAILABLE"
            for reason in f["reasons"]
        }
    )


def without_liquidity(assessment: dict, reason: str, keep_state: bool) -> dict:
    """Le meme verdict une fois la liquidite retiree d'un champ deja publie."""
    families = {
        **assessment.get("families", {}),
        "liquidity": unavailable(reason),
        "state": unavailable(reason),
    }
    if keep_state:
        families["state"] = _state_family(families)
    return {
        **assessment,
        "structure": reason,
        **overall(families),
        "reasons": disqualifying(families),
    }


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
        self._liquidity = LiquidityTracker(
            levels=book_levels, book_delay_ms=MAX_LIQUIDITY_AGE_MS
        )
        self._resistance = ResistanceMeter(
            window_ms=resistance_window_ms,
            snapshot_interval_ms=snapshot_interval_ms,
        )

        self._skipped_trades: int = 0
        self._last_flow: Optional[AggressiveFlow] = None
        # Mesures de la continuite en cours, de la plus ancienne a la plus recente.
        self._measures: deque[Union[LiquidityDynamics, _NoMeasure]] = deque(
            maxlen=_MEASURES
        )
        self._rupture = ""  # motif de la derniere continuite perdue
        self._book: Optional[NormalizedOrderBook] = None  # dernier carnet accepte
        self._broken: Optional[tuple] = None  # (marche, epoque) rompus
        self._last_trade: Optional[NormalizedTrade] = None
        self._field_trade: Optional[NormalizedTrade] = None  # celle du dernier flux
        self._market: Optional[tuple] = None
        # Refus en attente de l'ouverture de leur propre marche :
        # marche -> (motif, sans heure source) -> derniere heure.
        self._elsewhere: dict[tuple, dict[tuple[str, bool], Optional[int]]] = {}
        self._overflow: dict[tuple[str, bool], Optional[int]] = {}  # au-dela de 64
        # Refus sans heure source du marche en cours, en attente de sa prochaine
        # transaction comptee, qui en date le doute.
        self._untimed: set[str] = set()
        # Pertes annoncees, en attente de la prochaine transaction comptee de leur
        # session (flux), ou du premier carnet d'une session encore inconnue.
        self._lost: dict[tuple, set[str]] = {}
        self._unheard: dict[tuple, set[str]] = {}
        self._log = DoubtLog()  # note a l'arrivee, jamais a la publication
        # Identifiant -> faits, heure. Transactions comptees seulement, donc dans
        # l'ordre des heures : une rejetee n'y entre pas et n'en chasse aucune.
        self._seen: dict[str, tuple[bytes, int]] = {}
        self._previous_field_ms: Optional[int] = None  # base de l'acceleration
        self._received: Optional[int] = None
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
        refusal = self._refusal(trade)
        if refusal:
            self._refuse(trade, refusal)
            return None
        identity = market_identity(trade)
        if self._market != identity:
            if self._market is not None:
                for reason in self._untimed:
                    self._hold(self._market, reason, None)
                self._untimed.clear()
                self._new_market()
            self._market = identity
            self._claim_refusals(identity, trade.timestamp_ms)
        if self._is_repeated(trade) or self._is_late(trade):
            return None
        self._remember(trade)
        self._miss(trade, identity)
        if self._untimed:
            self._log.note(self._untimed, trade.timestamp_ms)
            self._untimed.clear()
        if self._lost or self._unheard:
            self._claim_losses(identity, trade.timestamp_ms)
        self._last_trade = trade
        self._on_reception(trade.received_ms, trade.timestamp_ms)
        # Garder la derniere mesure anterieure : son age dit pourquoi elle ne
        # sert plus.
        oldest = trade.timestamp_ms - MAX_LIQUIDITY_AGE_MS
        while len(self._measures) > 1 and self._measures[1].timestamp_ms < oldest:
            self._measures.popleft()
        doubts = trade_doubts(trade)
        if doubts:
            # Comptee : une mesure deja prise ne la contient pas, ni son doute.
            self._log.note(doubts, trade.timestamp_ms)
            self._liquidity.on_doubt(trade.timestamp_ms, doubts, identity)
        self._current_price = trade.price
        if self._reference_price is None:
            self._reference_price = trade.price

        self._liquidity.on_trade(trade)

        flow = self._flow.update(trade)
        if flow:
            if self._last_flow is not None:
                self._previous_field_ms = self._last_flow.timestamp_ms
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

    def _refuse(self, trade: NormalizedTrade, reason: str) -> None:
        """Comptee, jamais inventee ; les mesures savent qu'il en manque une."""
        self._skipped_trades += 1
        identity, ts = market_identity(trade), trade.timestamp_ms
        if self._market == identity:
            self._note(ts, reason)
            if ts is None:
                # Elle a pu avoir lieu jusqu'a la reprise, meme apres un silence.
                self._untimed.add(reason)
            return
        # Une refusee n'ouvre ni ne ferme aucun marche : son doute attend le sien.
        # Les carnets de ce marche, eux, peuvent deja etre la.
        self._doubt_executions(identity, ts, reason)
        self._hold(identity, reason, ts)

    def _hold(self, identity: tuple, reason: str, ts: Optional[int]) -> None:
        """Garde le doute d'un refus jusqu'a l'ouverture de son marche."""
        waiting = self._elsewhere.pop(identity, {})
        self._keep_latest(waiting, (reason, ts is None), ts)
        self._elsewhere[identity] = waiting  # le plus recent en dernier
        if len(self._elsewhere) > _WAITING_MARKETS:
            # Memoire bornee : le plus ancien perd son nom, pas son doute.
            forgotten = self._elsewhere.pop(next(iter(self._elsewhere)))
            for key, last in forgotten.items():
                self._keep_latest(self._overflow, key, last)

    @staticmethod
    def _keep_latest(doubts: dict, key: tuple[str, bool], ts: Optional[int]) -> None:
        known = [t for t in (doubts.get(key), ts) if t is not None]
        doubts[key] = max(known, default=None)

    def _claim_refusals(self, identity: tuple, ts: int) -> None:
        """
        A l'ouverture d'un marche, ses refus en attente servent une seule fois.
        Le journal ignore ceux d'avant la fenetre ; un refus sans heure date de cette
        ouverture. Un refus dont le marche a ete oublie touche toute ouverture,
        jusqu'a sa peremption.
        """
        oldest = ts - self._horizon_ms
        dated = {k: ts if t is None else min(t, ts) for k, t in self._overflow.items()}
        self._overflow = {k: t for k, t in dated.items() if t >= oldest}
        claimed = self._elsewhere.pop(identity, {})
        for (reason, _), last in (*claimed.items(), *self._overflow.items()):
            self._log.note([reason], ts if last is None else last)

    @staticmethod
    def _refusal(trade: NormalizedTrade) -> str:
        """Pourquoi une transaction n'entre dans aucune mesure, ou ""."""
        if is_contradictory(trade):
            return "CONVERSION_CONTRADICTION"
        if trade.size is None:
            return "UNCONVERTED_TRADES"
        if trade.timestamp_ms is None:
            return "UNTIMED_TRADES"
        return ""

    def _note(self, ts: Optional[int], *reasons: str) -> None:
        """
        Inscrit un doute sur les executions du marche en cours, date au plus tard
        de ce qu'il peut toucher.
        """
        last = self._last_trade.timestamp_ms if self._last_trade else None
        known = [t for t in (ts, last) if t is not None]
        self._log.note(reasons, max(known, default=None))
        if ts is None and last is not None:
            self._liquidity.on_doubt(last, reasons, self._market)
        self._doubt_executions(self._market, ts, *reasons)

    def _lose(self, fact: NormalizedCoverage) -> None:
        """
        Transactions perdues, ou connexion fermee. L'heure du fait est locale : elle
        ne date rien. Les transactions manquantes precedent au plus tard la
        prochaine comptee de leur session, donc le doute l'attend.
        """
        key, reason = market_identity(fact), f"TRADE_{fact.kind}"
        self._wait(self._lost, key, reason)
        if fact.session_id:
            seen = [market_identity(x) for x in (self._book, self._last_trade) if x]
            markets = {m for m in seen if _may_be(key, m)}
        else:
            markets = {None}  # n'importe lequel
        if not markets:
            self._wait(self._unheard, key, reason)
        for market in markets:
            if self._last_trade and market in (None, self._market):
                last = self._last_trade.timestamp_ms
                self._liquidity.on_doubt(last, [reason], market)
            self._doubt_executions(market, None, reason)

    @staticmethod
    def _wait(store: dict[tuple, set[str]], key: tuple, reason: str) -> None:
        store.setdefault(key, set()).add(reason)
        if len(store) > _WAITING_MARKETS:
            # Memoire bornee : la plus ancienne perd son nom, pas son doute.
            forgotten = store.pop(next(k for k in store if any(k)))
            store.setdefault(("",) * len(key), set()).update(forgotten)

    @staticmethod
    def _claim(store: dict[tuple, set[str]], identity: tuple) -> dict[tuple, set[str]]:
        """Retire les pertes qui peuvent toucher ce marche."""
        return {k: store.pop(k) for k in list(store) if _may_be(k, identity)}

    def _claim_losses(self, identity: tuple, ts: int) -> None:
        """La premiere transaction comptee apres une perte la date, une fois."""
        for key, reasons in self._claim(self._lost, identity).items():
            self._log.note(reasons, ts)
            if not key[-1]:
                # Sans session, elle peut aussi etre celle d'un marche a venir.
                for reason in reasons:
                    self._keep_latest(self._overflow, (reason, True), ts)
        self._claim_unheard(identity, ts)

    def _claim_unheard(self, identity: tuple, ts: Optional[int] = None) -> None:
        """Une perte d'une session alors inconnue date, elle aussi, du carnet."""
        for reasons in self._claim(self._unheard, identity).values():
            self._liquidity.on_doubt(None, reasons, identity)
            if ts is not None:
                self._liquidity.on_doubt(ts, reasons, identity)

    def _miss(self, trade: NormalizedTrade, identity: tuple) -> None:
        """
        Les mesures deja prises qui auraient du retrancher cette transaction. Les
        transactions comptees se suivent : une mesure deja marquee arrete la
        recherche, les precedentes le sont aussi.
        """
        window = self._liquidity.trade_window_ms
        for rank in range(len(self._measures) - 1, -1, -1):
            measure = self._measures[rank]
            ahead = measure.timestamp_ms - trade.timestamp_ms
            if ahead < 0:
                return
            if isinstance(measure, LiquidityDynamics):
                if measure.incomplete or measure.identity != identity:
                    return
                if ahead <= window:
                    self._measures[rank] = replace(measure, incomplete=True)

    def _doubt_executions(
        self, market: Optional[tuple], ts: Optional[int], *reasons: str
    ) -> None:
        """Doute sur une execution, pour les carnets a venir et les mesures prises."""
        self._liquidity.on_doubt(ts, reasons, market)
        window, known = self._liquidity.trade_window_ms, set(reasons)
        for rank, measure in enumerate(self._measures):
            if (
                isinstance(measure, LiquidityDynamics)
                and market in (None, measure.identity)
                and (ts is None or 0 <= measure.timestamp_ms - ts <= window)
                and not known.issubset(measure.doubts)  # une copie par motif
            ):
                doubts = tuple(sorted(known.union(measure.doubts)))
                self._measures[rank] = replace(measure, doubts=doubts)

    @property
    def _horizon_ms(self) -> int:
        return max(self._flow.window_ms, self._resistance.window_ms)

    def _is_repeated(self, trade: NormalizedTrade) -> bool:
        """Meme identifiant : deja comptee. D'autres faits sont un conflit."""
        known = self._seen.get(trade.trade_id) if trade.trade_id else None
        if known is None or known[1] < trade.timestamp_ms - self._horizon_ms:
            return False  # jamais comptee, ou sortie de toutes les fenetres
        if known[0] != trade_fingerprint(trade):
            self._note(trade.timestamp_ms, "CONFLICTING_TRADES")
        return True

    def _is_late(self, trade: NormalizedTrade) -> bool:
        """
        Plus ancienne que la derniere comptee : comme au rejeu, elle n'entre dans
        aucune mesure. Le doute porte sa date, donc seules les fenetres qui
        auraient du la contenir le disent.
        """
        ts, last = trade.timestamp_ms, self._last_trade
        if last is None or ts >= last.timestamp_ms:
            return False
        self._skipped_trades += 1
        self._log.note(["LATE_TRADES"], ts)
        self._doubt_executions(self._market, ts, "LATE_TRADES")
        return True

    def _remember(self, trade: NormalizedTrade) -> None:
        """Retient une transaction comptee, et oublie celles d'avant l'horizon."""
        if not trade.trade_id:
            return
        oldest = trade.timestamp_ms - self._horizon_ms
        while self._seen:
            first = next(iter(self._seen))
            if self._seen[first][1] >= oldest:
                break
            del self._seen[first]
        self._seen[trade.trade_id] = (trade_fingerprint(trade), trade.timestamp_ms)

    def _on_reception(self, received: Optional[int], ts: int) -> None:
        """Des donnees fournies hors de leur ordre de reception le disent."""
        if received is None:
            return
        if self._received is not None and received < self._received:
            self._log.note([ORDER_BROKEN], ts)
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
        self._last_flow = self._last_resistance = self._field_trade = None
        self._reference_price = self._previous_field_ms = self._last_trade = None
        self._log.clear()
        self._seen.clear()

    def _invalidate(self, reason: str) -> None:
        """Rupture : la mesure, son historique et le carnet precedent tombent."""
        had_measure = any(isinstance(m, LiquidityDynamics) for m in self._measures)
        self._measures.clear()
        self._liquidity.reset()
        self._rupture = reason
        if had_measure:
            for callback in self._on_break:
                callback(reason)

    def _on_coverage(self, fact: NormalizedCoverage) -> None:
        if fact.symbol != self.symbol and self.symbol:
            return
        if fact.channel == "trade":
            if fact.kind in ("LOSS", "DISCONNECTED"):
                self._lose(fact)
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

    def _on_book(self, book: NormalizedOrderBook) -> None:
        refusal = self._liquidity.refusal(book)
        if refusal and (not book.is_usable or book.timestamp_ms is None):
            # Continuite perdue, ou carnet impossible a dater : effet immediat.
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
                self._rupture = "ONLY_ONE_BOOK"
            elif book.timestamp_ms < before.timestamp_ms or (
                None not in (book.last_version, before.last_version)
                and book.last_version <= before.last_version
            ):
                return  # en retard ou deja vu : la mesure en cours reste
            elif not same_contract_size(before, book):
                # Les quantites des deux carnets ne sont pas dans la meme unite.
                self._liquidity.reset()
        self._book = book
        if self._unheard:
            self._claim_unheard(identity)
        # Un carnet refuse pour lui-meme n'agit, lui aussi, qu'une fois admis.
        self._measures.append(
            self._liquidity.on_book(book)
            or _NoMeasure(
                book.timestamp_ms,
                book.received_ms,
                identity,
                refusal or "ONLY_ONE_BOOK",
            )
        )

    def _liquidity_at(
        self, trade: NormalizedTrade
    ) -> tuple[Optional[LiquidityDynamics], str, str]:
        """
        (mesure, statut, motif) : la derniere mesure du meme marche, anterieure a
        la transaction, disponible a sa reception et agee d'au plus 5 s.
        """
        if not self._measures:
            return None, "UNAVAILABLE", self._rupture or "NO_BOOK"
        reason = self._rupture or "NOT_YET_KNOWN"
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
            if isinstance(measure, _NoMeasure):
                if rank and measure.reason == "ONLY_ONE_BOOK":
                    reason = "NOT_YET_KNOWN"  # la mesure suivante existe deja
                    break
                return None, "UNAVAILABLE", measure.reason
            if age > MAX_LIQUIDITY_AGE_MS:
                reason = "STALE"
                break
            return measure, "FALLBACK" if rank else "CURRENT", ""
        return None, "UNAVAILABLE", reason

    def _families(
        self, trade: NormalizedTrade, liq: Optional[LiquidityDynamics]
    ) -> dict[str, dict]:
        """Statut de chaque famille, selon les donnees dont elle depend encore."""
        ts = trade.timestamp_ms
        flow = self._log.since(ts - self._horizon_ms)
        # L'acceleration compare au debit du champ precedent : sa fenetre aussi.
        previous = ts if self._previous_field_ms is None else self._previous_field_ms
        families = {
            "flow": family(flow),
            "acceleration": family(self._log.since(previous - self._horizon_ms)),
        }
        if liq is not None:
            doubts = (flow & _WIDE).union(liq.doubts)
            if liq.incomplete:
                doubts.add(INCOMPLETE)
            if trade.received_ms is None:
                # Rien ne dit que cette mesure etait connue a cette coupure.
                doubts.add("TRADE_RECEPTION_UNKNOWN")
            families["liquidity"] = family(doubts)
        return families

    def _classify(
        self, trade: NormalizedTrade, price_change: float
    ) -> tuple[Optional[LiquidityDynamics], dict, tuple]:
        """Seul chemin vers un etat : champ emis et ``last_state`` le partagent."""
        liq, status, reason = self._liquidity_at(trade)
        families = self._families(trade, liq)
        # Une mesure incomplete ne fonde aucun etat : comme sans carnet, seul
        # ``quiet`` reste possible.
        usable = None if liq is None or liq.incomplete else liq
        result = classify_state(
            self._last_flow, usable, self._last_resistance, price_change
        )
        doubts = {r for f in families.values() for r in f["reasons"]}
        if doubts & _NO_STATE or reason.startswith(_BAD_BOOK):
            result = (None, None, result[2])
        if liq is None:
            families["liquidity"] = unavailable(reason)
        if result[0] is None:
            incomplete = liq is not None and usable is None
            why = INCOMPLETE if incomplete else "NO_STATE"
            families["state"] = unavailable(reason or why)
        else:
            families["state"] = _state_family(families)
        conversion = trade.conversion or "UNKNOWN"
        if "TRADE_CONVERSION_DEGRADED" in families["flow"]["reasons"]:
            conversion = "DEGRADED"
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
                **overall(families),
                "reasons": disqualifying(families),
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
        """Transactions refusees : contradictoires, sans taille, sans heure, en retard."""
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
