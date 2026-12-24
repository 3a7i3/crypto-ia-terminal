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
    ) -> None:
        self.levels = levels
        self.trade_window_ms = trade_window_ms
        self._prev_book: Optional[NormalizedOrderBook] = None
        self._recent_trades: deque[NormalizedTrade] = deque()
        # Doutes sur les executions de la meme duree, y compris celles qui n'ont
        # pas pu etre comptees : la part consommee en depend.
        self._recent_doubts: set[tuple[int, str]] = set()
        self._purged_ms = 0

    def reset(self) -> None:
        """Oublie le carnet precedent : aucune difference ne traverse une rupture."""
        self._prev_book = None

    def forget_trades(self) -> None:
        self._recent_trades.clear()
        self._recent_doubts.clear()
        self._purged_ms = 0

    def on_doubt(self, timestamp_ms: int, doubts: Iterable[str]) -> None:
        """Une execution de cet instant est douteuse ou n'a pas pu etre comptee."""
        if timestamp_ms >= self._oldest_ms:
            self._recent_doubts.update((timestamp_ms, doubt) for doubt in doubts)

    @property
    def _oldest_ms(self) -> int:
        """Debut de la duree d'execution qu'un carnet peut encore retrancher."""
        if not self._recent_trades:
            return 0
        return self._recent_trades[-1].timestamp_ms - self.trade_window_ms

    def on_trade(self, trade: NormalizedTrade) -> None:
        if trade.timestamp_ms is None or trade.size is None:
            return
        self._recent_trades.append(trade)
        cutoff = self._oldest_ms
        while self._recent_trades and self._recent_trades[0].timestamp_ms < cutoff:
            self._recent_trades.popleft()
        if cutoff >= self._purged_ms + self.trade_window_ms:
            # Sans ordre garanti : tout est relu, mais une fois par duree seulement.
            self._recent_doubts = {d for d in self._recent_doubts if d[0] >= cutoff}
            self._purged_ms = cutoff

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
        for t in self._recent_trades:
            if t.timestamp_ms > book.timestamp_ms:
                continue  # posterieure au carnet : elle n'explique pas sa baisse
            received.append(t.received_ms)
            val = t.price * t.size
            if t.side == "buy":
                ask_consumed += val
            elif t.side == "sell":
                bid_consumed += val
            else:
                unknown_consumed += val

        doubts = {*book_doubts(previous), *book_doubts(book)}
        oldest = self._oldest_ms
        doubts.update(
            doubt
            for ts, doubt in self._recent_doubts
            if oldest <= ts <= book.timestamp_ms
        )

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
