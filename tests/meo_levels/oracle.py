"""Decimal oracle for meo_levels.bands, built on meo_market_lab.quantity (exact decimal of each float string)."""
from decimal import Decimal, localcontext

from observability.meo_levels import BANDS
from observability.meo_market_lab import quantity


def oracle(book, size):
    with localcontext() as ctx:
        ctx.prec = 60
        s = quantity(size)
        bids = [(quantity(p), quantity(a)) for p, a, *_ in book["bids"]]
        asks = [(quantity(p), quantity(a)) for p, a, *_ in book["asks"]]
        mid = (bids[0][0] + asks[0][0]) / 2
        out = {}
        for name, levels, sign in (("bid_side", bids, -1), ("ask_side", asks, 1)):
            rows = []
            for b in BANDS:
                edge = mid * (1 + Decimal(sign * b) / 10000)
                inside = [(p, a) for p, a in levels if (p >= edge if sign < 0 else p <= edge)]
                covered = levels[-1][0] <= edge if sign < 0 else levels[-1][0] >= edge
                rows.append((sum((a * s for _, a in inside), Decimal(0)),
                             sum((p * a * s for p, a in inside), Decimal(0))) if covered else None)
            out[name] = rows
        return out
