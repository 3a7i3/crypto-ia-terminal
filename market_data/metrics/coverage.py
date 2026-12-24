"""
market_data/metrics/coverage.py — Ce que la collecte permet d'affirmer.

Cinq faits restent separes, aucun n'en remplace un autre :

  connection           la connexion repond (ping, message recu)
  subscription         la source a confirme l'abonnement
  book_continuity      les versions du carnet se suivent
  trade_exhaustiveness la source a-t-elle tout envoye ? jamais attestable ici :
                       ni un ping, ni des identifiants non contigus ne le disent
  loss                 une perte est demontree (message illisible, refus)

Un silence sur une connexion vivante n'est donc pas « zero transaction » : c'est
« aucune transaction recue sur une connexion vivante ».
"""

from __future__ import annotations

from collections import deque
from typing import Optional

from market_data.models import NormalizedCoverage

# Le connecteur envoie un ping toutes les 15 s et expire apres 30 s de silence.
LIVENESS_MS = 35_000

OBSERVED = "OBSERVED"
OBSERVED_NOT_ATTESTED = "OBSERVED_CONTINUITY_NOT_ATTESTED"
NO_TRADE = "NO_TRADE_RECEIVED_ON_LIVE_CONNECTION"
SILENCE = "SILENCE_NOT_ATTESTED"
NOT_COVERED = "CONNECTION_LOST"
LOSS = "LOSS_DEMONSTRATED"

_KEPT = 256


class CoverageTracker:
    """Faits de collecte d'une session, dans l'ordre ou ils sont connus."""

    def __init__(self, liveness_ms: int = LIVENESS_MS) -> None:
        self.liveness_ms = liveness_ms
        self.connection = "UNKNOWN"
        self.subscription = "UNKNOWN"
        self.book_continuity = "UNKNOWN"
        self.loss_count = 0
        self.loss_reasons: dict[str, int] = {}
        # Intervalles [debut, fin] ou la connexion a ete vue vivante.
        self._spans: deque[list[int]] = deque(maxlen=_KEPT)
        self._losses: deque[int] = deque(maxlen=_KEPT)
        self._outages: deque[list[Optional[int]]] = deque(maxlen=_KEPT)

    def on_fact(self, fact: NormalizedCoverage) -> None:
        kind, ts = fact.kind, fact.timestamp_ms
        if kind == "BOOK_SYNCED":
            self.book_continuity = "CONTIGUOUS"
        elif kind == "BOOK_BROKEN":
            self.book_continuity = f"BROKEN:{fact.reason}"
        if fact.channel == "orderbook":
            if kind == "DISCONNECTED":
                self.book_continuity = f"BROKEN:{fact.reason or kind}"
            return
        if kind == "SUBSCRIBED":
            self.subscription = "CONFIRMED"
            self._seen_alive(ts)
        elif kind == "SUBSCRIPTION_FAILED":
            self.subscription = "REFUSED"
        elif kind == "ALIVE":
            self._seen_alive(ts)
        elif kind == "DISCONNECTED":
            self.connection = "LOST"
            self.subscription = "UNKNOWN"
            self._outages.append([ts, None])
        elif kind == "LOSS":
            self.loss_count += 1
            self.loss_reasons[fact.reason] = self.loss_reasons.get(fact.reason, 0) + 1
            if ts is not None:
                self._losses.append(ts)
            self._seen_alive(ts)

    def on_trade(self, ts: int) -> None:
        """
        Une transaction recue. Elle ne prouve la vie d'une connexion que si une
        connexion a ete enregistree : un fichier sans temoin reste sans temoin.
        """
        if self.subscription == "CONFIRMED":
            self._seen_alive(ts)
        elif self.subscription == "UNKNOWN" and self.connection == "UNKNOWN":
            self.subscription = "INFERRED_FROM_TRADES"

    def _seen_alive(self, ts: Optional[int]) -> None:
        if ts is None or self.subscription != "CONFIRMED":
            return
        fresh = self.connection != "ALIVE"
        self.connection = "ALIVE"
        if fresh and self._outages and self._outages[-1][1] is None:
            self._outages[-1][1] = ts
        if not fresh and self._spans and ts <= self._spans[-1][1] + self.liveness_ms:
            self._spans[-1][1] = max(self._spans[-1][1], ts)
        else:
            self._spans.append([ts, ts])

    def status(self, start_ms: int, end_ms: int, n_trades: int) -> str:
        """Ce qu'on sait de [start, end), avec les faits connus a cet instant."""
        if any(start_ms <= ts < end_ms for ts in self._losses):
            return LOSS
        for start, end in self._outages:
            if (start is None or start < end_ms) and (end is None or end > start_ms):
                return NOT_COVERED
        live = any(s <= start_ms and end_ms <= e for s, e in self._spans)
        if n_trades:
            return OBSERVED if live else OBSERVED_NOT_ATTESTED
        return NO_TRADE if live else SILENCE

    def as_dict(self, now_ms: Optional[int] = None) -> dict:
        connection = self.connection
        if (
            connection == "ALIVE"
            and now_ms is not None
            and now_ms > self._spans[-1][1] + self.liveness_ms
        ):
            connection = "UNKNOWN"
        return {
            "connection": connection,
            "subscription": self.subscription,
            "book_continuity": self.book_continuity,
            "trade_exhaustiveness": (LOSS if self.loss_count else "NOT_ATTESTED"),
            "loss": {"count": self.loss_count, "reasons": dict(self.loss_reasons)},
        }
