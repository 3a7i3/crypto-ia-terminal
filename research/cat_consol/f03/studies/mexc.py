import gzip
import json
from collections import Counter

for a in ["BTC", "ETH", "SOL"]:
    c = Counter()
    for h in [9, 10]:
        last = None
        for line in gzip.open(
            "./carnets/" + a + "_USDT/" + str(1798329600000 + h * 3600000) + ".jsonl.gz"
        ):
            if not line.startswith(b'["b"') or b'"MEXC"' not in line:
                continue
            r = json.loads(line)
            if r[1] - r[3] > 1000:
                c["old"] += 1
                c["no_update"] += int(r[9] == 0)
                c["same_source"] += int(r[3] == last)
            last = r[3]
    print(a, dict(c), flush=True)
