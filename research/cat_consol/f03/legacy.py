"""Isolated excerpts from observability/market_tape/collect.py and research/micro_01a/quality.py.
Test doubles for validation helpers. No external services."""

RECENT = 300
RECENT_EACH = 60


def check(condition, label):
    if not condition:
        raise ValueError(label)


def integer(x):
    return type(x) is int


def number(x):
    return type(x) in (int, float)


def latest_rows(rows: list[list]) -> list[list]:
    """Les ``RECENT`` dernières exécutions, plus les ``RECENT_EACH`` dernières de chaque exchange ; ``rows`` par heure."""
    kept, counts = [], {}
    for row in reversed(rows[:-RECENT]):
        counts[row[1]] = counts.get(row[1], 0) + 1
        kept.append((row, counts[row[1]]))
    recent = rows[-RECENT:]
    held = {name: sum(row[1] == name for row in recent) for name in counts}
    return [
        row for row, rank in reversed(kept) if held[row[1]] + rank <= RECENT_EACH
    ] + recent


def live(d, a, t):
    check(
        d["symbol"] == a + "_USDT" and d["schema"] == "market-tape-live/1", "identity"
    )
    w = d["written_ms"]
    check(integer(w) and 0 < w <= t, "clock")
    events = []
    for ts, venue, p, q, side in d["recent"]:
        check(
            integer(ts)
            and 0 < ts <= w
            and isinstance(venue, str)
            and number(p)
            and p > 0
            and number(q)
            and integer(side)
            and side <= 1,
            "row",
        )
        if venue == "OKX":
            events.append((ts, p, q, side))
    last = max((x[0] for x in events), default=None)
    return dict(
        w=w,
        e=last,
        n=len(events),
        repeats=len(events) - len(set(events)),
        state="unknown" if not last else "old" if t - last > 60000 else "recent",
    )
