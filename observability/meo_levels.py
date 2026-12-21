"""EX-MKT-01 I3 — displayed liquidity, depth bands and passive pressure (meo-levels/1).

Pure functions plus a small in-process store fed by the depth collector. Nothing here places orders, reads
secrets or calls the network. Displayed volumes guarantee no execution.

Definitions (contract docs/contracts/MEO_LEVELS_01.md):
- local mid m = (best bid + best ask) / 2; bands b in BANDS basis points, cumulative and inclusive:
  bids with price >= m*(1-b/10000), asks with price <= m*(1+b/10000);
- base quantity Q = sum(q * contractSize), notional L = sum(p * q * contractSize) in the quote (USDT);
- a side is COVERED up to b when its last received level lies at or beyond the bound: every level of the band is
  then known. Covered and empty = 0. Not covered = null with NOT_COVERED, never 0;
- passive pressure I = (B - A) / (B + A) on notionals of the same band, both sides covered, B + A > 0;
- aggregate = ratio of sums over one set E of eligible venues, identical for both sides, re-evaluated at
  aggregation time (GPT-I3-01). Empty E or zero denominator = null.
"""
import json
import time
from decimal import Decimal

from observability.perp_depth import MAX_AGE_MS, InvalidBook, _validate_side

SCHEMA = "meo-levels/1"
BANDS = (5, 25, 100, 250, 500, 1000)
MIN_INTERVAL_MS = 1000          # at most one computation per pair and second (monotonic), whatever the generation
EDGE_REL = 1e-9                 # near a bound, decide in Decimal on the shortest decimal of each float (repr),
                                # i.e. on the decimal strings the exchange sent


def bands(book, contract_size):
    """Six cumulative bands per side. Validates the whole book (same rules as perp_depth.measure)."""
    if not isinstance(book, dict):
        raise InvalidBook("invalid snapshot")
    if type(contract_size) not in (int, float) or not contract_size > 0 or contract_size == float("inf"):
        raise InvalidBook("invalid contract size")
    bids, asks = book.get("bids"), book.get("asks")
    _validate_side(bids, descending=True)
    _validate_side(asks, descending=False)
    bid, ask = bids[0][0], asks[0][0]
    if bid >= ask:
        raise InvalidBook("locked or crossed book")
    mid = (bid + ask) / 2
    out = {"bid": bid, "ask": ask, "mid": mid, "contract_size": contract_size}
    for name, levels, sign in (("bid_side", bids, -1), ("ask_side", asks, 1)):
        bid_side = sign < 0
        last = levels[-1][0]
        n = len(levels)
        pos, raw_qty, raw_notional, rows = 0, 0.0, 0.0, []
        for b in BANDS:
            edge = mid * (1 + sign * b / 10000)
            lo, hi = edge * (1 - EDGE_REL), edge * (1 + EDGE_REL)

            def exact(b=b):
                return (Decimal(repr(bid)) + Decimal(repr(ask))) / 2 * (1 + Decimal(sign * b) / 10000)
            # Fast float path; the Decimal decision runs only within EDGE_REL of the bound.
            while pos < n:
                p = levels[pos][0]
                if bid_side:
                    if p < lo or (p <= hi and Decimal(repr(p)) < exact()):
                        break
                elif p > hi or (p >= lo and Decimal(repr(p)) > exact()):
                    break
                a = levels[pos][1]
                raw_qty += a
                raw_notional += p * a
                pos += 1
            if bid_side:
                covered = last < lo or (last <= hi and Decimal(repr(last)) <= exact())
            else:
                covered = last > hi or (last >= lo and Decimal(repr(last)) >= exact())
            # One conversion by contractSize, applied to the cumulative sums.
            rows.append({"bp": b, "qty": raw_qty * contract_size if covered else None,
                         "notional": raw_notional * contract_size if covered else None,
                         "levels": pos if covered else None, "coverage": "COVERED" if covered else "NOT_COVERED"})
        out[name] = rows
    return out


def pressure(b, a):
    """(value, state). Both sides covered and a positive denominator, else null with its reason."""
    if b is None or a is None:
        return None, "NOT_COVERED"
    total = b + a
    if not total > 0:
        return None, "EMPTY_BOTH_SIDES"
    return (b - a) / total, "OK"


def generation(ref):
    try:
        return json.loads(ref)[3:5]                 # (session, generation)
    except (TypeError, ValueError, IndexError):
        return None


def join_ok(levels_row, books_row):
    """A consumer may join a levels row with a books row only on the very same book_ref (REF_MISMATCH else)."""
    return (isinstance(levels_row, dict) and isinstance(books_row, dict)
            and books_row.get("status") == "ok" and levels_row.get("status") == "ok"
            and type(levels_row.get("book_ref")) is str and levels_row["book_ref"] == books_row.get("book_ref"))


class Levels:
    """Per pair: the last computed row, at most once a second, from the version just validated by measure()."""

    def __init__(self, assets, venues, active_venues, clock, mono=time.monotonic):
        self.assets, self.venues, self.active, self.clock = assets, venues, tuple(active_venues), clock
        self.mono = mono
        self.rows = {a: {v: {"status": "pending"} for v in venues} for a in assets}
        self.current = {a: dict.fromkeys(venues) for a in assets}       # latest published book_ref per pair
        self.last_compute = {a: dict.fromkeys(venues) for a in assets}  # monotonic seconds, kept across failures
        self.previous_included = {}
        self.computations = self.throttled = 0

    def offer(self, asset, venue, book, contract_size, ref, values, instrument):
        """Call in the same synchronous block as measure() and board.ok(): no await in between.

        Effective 1 Hz per pair (GPT-I3-03): a new generation inside the interval invalidates the old row at once
        and publishes THROTTLED until the next allowed computation; it never forces an extra computation."""
        self.current[asset][venue] = ref
        last, now = self.last_compute[asset][venue], self.mono()
        if last is not None and now - last < MIN_INTERVAL_MS / 1000:
            row = self.rows[asset][venue]
            if row.get("status") != "ok" or generation(row["book_ref"]) != generation(ref):
                self.throttled += 1
                self.rows[asset][venue] = {"status": "THROTTLED", "book_ref": ref,
                                           "retry_in_ms": round((last + MIN_INTERVAL_MS / 1000 - now) * 1000)}
            return
        self.last_compute[asset][venue] = now
        try:
            result = bands(book, contract_size)
        except InvalidBook as exc:
            self.rows[asset][venue] = {"status": "InvalidBook", "reason": str(exc)}
            return
        self.computations += 1
        self.rows[asset][venue] = {
            "status": "ok", "instrument": instrument, "book_ref": ref,
            "source_ms": values["exchange_ms"], "received_ms": values["received_ms"], "computed_ms": self.clock(),
            "unit_qty": "base", "unit_notional": "USDT", **result}

    def fail(self, asset, venue, status):
        """Any failure or invalidation of the pair: the last row is dropped, never carried over a break."""
        self.current[asset][venue] = None
        self.rows[asset][venue] = {"status": status}

    def _eligibility(self, row, current, now):
        """Same temporal checks as the I1 observatory (GPT-I3-02), re-evaluated at each aggregation."""
        if row.get("status") != "ok":
            return "NOT_OK"
        if current is None or generation(current) != generation(row["book_ref"]):
            return "GENERATION_BROKEN"
        rcv, src = row["received_ms"], row["source_ms"]
        if rcv > now:
            return "FUTURE_ROW"
        if row["computed_ms"] > now:
            return "CLOCK_REGRESSION"
        if src is None:
            return "NO_SOURCE_TIME"
        if src > rcv:
            return "SOURCE_AFTER_RECEIPT"
        if now - rcv > MAX_AGE_MS:
            return "SILENT"
        if now - src > MAX_AGE_MS:
            return "LAGGED_SOURCE"
        return None

    def document(self, published):
        """meo-levels/1. Freshness of the computed book is re-evaluated now, for every venue and aggregate."""
        now = published
        assets = {}
        for a in self.assets:
            venues, eligible = {}, {}
            for v in self.venues:
                row = dict(self.rows[a][v])
                current = self.current[a][v]
                why = self._eligibility(row, current, now)
                if row.get("status") == "ok":
                    row["time_state"] = why or "FRESH"
                    row["carried"] = current != row["book_ref"]      # newer version of the same generation seen
                    row["carried_ms"] = now - row["computed_ms"]
                    row["pressure"] = [dict(zip(("value", "state"), pressure(bs["notional"], as_["notional"])),
                                            bp=bs["bp"]) for bs, as_ in zip(row["bid_side"], row["ask_side"])]
                venues[v] = row
                if why is None and v in self.active:
                    eligible[v] = row
            aggregate = []
            for i, b in enumerate(BANDS):
                included, excluded = [], {}
                for v in self.venues:
                    if v not in self.active:
                        excluded[v] = "EXCLUDED_POLICY"
                    elif v not in eligible:
                        excluded[v] = venues[v].get("time_state") or venues[v]["status"]
                    elif eligible[v]["bid_side"][i]["notional"] is None or eligible[v]["ask_side"][i]["notional"] is None:
                        excluded[v] = "NOT_COVERED"
                    else:
                        included.append(v)
                if included:
                    sb = sum(eligible[v]["bid_side"][i]["notional"] for v in included)
                    sa = sum(eligible[v]["ask_side"][i]["notional"] for v in included)
                    value, state = pressure(sb, sa)
                    stamps = [eligible[v]["source_ms"] for v in included]
                    spread = max(stamps) - min(stamps)
                    carried = sorted(v for v in included if venues[v]["carried"])
                else:
                    sb = sa = value = spread = None
                    state, carried = "NO_ELIGIBLE_VENUE", []
                key = (a, b)
                changed = key in self.previous_included and self.previous_included[key] != included
                self.previous_included[key] = included
                aggregate.append({"bp": b, "pressure": value, "state": state, "bid_notional": sb,
                                  "ask_notional": sa, "included": included, "excluded": excluded,
                                  "source_spread_ms": spread, "carried": carried, "composition_changed": changed})
            assets[a] = {"venues": venues, "aggregate": aggregate}
        return {"schema": SCHEMA, "published_ms": published, "bands_bp": list(BANDS),
                "active_venues": list(self.active), "assets": assets}
