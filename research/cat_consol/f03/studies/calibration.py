import gzip
import json
import hashlib
import math
from pathlib import Path
from collections import Counter

base = 1798329600
V = "BITGET GATE HTX KUCOIN MEXC OKX".split()


def quant(c, p):
    n = math.ceil(sum(c.values()) * p / 100)
    for x in sorted(c):
        n -= c[x]
        if n <= 0:
            return x
    raise ValueError("no sample")


for a in "BTC ETH SOL".split():
    L = {}
    state = {v: None for v in V}
    high = dict.fromkeys(V)
    dist = {v: Counter() for v in V}
    for hour in range(1, 12):
        start = base + hour * 3600
        file = Path("./carnets") / (a + "_USDT") / (str(start * 1000) + ".jsonl.gz")
        print("H", a, hour, hashlib.sha256(file.read_bytes()).hexdigest(), flush=True)
        B = {v: {} for v in V}
        M = {v: {} for v in V}
        with gzip.open(file) as f:
            header = json.loads(next(f))
            assert (
                header["hour_ms"] == start * 1000
                and header["symbol"] == a + "_USDT"
                and header["schema"] == "market-books/1"
            )
            for line in f:
                if line.startswith(b'["t",'):
                    continue
                r = json.loads(line)
                k, t, v = r[:3]
                i = t // 1000 - start
                assert 0 <= i < 3600
                if k == "b":
                    assert i not in B[v] and len(r) == 13
                    B[v][i] = (t, r[3], 0 < r[4] < r[6])
                elif k in ("o", "x") and r[3] == "carnet":
                    M[v].setdefault(i, []).append((t, k))
                else:
                    assert k in ("o", "x") and r[3] == "transactions"
        for v in V:
            c = Counter()
            prev = False
            ages = Counter()
            for i in range(3600):
                marks = M[v].get(i, [])
                for t, k in marks:
                    state[v] = k == "o"
                    high[v] = None
                    c[k] += 1
                ok = False
                if i not in B[v]:
                    c["miss"] += 1
                else:
                    t, s, p = B[v][i]
                    d = t - s
                    if marks or not state[v]:
                        c["session"] += 1
                    elif not p or s <= 0:
                        c["bad"] += 1
                    elif d < 0:
                        c["ahead"] += 1
                    elif high[v] is not None and s < high[v]:
                        c["back"] += 1
                    else:
                        high[v] = s
                        if d > 0:
                            ages[d] += 1
                        if hour >= 9:
                            ok = d <= L[v]
                            c["ok" if ok else "old"] += 1
                            if prev and ok:
                                c["pairs"] += 1
                prev = ok
            if 2 <= hour < 8:
                dist[v].update(ages)
            if hour >= 9 or hour <= 1:
                print(
                    "T",
                    a,
                    v,
                    hour,
                    *[
                        c[x]
                        for x in "miss session bad ahead back old ok pairs o x".split()
                    ],
                    flush=True,
                )
        if hour == 7:
            L = {v: min(1000, 50 * math.ceil(quant(dist[v], 99) / 50)) for v in V}
            for v in V:
                print(
                    "C",
                    a,
                    v,
                    sum(dist[v].values()),
                    *[quant(dist[v], p) for p in (50, 95, 99)],
                    L[v],
                    flush=True,
                )
