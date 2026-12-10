"""Reçus d'exécution PAPER : arithmétique d'un ordre au marché contre un carnet visible.

Recherche, non autoritaire : ce module ne remplit aucun ordre du Wallet, ne lit aucun réseau, ne
touche à aucun runtime. Il répond à une seule question : « si la machine avait envoyé cet ordre, quels
niveaux du carnet visible l'auraient servi, à quel prix moyen, avec quels frais, et que reste-t-il
d'inconnu ? »

Règles (déclarées, pas déduites) :

* Un ordre ACHAT prend les ventes (asks) du meilleur prix vers le pire ; un ordre VENTE prend les achats
  (bids). Seuls les niveaux visibles comptent (Kraken profondeur 10). Ce qui dépasse le carnet visible
  n'est ni rempli ni déclaré vide : c'est un ``reste inconnu``.
* Enveloppe partagée : une quantité prise à un prix par un ordre simulé n'est plus disponible pour les
  ordres suivants. Elle reste déduite tant que ce prix est encore affiché dans la fenêtre visible ; elle
  n'est libérée que lorsque ce prix disparaît alors qu'il est à l'intérieur de la fenêtre (entre le
  meilleur et le pire niveau visibles). Un prix sorti de la fenêtre reste déduit. Règle prudente : elle
  peut sous-estimer la liquidité (jamais la surestimer à cause d'un autre ordre simulé).
* Toute quantité est un ``Decimal`` exact. Les quantités prises sont tronquées au pas ``lot`` (vers le
  bas, jamais d'arrondi favorable).
"""
from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

BUY, SELL = "BUY", "SELL"
FILLED = "FILLED"                              # entièrement servi par le carnet visible
PARTIAL = "PARTIAL_REMAINDER_UNKNOWN"          # servi en partie ; le reste dépasse le carnet visible
NONE_LEFT = "NO_VISIBLE_LIQUIDITY_LEFT"        # tout le visible a déjà été pris par des ordres simulés
INDETERMINATE = "INDETERMINATE"                # carnet non reconstruit à cet instant : aucun chiffre
LOT = Decimal("0.00000001")
BP = Decimal(10_000)


def D(x) -> Decimal:
    d = x if isinstance(x, Decimal) else Decimal(str(x))
    if not d.is_finite():
        raise ValueError(f"not finite: {x!r}")
    return d


class Envelope:
    """Liquidité déjà consommée par des ordres simulés, par côté du carnet et par prix."""

    def __init__(self):
        self.used = {"asks": {}, "bids": {}}

    def refresh(self, book_side: str, levels) -> list:
        """Libère les prix disparus à l'intérieur de la fenêtre visible ; renvoie les prix libérés."""
        if not levels:
            return []
        prices = [D(p) for p, _ in levels]
        lo, hi = min(prices), max(prices)
        present = set(prices)
        freed = [p for p in self.used[book_side] if lo <= p <= hi and p not in present]
        for p in freed:
            del self.used[book_side][p]
        return sorted(freed)

    def get(self, book_side: str, price: Decimal) -> Decimal:
        return self.used[book_side].get(price, Decimal(0))

    def take(self, book_side: str, price: Decimal, qty: Decimal) -> None:
        if qty > 0:
            self.used[book_side][price] = self.get(book_side, price) + qty


def _cost_bp(side, avg, ref):
    """Coût signé en points de base : positif = moins bon que la référence."""
    if avg is None or ref is None or ref == 0:
        return None
    diff = (avg - ref) if side == BUY else (ref - avg)
    return diff / ref * BP


def execute(order: dict, bids, asks, envelope: Envelope, *, fee_rate, lot=LOT) -> dict:
    """Un reçu pour un ordre au marché contre un carnet visible (niveaux texte, meilleur d'abord).

    ``order`` : ``side`` BUY|SELL et soit ``qty`` (base, ex. BTC), soit ``quote`` (montant, ex. USDT)."""
    side = order["side"]
    if side not in (BUY, SELL):
        raise ValueError("SIDE")
    if ("qty" in order) == ("quote" in order):
        raise ValueError("QTY_XOR_QUOTE")
    by_quote = "quote" in order
    want = D(order["quote"] if by_quote else order["qty"])
    if want <= 0:
        raise ValueError("SIZE_NOT_POSITIVE")
    fee_rate = D(fee_rate)
    book_side = "asks" if side == BUY else "bids"
    levels = asks if side == BUY else bids
    freed = envelope.refresh(book_side, levels)
    best_bid, best_ask = D(bids[0][0]), D(asks[0][0])
    mid = (best_bid + best_ask) / 2
    touch = best_ask if side == BUY else best_bid

    rows, remaining, filled, notional = [], want, Decimal(0), Decimal(0)
    for p_text, q_text in levels:
        price, visible = D(p_text), D(q_text)
        used = envelope.get(book_side, price)
        available = max(visible - used, Decimal(0))
        cap = remaining / price if by_quote else remaining
        taken = min(available, cap).quantize(lot, rounding=ROUND_DOWN)
        if taken > 0:
            envelope.take(book_side, price, taken)
            filled += taken
            notional += taken * price
            remaining -= taken * price if by_quote else taken
        rows.append({"price": p_text, "visible": q_text, "already_taken_by_earlier_orders": format(used, "f"),
                     "available": format(available, "f"), "taken": format(taken, "f")})
        if remaining <= 0 or (by_quote and remaining < lot * price):
            break
    # Reste exprimé dans l'unité demandée ; en mode quote, une poussière < 1 lot n'est pas un reste.
    remainder = Decimal(0) if by_quote and remaining < lot * touch else max(remaining, Decimal(0))
    if remainder == 0:
        status = FILLED
    elif filled == 0:
        status = NONE_LEFT
    else:
        status = PARTIAL
    avg = notional / filled if filled else None
    fee = notional * fee_rate
    slip_mid = _cost_bp(side, avg, mid)
    slip_touch = _cost_bp(side, avg, touch)
    return {
        "status": status,
        "side": side,
        "requested": {"quote": str(want)} if by_quote else {"qty": str(want)},
        "levels": rows,
        "filled_qty": str(filled),
        "notional_quote": _x(notional),
        "avg_price": _s(avg),
        "fee_rate": str(fee_rate),
        "fee_quote": _x(fee),
        "remainder_unknown": ({"quote": str(remainder)} if by_quote else {"qty": str(remainder)})
        if remainder else None,
        "reference": {"best_bid": str(best_bid), "best_ask": str(best_ask), "mid": _s(mid), "touch": str(touch)},
        "cost_bp": {"slippage_vs_mid": _r(slip_mid), "slippage_vs_touch": _r(slip_touch),
                    "fee": _r(fee_rate * BP) if filled else None,
                    "total_vs_mid": _r(slip_mid + fee_rate * BP) if slip_mid is not None else None},
        "envelope_prices_freed": [str(p) for p in freed],
    }


def indeterminate(order: dict, reason: str) -> dict:
    """Le carnet n'est pas reconstruit à l'instant d'arrivée : aucun prix, aucune taille, aucun frais."""
    side = order["side"]
    return {"status": INDETERMINATE, "side": side, "reason": reason,
            "requested": {"quote": str(D(order["quote"]))} if "quote" in order else {"qty": str(D(order["qty"]))},
            "levels": None, "filled_qty": None, "notional_quote": None, "avg_price": None, "fee_rate": None,
            "fee_quote": None, "remainder_unknown": None, "reference": None, "cost_bp": None,
            "envelope_prices_freed": []}


def _s(d):
    return None if d is None else format(d.quantize(Decimal("1e-10")).normalize(), "f")


def _r(d):
    return None if d is None else str(d.quantize(Decimal("0.01")))


def _x(d):
    return format(d.normalize(), "f") if d else "0"
