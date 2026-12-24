"""
market_data/connectors/mexc_book.py — Reconstruction du carnet MEXC Futures.

Machine a etats pure : ni reseau, ni horloge. Elle recoit l'instantane REST et
les increments ``push.depth``, et dit a chaque message ce qu'il en est.

Protocole (MEXC, « incremental order book maintenance mechanism ») :
  - un increment porte des quantites absolues ; 0 supprime le niveau ;
  - les versions se suivent sans trou depuis l'instantane.

Sur les messages observes, un increment couvre l'intervalle [begin, end] et
``version`` vaut ``end`` ; ``begin`` suit le ``end`` precedent. Le controle porte
donc sur begin/end : comparer ``version`` a la precedente + 1 signalerait de
faux trous des qu'un message couvre plusieurs versions.

Un niveau est [prix, contrats, nombre d'ordres]. La page MEXC du canal depth
annonce les deux dernieres colonnes dans l'autre ordre ; les executions
observees prouvent l'ordre retenu ici. Garde-fou : il ne peut pas y avoir plus
d'ordres que de contrats, sinon le carnet est bloque.
"""

from __future__ import annotations

import heapq
import json
import math
from collections import OrderedDict, deque
from typing import Optional

from market_data.exact import LossyFloat, exact_decimal, to_float

SNAPSHOT_LIMIT = 1000
MAX_BUFFER = 2000
_REMEMBERED = 256

# Issue d'un message
APPLIED = "APPLIED"  # le carnet a change de version
DUPLICATE = "DUPLICATE"  # deja applique : rien ne change, rien n'est publie
BUFFERED = "BUFFERED"  # conserve en attendant un instantane
BLOCKED = "BLOCKED"  # ce message vient de rompre la continuite

VALID = "VALID"


class LevelRefusal(ValueError):
    """Niveau de carnet illisible ou contraire au format prouve."""


def _number(value: object) -> float:
    if isinstance(value, bool):
        raise LevelRefusal("MALFORMED_LEVEL")
    if isinstance(value, float) or (isinstance(value, int) and abs(value) < 2**53):
        number = float(value)
    else:
        exact = exact_decimal(value)
        if exact is None:
            raise LevelRefusal("MALFORMED_LEVEL")
        number = to_float(exact)
    if not math.isfinite(number) or number < 0:
        raise LevelRefusal("MALFORMED_LEVEL")
    return number


def parse_levels(levels: object) -> list[tuple[float, float]]:
    """
    [(prix, contrats)] ; leve LevelRefusal au premier niveau douteux.

    Un prix que le flottant ne redonne pas pourrait se confondre avec un prix
    voisin : le carnet est refuse. Une quantite arrondie reste, marquee
    ``LossyFloat``.
    """
    if not isinstance(levels, list):
        raise LevelRefusal("MALFORMED_LEVEL")
    out = []
    prices = set()
    for level in levels:
        if not isinstance(level, (list, tuple)) or len(level) < 3:
            raise LevelRefusal("MALFORMED_LEVEL")
        price, contracts, orders = (_number(v) for v in level[:3])
        if price == 0:
            raise LevelRefusal("MALFORMED_LEVEL")
        if orders > contracts:
            raise LevelRefusal("COLUMN_ORDER_VIOLATION")
        if isinstance(price, LossyFloat):
            raise LevelRefusal("PRICE_PRECISION_LOSS")
        if price in prices:
            raise LevelRefusal("PRICE_COLLISION")
        prices.add(price)
        out.append((price, contracts))
    return out


def _version(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise LevelRefusal("MALFORMED_VERSION")
    return value


class MexcDepthBook:
    """Carnet d'un symbole : bloque des qu'un doute existe, repart d'un instantane."""

    def __init__(
        self, *, snapshot_limit: int = SNAPSHOT_LIMIT, max_buffer: int = MAX_BUFFER
    ) -> None:
        self.snapshot_limit = snapshot_limit
        self.max_buffer = max_buffer
        self.status = "WAITING_SNAPSHOT"
        self.version: Optional[int] = None
        self.first_version: Optional[int] = None
        self.source_ms: Optional[int] = None
        self.epoch = 0
        self.breaks = 0
        self._bids: dict[float, float] = {}
        self._asks: dict[float, float] = {}
        self._floor = 0.0  # en deca, la profondeur n'est pas garantie
        self._ceiling = math.inf
        self._buffer: deque[dict] = deque()
        self._seen: OrderedDict[tuple[int, int], str] = OrderedDict()

    @property
    def is_valid(self) -> bool:
        return self.status == VALID

    def block(self, reason: str, *keep: dict) -> str:
        """Invalide le carnet ; ``keep`` garde les messages encore utiles."""
        self.status = reason
        self.breaks += 1
        self._bids, self._asks = {}, {}
        self._buffer = deque(keep)
        self._seen.clear()
        return BLOCKED

    # ------------------------------------------------------------------

    def on_snapshot(self, data: dict) -> bool:
        """Installe un instantane puis rejoue les increments en attente."""
        try:
            version = _version(data.get("version"))
            bids = dict(parse_levels(data.get("bids")))
            asks = dict(parse_levels(data.get("asks")))
        except LevelRefusal as exc:
            self.block(str(exc), *self._buffer)
            return False
        self._bids = {p: q for p, q in bids.items() if q}
        self._asks = {p: q for p, q in asks.items() if q}
        self._floor = min(bids) if len(bids) >= self.snapshot_limit else 0.0
        self._ceiling = max(asks) if len(asks) >= self.snapshot_limit else math.inf
        self.version = self.first_version = version
        self.source_ms = source_time_ms(data.get("timestamp"))
        self._seen.clear()
        self.status = VALID
        self.epoch += 1
        if self._is_crossed():
            self.block("CROSSED")
            return False
        pending, self._buffer = self._buffer, deque()
        while pending:
            message = pending.popleft()
            if self.on_increment(message) == BLOCKED:
                self._buffer.extend(pending)
                return False
        return True

    def on_increment(self, data: dict) -> str:
        if not self.is_valid:
            if len(self._buffer) >= self.max_buffer:
                # Le debut est perdu : garder la suite contigue la plus recente.
                self._buffer.clear()
            self._buffer.append(data)
            return BUFFERED
        try:
            last = _version(data.get("end", data.get("version")))
            first = _version(data.get("begin", last))
            if first > last:
                raise LevelRefusal("MALFORMED_VERSION")
            bids = parse_levels(data.get("bids", []))
            asks = parse_levels(data.get("asks", []))
        except LevelRefusal as exc:
            return self.block(str(exc))
        assert self.version is not None
        content = json.dumps([data.get("bids"), data.get("asks")], default=str)
        if last <= self.version:
            known = self._seen.get((first, last))
            if known is not None and known != content:
                return self.block("VERSION_CONFLICT")
            return DUPLICATE
        if first > self.version + 1:
            return self.block("VERSION_GAP", data)
        for side, levels in ((self._bids, bids), (self._asks, asks)):
            for price, contracts in levels:
                if contracts:
                    side[price] = contracts
                else:
                    side.pop(price, None)
        self.first_version, self.version = first, last
        self.source_ms = source_time_ms(data.get("cts", data.get("timestamp")))
        self._seen[(first, last)] = content
        if len(self._seen) > _REMEMBERED:
            self._seen.popitem(last=False)
        if self._is_crossed():
            return self.block("CROSSED")
        return APPLIED

    # ------------------------------------------------------------------

    def _is_crossed(self) -> bool:
        return bool(self._bids and self._asks and max(self._bids) >= min(self._asks))

    def top(
        self, depth: int
    ) -> tuple[list[tuple[float, float]], list[tuple[float, float]], bool]:
        """
        (bids, asks, suffisant), en contrats. ``suffisant`` est faux si la
        profondeur garantie ne couvre plus la demande : un instantane tronque ne
        dit rien des niveaux situes au-dela de son bord.
        """
        bids = heapq.nlargest(
            depth, (i for i in self._bids.items() if i[0] >= self._floor)
        )
        asks = heapq.nsmallest(
            depth, (i for i in self._asks.items() if i[0] <= self._ceiling)
        )
        enough = (
            bool(bids)
            and bool(asks)
            and (len(bids) >= depth or self._floor == 0.0)
            and (len(asks) >= depth or self._ceiling == math.inf)
        )
        return bids, asks, enough


def source_time_ms(value: object) -> Optional[int]:
    """Heure source en ms, None si absente ou invraisemblable."""
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value >= 1_000_000_000_000:
        return value
    if value >= 1_000_000_000:  # secondes
        return value * 1000
    return None
