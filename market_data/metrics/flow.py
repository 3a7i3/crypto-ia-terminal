"""
market_data/metrics/flow.py — Metriques de flux d'ordres (microstructure).

Metriques implementees :
  VolumeSums        : volumes exacts par sens et par marque d'auto-transaction
  DeltaWindow       : delta achats - ventes sur une fenetre glissante
  WindowGrid        : fenetres fixes [debut, fin), vides et partielles comprises
  AbsorptionTracker : candidats « gros volume, prix immobile »
  SweepDetector     : candidats « volume et prix partent vite du meme cote »
  PersistenceTracker: vie des murs du carnet
  FlowSnapshot      : agregat complet pour le replay engine

Regles :
  - un sens inconnu n'est ni un achat ni une vente : il borne le delta ;
  - les sommes sont tenues en decimal exact, les flottants servent a l'affichage ;
  - un detecteur sans seuil explicite est desactive et dit pourquoi, les mesures
    descriptives continuent ;
  - une detection est un CANDIDAT : aucune valeur predictive n'est etablie ;
  - l'heure d'un evenement et l'heure ou on l'a su sont deux champs.
"""

from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Iterable, Optional

from market_data.exact import EXACT
from market_data.models import NormalizedOrderBook, NormalizedTrade

NO_THRESHOLD = "THRESHOLD_NOT_CONFIGURED"
CANDIDATE = "CANDIDATE"
_ZERO = Decimal(0)
_BPS = Decimal(10_000)


def _text(value: Decimal) -> str:
    return format(value, "f")


def _ratio(numerator: Decimal, denominator: Decimal) -> float:
    """Quotient pour l'affichage (contexte decimal ordinaire, 28 chiffres)."""
    return float(numerator / denominator)


def _reaches(price: float, size: float, minimum: float) -> bool:
    """prix x quantite >= seuil, sans laisser un arrondi trancher une egalite."""
    value = price * size
    if abs(value - minimum) > 1e-9 * abs(minimum):
        return value > minimum
    return EXACT.multiply(Decimal(str(price)), Decimal(str(size))) >= Decimal(
        str(minimum)
    )


def _stands_out(index: int, values: list[float], levels: list[tuple]) -> bool:
    """valeur > moyenne + ecart-type ; une quasi-egalite est refaite en exact."""
    mean, stdev = statistics.fmean(values), statistics.stdev(values)
    gap = values[index] - (mean + stdev)
    if abs(gap) > 1e-9 * max(values):
        return gap > 0
    exact = [Fraction(str(p)) * Fraction(str(s)) for _, p, s in levels]
    center = sum(exact) / len(exact)
    variance = sum((v - center) ** 2 for v in exact) / (len(exact) - 1)
    above = exact[index] - center
    return variance == 0 or (above > 0 and above**2 > variance)


def robust_side(buy, sell, unknown) -> str:
    """
    Cote majoritaire, seulement si le volume inconnu ne peut pas le renverser.
    Une egalite connue est "neutral", un doute est "unknown".
    """
    if buy > sell + unknown:
        return "buy"
    if sell > buy + unknown:
        return "sell"
    return "neutral" if not unknown else "unknown"


class VolumeSums:
    """Quantites et notionnels exacts, par sens et par auto-transaction."""

    __slots__ = ("base", "notional", "count")

    def __init__(self) -> None:
        self.base: dict[tuple[str, Optional[bool]], Decimal] = {}
        self.notional: dict[tuple[str, Optional[bool]], Decimal] = {}
        self.count: dict[tuple[str, Optional[bool]], int] = {}

    def add(self, trade: NormalizedTrade, sign: int = 1) -> None:
        """Ajoute (sign=1) ou retire (sign=-1) une transaction convertie."""
        side = trade.side if trade.side in ("buy", "sell") else "unknown"
        key = (side, trade.self_trade)
        size = trade.size_exact
        value = EXACT.multiply(trade.price_exact, size)
        op = EXACT.add if sign > 0 else EXACT.subtract
        self.base[key] = op(self.base.get(key, _ZERO), size)
        self.notional[key] = op(self.notional.get(key, _ZERO), value)
        self.count[key] = self.count.get(key, 0) + sign

    @staticmethod
    def _pick(cells: dict, side: Optional[str], flags: tuple):
        total = 0 if cells and isinstance(next(iter(cells.values())), int) else _ZERO
        for (s, flag), value in cells.items():
            if (side is None or s == side) and flag in flags:
                total = (
                    total + value if isinstance(value, int) else EXACT.add(total, value)
                )
        return total

    def volume(self, side: Optional[str] = None, *, flags=(True, False, None)):
        return self._pick(self.base, side, flags)

    def value(self, side: Optional[str] = None, *, flags=(True, False, None)):
        return self._pick(self.notional, side, flags)

    def trades(self, side: Optional[str] = None) -> int:
        return int(self._pick(self.count, side, (True, False, None)))

    def bounds(self) -> tuple[Decimal, Decimal]:
        """Bornes du delta : tout l'inconnu vendu, puis tout l'inconnu achete."""
        delta = EXACT.subtract(self.volume("buy"), self.volume("sell"))
        unknown = self.volume("unknown")
        return EXACT.subtract(delta, unknown), EXACT.add(delta, unknown)

    def as_dict(self) -> dict:
        low, high = self.bounds()
        return {
            "buy": _text(self.volume("buy")),
            "sell": _text(self.volume("sell")),
            "unknown": _text(self.volume("unknown")),
            "total": _text(self.volume()),
            "delta_min": _text(low),
            "delta_max": _text(high),
            "self_trade": _text(self.volume(flags=(True,))),
            "not_self_trade": _text(self.volume(flags=(False,))),
            "self_trade_unknown": _text(self.volume(flags=(None,))),
            "total_excluding_self_trade": _text(self.volume(flags=(False, None))),
            "notional_buy": _text(self.value("buy")),
            "notional_sell": _text(self.value("sell")),
            "notional_unknown": _text(self.value("unknown")),
            "notional_total": _text(self.value()),
        }


def _measurable(trade: NormalizedTrade) -> bool:
    """Sans heure source ou sans conversion, une transaction reste hors fenetre."""
    return trade.timestamp_ms is not None and trade.size is not None


# ---------------------------------------------------------------------------
# Cumulative Volume Delta (CVD)
# ---------------------------------------------------------------------------


@dataclass
class DeltaWindow:
    """CVD sur une fenetre glissante (t - window_ms, t]."""

    window_ms: int
    _trades: deque = field(default_factory=deque, repr=False)
    _sums: VolumeSums = field(default_factory=VolumeSums, repr=False)

    def update(self, trade: NormalizedTrade) -> None:
        if not _measurable(trade):
            return
        if self._trades and trade.timestamp_ms < self._trades[-1].timestamp_ms:
            # Retardataire : a sa place s'il est encore dans la fenetre.
            if trade.timestamp_ms <= self._trades[-1].timestamp_ms - self.window_ms:
                return
            index = len(self._trades)
            while index and self._trades[index - 1].timestamp_ms > trade.timestamp_ms:
                index -= 1
            self._trades.insert(index, trade)
        else:
            self._trades.append(trade)
        self._sums.add(trade)
        cutoff = self._trades[-1].timestamp_ms - self.window_ms
        while self._trades[0].timestamp_ms <= cutoff:
            self._sums.add(self._trades.popleft(), -1)

    @property
    def sums(self) -> VolumeSums:
        return self._sums

    @property
    def delta(self) -> Optional[float]:
        """Achats - ventes, None si un sens est inconnu (voir delta_bounds)."""
        if self._sums.volume("unknown"):
            return None
        return float(self._sums.bounds()[0])

    @property
    def delta_bounds(self) -> tuple[float, float]:
        low, high = self._sums.bounds()
        return float(low), float(high)

    @property
    def unknown_volume(self) -> float:
        return float(self._sums.volume("unknown"))

    @property
    def buy_volume(self) -> float:
        return float(self._sums.volume("buy"))

    @property
    def sell_volume(self) -> float:
        return float(self._sums.volume("sell"))

    @property
    def total_volume(self) -> float:
        return float(self._sums.volume())

    @property
    def delta_pct(self) -> Optional[float]:
        """Delta en % du volume total."""
        if self._sums.volume("unknown"):
            return None
        total = self._sums.volume()
        return _ratio(self._sums.bounds()[0], total) * 100.0 if total else 0.0

    @property
    def n_trades(self) -> int:
        return len(self._trades)

    @property
    def buy_count(self) -> int:
        return self._sums.trades("buy")

    @property
    def sell_count(self) -> int:
        return self._sums.trades("sell")


class CumulativeDeltaTracker:
    """
    Suit le CVD sur plusieurs fenetres simultanement (1m, 5m, 15m).
    Reinitialise a chaque nouvelle bougie si desired.
    """

    def __init__(
        self,
        windows_ms: Optional[list[int]] = None,
    ) -> None:
        windows_ms = windows_ms or [60_000, 300_000, 900_000]  # 1m, 5m, 15m
        self.windows: dict[int, DeltaWindow] = {
            w: DeltaWindow(window_ms=w) for w in windows_ms
        }
        self.session = VolumeSums()

    def update(self, trade: NormalizedTrade) -> None:
        if not _measurable(trade):
            return
        for w in self.windows.values():
            w.update(trade)
        self.session.add(trade)

    @property
    def session_delta(self) -> Optional[float]:
        """None des qu'un sens est inconnu ; voir ``session.bounds()``."""
        if self.session.volume("unknown"):
            return None
        return float(self.session.bounds()[0])

    def snapshot(self) -> dict[str, Optional[float]]:
        result: dict[str, Optional[float]] = {"session_delta": self.session_delta}
        for ms, w in self.windows.items():
            label = f"{ms // 60_000}m"
            result[f"delta_{label}"] = w.delta
            result[f"delta_pct_{label}"] = w.delta_pct
            result[f"buy_vol_{label}"] = w.buy_volume
            result[f"sell_vol_{label}"] = w.sell_volume
            result[f"unknown_vol_{label}"] = w.unknown_volume
            low, high = w.delta_bounds
            result[f"delta_min_{label}"] = low
            result[f"delta_max_{label}"] = high
        return result

    def reset_session(self) -> None:
        self.session = VolumeSums()


# ---------------------------------------------------------------------------
# Fenetres fixes
# ---------------------------------------------------------------------------


@dataclass
class FlowWindow:
    """
    Mesures descriptives de [start_ms, end_ms).

    Une suite de fenetres vides est resumee en un seul objet (``windows`` > 1).
    ``partial`` : la fenetre a commence avant l'observation ou n'est pas finie.
    """

    start_ms: int
    end_ms: int
    detected_at_ms: Optional[int]  # premier instant ou la fin etait connue
    sums: VolumeSums
    n_trades: int = 0
    windows: int = 1
    partial: bool = False
    partial_reason: str = ""
    open: Optional[Decimal] = None
    high: Optional[Decimal] = None
    low: Optional[Decimal] = None
    close: Optional[Decimal] = None
    last_trade_ms: Optional[int] = None
    coverage: str = ""
    doubts: list[str] = field(default_factory=list)  # transactions de la fenetre

    @property
    def net_move_bps(self) -> Optional[float]:
        """Deplacement signe entre la premiere et la derniere transaction."""
        if not self.open:
            return None
        return _ratio((self.close - self.open) * _BPS, self.open)

    @property
    def excursion_bps(self) -> Optional[float]:
        """Etendue parcourue ; un aller-retour ne vaut pas une immobilite."""
        if not self.open:
            return None
        return _ratio((self.high - self.low) * _BPS, self.open)

    @property
    def dominant_side(self) -> str:
        return robust_side(
            self.sums.value("buy"), self.sums.value("sell"), self.sums.value("unknown")
        )

    def as_dict(self) -> dict:
        def move(value: Optional[float]) -> Optional[float]:
            return None if value is None else round(value, 4)

        return {
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "detected_at_ms": self.detected_at_ms,
            "windows": self.windows,
            "partial": self.partial,
            "partial_reason": self.partial_reason,
            "n_trades": self.n_trades,
            "doubts": self.doubts,
            "coverage": self.coverage,
            "net_move_bps": move(self.net_move_bps),
            "excursion_bps": move(self.excursion_bps),
            "dominant_side": self.dominant_side if self.n_trades else None,
            "volume": self.sums.as_dict() if self.n_trades else None,
        }


class WindowGrid:
    """
    Decoupe le temps en fenetres [k*W, (k+1)*W), alignees sur l'epoque UTC.

    La grille ne depend pas de la premiere transaction : deux passages, ou deux
    demarrages, decoupent le temps au meme endroit.
    """

    def __init__(self, window_ms: int) -> None:
        if window_ms <= 0:
            raise ValueError("WINDOW_REQUIRED")
        self.window_ms = window_ms
        self._current: Optional[FlowWindow] = None

    def update(self, trade: NormalizedTrade) -> list[FlowWindow]:
        """Range la transaction ; rend les fenetres que son heure a closes."""
        ts = trade.timestamp_ms
        if not _measurable(trade):
            return []
        closed: list[FlowWindow] = []
        current = self._current
        if current is not None and ts < current.start_ms:
            return []  # sa fenetre est deja rendue : l'appelant compte le retard
        if current is None or ts >= current.end_ms:
            start = ts - ts % self.window_ms
            if current is not None:
                current.detected_at_ms = ts
                closed.append(current)
                if start > current.end_ms:
                    closed.append(
                        FlowWindow(
                            current.end_ms,
                            start,
                            ts,
                            VolumeSums(),
                            windows=(start - current.end_ms) // self.window_ms,
                        )
                    )
            fresh = FlowWindow(start, start + self.window_ms, None, VolumeSums())
            if current is None and ts > start:
                fresh.partial, fresh.partial_reason = True, "OPEN_AT_START"
            self._current = current = fresh
        price = trade.price_exact
        if current.n_trades == 0:
            current.open = current.high = current.low = price
        current.high = max(current.high, price)
        current.low = min(current.low, price)
        current.close = price
        current.n_trades += 1
        current.last_trade_ms = ts
        current.sums.add(trade)
        return closed

    def flush(self) -> Optional[FlowWindow]:
        """Fin des donnees : rend la fenetre en cours, toujours partielle."""
        current, self._current = self._current, None
        if current is not None:
            current.partial = True
            current.partial_reason = "+".join(
                r for r in (current.partial_reason, "OPEN_AT_END") if r
            )
            current.detected_at_ms = current.last_trade_ms
        return current


# ---------------------------------------------------------------------------
# Absorption
# ---------------------------------------------------------------------------


@dataclass
class AbsorptionEvent:
    timestamp_ms: int  # derniere transaction de la fenetre
    side: str  # cote AGRESSEUR dominant ("buy" | "sell")
    price: float
    volume_absorbed: float  # notionnel agresseur dominant
    price_move_bps: float  # excursion de la fenetre
    absorption_score: (
        float  # volume / |price_move| (plus c'est haut, plus c'est absorbant)
    )
    passive_side: str = ""  # cote du carnet qui a pu absorber ("bid" | "ask")
    net_move_bps: Optional[float] = None
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    detected_at_ms: Optional[int] = None
    qualification: str = CANDIDATE


class AbsorptionTracker:
    """
    Releve les fenetres au volume agresseur eleve et au prix immobile.

    Ce sont des candidats : la fenetre ne prouve pas qu'un acteur passif a
    absorbe le flux. Sans ``min_volume_usd`` le detecteur est desactive et
    seules les fenetres descriptives (``closed_windows``) sont produites.
    """

    def __init__(
        self,
        window_ms: int = 5_000,  # fenetre d'observation (5 secondes)
        min_volume_usd: Optional[float] = None,  # aucun seuil par defaut
        max_price_move_bps: float = 5.0,  # excursion max pour qualifier
    ) -> None:
        self.window_ms = window_ms
        self.min_volume_usd = min_volume_usd
        self.max_price_move_bps = max_price_move_bps
        self.closed_windows: list[FlowWindow] = []  # closes par la derniere mise a jour
        self._grid = WindowGrid(window_ms)

    @property
    def disabled_reason(self) -> str:
        return NO_THRESHOLD if self.min_volume_usd is None else ""

    def update(self, trade: NormalizedTrade) -> Optional[AbsorptionEvent]:
        """
        Ajoute un trade. Retourne un AbsorptionEvent si detecte, None sinon.
        """
        self.closed_windows = self._grid.update(trade)
        return self._evaluate(self.closed_windows[0]) if self.closed_windows else None

    def flush(self) -> Optional[FlowWindow]:
        """Fin des donnees : la fenetre partielle est decrite, jamais qualifiee."""
        return self._grid.flush()

    def _evaluate(self, window: FlowWindow) -> Optional[AbsorptionEvent]:
        if self.min_volume_usd is None or window.partial:
            return None
        side = window.dominant_side
        if side not in ("buy", "sell"):
            return None
        exact = window.sums.value(side)
        # Seuils compares en decimal exact : un arrondi ne change pas la decision.
        moved = EXACT.multiply(EXACT.subtract(window.high, window.low), _BPS)
        allowed = EXACT.multiply(Decimal(str(self.max_price_move_bps)), window.open)
        if exact < Decimal(str(self.min_volume_usd)) or moved > allowed:
            return None
        volume = float(exact)
        excursion = window.excursion_bps
        return AbsorptionEvent(
            timestamp_ms=window.last_trade_ms,
            side=side,
            price=float(window.close),
            volume_absorbed=volume,
            price_move_bps=excursion,
            # max(excursion, 0.1) pour eviter la division par zero
            absorption_score=volume / max(excursion, 0.1),
            passive_side="ask" if side == "buy" else "bid",
            net_move_bps=window.net_move_bps,
            start_ms=window.start_ms,
            end_ms=window.end_ms,
            detected_at_ms=window.detected_at_ms,
        )


# ---------------------------------------------------------------------------
# Sweep Detection
# ---------------------------------------------------------------------------


@dataclass
class SweepEvent:
    timestamp_ms: int
    side: str  # "buy" | "sell" | "non_directional"
    start_price: float
    end_price: float
    price_move_bps: float
    volume_usd: float
    duration_ms: float
    velocity: float  # volume_usd / duration_ms (USD par ms)
    n_trades: int
    detected_at_ms: Optional[int] = None
    qualification: str = CANDIDATE


class SweepDetector:
    """
    Releve les deplacements rapides accompagnes de volume.

    Criteres :
      - volume_usd >= min_volume_usd (obligatoire : sans lui, desactive)
      - price_move_bps >= min_move_bps
      - duree < max_duration_ms

    Le cote n'est donne que si le volume, inconnus compris, et le sens du prix
    disent la meme chose ; sinon le candidat est "non_directional".
    """

    def __init__(
        self,
        min_volume_usd: Optional[float] = None,  # aucun seuil par defaut
        min_move_bps: float = 10.0,
        max_duration_ms: float = 2_000.0,
    ) -> None:
        self.min_volume_usd = min_volume_usd
        self.min_move_bps = min_move_bps
        self.max_duration_ms = max_duration_ms
        self._buffer: deque[NormalizedTrade] = deque()
        self._sums = VolumeSums()

    @property
    def disabled_reason(self) -> str:
        return NO_THRESHOLD if self.min_volume_usd is None else ""

    def update(self, trade: NormalizedTrade) -> Optional[SweepEvent]:
        if self.min_volume_usd is None or not _measurable(trade):
            return None
        if self._buffer and trade.timestamp_ms < self._buffer[-1].timestamp_ms:
            return None
        self._buffer.append(trade)
        self._sums.add(trade)
        # Garder seulement les trades dans la fenetre temporelle
        cutoff = trade.timestamp_ms - self.max_duration_ms
        while self._buffer[0].timestamp_ms <= cutoff:
            self._sums.add(self._buffer.popleft(), -1)

        first = self._buffer[0]
        duration_ms = trade.timestamp_ms - first.timestamp_ms
        if duration_ms <= 0:
            return None

        total = self._sums.value()
        start = first.price_exact
        moved = EXACT.multiply(EXACT.subtract(trade.price_exact, start), _BPS)
        needed = EXACT.multiply(Decimal(str(self.min_move_bps)), start)
        if abs(moved) < needed or total < Decimal(str(self.min_volume_usd)):
            return None
        signed_bps = _ratio(moved, start)
        total_usd = float(total)

        side = robust_side(
            self._sums.value("buy"),
            self._sums.value("sell"),
            self._sums.value("unknown"),
        )
        if side != ("buy" if signed_bps > 0 else "sell"):
            side = "non_directional"
        event = SweepEvent(
            timestamp_ms=trade.timestamp_ms,
            side=side,
            start_price=first.price,
            end_price=trade.price,
            price_move_bps=abs(signed_bps),
            volume_usd=total_usd,
            duration_ms=duration_ms,
            velocity=total_usd / max(duration_ms, 1.0),
            n_trades=len(self._buffer),
            detected_at_ms=trade.timestamp_ms,
        )
        self._buffer.clear()
        self._sums = VolumeSums()
        return event


# ---------------------------------------------------------------------------
# Persistence & Wall Migration
# ---------------------------------------------------------------------------

# Destins possibles d'un mur disparu. Aucun ne nomme une intention.
UNDETERMINED = "undetermined"
WITHDRAWAL_OBSERVED = "withdrawal_observed"  # baisse sans execution observee
EXECUTION_COMPATIBLE = "execution_compatible"
PARTIAL_EXECUTION_COMPATIBLE = "partial_execution_compatible"


@dataclass
class WallSnapshot:
    timestamp_ms: int
    side: str
    price: float
    size_usd: float


@dataclass
class WallLifecycle:
    """Cycle de vie complet d'un mur (apparition, deplacement, disparition)."""

    side: str
    first_seen_ms: int
    last_seen_ms: int
    initial_price: float
    final_price: float
    initial_size_usd: float
    final_size_usd: float
    price_migration_bps: float  # deplacement du mur en bps
    duration_ms: float
    fate: str  # un des destins ci-dessus
    reason: str = ""  # pourquoi le destin est indetermine
    attribution: str = "NOT_DEMONSTRATED"  # qui a agi n'est jamais demontre
    migration_candidate: bool = False
    replenished: float = 0.0  # quantite de base reapparue apres execution
    gaps: int = 0  # disparitions suivies d'un retour
    detected_at_ms: Optional[int] = None
    doubts: list[str] = field(default_factory=list)  # carnets et transactions


@dataclass
class _Wall:
    first: WallSnapshot
    last: WallSnapshot
    size: float  # quantite de base au dernier carnet
    moves: int = 0
    replenished: float = 0.0
    gaps: int = 0
    fills: list[tuple[int, float]] = field(default_factory=list)
    # Renseignes a la disparition
    gone_ms: Optional[int] = None
    size_after: Optional[float] = None
    gone_reason: str = ""
    doubts: set[str] = field(default_factory=set)  # carnets douteux traverses

    def filled(self, after_ms: int, until_ms: int) -> float:
        return sum(q for ts, q in self.fills if after_ms < ts <= until_ms)


class PersistenceTracker:
    """
    Suit les murs de liquidite a travers les snapshots du book.

    Un mur disparu est « en attente » puis ferme apres ``max_gap_ms``. Son destin
    reste indetermine tant que le carnet contigu, la profondeur ou les
    transactions ne permettent pas d'en dire plus. Un mur qui reapparait a un
    prix proche est un deplacement candidat ; deux possibilites = ambigu.

    Usage :
      tracker.on_trade(trade)        (facultatif : sans lui, destin indetermine)
      tracker.update(book_snapshot)  -> list[WallLifecycle] (murs fermes)
    """

    def __init__(
        self,
        min_wall_usd: Optional[float] = None,  # aucun seuil par defaut
        price_tolerance_bps: float = 10.0,  # pour tracker un mur qui migre
        max_gap_ms: int = 30_000,  # si absent > 30s, le mur est ferme
    ) -> None:
        self.min_wall_usd = min_wall_usd
        self.price_tolerance_bps = price_tolerance_bps
        self.max_gap_ms = max_gap_ms
        self._walls: list[_Wall] = []
        self._trades_seen = False
        self._epoch: Optional[int] = None
        self._last_ts: Optional[int] = None

    @property
    def disabled_reason(self) -> str:
        return NO_THRESHOLD if self.min_wall_usd is None else ""

    @property
    def active_wall_count(self) -> int:
        """Murs presents dans le dernier carnet."""
        return sum(1 for w in self._walls if w.gone_ms is None)

    @property
    def pending_wall_count(self) -> int:
        """Murs disparus, dont on attend encore un retour."""
        return sum(1 for w in self._walls if w.gone_ms is not None)

    @property
    def doubts(self) -> set[str]:
        """Doutes des carnets que les murs suivis ont traverses."""
        return set().union(*(w.doubts for w in self._walls))

    def add_doubt(self, reason: str) -> None:
        """Un carnet que les murs suivis auraient du traverser n'a pas ete lu."""
        for wall in self._walls:
            wall.doubts.add(reason)

    @property
    def oldest_wall_ms(self) -> Optional[int]:
        return min((w.first.timestamp_ms for w in self._walls), default=None)

    def on_trade(self, trade: NormalizedTrade) -> None:
        """Execution au prix d'un mur : agresseur oppose, ou sens inconnu."""
        if self.min_wall_usd is None or not _measurable(trade):
            return
        self._trades_seen = True
        for wall in self._walls:
            if wall.last.price != trade.price:
                continue
            if trade.side != ("buy" if wall.last.side == "bid" else "sell"):
                wall.fills.append((trade.timestamp_ms, trade.size))

    def break_sequence(self, ts: Optional[int], reason: str) -> list[WallLifecycle]:
        """Continuite perdue : on ne sait plus rien des murs suivis."""
        walls, self._walls = self._walls, []
        self._epoch = None
        for wall in walls:
            wall.gone_reason = wall.gone_reason or reason
        return [self._lifecycle(w, UNDETERMINED, w.gone_reason, ts) for w in walls]

    def update(
        self,
        book: NormalizedOrderBook,
        doubts: Iterable[str] = (),
    ) -> list[WallLifecycle]:
        """
        Met a jour le tracker avec un nouveau snapshot.
        Retourne les murs qui viennent de fermer.

        ``doubts`` : reserves sur ce carnet. Presence ou absence, il a compte
        pour chaque mur suivi, qui les garde donc jusqu'a sa fermeture.
        """
        if self.min_wall_usd is None:
            return []
        ts = book.timestamp_ms
        if not book.is_usable:
            return self.break_sequence(ts, "SEQUENCE_LOSS")
        if ts is None or (self._last_ts is not None and ts < self._last_ts):
            return []
        closed: list[WallLifecycle] = []
        if self._epoch is not None and book.epoch != self._epoch:
            closed = self.break_sequence(ts, "SEQUENCE_LOSS")
        self._epoch, self._last_ts = book.epoch, ts

        found = self._find_walls(book, ts)
        for side in ("bid", "ask"):
            self._match(side, [f for f in found if f[0].side == side], book, ts)
        if doubts:
            for wall in self._walls:
                wall.doubts.update(doubts)

        kept: list[_Wall] = []
        for wall in self._walls:
            if (
                wall.gone_ms is not None
                and ts - wall.last.timestamp_ms > self.max_gap_ms
            ):
                fate, reason = self._fate(wall, book)
                closed.append(self._lifecycle(wall, fate, reason, ts))
            else:
                kept.append(wall)
        self._walls = kept
        return closed

    def _find_walls(
        self, book: NormalizedOrderBook, ts: int
    ) -> list[tuple[WallSnapshot, float]]:
        """Niveaux au-dessus du seuil et nettement au-dessus des autres."""
        levels = [("bid", p, s) for p, s in book.bids] + [
            ("ask", p, s) for p, s in book.asks
        ]
        if len(levels) < 3:
            return []
        values = [p * s for _, p, s in levels]
        return [
            (WallSnapshot(ts, side, p, v), s)
            for i, ((side, p, s), v) in enumerate(zip(levels, values))
            if _reaches(p, s, self.min_wall_usd) and _stands_out(i, values, levels)
        ]

    def _match(
        self,
        side: str,
        found: list[tuple[WallSnapshot, float]],
        book: NormalizedOrderBook,
        ts: int,
    ) -> None:
        walls = [w for w in self._walls if w.last.side == side]
        by_price = {w.last.price: w for w in walls}
        new, matched = [], set()
        for snap, size in found:
            wall = by_price.get(snap.price)
            if wall is None:
                new.append((snap, size))
                continue
            matched.add(id(wall))
            self._seen_again(wall, snap, size)

        # Prix different : rattacher seulement si le lien est unique des deux cotes.
        lost = [w for w in walls if id(w) not in matched]
        near = [
            [
                j
                for j, (snap, _) in enumerate(new)
                if self._is_near(w.last.price, snap.price)
            ]
            for w in lost
        ]
        taken = set()
        for i, wall in enumerate(lost):
            rivals = {k for k, js in enumerate(near) if set(js) & set(near[i])}
            if len(near[i]) == 1 and rivals == {i}:
                snap, size = new[near[i][0]]
                taken.add(near[i][0])
                wall.moves += 1
                wall.fills = []
                wall.last, wall.size = snap, size
                wall.gone_ms, wall.size_after, wall.gone_reason = None, None, ""
                continue
            if near[i]:
                wall.gone_reason = "AMBIGUOUS_MATCH"
            if wall.gone_ms is None:
                self._mark_gone(wall, book, ts)
        for j, (snap, size) in enumerate(new):
            if j not in taken:
                self._walls.append(_Wall(first=snap, last=snap, size=size))

    def _is_near(self, old: float, new: float) -> bool:
        return abs(new - old) / old * 10_000.0 <= self.price_tolerance_bps

    @staticmethod
    def _seen_again(wall: _Wall, snap: WallSnapshot, size: float) -> None:
        if wall.gone_ms is not None:
            wall.gaps += 1
            wall.gone_ms, wall.size_after, wall.gone_reason = None, None, ""
        filled = wall.filled(wall.last.timestamp_ms, snap.timestamp_ms)
        if filled:
            wall.replenished += max(0.0, size - (wall.size - filled))
        # Une execution posterieure a ce carnet sert a l'intervalle suivant.
        wall.fills = [f for f in wall.fills if f[0] > snap.timestamp_ms]
        wall.last, wall.size = snap, size

    @staticmethod
    def _mark_gone(wall: _Wall, book: NormalizedOrderBook, ts: int) -> None:
        """Note ce que le carnet montre a la disparition ; ne conclut pas."""
        wall.gone_ms = ts
        levels = book.bids if wall.last.side == "bid" else book.asks
        prices = [p for p, _ in levels]
        price = wall.last.price
        visible = bool(prices) and (
            price >= min(prices) if wall.last.side == "bid" else price <= max(prices)
        )
        wall.size_after = dict(levels).get(price, 0.0) if visible else None
        if wall.gone_reason:
            return
        if book.status != "VALID":
            wall.gone_reason = "CONTINUITY_NOT_ATTESTED"
        elif not visible:
            wall.gone_reason = "INSUFFICIENT_DEPTH"

    def _fate(self, wall: _Wall, book: NormalizedOrderBook) -> tuple[str, str]:
        """
        Destin evalue a la fermeture : les transactions arrivees apres le carnet
        qui montrait la disparition sont alors connues.
        """
        if wall.gone_reason:
            return UNDETERMINED, wall.gone_reason
        if not self._trades_seen:
            return UNDETERMINED, "NO_TRADE_FEED"
        removed = wall.size - wall.size_after
        filled = wall.filled(wall.last.timestamp_ms, wall.gone_ms)
        if removed <= 0:
            return UNDETERMINED, "LEVEL_STILL_PRESENT"
        if filled == 0:
            return WITHDRAWAL_OBSERVED, ""
        # Tolerance d'arrondi flottant sur des quantites deja converties.
        if filled >= removed * (1 - 1e-9):
            return EXECUTION_COMPATIBLE, ""
        return PARTIAL_EXECUTION_COMPATIBLE, ""

    @staticmethod
    def _lifecycle(
        wall: _Wall, fate: str, reason: str, ts: Optional[int]
    ) -> WallLifecycle:
        first, last = wall.first, wall.last
        return WallLifecycle(
            side=first.side,
            first_seen_ms=first.timestamp_ms,
            last_seen_ms=last.timestamp_ms,
            initial_price=first.price,
            final_price=last.price,
            initial_size_usd=first.size_usd,
            final_size_usd=last.size_usd,
            price_migration_bps=abs(last.price - first.price) / first.price * 10_000.0,
            duration_ms=float(last.timestamp_ms - first.timestamp_ms),
            fate=fate,
            reason=reason,
            migration_candidate=wall.moves > 0,
            replenished=wall.replenished,
            gaps=wall.gaps,
            detected_at_ms=ts,
            doubts=sorted(wall.doubts),
        )


# ---------------------------------------------------------------------------
# Agregat complet (pour le replay engine)
# ---------------------------------------------------------------------------


@dataclass
class FlowSnapshot:
    """Etat complet des metriques de flux a un instant T."""

    timestamp_ms: int
    symbol: str
    # CVD
    delta_1m: Optional[float]
    delta_5m: Optional[float]
    delta_pct_1m: Optional[float]
    # Imbalance book
    book_imbalance: Optional[float]
    book_pressure_imbalance: Optional[float]
    spread_bps: Optional[float]
    # Evenements recents
    last_absorption: Optional[AbsorptionEvent]
    last_sweep: Optional[SweepEvent]
    active_wall_count: Optional[int]
    # Identite, provenance et limites
    exchange: str = ""
    product_type: str = ""
    quote: str = ""
    session_id: str = ""
    volume_1m: Optional[dict] = None
    volume_5m: Optional[dict] = None
    pending_wall_count: Optional[int] = None
    book_status: str = ""
    book_age_ms: Optional[int] = None
    coverage: Optional[dict] = None
    windows: list[FlowWindow] = field(default_factory=list)
    wall_closures: list[WallLifecycle] = field(default_factory=list)
    detectors: dict = field(default_factory=dict)
    side_basis: str = ""
    quality_flags: list[str] = field(default_factory=list)
    reservations: list[str] = field(default_factory=list)
    wall_status: str = ""  # "OBSERVED", ou pourquoi les murs valent None
    book_version: Optional[int] = None
    book_epoch: Optional[int] = None
    book_timestamp_ms: Optional[int] = None
    replay_mode: str = ""
    # Validite structurelle, conversion, causalite et qualification, separees.
    assessment: Optional[dict] = None

    @property
    def qualified(self) -> bool:
        """
        Faux des qu'une anomalie connue touche les mesures publiees, que l'ordre
        de connaissance n'est pas atteste, ou que rien n'a ete evalue. Les fenetres
        et les murs fermes livres comptent : ce verdict est celui du lot, et depend
        donc de la cadence. Celui des mesures du moment est ``assessment["cut"]``.
        """
        if not self.assessment or not self.assessment.get("scope"):
            return False
        return self.assessment["scientific"] == "QUALIFIED_WITH_RESERVATIONS"

    def as_dict(self) -> dict:
        def r(value: Optional[float], digits: int) -> Optional[float]:
            return None if value is None else round(value, digits)

        d = {
            "timestamp_ms": self.timestamp_ms,
            "symbol": self.symbol,
            "exchange": self.exchange,
            "product_type": self.product_type,
            "quote": self.quote,
            "session_id": self.session_id,
            "delta_1m": r(self.delta_1m, 4),
            "delta_5m": r(self.delta_5m, 4),
            "delta_pct_1m": r(self.delta_pct_1m, 2),
            "volume_1m": self.volume_1m,
            "volume_5m": self.volume_5m,
            "side_basis": self.side_basis,
            "book_imbalance": r(self.book_imbalance, 4),
            "book_pressure_imbalance": r(self.book_pressure_imbalance, 4),
            "spread_bps": r(self.spread_bps, 4),
            "book_status": self.book_status,
            "book_age_ms": self.book_age_ms,
            "book_timestamp_ms": self.book_timestamp_ms,
            "book_version": self.book_version,
            "book_epoch": self.book_epoch,
            "wall_status": self.wall_status,
            "active_wall_count": self.active_wall_count,
            "pending_wall_count": self.pending_wall_count,
            "coverage": self.coverage,
            "windows": [w.as_dict() for w in self.windows],
            "wall_closures": [vars(w) for w in self.wall_closures],
            "detectors": self.detectors,
            "qualified": self.qualified,
            "quality_flags": self.quality_flags,
            "reservations": self.reservations,
            "replay_mode": self.replay_mode,
            "assessment": self.assessment,
        }
        if self.last_absorption:
            d["absorption_score"] = round(self.last_absorption.absorption_score, 2)
            d["absorption_side"] = self.last_absorption.side
            d["absorption"] = vars(self.last_absorption)
        if self.last_sweep:
            d["sweep_velocity"] = round(self.last_sweep.velocity, 2)
            d["sweep_side"] = self.last_sweep.side
            d["sweep"] = vars(self.last_sweep)
        return d
