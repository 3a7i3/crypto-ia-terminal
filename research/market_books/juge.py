"""Juge : le carnet tenu en continu est-il celui que l'exchange publie par HTTPS au même numéro ? HTX et Bitget n'ont pas
de numéro commun : il est cherché, à l'identique sur dix prix de chaque côté, parmi les états récents. + bilan de charge.
Usage : juge.py ETAT LIVE SECONDES [juge [EXCHANGE,...]]"""
import collections, sys, threading, time
from pathlib import Path
from observability.market_books import collect, depth, record
S, L, N = Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]); S.mkdir(parents=True, exist_ok=True); L.mkdir(exist_ok=True)
KEEP, saved = {}, depth.Depth.apply
def apply(self, b, a, last, at):
    saved(self, b, a, last, at); h = KEEP.setdefault(id(self), collections.OrderedDict())
    h[last] = h[at] = (sorted(self.bids.items(), reverse=True)[:50], sorted(self.asks.items())[:50])
    while len(h) > 800: h.popitem(last=False)
JUDGE = len(sys.argv) > 4
if JUDGE: depth.Depth.apply = apply
r = collect.Recorder(S, L, tuple(sys.argv[5].split(",")) if len(sys.argv) > 5 else tuple(collect.FEEDS)); t0 = time.time(); threading.Timer(N, r.stop.set).start(); res = collections.Counter(); ex = {}
U = {"OKX": lambda c, i: (lambda d: (d["seqId"], d))(c.data(f"market/books?instId={i.contract}&sz=100")[0]), "GATE": lambda c, i: (lambda d: (d["id"], d))(c.data(f"order_book?contract={i.contract}&limit=100&interval=0&with_id=true")),
     "HTX": lambda c, i: (lambda d: (d["ts"], d))(c.data(f"linear-swap-ex/market/depth?contract_code={i.contract}&type=step0", plain=True)["tick"]),
     "BITGET": lambda c, i: (lambda d: (d["ts"], d))(c.data(f"merge-depth?productType=usdt-futures&symbol={i.contract}&limit=max&precision=scale0"))}
def judge():
    cs = {x.name: collect.Client(collect.VENUES[x.name], collect.Pace(.3)) for x in r.readers}
    while not r.stop.wait(2):
        for x in r.readers:
            for line in list(x.lines.values()):
                try:
                    if x.name in U:
                        q, d = U[x.name](cs[x.name], line.item); z = float(line.item.size); g = lambda s: [(float(k["p"]), float(k["s"])) if isinstance(k, dict) else (float(k[0]), float(k[1])) for k in d[s]]
                        b, a = [(p, s * z) for p, s in g("bids")], [(p, s * z) for p, s in g("asks")]
                    elif x.feed.photo_by_https: ph = x.feed.photo(cs[x.name], line.item); q, b, a = ph.last, ph.bids, ph.asks
                    else: continue
                    time.sleep(.6); held = KEEP.get(id(line.depth), {}); h = held.get(int(q))
                    if x.name in ("HTX", "BITGET"):
                        top = lambda bids, asks: [(p, round(s, 8)) for p, s in bids[:10] + asks[:10]]; real = top(sorted(b, reverse=True), sorted(a))
                        near = [sum(u == v for u, v in zip(top(*state), real)) for state in list(held.values())]
                        res[x.name, "identique à un état récent" if near and max(near) == 20 else f"au mieux {max(near, default=0)} sur 20"] += 1; continue
                    if h is None: res[x.name, "numéro non vu"] += 1; continue
                    mine = [(p, round(s, 8)) for p, s in h[0][:20] + h[1][:20]]; real = [(p, round(s, 8)) for p, s in sorted(b, reverse=True)[:20] + sorted(a)[:20]]
                    ok = mine == real; res[x.name, "identique" if ok else "différent"] += 1
                    if not ok: ex.setdefault(x.name, [m for m in zip(mine, real) if m[0] != m[1]][:3])
                except Exception as e: res[x.name, repr(e)[:80]] += 1
if JUDGE: threading.Thread(target=judge, daemon=True).start()
threading.Timer(N - 1, lambda: print({x.name: {a: (b["open"], b["gaps"], b["last_gap"]) for a, b in x.state()["books"].items()} | {"err": x.error, "msg": x.messages} for x in r.readers})).start()
r.run(); d = time.time() - t0
import resource
print("processeur %", round(100 * time.process_time() / d, 1), "mémoire Mo", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "octets/s", round(r.written / d)); print(dict(res), ex)
for a in collect.UNITS:
    n = collections.Counter(row[2] + " " + row[0] for row in record.read(S / "carnets", a + "_USDT", int(t0 * 1000) - 9000, int(time.time() * 1000)) if isinstance(row, list)); print(a, dict(sorted(n.items())))
