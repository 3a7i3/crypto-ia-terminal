"""Quality control only. Finalized hours cannot establish past availability."""

from collections import Counter
import sys

from .panel import fingerprint
from .sources import ASSETS, HOUR, check, decode, encode, integer, okx


def review(docs, first, last):
    check(
        integer(first)
        and integer(last)
        and first >= HOUR
        and first % HOUR == last % HOUR == 0
        and 0 <= last - first < 70 * 24 * HOUR,
        "GRID",
    )
    index = {}
    for doc in docs:
        asset = doc["symbol"].removesuffix("_USDT")
        start = doc["hour_ms"]
        check(integer(start) and start % HOUR == 0 and asset in ASSETS, "SOURCE_KEY")
        key = (asset, start + HOUR)
        check(first <= key[1] <= last, "RANGE")
        check(key not in index, "DUPLICATE_HOUR")
        index[key] = doc
    rows = []
    for t in range(first, last + HOUR, HOUR):
        for asset in ASSETS:
            doc = index.get((asset, t))
            value, status = None, "MISSING"
            if doc is not None:
                try:
                    value = okx(doc, asset, t)
                    encode(value)
                    status = "COMPLETE"
                    if value["okx_minutes"] < 15:
                        status = "PRICE_MINUTES"
                    elif value["peak_share"] is None:
                        status = "NO_RELIABLE_GROUP"
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    IndexError,
                    ArithmeticError,
                ) as exc:
                    status = "GAP" if str(exc) == "GAP" else "INVALID"
                    value = None
            rows.append(
                {
                    "asset": asset,
                    "t_ms": t,
                    "status": status,
                    "okx": value,
                    "eligible": False,
                    "evidence": "archive",
                    "observed_ms": None,
                    "document_sha256": fingerprint(doc) if doc else None,
                }
            )
    return {
        "schema": "micro-01a-diagnostic/1",
        "rows": rows,
        "summary": {
            "expected": len(rows),
            "present": len(index),
            "usable": 0,
            "excluded": len(rows),
            "quality": dict(Counter(row["status"] for row in rows)),
        },
    }


if __name__ == "__main__":
    first, last = map(int, sys.argv[1:])
    print(encode(review(decode(sys.stdin.read()), first, last)))
