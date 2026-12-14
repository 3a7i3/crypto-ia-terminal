"""Q08.2 · historique REST public Kraken XBTUSDT sur une période (contrôle indépendant du WS). Réseau : GET public.

    python3 -B research/quant_lab/q08-2-v1/rest_fetch.py --start 2026-12-10T00:00:00Z --end 2026-12-12T12:00:00Z --out DIR

Au plus 400 pages, au moins 1,2 s entre deux requêtes, arrêt si le curseur n'avance pas. Les pages déjà présentes
dans DIR sont relues, pas retéléchargées. Chaque page est décodée strictement (``kraken_trades.decode_rest_trades``)
et son sha256 est consigné dans ``pages.log`` (n, curseur, lignes, premier id, dernier id, sha256).
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from observability.market_flow.kraken_trades import decode_rest_trades  # noqa: E402

URL = "https://api.kraken.com/0/public/Trades?pair=XBTUSDT&since="
MAX_PAGES = 400


def ns(text):
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()) * 1_000_000_000


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    start, end, out = ns(a.start), ns(a.end), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cursor, log = str(start - 3600 * 1_000_000_000), []
    for n in range(MAX_PAGES):
        path = out / f"page-{n:03}.json"
        if path.exists():
            raw = path.read_bytes()
        else:
            for attempt in range(3):
                time.sleep(1.2 + 4 * attempt)
                try:
                    with urllib.request.urlopen(URL + cursor, timeout=15) as r:
                        raw = r.read(2_000_000)
                    decode_rest_trades(raw)
                    break
                except Exception:
                    if attempt == 2:
                        raise
            path.write_bytes(raw)
        rows, last = decode_rest_trades(raw)
        ids = sorted(int(k) for k in rows)
        log.append(f"{n} {cursor} {len(rows)} {ids[0]} {ids[-1]} {hashlib.sha256(raw).hexdigest()}")
        print(log[-1], flush=True)
        if max(r["time_ns"] for r in rows.values()) >= end:
            break
        if int(last) <= int(cursor):
            raise SystemExit("CURSOR_STUCK")
        cursor = last
    (out / "pages.log").write_text("\n".join(log) + "\n")


if __name__ == "__main__":
    main()
