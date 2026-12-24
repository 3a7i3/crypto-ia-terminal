"""
market_data/quality.py — Doutes sur une donnee, et ce qu'ils retirent.

Une seule regle pour le rejeu et le LMI :

  - une transaction est jugee quand elle arrive ;
  - un carnet est juge quand il devient admissible, pas quand il est lu : un
    carnet encore inconnu a l'instant T ne doit rien changer a la sortie de T.

Un doute porte un motif. Certains motifs laissent une mesure descriptive, les
autres la disqualifient. Une mesure absente n'est ni l'une ni l'autre.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from typing import Iterable, Optional, Union

from market_data.exact import EXACT, is_lossless
from market_data.models import NormalizedOrderBook, NormalizedTrade

QUALIFIED = "QUALIFIED_WITH_RESERVATIONS"
DESCRIPTIVE = "DESCRIPTIVE_ONLY"
NOT_QUALIFIED = "NOT_QUALIFIED"
UNAVAILABLE = "UNAVAILABLE"

ORDER_BROKEN = "RECEPTION_ORDER_BROKEN"
RETROSPECTIVE_REASON = "RETROSPECTIVE"

# L'ordre de connaissance n'est pas atteste.
CAUSAL_REASONS = frozenset(
    {
        ORDER_BROKEN,
        "TRADE_RECEPTION_UNKNOWN",
        "TRADE_SPEC_TIME_UNKNOWN",
        "TRADE_SPEC_NOT_YET_AVAILABLE",
        "BOOK_RECEPTION_UNKNOWN",
        "BOOK_SPEC_TIME_UNKNOWN",
        "BOOK_SPEC_NOT_YET_AVAILABLE",
    }
)
# La mesure reste lisible, sans plus. Tout autre motif la disqualifie.
DESCRIPTIVE_REASONS = CAUSAL_REASONS | {
    "TRADE_CONVERSION_UNKNOWN",
    "TRADE_CONVERSION_UNPROVEN",
    RETROSPECTIVE_REASON,
}

Item = Union[NormalizedTrade, NormalizedOrderBook]


def is_contradictory(item: Item) -> bool:
    """La conversion annoncee est incompatible avec ce que porte l'evenement."""
    if item.conversion.startswith("REFUSED"):
        if isinstance(item, NormalizedOrderBook):
            return bool(item.bids or item.asks)
        return item.size is not None
    return item.conversion == "OK" and item.contract_source not in ("", "api")


def _conversion_doubt(item: Item) -> str:
    """
    Une fiche de contrat ne sert qu'une fois recue. Reception de l'evenement
    inconnue : la comparaison est impossible, et ce doute est deja dit.
    """
    if item.conversion == "DEGRADED":
        return "CONVERSION_DEGRADED"
    if item.conversion != "OK":
        return "CONVERSION_UNKNOWN"
    if item.contract_source != "api" or item.contract_size is None:
        return "CONVERSION_UNPROVEN"
    if item.contract_fetched_at_ms is None:
        return "SPEC_TIME_UNKNOWN"
    if item.received_ms is not None and item.contract_fetched_at_ms > item.received_ms:
        return "SPEC_NOT_YET_AVAILABLE"
    return ""


def _is_exact(number: float, text: Optional[str], exact: Decimal) -> bool:
    # Jusqu'a 15 caracteres, donc 15 chiffres, le flottant redonne toujours le texte.
    return text is None or len(text) <= 15 or is_lossless(number, exact)


def trade_doubts(trade: NormalizedTrade) -> tuple[str, ...]:
    """Doutes propres a une transaction mesurable."""
    doubts = []
    if trade.received_ms is None:
        doubts.append("TRADE_RECEPTION_UNKNOWN")
    conversion = _conversion_doubt(trade)
    if conversion:
        doubts.append("TRADE_" + conversion)
    if not (
        _is_exact(trade.price, trade.price_text, trade.price_exact)
        and _is_exact(trade.size, trade.size_text, trade.size_exact)
    ):
        doubts.append("TRADE_PRECISION_LOSS")
    return tuple(doubts)


def book_doubts(book: NormalizedOrderBook) -> tuple[str, ...]:
    """Doutes propres a un carnet, a retenir quand il devient admissible."""
    doubts = []
    if book.received_ms is None:
        doubts.append("BOOK_RECEPTION_UNKNOWN")
    conversion = _conversion_doubt(book)
    if conversion:
        doubts.append("BOOK_" + conversion)
    if book.precision == "LOSSY":
        doubts.append("BOOK_PRECISION_LOSS")
    return tuple(doubts)


def same_contract_size(before: Item, after: Item) -> bool:
    """Faux si le multiplicateur a change : les quantites ne se comparent plus."""
    if before.contract_size is None or after.contract_size is None:
        return True  # inconnu : deja dit par la conversion
    return Decimal(before.contract_size) == Decimal(after.contract_size)


class DoubtLog:
    """Derniere heure touchee par chaque motif. Rien ne s'efface : on interroge."""

    def __init__(self) -> None:
        self._last: dict[str, Optional[int]] = {}

    def note(self, reasons: Iterable[str], ts: Optional[int]) -> None:
        for reason in reasons:
            seen = self._last.get(reason)
            self._last[reason] = (
                ts if seen is None else seen if ts is None else max(seen, ts)
            )

    def settle(self, ts: int) -> None:
        """Date les doutes anterieurs a toute heure connue."""
        for reason, seen in self._last.items():
            if seen is None:
                self._last[reason] = ts

    def since(self, first_ms: int) -> set[str]:
        """Motifs dont la derniere heure est ``first_ms`` ou apres."""
        if not self._last:
            return set()
        return {r for r, seen in self._last.items() if seen is None or seen >= first_ms}

    def clear(self) -> None:
        self._last.clear()


def verdict(reasons: Iterable[str]) -> str:
    reasons = set(reasons)
    if not reasons:
        return QUALIFIED
    return DESCRIPTIVE if reasons <= DESCRIPTIVE_REASONS else NOT_QUALIFIED


def family(reasons: Iterable[str]) -> dict:
    """Statut d'une famille de mesures publiee."""
    reasons = sorted(reasons)
    return {"status": verdict(reasons), "reasons": reasons}


def unavailable(reason: str) -> dict:
    """Famille dont aucune mesure n'est publiee."""
    return {"status": UNAVAILABLE, "reasons": [reason]}


def overall(families: dict[str, dict]) -> dict:
    """
    Portee et qualification d'ensemble. Toute famille publiee est dans la portee
    et la moins sure l'emporte. Une portee vide n'est jamais qualifiee.
    """
    scope = [name for name, f in families.items() if f["status"] != UNAVAILABLE]
    reasons = {reason for name in scope for reason in families[name]["reasons"]}
    causal = sorted(reasons & CAUSAL_REASONS)
    if RETROSPECTIVE_REASON in reasons:
        causality = RETROSPECTIVE_REASON
    elif not scope:
        causality = UNAVAILABLE
    else:
        causality = "NOT_ATTESTED" if causal else "ATTESTED"
    return {
        "scope": scope,
        "families": families,
        "causality": causality,
        "causality_reasons": causal,
        "scientific": verdict(reasons) if scope else UNAVAILABLE,
    }


def disqualifying(families: dict[str, dict]) -> list[str]:
    """Motifs qui disqualifient au moins une famille publiee."""
    return sorted(
        {
            reason
            for f in families.values()
            if f["status"] != UNAVAILABLE
            for reason in f["reasons"]
        }
        - DESCRIPTIVE_REASONS
    )


# --------------------------------------------------------------------------
# Identite d'une transaction repetee
# --------------------------------------------------------------------------


def _trade_facts(trade: NormalizedTrade) -> tuple:
    """
    Tout ce que la source dit d'une transaction. La reception (heure, lot, rang,
    mode, lecture du multiplicateur) peut differer entre deux envois du meme fait.
    """
    return (
        trade.timestamp_ms,
        trade.price_exact,
        trade.size_exact,
        trade.side,
        trade.is_liquidation,
        None if trade.raw_qty is None else Decimal(trade.raw_qty),
        trade.raw_unit,
        trade.conversion,
        None if trade.contract_size is None else Decimal(trade.contract_size),
        trade.contract_source,
        trade.side_basis,
        trade.self_trade,
        trade.self_trade_raw,
        trade.granularity,
    )


def trade_fingerprint(trade: NormalizedTrade) -> bytes:
    """Empreinte des faits : 1 et 1.0 sont le meme nombre, pas 1 et 1.00001."""
    parts = (
        str(EXACT.normalize(fact)) if isinstance(fact, Decimal) else repr(fact)
        for fact in _trade_facts(trade)
    )
    return hashlib.blake2b("|".join(parts).encode(), digest_size=16).digest()
