"""Le carnet tenu en continu est-il celui que l'exchange publie par HTTPS ? Et combien coûte la lecture ?

Usage : ``python research/market_books/juge.py ETAT LIVE SECONDES [juge [EXCHANGE,...]]``, depuis la racine du dépôt.

MEXC, OKX, Gate et KuCoin numérotent leurs carnets : vingt prix de chaque côté sont comparés au même numéro. HTX et Bitget
n'ont pas de numéro commun aux deux voies : dix prix de chaque côté sont cherchés parmi nos états récents.
"""

import collections
import resource
import sys
import threading
import time
from pathlib import Path

from observability.market_books import collect, depth, record

HELD = 800  # états récents gardés par carnet
_apply = depth.Depth.apply
states: dict[int, collections.OrderedDict] = {}
results: collections.Counter = collections.Counter()
differences: dict[str, list] = {}


def remember(self, bids, asks, last, source_ms):
    _apply(self, bids, asks, last, source_ms)
    held = states.setdefault(id(self), collections.OrderedDict())
    held[last] = (sorted(self.bids.items(), reverse=True)[:20], sorted(self.asks.items())[:20])
    while len(held) > HELD:
        held.popitem(last=False)


def top(bids, asks, count: int) -> list:
    return [(price, round(size, 8)) for price, size in [*bids[:count], *asks[:count]]]


def published(reader, client, item):
    """``(numéro ou None, achats, ventes)`` lus par HTTPS, en crypto ; ``None`` si le numéro n'est pas publié."""
    if reader.feed.photo_by_https:
        photo = reader.feed.photo(client, item)
        return photo.last, photo.bids, photo.asks
    name, contract, number = reader.name, item.contract, None
    if name == "OKX":
        book = client.data(f"market/books?instId={contract}&sz=100")[0]
        number = int(book["seqId"])
    elif name == "GATE":
        book = client.data(f"order_book?contract={contract}&limit=100&interval=0&with_id=true")
        number = int(book["id"])
    elif name == "HTX":
        book = client.data(f"linear-swap-ex/market/depth?contract_code={contract}&type=step0", plain=True)["tick"]
    else:
        book = client.data(f"merge-depth?productType=usdt-futures&symbol={contract}&limit=max&precision=scale0")
    sides = []
    for side in ("bids", "asks"):
        rows = [(row["p"], row["s"]) if isinstance(row, dict) else row[:2] for row in book[side]]
        sides.append([(float(price), float(size) * float(item.size)) for price, size in rows])
    return number, *sides


def compare(reader, client, line) -> str:
    number, bids, asks = published(reader, client, line.item)
    bids, asks = sorted(bids, reverse=True), sorted(asks)
    time.sleep(0.6)  # laisse arriver le même état par la connexion continue
    held = states.get(id(line.depth), {})
    if number is None:
        wanted = top(bids, asks, 10)
        near = max((sum(a == b for a, b in zip(top(*state, 10), wanted)) for state in list(held.values())), default=0)
        return "identique à un état récent" if near == 20 else f"au mieux {near} sur 20"
    if number not in held:
        return "numéro non vu"
    mine, wanted = top(*held[number], 20), top(bids, asks, 20)
    if mine == wanted:
        return "identique"
    differences.setdefault(reader.name, [pair for pair in zip(mine, wanted) if pair[0] != pair[1]][:3])
    return "différent"


def judge(recorder) -> None:
    clients = {r.name: collect.Client(collect.VENUES[r.name], collect.Pace(0.3)) for r in recorder.readers}
    while not recorder.stop.wait(2):
        for reader in recorder.readers:
            for line in list(reader.lines.values()):
                try:
                    results[reader.name, compare(reader, clients[reader.name], line)] += 1
                except collect.FAILURES as exc:
                    results[reader.name, repr(exc)[:80]] += 1


def show(recorder) -> None:
    for reader in recorder.readers:
        print(reader.name, reader.state())


def main(state: Path, live: Path, seconds: float, judged: bool, names: tuple[str, ...]) -> None:
    state.mkdir(parents=True, exist_ok=True)
    live.mkdir(parents=True, exist_ok=True)
    recorder = collect.Recorder(state, live, names)
    began = time.time()
    threading.Timer(seconds - 1, show, (recorder,)).start()
    threading.Timer(seconds, recorder.stop.set).start()
    if judged:
        depth.Depth.apply = remember
        threading.Thread(target=judge, args=(recorder,), daemon=True).start()
    recorder.run()
    spent = time.time() - began
    memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    print(f"processeur {100 * time.process_time() / spent:.1f} %, mémoire {memory} Mo, {recorder.written / spent:.0f} octets/s")
    print(dict(results), differences)
    for asset in collect.UNITS:
        rows = record.read(state / "carnets", f"{asset}_USDT", int(began * 1000) - 9_000, collect.now_ms())
        print(asset, dict(sorted(collections.Counter(f"{row[2]} {row[0]}" for row in rows if isinstance(row, list)).items())))


if __name__ == "__main__":
    venues = tuple(sys.argv[5].split(",")) if len(sys.argv) > 5 else tuple(collect.FEEDS)
    main(Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]), len(sys.argv) > 4, venues)
