from pathlib import Path
import sys
import json
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "baseline"))
from f03 import replay, fmt, Q, digest, encode

root = Path(sys.argv[1])
h = int(sys.argv[2])
hashes = json.loads(Path(sys.argv[3]).read_text())
for sym in ("BTC", "ETH", "SOL"):
    sha = hashes[str(h)][sym]
    for v in "BITGET GATE HTX KUCOIN MEXC OKX".split():
        m = dict(
            symbol=sym + "_USDT",
            venue=v,
            start=h,
            end=h + 3600,
            valid_from=h,
            valid_until=h + 3600,
            limit_ms=None,
            sha256={str(h * 1000): sha},
        )
        result = replay(root, m)
        f = result["meta"]["files"][h]
        assert f["sha256"] == sha
        rows = result["seconds"]
        ages = [r["age_ms"] for r in rows if r["age_ms"] is not None]
        spreads = [Q(r["descriptive"]["spread_bps"]) for r in rows if r["descriptive"]]
        print(
            sym,
            v,
            len(rows),
            sum(r["count"] > 0 for r in rows),
            sum(r["count"] > 1 for r in rows),
            sum(x < 0 for x in ages),
            sum(x > 2000 for x in ages),
            max(ages, default=None),
            fmt(median(spreads)) if spreads else "-",
            len(spreads),
            sum(bool(r["eligible"]) for r in rows),
            len(f["errors"]),
            f["status"],
            sum("GAP" in r["reasons"] for r in rows),
            sum("SOURCE_REGRESSION" in r["reasons"] for r in rows),
            digest(encode(result).encode())[:16],
            flush=True,
        )
