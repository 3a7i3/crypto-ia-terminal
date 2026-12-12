"""Public linear USDT perpetual books. Run with the lab's ccxt.pro environment."""
import argparse
import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

ASSETS = ("BTC", "ETH", "SOL", "DOGE", "SUI")
VENUES = ("okx", "bitget", "gate", "kucoinfutures", "htx", "bitfinex", "mexc", "binanceusdm")


def measure(book, size):
    bids, asks = book["bids"], book["asks"]
    bid, ask = bids[0][0], asks[0][0]
    if not 0 < bid < ask or size <= 0:
        raise ValueError("invalid book")
    mid = (bid + ask) / 2
    low, high = mid * .9995, mid * 1.0005
    return dict(bid=bid, ask=ask, spread_bp=(ask-bid)/mid*10000,
                buy=sum(q[1]*size for q in bids if q[0]>=low) if bids[-1][0]<=low else None,
                sell=sum(q[1]*size for q in asks if q[0]<=high) if asks[-1][0]>=high else None,
                exchange_ms=book.get("timestamp"), received_ms=time.time_ns()//1000000)


async def collect(path, seconds):
    import ccxt.pro as feeds
    rows = {a:{v:{"status":"pending"} for v in VENUES} for a in ASSETS}
    async def venue(v):
        ex = getattr(feeds,v)()
        async def observe(a):
            sym = a+"/USDT:USDT"
            while True:
                try:
                    m = ex.market(sym)
                    if not (m["active"] and m["linear"] and m["swap"]):
                        rows[a][v]={"status":"absent"}
                        return
                    book = await asyncio.wait_for(ex.watch_order_book(sym),30)
                    rows[a][v]={"status":"ok", **measure(book,m["contractSize"])}
                except Exception as err:
                    rows[a][v]={"status":type(err).__name__}
                    await asyncio.sleep(5)
        try:
            await ex.load_markets()
            await asyncio.gather(*(observe(a) for a in ASSETS))
        except Exception as err:
            for a in ASSETS:
                rows[a][v]={"status":type(err).__name__}
        finally:
            await ex.close()
    tasks=[asyncio.create_task(venue(v)) for v in VENUES]
    start=time.monotonic()
    try:
        while not seconds or time.monotonic()-start<seconds:
            await asyncio.sleep(1)
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode="w") as f:
                json.dump({"published_ms":time.time_ns()//1000000,"assets":rows},f,allow_nan=False)
            os.replace(f.name,path)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--seconds",type=int,default=0)
    args=parser.parse_args()
    asyncio.run(collect(args.output,args.seconds))
