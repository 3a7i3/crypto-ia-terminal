import gzip
import json
import hashlib
import statistics
from decimal import Decimal as D
from collections import defaultdict

for h in (1798376400, 1798380000):
    for sym in ["BTC", "ETH", "SOL"]:
        p = f"./carnets/{sym}_USDT/{h * 1000}.jsonl.gz"
        print(h, sym, hashlib.sha256(open(p, "rb").read()).hexdigest())
        books = defaultdict(dict)
        marks = defaultdict(list)
        with gzip.open(p) as f:
            for line in f:
                if not line.startswith((b'["b"', b'["x"', b'["o"')):
                    continue
                r = json.loads(line, parse_float=D)
                k, t, v = r[:3]
                if k == "b":
                    assert t // 1000 not in books[v]
                    books[v][t // 1000] = (
                        t - r[3],
                        D(20000) * (r[6] - r[4]) / (r[6] + r[4]),
                    )
                elif r[3] == "carnet":
                    marks[v].append((t, k))
        for v, d in sorted(books.items()):
            holes = set(range(h, h + 3600)) - set(d)
            covered = set()
            start = None
            for t, k in marks[v]:
                if k == "x":
                    start = t // 1000
                elif start is not None:
                    covered.update(range(start, t // 1000 + 1))
                    start = None
            a, p = zip(*d.values())
            print(
                sym,
                v,
                len(d),
                len(holes),
                sum(x < 0 for x in a),
                sum(x > 2000 for x in a),
                max(a),
                format(statistics.median(p), ".4f"),
                len(holes & covered),
                len(marks[v]),
                format(statistics.median(round(z, 4) for z in p), ".4f"),
                flush=True,
            )
