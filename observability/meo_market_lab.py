"""Isolated public linear-perpetual observer. Run only with an empty lab directory."""
import argparse
import asyncio
import hashlib
import json
import os
import time
from decimal import Decimal
from pathlib import Path

from observability.perp_depth import ASSETS, VENUES

BANDS = (5, 25, 100, 250, 500, 1000)
LIMITS = {"mexc": 1000, "okx": 400, "gate": 100}
D = Decimal


def now():
    return time.time_ns() // 1_000_000


def quantity(value):
    n = D(str(value))
    if not n.is_finite() or n <= 0:
        raise ValueError("invalid level")
    return n


def depth(book, size, received):
    """Keep the largest displayed price level per side and distance, never extrapolate."""
    unit = quantity(size)
    sides = [[(quantity(p), quantity(q) * unit) for p, q, *_ in book[key]]
             for key in ("bids", "asks")]
    bid, ask = (levels[0][0] for levels in sides)
    if bid >= ask:
        raise ValueError("crossed")
    mid = (bid + ask) / 2
    result = dict(status="ok", bid=float(bid), ask=float(ask),
                  spread_bp=float((ask-bid)*10000/mid), received_ms=received,
                  exchange_ms=book.get("timestamp"), bands={})
    for i, levels in enumerate(sides):
        sign = -1 if i == 0 else 1
        if any((b[0]-a[0])*sign <= 0 for a, b in zip(levels, levels[1:])):
            raise ValueError("book ordering")
        pos = 0
        total = D(0)
        peak = None
        for bp in BANDS:
            edge = mid * (1 + sign*D(bp)/10000)
            while pos < len(levels) and (levels[pos][0]-edge)*sign <= 0:
                price, volume = levels[pos]
                total += volume
                if not peak or peak[1] < volume:
                    peak = (price, volume)
                pos += 1
            covered = (levels[-1][0]-edge)*sign >= 0
            result["bands"].setdefault(str(bp), []).append(
                [float(total), *map(float, peak or (0, 0))] if covered else None)
    result["buy"], result["sell"] = [x[0] if x else None for x in result["bands"]["5"]]
    return result


def flow(trades, size, end):
    """Public sample only. Same trade ID with different content invalidates the sample."""
    seen = {}
    for t in trades:
        ts, key, side = t.get("timestamp"), t.get("id"), t.get("side")
        if not isinstance(ts, int) or ts > end or not key or side not in ("buy", "sell"):
            raise ValueError("unknown trade")
        if ts <= end - 60000:
            continue
        value = (ts, side, quantity(t["amount"])*quantity(size), quantity(t["price"]))
        if seen.setdefault(key, value) != value:
            raise ValueError("conflict")
    if not seen:
        return None
    return dict(end=end, count=len(seen),
                **{s: float(sum(v[2] for v in seen.values() if v[1] == s)) for s in ("buy","sell")})


def save(root, snapshot):
    raw = json.dumps(snapshot, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()
    if len(raw) > 128000:
        raise ValueError("API size limit")
    tmp = root / "books.tmp"
    tmp.write_bytes(raw)
    os.replace(tmp, root / "books.json")
    with (root / "samples.jsonl").open("ab") as f:
        f.write(hashlib.sha256(raw).hexdigest().encode() + b" " + raw + b"\n")


async def run(root, asset, seconds):
    import ccxt.async_support as ccxt
    rows = {v: {"status": "pending"} for v in VENUES}
    symbol = asset + "/USDT:USDT"
    gate = asyncio.Semaphore(2)

    clients = {}

    async def prepare(v):
        async with gate:
            opts = {"defaultType": "swap"}
            ex = getattr(ccxt, v)({"enableRateLimit": True, "timeout": 6000, "options": opts})
            try:
                await ex.load_markets()
                m = ex.market(symbol)
                if not (m["active"] and m["linear"] and m["swap"] and m["settle"] == "USDT"):
                    raise ValueError("wrong instrument")
                client = getattr(ccxt, v)({"enableRateLimit": True, "timeout": 6000,
                                            "options": {"defaultType": "swap"}})
                client.open()
                client.set_markets({symbol: m})
                clients[v] = (client, m)
            except Exception as err:
                rows[v] = {"status": type(err).__name__}
            finally:
                await ex.close()

    async def loop(v):
        ex, m = clients[v]
        size = m["contractSize"]
        while True:
            try:
                trades = await ex.fetch_trades(symbol, limit=100)
                sample = flow(trades, size, now())
                reason = None if sample else "no_sample"
            except Exception as err:
                sample, reason = None, type(err).__name__
            try:
                book = await ex.fetch_order_book(symbol, limit=LIMITS.get(v, 25 if v == "bitfinex" else 20))
                row = depth(book, size, now())
                if book.get("symbol") not in (None, symbol):
                    raise ValueError("symbol mismatch")
            except Exception as err:
                row = {"status": type(err).__name__}
            rows[v] = dict(row, flow=sample, flow_error=reason,
                           instrument=m["id"], contract_size=size)
            await asyncio.sleep(4)

    root.mkdir(mode=0o700)
    await asyncio.gather(*(prepare(v) for v in VENUES))
    tasks = [asyncio.create_task(loop(v)) for v in clients]
    try:
        for _ in range(seconds):
            await asyncio.sleep(1)
            save(root, dict(published_ms=now(), assets={asset: rows}, schema="meo.lab/3"))
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*(ex.close() for ex, _ in clients.values()), return_exceptions=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--asset", choices=ASSETS, default="DOGE")
    parser.add_argument("--seconds", type=int, choices=range(1, 121), default=60)
    args = parser.parse_args()
    asyncio.run(run(args.directory, args.asset, args.seconds))
