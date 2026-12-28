"""Carnet local d'un contrat, tenu à jour par les messages d'un exchange, et relevé une fois par seconde.

Un numéro manquant rend le carnet inutilisable jusqu'à la prochaine photo complète : il est alors fermé, jamais deviné.
Au-delà de la profondeur publiée, la quantité est inconnue : aucune tranche n'est écrite, et elle ne vaut pas zéro.
"""

from __future__ import annotations

from observability.market_tape.orders import ceil_of, floor_of

SLICES = 40  # tranches gardées de chaque côté du milieu
CROSSED_FRAMES = 3  # relevés de suite où l'achat dépasse la vente avant de tout reprendre


class Gap(Exception):
    """Suite de messages rompue ; le texte est la raison écrite dans l'historique."""


class Depth:
    """``bids`` et ``asks`` : prix de l'exchange → quantité de crypto. ``last`` : dernier numéro appliqué."""

    def __init__(self, unit: float, per: int = 1):
        self.unit, self.per = unit, per
        self.clear()

    def clear(self) -> None:
        self.bids: dict[float, float] = {}
        self.asks: dict[float, float] = {}
        self.last: int | None = None
        self.low = self.high = 0.0  # prix extrêmes de la photo : au-delà, le carnet n'est pas connu en entier
        self.fixed_reach = False
        self.best: tuple[float, float, float, float] | None = None
        self.source_ms, self.push, self.changes, self.crossed = 0, 0.0, 0, 0
        self.heard_ms: int | None = None  # heure de la machine quand le dernier message a été lu

    @property
    def ready(self) -> bool:
        return self.last is not None

    def load(self, bids, asks, last: int, source_ms: int, fixed_reach: bool = False) -> None:
        """Photo complète. ``fixed_reach`` : les messages suivants ne complètent pas le carnet plus loin que la photo.

        Rechargée sur un carnet encore ouvert, elle compte dans la pression comme un message ; après une coupure, non."""
        push, changes, before = self.push, self.changes, self.best if self.ready else None
        self.clear()
        self.bids = {price: size for price, size in bids if size > 0}
        self.asks = {price: size for price, size in asks if size > 0}
        if not self.bids or not self.asks:
            self.clear()
            raise Gap("photo vide")
        self.last, self.source_ms, self.fixed_reach = last, source_ms, fixed_reach
        self.push, self.changes = push, changes
        self.low, self.high = min(self.bids), max(self.asks)
        self.best = self._top()
        if before is not None:
            self.push += pressure(before, self.best)

    def _top(self) -> tuple[float, float, float, float] | None:
        if not self.bids or not self.asks:
            return None
        bid, ask = max(self.bids), min(self.asks)
        return bid, self.bids[bid], ask, self.asks[ask]

    def apply(self, bids, asks, last: int, source_ms: int) -> None:
        """Quantités absolues ; zéro retire le prix."""
        for side, rows in ((self.bids, bids), (self.asks, asks)):
            for price, size in rows:
                if size > 0:
                    side[price] = size
                else:
                    side.pop(price, None)
        self.last, self.source_ms = last, max(source_ms, self.source_ms)
        self.changes += 1
        before, now = self.best, self._best(bids, asks)
        if now is None:
            raise Gap("carnet vide")
        if before is not None:
            self.push += pressure(before, now)
        self.best = now

    def _best(self, bids, asks) -> tuple[float, float, float, float] | None:
        """Évite de reparcourir le carnet quand le meilleur prix n'a pas été retiré."""
        if self.best is None or not self.bids or not self.asks:
            return self._top()
        bid, _, ask, _ = self.best
        bid = max([bid, *(p for p, s in bids if s > 0)]) if bid in self.bids else max(self.bids)
        ask = min([ask, *(p for p, s in asks if s > 0)]) if ask in self.asks else min(self.asks)
        return bid, self.bids[bid], ask, self.asks[ask]

    def near_edge(self) -> bool:
        """Vrai quand le prix s'approche du bord de la photo : il en faut une nouvelle."""
        if not self.fixed_reach or self.best is None:
            return False
        need = SLICES * self.unit * self.per
        return self.best[0] - self.low < need <= self.high - self.low or self.high - self.best[2] < need <= self.high - self.low

    def frame(self, at_ms: int, venue: str) -> list | None:
        """``None`` : carnet fermé ou croisé. Sinon une ligne ``b`` (voir ``record``)."""
        if not self.ready or self.best is None:
            return None
        bid, bid_size, ask, ask_size = self.best
        if bid >= ask:
            self.crossed += 1
            if self.crossed >= CROSSED_FRAMES:
                raise Gap("carnet croisé")
            return None
        self.crossed = 0
        first, buy, sell = self.slices()
        push, changes, self.push, self.changes = self.push, self.changes, 0.0, 0
        return [
            "b", at_ms, venue, self.source_ms, _price(bid / self.per), round(bid * bid_size), _price(ask / self.per),
            round(ask * ask_size), round(push), changes, first, buy, sell, self.heard_ms,
        ]  # fmt: skip

    def slices(self) -> tuple[int, list[int], list[int]]:
        """Tranches entièrement couvertes, autour du milieu ; mêmes limites que ``market_tape.orders``."""
        per, unit = self.per, self.unit
        low, high = (self.low, self.high) if self.fixed_reach else (min(self.bids), max(self.asks))
        middle = floor_of((self.best[0] + self.best[2]) / 2 / per, unit)
        first = max(ceil_of(low / per, unit), middle - SLICES)
        last = min(floor_of(high / per, unit) - 1, middle + SLICES)
        size = max(0, last - first + 1)
        buy, sell = [0.0] * size, [0.0] * size
        floor, top = (first - 1) * unit * per, (last + 2) * unit * per
        for price, quantity in self.bids.items():
            if price >= floor and 0 <= (at := floor_of(price / per, unit) - first) < size:
                buy[at] += price * quantity
        for price, quantity in self.asks.items():
            if price <= top and 0 <= (at := ceil_of(price / per, unit) - 1 - first) < size:
                sell[at] += price * quantity
        return first, [round(v) for v in buy], [round(v) for v in sell]


def _price(value: float) -> float:
    return float(f"{value:.10g}")


def pressure(before, now) -> float:
    """Pression au meilleur prix en USDT, d'après Cont, Kukanov et Stoikov (arXiv 1011.6402) : positive côté achat."""
    b0, bq0, a0, aq0 = before
    b1, bq1, a1, aq1 = now
    out = b1 * bq1 if b1 > b0 else b1 * (bq1 - bq0) if b1 == b0 else -b0 * bq0
    out -= a1 * aq1 if a1 < a0 else a1 * (aq1 - aq0) if a1 == a0 else -a0 * aq0
    return out
