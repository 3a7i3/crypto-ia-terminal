"""Offline Q07 audit on one pinned BTC/USDT spot capture, host receipt clock."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

from observability.radar_composite import kraken_book_replay as book
from research.execution_receipts.replay import read_members

BOOK = "597aa01d7fe8f88ef9b46b8ae11d2a21ae0d087811bd3310bd713e69564e2209"
TRADES = "bc12ce51994ac0ae78dda86a02609f9ae4b0b8fadd2d172e27bd5ea4d45a4933"


def load(path, expected):
    members = read_members(Path(path))
    raw = members["manifest.json"]
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Unexpected manifest")
    manifest = json.loads(raw)
    if manifest["status"] != "COMPLETED":
        raise ValueError("Incomplete capture")
    return manifest, members


def audit(book_dir, trade_dir):
    _, books = load(book_dir, BOOK)
    manifest, trades = load(trade_dir, TRADES)
    _, updates = book.read_capture(books)
    feed = book.verify_journal(manifest, trades["events.jsonl"], trades["frames.bin"])
    start = max(updates[0]["recv_wall_ns"], feed[0]["recv_wall_ns"])
    end = min(updates[-1]["recv_wall_ns"], feed[-1]["recv_wall_ns"])
    seen = {}
    prints = []
    duplicates = 0
    for event in feed:
        if event["kind"] != "ws_message" or event.get("opcode") != 1:
            continue
        message = json.loads(event["payload"], parse_float=Decimal)
        if message.get("channel") != "trade" or message.get("type") != "update":
            continue
        t = event["recv_wall_ns"]
        if not start <= t <= end:
            continue
        for trade in message["data"]:
            key = trade["trade_id"]
            if key in seen:
                if trade != seen[key]:
                    raise ValueError("Conflicting trade ID")
                duplicates += 1
                continue
            if trade["symbol"] != book.SYMBOL or trade["side"] not in ("buy", "sell"):
                raise ValueError("Unknown trade")
            seen[key] = trade
            prints.append((t, trade))
    if not prints:
        raise ValueError("No trades")
    states, counters = book.sample(updates, [t for t, _ in prints])
    volume = {"buy": Decimal(0), "sell": Decimal(0)}
    for _, trade in prints:
        volume[trade["side"]] += Decimal(trade["qty"])
    return dict(
        start_ns=start,
        end_ns=end,
        trades=len(prints),
        duplicates=duplicates,
        book_valid=sum(s["state"] == "VALID" for s in states),
        buy_btc=str(volume["buy"]),
        sell_btc=str(volume["sell"]),
        delta_btc=str(volume["buy"] - volume["sell"]),
        counters=counters,
    )


if __name__ == "__main__":
    import sys

    print(json.dumps(audit(*sys.argv[1:]), sort_keys=True))
