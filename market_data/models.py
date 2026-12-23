"""
market_data/models.py — Modeles de donnees normalises multi-exchange.

Toutes les donnees brutes de Binance, Hyperliquid et MEXC sont converties
vers ces structures avant d'entrer dans le systeme.

Principe : un seul modele, n sources.

NormalizedTrade         : un echange (tape) sur n'importe quel exchange
NormalizedOrderBook     : snapshot/update du book a un instant T
NormalizedLiquidityEvent: liquidation ou sweep detecte
NormalizedCandle        : chandelle OHLCV avec volumes directionnels
MarketEvent             : enveloppe unifiee pour le stream
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal, Optional, Union


# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

Exchange = Literal["binance", "hyperliquid", "mexc"]
EventType = Literal["trade", "orderbook", "candle", "liquidity", "coverage"]

# Version du format JSONL. Une ligne sans ``schema_version`` est de version 1 :
# l'ancien connecteur y avait deja confondu "vente" et "sens inconnu", ces
# lignes restent lisibles mais ne sont jamais qualifiees.
SCHEMA_VERSION = 2

COVERAGE_KINDS = (
    "CONNECTED",
    "SUBSCRIBED",
    "SUBSCRIPTION_FAILED",
    "ALIVE",
    "BOOK_SYNCED",
    "BOOK_BROKEN",
    "LOSS",
    "DISCONNECTED",
)

BUY, SELL, UNKNOWN_SIDE = "buy", "sell", "unknown"


def market_identity(item: object) -> tuple:
    """Place, symbole, produit, cotation, reglement et session d'une donnee."""
    return (
        item.exchange,
        item.symbol,
        item.product_type,
        item.quote,
        item.settle,
        item.session_id,
    )


def normalize_side(value: object) -> str:
    """Seuls "buy" et "sell" sont des sens connus ; tout le reste est inconnu."""
    return value if value in (BUY, SELL) else UNKNOWN_SIDE


# ---------------------------------------------------------------------------
# Structures de base
# ---------------------------------------------------------------------------


@dataclass(slots=True)  # jusqu'a 60 000 gardees par fenetre de 5 minutes
class NormalizedTrade:
    """
    Un echange (tape) sur le marche.
    side = cote du TAKER (celui qui traverse le book), ou "unknown".

    Une valeur inconnue vaut ``None`` (ou "unknown"), jamais 0 ni un cote par
    defaut. ``timestamp_ms`` est l'heure de l'evenement chez la source ; elle
    n'est jamais remplacee par l'horloge locale.
    """

    exchange: str
    symbol: str  # format unifie "BTCUSDT"
    timestamp_ms: Optional[int]  # UTC epoch ms, None si la source ne le donne pas
    price: float
    size: Optional[float]  # quantite en base asset, None si conversion refusee
    side: str  # "buy" | "sell" | "unknown"
    trade_id: str = ""  # identifiant natif, "" si absent (jamais fabrique)
    is_liquidation: bool = False
    raw: dict = field(default_factory=dict, compare=False, repr=False)

    # Quantite native et conversion
    raw_qty: Optional[str] = None  # texte decimal, dans l'unite de la source
    raw_unit: str = ""  # "contracts" | "base" | ""
    conversion: str = ""  # "OK" | "DEGRADED" | "REFUSED:<motif>" | ""
    contract_size: Optional[str] = None
    contract_source: str = ""
    contract_fetched_at_ms: Optional[int] = None

    # Identite du marche (cle d'isolation avec exchange et symbol)
    product_type: str = ""  # "linear" | "inverse" | "" (inconnu)
    quote: str = ""
    settle: str = ""
    session_id: str = ""

    # Provenance
    side_basis: str = ""  # "ATTESTED" | "UNATTESTED" | "" (inconnu)
    self_trade: Optional[bool] = None
    self_trade_raw: Optional[str] = None
    granularity: str = "unknown"  # "individual" | "aggregated" | "unknown"
    subscription_mode: str = ""
    received_ms: Optional[int] = None  # horloge locale de reception
    batch_seq: Optional[int] = None  # numero du message recu
    batch_index: Optional[int] = None  # rang d'origine dans le message
    order_flag: str = ""  # "ID_TIME_DISAGREE" si l'identifiant contredit l'heure

    # Texte decimal exact, None si le flottant est la seule valeur connue
    price_text: Optional[str] = None
    size_text: Optional[str] = None

    @property
    def price_exact(self) -> Decimal:
        return Decimal(self.price_text or str(self.price))

    @property
    def size_exact(self) -> Optional[Decimal]:
        return None if self.size is None else Decimal(self.size_text or str(self.size))

    @property
    def value_usd(self) -> Optional[float]:
        return None if self.size is None else self.price * self.size

    @property
    def signed_size(self) -> Optional[float]:
        """Positif pour buy, negatif pour sell, None si sens ou taille inconnus."""
        if self.size is None or self.side not in (BUY, SELL):
            return None
        return self.size if self.side == BUY else -self.size


@dataclass
class OrderBookLevel:
    """Un niveau du carnet d'ordres."""

    price: float
    size: float


@dataclass
class NormalizedOrderBook:
    """
    Snapshot du carnet d'ordres a un instant T.

    bids : [(price, size), ...] tries par prix DECROISSANT (meilleur bid en premier)
    asks : [(price, size), ...] tries par prix CROISSANT (meilleur ask en premier)
    is_snapshot : True pour snapshot complet, False pour update partiel
    status      : "VALID" si la continuite est controlee par le connecteur,
                  "UNATTESTED" si elle n'est pas connue, sinon motif de blocage
    """

    exchange: str
    symbol: str
    timestamp_ms: Optional[int]
    bids: list[tuple[float, float]]  # (price, size) desc
    asks: list[tuple[float, float]]  # (price, size) asc
    sequence: int = 0
    is_snapshot: bool = True
    status: str = "UNATTESTED"
    first_version: Optional[int] = None
    last_version: Optional[int] = None
    epoch: int = 0  # change a chaque resynchronisation ; 0 = inconnu
    guaranteed_levels: Optional[int] = None  # profondeur garantie, cote le plus court
    received_ms: Optional[int] = None
    product_type: str = ""
    quote: str = ""
    settle: str = ""
    session_id: str = ""

    # Unites et precision, independantes de ``status`` qui ne parle que de la
    # continuite. "" = inconnu, jamais "OK".
    conversion: str = ""  # "OK" | "DEGRADED" | "REFUSED:<motif>" | ""
    contract_size: Optional[str] = None
    contract_source: str = ""
    contract_fetched_at_ms: Optional[int] = None
    precision: str = ""  # "EXACT" | "LOSSY" | ""

    @property
    def is_usable(self) -> bool:
        """Un increment ou un carnet bloque ne sert a aucun calcul."""
        return self.is_snapshot and self.status in ("VALID", "UNATTESTED")

    @property
    def best_bid(self) -> Optional[float]:
        return self.bids[0][0] if self.bids else None

    @property
    def best_ask(self) -> Optional[float]:
        return self.asks[0][0] if self.asks else None

    @property
    def mid_price(self) -> Optional[float]:
        if self.best_bid and self.best_ask:
            return (self.best_bid + self.best_ask) / 2.0
        return None

    @property
    def spread(self) -> Optional[float]:
        if self.best_bid and self.best_ask:
            return self.best_ask - self.best_bid
        return None

    @property
    def spread_bps(self) -> Optional[float]:
        if self.best_bid and self.best_ask and self.best_bid > 0:
            return (self.best_ask - self.best_bid) / self.best_bid * 10_000.0
        return None

    def bid_depth(self, levels: int = 5) -> float:
        """Volume total en USDT sur les N premiers niveaux bid."""
        return sum(p * s for p, s in self.bids[:levels])

    def ask_depth(self, levels: int = 5) -> float:
        """Volume total en USDT sur les N premiers niveaux ask."""
        return sum(p * s for p, s in self.asks[:levels])

    def imbalance(self, levels: int = 5) -> Optional[float]:
        """
        Desequilibre entre bids et asks.
        Range [-1, +1] : +1 = full buy pressure, -1 = full sell pressure.
        None si un cote manque : l'absence n'est pas un equilibre.
        """
        if not self.bids or not self.asks:
            return None
        b = self.bid_depth(levels)
        a = self.ask_depth(levels)
        total = b + a
        if total == 0:
            return None
        return (b - a) / total

    def walls(
        self, min_size_usd: float = 100_000.0
    ) -> dict[str, list[tuple[float, float]]]:
        """
        Retourne les niveaux dont le volume depasse min_size_usd (murs de liquidite).
        {"bids": [(price, size_usd), ...], "asks": [...]}
        """
        bid_walls = [(p, p * s) for p, s in self.bids if p * s >= min_size_usd]
        ask_walls = [(p, p * s) for p, s in self.asks if p * s >= min_size_usd]
        return {"bids": bid_walls, "asks": ask_walls}


@dataclass
class NormalizedLiquidityEvent:
    """
    Evenement de liquidite exceptionnel : liquidation forcee, sweep, gros ordre.
    Ces evenements sont des signaux de comportement fort.
    """

    exchange: str
    symbol: str
    timestamp_ms: int
    event_type: str  # "liquidation" | "sweep" | "large_order"
    side: str  # "buy" | "sell" (direction du trade liquidant)
    price: float
    size: float  # quantite base asset
    value_usd: float = 0.0
    raw: dict = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.value_usd == 0.0:
            self.value_usd = self.price * self.size


@dataclass
class NormalizedCandle:
    """
    Chandelle OHLCV avec volumes directionnels si disponibles.
    buy_volume / sell_volume = repartition taker (CVD par candle), None si la
    source ne la fournit pas. is_closed : True seulement avec une preuve
    temporelle, None sinon.
    """

    exchange: str
    symbol: str
    timestamp_ms: int  # open time UTC ms
    timeframe: str  # "1m" | "5m" | "15m" | "1h" | "4h" | "1d"
    open: float
    high: float
    low: float
    close: float
    volume: Optional[float]  # volume total base asset, None si non convertible
    buy_volume: Optional[float] = None  # taker buy volume (si dispo)
    sell_volume: Optional[float] = None
    trade_count: int = 0
    is_closed: Optional[bool] = None
    raw_volume: Optional[str] = None  # quantite native (texte decimal)
    raw_unit: str = ""
    conversion: str = ""

    @property
    def delta(self) -> Optional[float]:
        """CVD de la candle : buy_volume - sell_volume, None si inconnu."""
        if self.buy_volume is None or self.sell_volume is None:
            return None
        return self.buy_volume - self.sell_volume

    @property
    def delta_pct(self) -> Optional[float]:
        """Delta en % du volume total."""
        if self.volume == 0:
            return 0.0
        if self.volume is None or self.delta is None:
            return None
        return self.delta / self.volume * 100.0

    @property
    def body_pct(self) -> float:
        """Taille du corps en % du range HL."""
        hl = self.high - self.low
        if hl == 0:
            return 0.0
        return abs(self.close - self.open) / hl * 100.0

    @property
    def is_bullish(self) -> bool:
        return self.close >= self.open


@dataclass
class NormalizedCoverage:
    """
    Fait de collecte, distinct des faits de marche.

    kind :
      CONNECTED            connexion ouverte
      SUBSCRIBED           abonnement confirme par la source
      SUBSCRIPTION_FAILED  abonnement refuse par la source
      ALIVE                reponse au ping : la connexion vit, rien de plus
      BOOK_SYNCED          carnet complet et contigu
      BOOK_BROKEN          carnet bloque (reason)
      LOSS                 perte demontree (reason)
      DISCONNECTED         connexion fermee (reason)

    Aucun de ces faits ne certifie que la source a tout envoye.
    """

    exchange: str
    symbol: str
    timestamp_ms: Optional[int]
    kind: str
    channel: str = ""  # "trade" | "orderbook"
    reason: str = ""
    received_ms: Optional[int] = None
    product_type: str = ""
    quote: str = ""
    settle: str = ""
    session_id: str = ""


# ---------------------------------------------------------------------------
# Enveloppe unifiee pour le stream
# ---------------------------------------------------------------------------

MarketData = Union[
    NormalizedTrade,
    NormalizedOrderBook,
    NormalizedLiquidityEvent,
    NormalizedCandle,
    NormalizedCoverage,
]


@dataclass
class MarketEvent:
    """
    Enveloppe unifiee pour le stream multi-exchange.
    Permet de traiter tous les types d'evenements dans une seule file.
    """

    event_type: EventType
    exchange: str
    symbol: str
    timestamp_ms: Optional[int]
    data: MarketData

    @classmethod
    def from_trade(cls, trade: NormalizedTrade) -> "MarketEvent":
        return cls("trade", trade.exchange, trade.symbol, trade.timestamp_ms, trade)

    @classmethod
    def from_orderbook(cls, book: NormalizedOrderBook) -> "MarketEvent":
        return cls("orderbook", book.exchange, book.symbol, book.timestamp_ms, book)

    @classmethod
    def from_candle(cls, candle: NormalizedCandle) -> "MarketEvent":
        return cls(
            "candle", candle.exchange, candle.symbol, candle.timestamp_ms, candle
        )

    @classmethod
    def from_liquidity(cls, event: NormalizedLiquidityEvent) -> "MarketEvent":
        return cls("liquidity", event.exchange, event.symbol, event.timestamp_ms, event)

    @classmethod
    def from_coverage(cls, fact: NormalizedCoverage) -> "MarketEvent":
        return cls("coverage", fact.exchange, fact.symbol, fact.timestamp_ms, fact)

    def as_dict(self) -> dict:
        """Serialisation pour stockage JSONL."""
        import dataclasses

        base = {
            "schema_version": SCHEMA_VERSION,
            "event_type": self.event_type,
            "exchange": self.exchange,
            "symbol": self.symbol,
            "timestamp_ms": self.timestamp_ms,
        }
        d = dataclasses.asdict(self.data)
        d.pop("raw", None)
        base["data"] = d
        return base
