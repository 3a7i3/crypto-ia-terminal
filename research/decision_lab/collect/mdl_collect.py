"""MDL-1 — figer un dataset réel pour le Market Decision Lab. Autonome : bibliothèque standard seule.

    python3 mdl_collect.py candles --out ~/mdl/datasets            # bougies publiques Kraken BTC/USDT 1h/4h/1d
    python3 mdl_collect.py archive-states --src /var/lib/cat-meo-overview/states --dst ~/mdl/archive/meo-states

candles : GET public Kraken /0/public/OHLC (aucune clé, aucune écriture exchange). Seules les bougies closes
au moment de la requête sont gardées. Sortie = decision-lab-candles/1 + empreinte, jamais réécrite.
archive-states : copie write-once des états MEO scellés dont l'empreinte correspond au ledger du producteur
(le producteur les purge à 7 jours) ; ledger d'archive propre. Un état faux n'est jamais copié.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path

KRAKEN_OHLC = "https://api.kraken.com/0/public/OHLC?pair={pair}&interval={minutes}"
TIMEFRAMES = {"1h": 60, "4h": 240, "1d": 1440}
SCHEMA = "decision-lab-candles/1"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_once(path: Path, data: bytes) -> bool:
    if path.exists():
        return False
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return True


def parse_ohlc(payload: dict, minutes: int, now_s: int) -> list:
    """Kraken OHLC → bougies closes, chronologiques. Ligne = [time, open, high, low, close, vwap, volume, count]."""
    if payload.get("error"):
        raise RuntimeError("Kraken : " + ",".join(payload["error"]))
    result = payload.get("result") or {}
    series = [v for k, v in result.items() if k != "last"]
    if len(series) != 1:
        raise RuntimeError("réponse Kraken inattendue")
    rows = []
    for r in series[0]:
        t = int(r[0])
        if t + minutes * 60 > now_s:
            continue  # bougie encore ouverte : jamais figée
        rows.append(
            {
                "ts_ms": t * 1000,
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume": float(r[6]),
                "vwap": float(r[5]),
                "trades": int(r[7]),
            }
        )
    rows.sort(key=lambda x: x["ts_ms"])
    return rows


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "cat-mdl-collect/1"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def cmd_candles(out: Path, pair: str, symbol: str, fetch=_get, now_s=None) -> Path:
    now_s = int(now_s if now_s is not None else time.time())
    tfs = {}
    for tf, minutes in TIMEFRAMES.items():
        tfs[tf] = parse_ohlc(
            fetch(KRAKEN_OHLC.format(pair=pair, minutes=minutes)), minutes, now_s
        )
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now_s))
    doc = {
        "schema": SCHEMA,
        "symbol": symbol,
        "source": "KRAKEN_PUBLIC_OHLC",
        "provenance": f"GET /0/public/OHLC pair={pair} at {stamp}, closed candles only",
        "fetched_at_s": now_s,
        "timeframes": tfs,
    }
    data = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"candles-kraken-{pair.lower()}-{stamp}.json"
    if not _write_once(path, data):
        raise RuntimeError(f"existe déjà : {path}")
    (out / (path.name + ".sha256")).write_text(f"{_sha(data)}  {path.name}\n")
    counts = {tf: len(r) for tf, r in tfs.items()}
    print(f"MDL-CANDLES-OK {path} sha256={_sha(data)} {json.dumps(counts)}")
    return path


def cmd_archive(src: Path, dst: Path) -> dict:
    """Copie write-once des états dont le sha correspond au ledger source ; ledger d'archive en ajout seul."""
    ledger = src / "ledger.jsonl"
    entries = (
        [json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]
        if ledger.exists()
        else []
    )
    dst.mkdir(parents=True, exist_ok=True)
    out_ledger = dst / "ledger.jsonl"
    known = set()
    if out_ledger.exists():
        known = {
            json.loads(line)["file"]
            for line in out_ledger.read_text().splitlines()
            if line.strip()
        }
    stats = {"copied": 0, "already": 0, "missing": 0, "sha_mismatch": 0}
    new_lines = []
    for e in sorted(entries, key=lambda x: x["bucket_start_ms"]):
        if e["file"] in known:
            stats["already"] += 1
            continue
        s = src / e["file"]
        if not s.exists():
            stats["missing"] += 1
            continue
        data = s.read_bytes()
        if _sha(data) != e["sha256"]:
            stats["sha_mismatch"] += 1
            continue
        d = dst / e["file"]
        d.parent.mkdir(parents=True, exist_ok=True)
        if not d.exists():
            shutil.copyfile(s, d)
        if _sha(d.read_bytes()) != e["sha256"]:
            raise RuntimeError(f"copie altérée : {d}")
        new_lines.append(
            json.dumps(
                {
                    "bucket_start_ms": e["bucket_start_ms"],
                    "file": e["file"],
                    "sha256": e["sha256"],
                },
                sort_keys=True,
            )
        )
        stats["copied"] += 1
    if new_lines:
        with out_ledger.open("a") as fh:
            fh.write("\n".join(new_lines) + "\n")
    total = len(known) + stats["copied"]
    print(f"MDL-ARCHIVE-OK {json.dumps(stats, sort_keys=True)} total={total}")
    return stats


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mdl_collect")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candles")
    c.add_argument("--out", required=True)
    c.add_argument("--pair", default="XBTUSDT")
    c.add_argument("--symbol", default="BTC/USDT")
    a = sub.add_parser("archive-states")
    a.add_argument("--src", default="/var/lib/cat-meo-overview/states")
    a.add_argument("--dst", required=True)
    args = p.parse_args(argv)
    if args.cmd == "candles":
        cmd_candles(Path(args.out).expanduser(), args.pair, args.symbol)
    else:
        cmd_archive(Path(args.src), Path(args.dst).expanduser())
    return 0


if __name__ == "__main__":
    sys.exit(main())
