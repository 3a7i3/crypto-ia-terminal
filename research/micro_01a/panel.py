"""Point-in-time research panel. Inputs are complete versions, never additive."""

from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256

from .sources import ASSETS, HOUR, MINUTE, check, encode, integer, kraken, okx

VERSION = "micro-01a/1"
DELAY = 2 * MINUTE
FEEDS = ("okx", "kraken")


def fingerprint(data):
    return sha256(encode(data).encode()).hexdigest()


def select(versions, asset, feed, t, cutoff):
    # Arrival time means first observed completion of this specific version.
    # No use of fetched_at_s, file mtime or exchange time as arrival.
    known = {}
    for v in versions:
        if v.get("evidence") != "observed":
            continue
        seen = v.get("observed_ms")
        if not integer(seen) or seen > cutoff:
            continue
        if seen in known:
            return None, None, "DUPLICATE_VERSION"
        known[seen] = v
    if not known:
        return None, None, "NOT_OBSERVED_AT_CUTOFF"
    seen = max(known)
    version = known[seen]
    stamp = {"observed_ms": seen, "sha256": fingerprint(version)}
    try:
        check(t <= seen, "SEEN_BEFORE_CLOSE")
        doc = version["doc"]
        if feed == "okx":
            check(
                version["instrument"] == asset + "-USDT-SWAP"
                and version["unit"] == "USDT",
                "SWAP_CONTRACT",
            )
            value = okx(doc, asset, t)
        else:
            check(
                version["instrument"] == asset + "/USDT:spot"
                and version["unit"] == asset,
                "SPOT_CONTRACT",
            )
            check(
                integer(doc["fetched_at_s"]) and doc["fetched_at_s"] * 1000 <= seen,
                "CLOCK",
            )
            value = kraken(doc, asset, t)
        encode(value)
        return stamp, value, None
    except (TypeError, KeyError, IndexError, ArithmeticError, ValueError) as exc:
        code = str(exc)
        reason = (
            code
            if isinstance(exc, ValueError) and code.isidentifier() and code.isupper()
            else "BAD_INPUT"
        )
        return stamp, None, reason


def freeze(asset, t, grouped, calculated_ms, *, delay=DELAY):
    check(delay in (DELAY, 4 * MINUTE), "DELAY")
    cutoff = t + delay
    check(
        integer(calculated_ms) and calculated_ms >= cutoff, "CALCULATION_BEFORE_FREEZE"
    )
    issues, inputs, values = [], {}, {}
    for feed in FEEDS:
        stamp, value, error = select(grouped[feed], asset, feed, t, cutoff)
        inputs[feed], values[feed] = stamp, value
        if error:
            issues.append(feed + "." + error)
    swap = values["okx"]
    if swap is not None:
        if swap["okx_minutes"] != 15:
            issues.append("okx.PRICE_MINUTES")
        if not swap["volume_usdt"]:
            issues.append("okx.NO_POSITIVE_VOLUME")
        elif swap["peak_share"] is None:
            issues.append("okx.NO_RELIABLE_GROUP")
    return {
        "schema": VERSION,
        "asset": asset,
        "t_ms": t,
        "window_start_ms": t - 15 * MINUTE,
        "cutoff_ms": cutoff,
        "calculated_ms": calculated_ms,
        "inputs": inputs,
        "okx": swap,
        "kraken": values["kraken"],
        "issues": issues,
        "eligible": not issues,
    }


def outcome(row, version, evaluated_ms):
    """Separate record. Bind the later observation to one immutable feature row."""
    check(
        row["schema"] == VERSION and row["eligible"] and not row["issues"], "INELIGIBLE"
    )
    asset, end = row["asset"], row["t_ms"] + HOUR
    check(
        version["asset"] == asset
        and version["feed"] == "kraken"
        and version["t_ms"] == end
        and version["evidence"] == "observed",
        "TARGET_ID",
    )
    seen = version["observed_ms"]
    check(
        integer(seen)
        and integer(evaluated_ms)
        and end <= seen <= evaluated_ms
        and version["instrument"] == asset + "/USDT:spot"
        and version["unit"] == asset,
        "TARGET_OBSERVATION",
    )
    doc = version["doc"]
    check(
        integer(doc["fetched_at_s"]) and doc["fetched_at_s"] * 1000 <= seen,
        "TARGET_CLOCK",
    )
    price = kraken(doc, asset, end, target=True)
    return {
        "schema": "micro-01a-label/1",
        "row_sha256": fingerprint(row),
        "target_end_ms": end,
        "observed_ms": seen,
        "source_sha256": fingerprint(version),
        "up": int(price > row["kraken"]["close"]),
    }


def panel(request):
    """Batch replay. Explicit grid prevents silent loss of missing asset-hours."""
    first, last = request["first_ms"], request["last_ms"]
    check(
        integer(first)
        and integer(last)
        and first >= 25 * HOUR
        and first % HOUR == last % HOUR == 0
        and 0 <= last - first < 70 * 24 * HOUR,
        "GRID",
    )
    grouped = defaultdict(lambda: defaultdict(list))
    audit = Counter()
    for v in request["versions"]:
        asset, t, feed = v["asset"], v["t_ms"], v["feed"]
        check(
            asset in ASSETS and integer(t) and t % HOUR == 0 and feed in FEEDS,
            "SOURCE_KEY",
        )
        if not first <= t <= last:
            audit["outside_grid"] += 1
            continue
        if v.get("evidence") != "observed" or not integer(v.get("observed_ms")):
            audit["unwitnessed"] += 1
        elif v["observed_ms"] > t + DELAY:
            audit["late"] += 1
        else:
            grouped[asset, t][feed].append(v)
    rows = [
        freeze(asset, t, grouped[asset, t], request["calculated_ms"])
        for t in range(first, last + HOUR, HOUR)
        for asset in ASSETS
    ]
    reasons = Counter(issue for row in rows for issue in row["issues"])
    observed = sum(all(row["inputs"].values()) for row in rows)
    usable = sum(row["eligible"] for row in rows)
    return {
        "schema": "micro-01a-panel/1",
        "rows": rows,
        "summary": {
            "expected": len(rows),
            "both_seen": observed,
            "usable": usable,
            "excluded": len(rows) - usable,
            "causes": dict(reasons),
            "discarded_versions": dict(audit),
        },
    }
