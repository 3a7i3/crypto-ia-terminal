"""
trade_analysis/liquidity_tracker.py — Suivi de la dynamique de liquidite.

Repond a la question :
  "Ce qui disparait du book a-t-il ete consomme ou retire ?"

Observe :
  - Liquidite ajoutee vs retiree entre deux snapshots
  - Distinction retiree (annulee) vs consommee (executee)
  - Taux d'annulation par cote
  - Variation nette de liquidite

La distinction retiree/consommee est l'un des signaux les plus riches :
  - Retiree sans execution = potentiel spoofing ou perte de confiance
  - Consommee = vraie absorption de pression adverse

Strictement passif (ADR-0007).
"""

from __future__ import annotations

from collections import deque
from typing import Iterable, Optional

from market_data.models import NormalizedOrderBook, NormalizedTrade, market_identity
from market_data.quality import book_doubts, is_contradictory
from trade_analysis.models import LiquidityDynamics


_MARKETS = 64  # marches dont les doutes restent nommes
Key = tuple[Optional[tuple], str]  # marche, motif
FORGOTTEN = "EXECUTIONS_FORGOTTEN"


class LiquidityTracker:
    """
    Compare les snapshots successifs du book pour mesurer
    les flux de liquidite.

    Le tracker utilise les trades recents pour distinguer
    la liquidite consommee (matched par un trade agressif) de la
    liquidite retiree (annulee par le maker).

    Usage :
        tracker = LiquidityTracker()
        # Feed trades as they arrive
        tracker.on_trade(trade)
        # Feed book snapshots periodically
        dynamics = tracker.on_book(book_snapshot)
    """

    def __init__(
        self,
        levels: int = 20,
        trade_window_ms: int = 5_000,
        book_delay_ms: int = 5_000,
    ) -> None:
        self.levels = levels
        self.trade_window_ms = trade_window_ms
        self._prev_book: Optional[NormalizedOrderBook] = None
        # Un carnet peut arriver apres des transactions plus recentes que lui : ses
        # propres executions sont gardees ce temps de plus.
        self.book_delay_ms = book_delay_ms
        self._market: Optional[tuple] = None  # celui des executions gardees
        self._recent_trades: deque[NormalizedTrade] = deque()
        # Doutes sur les executions de ce marche, y compris celles qui n'ont pas pu
        # etre comptees : un par heure et par motif.
        self._recent_doubts: set[tuple[int, str]] = set()
        # Plus anciens, ou d'un autre marche : premiere et derniere heure par marche
        # et motif. Marche None : n'importe lequel.
        self._spans: dict[Key, tuple[int, int]] = {}
        self._undated: dict[Key, None] = {}  # attendent le prochain carnet
        self._purged_ms = 0

    def reset(self) -> None:
        """Oublie le carnet precedent : aucune difference ne traverse une rupture."""
        self._prev_book = None

    def open_market(self, identity: tuple) -> None:
        """Les executions d'un marche n'expliquent que ses carnets."""
        if identity == self._market:
            return
        for trade in self._recent_trades:
            self._span(self._market, FORGOTTEN, trade.timestamp_ms)
        for ts, doubt in self._recent_doubts:
            self._span(self._market, doubt, ts)
        self._recent_trades.clear()
        self._recent_doubts.clear()
        self._purged_ms = 0
        self._market = identity

    def on_doubt(
        self,
        timestamp_ms: Optional[int],
        doubts: Iterable[str],
        market: Optional[tuple] = None,
    ) -> None:
        """
        Une execution de cet instant est douteuse ou n'a pas pu etre comptee. Sans
        heure, elle date au plus tard du prochain carnet.
        """
        for doubt in doubts:
            if timestamp_ms is None:
                self._undated[market, doubt] = None
                for _, old in self._crowded(self._undated):
                    self._undated[None, old] = None
            elif market and market == self._market and timestamp_ms >= self._oldest_ms:
                self._recent_doubts.add((timestamp_ms, doubt))
            else:
                self._span(market, doubt, timestamp_ms)

    def _span(self, market: Optional[tuple], doubt: str, *hours: int) -> None:
        """Etend la duree d'un doute : jamais trop courte, meme si elle a un trou."""
        hours += self._spans.get((market, doubt), ())
        self._spans[market, doubt] = (min(hours), max(hours))
        for span, old in self._crowded(self._spans):
            self._span(None, old, *span)

    @staticmethod
    def _crowded(store: dict) -> list[tuple]:
        """
        Memoire bornee : au-dela de 64 marches, retire les doutes du plus ancien.
        Ils perdent leur nom, pas leur effet.
        """
        markets = dict.fromkeys(m for m, _ in store if m is not None)
        if len(markets) <= _MARKETS:
            return []
        first = next(iter(markets))
        return [(store.pop(key), key[1]) for key in list(store) if key[0] == first]

    @property
    def _oldest_ms(self) -> int:
        """En deca, un doute n'est plus garde heure par heure."""
        if not self._recent_trades:
            return 0
        return self._recent_trades[-1].timestamp_ms - self.trade_window_ms

    def on_trade(self, trade: NormalizedTrade) -> None:
        if trade.timestamp_ms is None or trade.size is None:
            return
        self.open_market(market_identity(trade))
        self._recent_trades.append(trade)
        oldest = self._oldest_ms
        cutoff = oldest - self.book_delay_ms
        while self._recent_trades and self._recent_trades[0].timestamp_ms < cutoff:
            old = self._recent_trades.popleft()
            self._span(self._market, FORGOTTEN, old.timestamp_ms)
        if oldest >= self._purged_ms + self.trade_window_ms:
            # Sans ordre garanti : tout est relu, mais une fois par duree seulement.
            for ts, doubt in self._recent_doubts:
                if ts < oldest:
                    self._span(self._market, doubt, ts)
            self._recent_doubts = {d for d in self._recent_doubts if d[0] >= oldest}
            self._purged_ms = oldest

    def _doubts_at(self, book: NormalizedOrderBook) -> set[str]:
        """Doutes sur les executions que ce carnet peut retrancher."""
        first, last = book.timestamp_ms - self.trade_window_ms, book.timestamp_ms
        identity = market_identity(book)
        found = {
            doubt
            for (market, doubt), (start, end) in self._spans.items()
            if market in (None, identity) and start <= last and end >= first
        }
        if identity == self._market:
            found.update(d for ts, d in self._recent_doubts if first <= ts <= last)
        return found

    def _settle(self, book: NormalizedOrderBook) -> None:
        """Date les doutes sans heure de ce premier carnet qui les suit."""
        mine = (None, market_identity(book))
        for market, doubt in [key for key in self._undated if key[0] in mine]:
            del self._undated[market, doubt]
            self.on_doubt(book.timestamp_ms, [doubt], market)

    @staticmethod
    def refusal(book: NormalizedOrderBook) -> str:
        """Pourquoi un carnet ne peut entrer dans aucune difference, ou ""."""
        if not book.is_snapshot:
            return "NOT_A_FULL_BOOK"
        if not book.is_usable:
            return f"BOOK_{book.status}"
        if not book.bids or not book.asks:
            return "ONE_SIDED"
        if book.timestamp_ms is None:
            return "UNTIMED"
        if book.conversion == "DEGRADED" or book.conversion.startswith("REFUSED"):
            return "BOOK_CONVERSION_" + book.conversion.partition(":")[0]
        if is_contradictory(book):
            return "BOOK_CONVERSION_CONTRADICTION"
        if book.precision == "LOSSY":
            return "BOOK_PRECISION_LOSS"
        return ""

    def _is_comparable(self, book: NormalizedOrderBook) -> bool:
        """Meme marche, meme session, meme epoque, et bien posterieur."""
        before = self._prev_book
        if market_identity(before) != market_identity(book):
            return False
        if before.epoch != book.epoch or book.timestamp_ms < before.timestamp_ms:
            return False
        versions = (before.last_version, book.last_version)
        return None in versions or versions[0] < versions[1]

    def on_book(self, book: NormalizedOrderBook) -> Optional[LiquidityDynamics]:
        if self.refusal(book):
            self.reset()
            return None
        self._settle(book)
        if self._prev_book is not None and not self._is_comparable(book):
            self.reset()
        if self._prev_book is None:
            self._prev_book = book
            return None

        prev_bids = dict(self._prev_book.bids[: self.levels])
        prev_asks = dict(self._prev_book.asks[: self.levels])
        curr_bids = dict(book.bids[: self.levels])
        curr_asks = dict(book.asks[: self.levels])

        bid_added, bid_removed = self._diff_side(prev_bids, curr_bids)
        ask_added, ask_removed = self._diff_side(prev_asks, curr_asks)

        bid_consumed = 0.0
        ask_consumed = 0.0
        unknown_consumed = 0.0
        previous = self._prev_book
        received = [previous.received_ms, book.received_ms]
        # La duree se compte depuis le carnet : sans nouvelle transaction, une
        # execution se perime quand meme. Posterieure au carnet, ou d'un autre
        # marche, elle n'explique pas sa baisse.
        first, last = book.timestamp_ms - self.trade_window_ms, book.timestamp_ms
        same = self._market == market_identity(book)
        for t in self._recent_trades if same else ():
            if not first <= t.timestamp_ms <= last:
                continue
            received.append(t.received_ms)
            val = t.price * t.size
            if t.side == "buy":
                ask_consumed += val
            elif t.side == "sell":
                bid_consumed += val
            else:
                unknown_consumed += val

        doubts = {
            *book_doubts(previous),
            *book_doubts(book),
            *self._doubts_at(book),
        }

        bid_removed_net = max(0.0, bid_removed - bid_consumed)
        ask_removed_net = max(0.0, ask_removed - ask_consumed)

        canc_bid = (
            bid_removed_net / (bid_removed_net + bid_consumed)
            if (bid_removed_net + bid_consumed) > 0
            else 0.0
        )
        canc_ask = (
            ask_removed_net / (ask_removed_net + ask_consumed)
            if (ask_removed_net + ask_consumed) > 0
            else 0.0
        )

        if unknown_consumed > 0:
            # On ne sait pas quel cote a ete execute : la part retiree par
            # annulation n'est pas determinable.
            canc_bid = canc_ask = None

        net_change = (bid_added + ask_added) - (bid_removed + ask_removed)

        self._prev_book = book

        return LiquidityDynamics(
            timestamp_ms=book.timestamp_ms,
            bid_added_usd=bid_added,
            bid_removed_usd=bid_removed_net,
            ask_added_usd=ask_added,
            ask_removed_usd=ask_removed_net,
            bid_consumed_usd=bid_consumed,
            ask_consumed_usd=ask_consumed,
            cancellation_rate_bid=canc_bid,
            cancellation_rate_ask=canc_ask,
            net_liquidity_change_usd=net_change,
            unknown_consumed_usd=unknown_consumed,
            identity=market_identity(book),
            epoch=book.epoch,
            version=book.last_version,
            previous_version=previous.last_version,
            previous_timestamp_ms=previous.timestamp_ms,
            available_ms=None if None in received else max(received),
            conversion="OK" if previous.conversion == book.conversion == "OK" else "",
            doubts=tuple(sorted(doubts)),
        )

    def _diff_side(
        self,
        prev: dict[float, float],
        curr: dict[float, float],
    ) -> tuple[float, float]:
        added = 0.0
        removed = 0.0
        all_prices = set(prev.keys()) | set(curr.keys())
        for price in all_prices:
            prev_size = prev.get(price, 0.0)
            curr_size = curr.get(price, 0.0)
            prev_usd = price * prev_size
            curr_usd = price * curr_size
            diff = curr_usd - prev_usd
            if diff > 0:
                added += diff
            elif diff < 0:
                removed += abs(diff)
        return added, removed
