"""
trade_analysis/models.py — Modeles de donnees du Live Market Interaction (LMI).

Couche d'observation strictement passive (ADR-0007).
Ces structures decrivent l'etat du marche tel qu'il est observe,
sans jamais influencer une decision de trading.

Quatre dimensions d'observation :
  1. AggressiveFlow   : ce qui s'execute (pression, acceleration, taille)
  2. LiquidityDynamics: ce qui change dans le book (retire vs consomme)
  3. MarketResistance  : reponse du prix a la pression appliquee
  4. PressureField     : synthese des 3 dimensions + classification d'etat
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

# Version du contrat LMI. 2 : sens inconnu separe, liquidite absente = null,
# etat null quand les donnees ne permettent pas de classer. Les valeurs de la
# version 1 reposaient sur des increments pris pour des carnets : elles ne se
# comparent pas a celles de la version 2.
LMI_CONTRACT = "lmi/2"


class MarketStateLabel(Enum):
    """Classification de l'etat structurel du marche."""

    ACCUMULATION = "accumulation"
    DISTRIBUTION = "distribution"
    ABSORPTION_BUY = "absorption_buy"
    ABSORPTION_SELL = "absorption_sell"
    FRAGILITY_UP = "fragility_up"
    FRAGILITY_DOWN = "fragility_down"
    COMPRESSION = "compression"
    EXPANSION = "expansion"
    EXHAUSTION_BUY = "exhaustion_buy"
    EXHAUSTION_SELL = "exhaustion_sell"
    VACUUM_UP = "vacuum_up"
    VACUUM_DOWN = "vacuum_down"
    CONFLICT = "conflict"
    QUIET = "quiet"


def _round(value: Optional[float], digits: int) -> Optional[float]:
    return None if value is None else round(value, digits)


@dataclass
class AggressiveFlow:
    """Flux d'ordres agressifs sur une fenetre temporelle."""

    timestamp_ms: int
    window_ms: int

    buy_volume_usd: float
    sell_volume_usd: float
    buy_count: int
    sell_count: int

    buy_avg_size_usd: float
    sell_avg_size_usd: float
    large_buy_count: int
    large_sell_count: int

    buy_acceleration: float
    sell_acceleration: float

    dominant_side: str  # "buy" | "sell" | "neutral" | "unknown"
    pressure_ratio: Optional[float]  # None si une part du volume est sans sens

    unknown_volume_usd: float = 0.0
    unknown_count: int = 0
    pressure_ratio_min: Optional[float] = None
    pressure_ratio_max: Optional[float] = None

    @property
    def total_volume_usd(self) -> float:
        return self.buy_volume_usd + self.sell_volume_usd + self.unknown_volume_usd

    @property
    def net_flow_usd(self) -> Optional[float]:
        if self.unknown_volume_usd:
            return None
        return self.buy_volume_usd - self.sell_volume_usd

    def as_dict(self) -> dict:
        return {
            "timestamp_ms": self.timestamp_ms,
            "window_ms": self.window_ms,
            "buy_volume_usd": round(self.buy_volume_usd, 2),
            "sell_volume_usd": round(self.sell_volume_usd, 2),
            "buy_count": self.buy_count,
            "sell_count": self.sell_count,
            "buy_avg_size_usd": round(self.buy_avg_size_usd, 2),
            "sell_avg_size_usd": round(self.sell_avg_size_usd, 2),
            "large_buy_count": self.large_buy_count,
            "large_sell_count": self.large_sell_count,
            "buy_acceleration": round(self.buy_acceleration, 4),
            "sell_acceleration": round(self.sell_acceleration, 4),
            "dominant_side": self.dominant_side,
            "pressure_ratio": _round(self.pressure_ratio, 4),
            "unknown_volume_usd": round(self.unknown_volume_usd, 2),
            "unknown_count": self.unknown_count,
            "pressure_ratio_min": _round(self.pressure_ratio_min, 4),
            "pressure_ratio_max": _round(self.pressure_ratio_max, 4),
        }


@dataclass
class LiquidityDynamics:
    """Dynamique de la liquidite entre deux snapshots du book."""

    timestamp_ms: int

    bid_added_usd: float
    bid_removed_usd: float
    ask_added_usd: float
    ask_removed_usd: float

    bid_consumed_usd: float
    ask_consumed_usd: float

    cancellation_rate_bid: Optional[float]  # None si non determinable
    cancellation_rate_ask: Optional[float]

    net_liquidity_change_usd: float
    unknown_consumed_usd: float = 0.0  # executions dont le cote est inconnu

    # Les deux carnets compares : meme marche, meme session, meme epoque.
    identity: tuple = ()
    epoch: int = 0
    version: Optional[int] = None
    previous_version: Optional[int] = None
    previous_timestamp_ms: Optional[int] = None
    # Instant ou la mesure etait calculable : reception du dernier des elements
    # utilises. None si une reception est inconnue.
    available_ms: Optional[int] = None
    conversion: str = ""  # la moins sure des deux conversions
    doubts: tuple[str, ...] = ()  # carnets compares et transactions deduites
    # Une transaction comptee depuis aurait du y etre retranchee. Les montants ne
    # sont pas refaits : c'est la publication qui le dit, dans son verdict.
    incomplete: bool = False

    def as_dict(self) -> dict:
        return {
            "version": self.version,
            "previous_version": self.previous_version,
            "previous_timestamp_ms": self.previous_timestamp_ms,
            "epoch": self.epoch,
            "available_ms": self.available_ms,
            "conversion": self.conversion or "UNKNOWN",
            "doubts": list(self.doubts),
            "timestamp_ms": self.timestamp_ms,
            "bid_added_usd": round(self.bid_added_usd, 2),
            "bid_removed_usd": round(self.bid_removed_usd, 2),
            "ask_added_usd": round(self.ask_added_usd, 2),
            "ask_removed_usd": round(self.ask_removed_usd, 2),
            "bid_consumed_usd": round(self.bid_consumed_usd, 2),
            "ask_consumed_usd": round(self.ask_consumed_usd, 2),
            "cancellation_rate_bid": _round(self.cancellation_rate_bid, 4),
            "cancellation_rate_ask": _round(self.cancellation_rate_ask, 4),
            "net_liquidity_change_usd": round(self.net_liquidity_change_usd, 2),
            "unknown_consumed_usd": round(self.unknown_consumed_usd, 2),
        }


@dataclass
class MarketResistance:
    """Mesure de la resistance du marche a la pression."""

    timestamp_ms: int

    volume_applied_usd: float
    price_displacement_bps: float

    resistance_score: float
    fragility_score: float
    absorption_ratio: float

    def as_dict(self) -> dict:
        return {
            "timestamp_ms": self.timestamp_ms,
            "volume_applied_usd": round(self.volume_applied_usd, 2),
            "price_displacement_bps": round(self.price_displacement_bps, 4),
            "resistance_score": round(self.resistance_score, 2),
            "fragility_score": round(self.fragility_score, 4),
            "absorption_ratio": round(self.absorption_ratio, 4),
        }


@dataclass
class PressureField:
    """Champ de pression du marche — synthese complete du LMI."""

    timestamp_ms: int
    symbol: str
    price: float
    price_change_bps: float

    flow: AggressiveFlow
    liquidity: Optional[LiquidityDynamics]  # None = indisponible, jamais 0
    resistance: MarketResistance

    state: Optional[MarketStateLabel]  # None = non determinable
    state_confidence: Optional[float]
    state_components: dict = field(default_factory=dict)

    # "CURRENT", "FALLBACK" (un carnet plus recent existe, mais il est posterieur
    # a la transaction) ou "UNAVAILABLE", avec l'age de la mesure ou le motif.
    liquidity_status: str = ""
    liquidity_reason: str = ""
    liquidity_age_ms: Optional[int] = None
    # Structure, conversion, causalite et qualification, separees.
    assessment: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "contract": LMI_CONTRACT,
            "timestamp_ms": self.timestamp_ms,
            "symbol": self.symbol,
            "price": self.price,
            "price_change_bps": round(self.price_change_bps, 4),
            "flow": self.flow.as_dict(),
            "liquidity": self.liquidity.as_dict() if self.liquidity else None,
            "liquidity_status": self.liquidity_status,
            "liquidity_reason": self.liquidity_reason,
            "liquidity_age_ms": self.liquidity_age_ms,
            "assessment": self.assessment,
            "resistance": self.resistance.as_dict(),
            "state": self.state.value if self.state else None,
            "state_confidence": _round(self.state_confidence, 4),
            "state_components": self.state_components,
        }
