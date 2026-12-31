"""RADAR-DATA-01 : bougies d'une minute publiées aujourd'hui par KuCoin pour les périodes des échecs. Lecture publique, sans clé, lente.

    python tools/radar_data01_klines.py DÉBUT_S FIN_S SORTIE.jsonl CONTRAT…
"""

import json
import sys
import time
import urllib.request

START, END, OUTPUT = int(sys.argv[1]) // 60 * 60, int(sys.argv[2]) // 60 * 60, sys.argv[3]
with open(OUTPUT, "a") as stream:
    for contract in sys.argv[4:]:
        for at in range(START, END, 200 * 60):
            url = f"https://api-futures.kucoin.com/api/v1/kline/query?symbol={contract}&granularity=1&from={at}000&to={min(at + 199 * 60, END)}000"
            asked = time.time_ns() // 1_000_000
            with urllib.request.urlopen(url, timeout=20) as answer:
                raw, date, status = answer.read(), answer.headers.get("Date"), answer.status
            stream.write(json.dumps({"contract": contract, "from": at, "asked_ms": asked, "status": status, "date": date, "bytes": len(raw), "raw": raw.decode()}) + "\n")
            time.sleep(0.25)
        print(contract, "lu", flush=True)
