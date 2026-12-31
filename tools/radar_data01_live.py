"""RADAR-DATA-01 : relevé en direct. Même demande de bougies que le Radar, puis transactions du même contrat, et carnet si la réponse est vide.

    python tools/radar_data01_live.py TOURS SORTIE.jsonl CONTRAT…      un tour par minute, lecture publique sans clé
"""

import json
import sys
import time
import urllib.request

BASE = "https://api-futures.kucoin.com/api/v1/"


def get(path: str) -> dict:
    asked = time.time_ns() // 1_000_000
    try:
        with urllib.request.urlopen(BASE + path, timeout=15) as answer:
            raw, status, date = answer.read(), answer.status, answer.headers.get("Date")
        return {"asked_ms": asked, "got_ms": time.time_ns() // 1_000_000, "status": status, "date": date, "bytes": len(raw), "data": json.loads(raw)}
    except Exception as exc:
        return {"asked_ms": asked, "got_ms": time.time_ns() // 1_000_000, "error": repr(exc)}


rounds, output, contracts = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
with open(output, "a") as stream:
    for _ in range(rounds):
        began = time.time()
        server = get("timestamp")
        for contract in contracts:
            now = int(time.time())
            start = now // 60 * 60 - 6 * 60  # dernière minute close connue, moins cinq minutes
            bars = get(f"kline/query?symbol={contract}&granularity=1&from={start}000&to={now // 60 * 60}000")
            row = {"contract": contract, "from": start, "server": server.get("data", {}).get("data"), "server_asked": server["asked_ms"], "bars": bars}
            trades = get(f"trade/history?symbol={contract}")
            if "data" in trades:
                found = trades["data"].get("data") or []
                times = [int(t["ts"]) // 1_000_000 for t in found]
                row["trades"] = {k: trades[k] for k in ("asked_ms", "got_ms", "status")} | {"count": len(times), "times": times}
            if not (bars.get("data") or {}).get("data"):
                row["ticker"] = get(f"ticker?symbol={contract}")
            stream.write(json.dumps(row) + "\n")
            stream.flush()
            time.sleep(0.15)
        time.sleep(max(0, 60 - (time.time() - began)))
