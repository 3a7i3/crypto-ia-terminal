"""RADAR-OPT-01 : six exchanges simulés, sans réseau ni hasard caché. Sert aux tests et à la longue simulation.

    python tests/radar_opt01_world.py --code DOSSIER --hours 27 --group 0/3 --output SORTIE.jsonl [--incremental --check 4]

Tout dépend de la graine et de l'heure simulée : deux versions du Radar reçoivent donc exactement les mêmes réponses. Une ligne
par passe : résultat, demandes de chaque exchange dans l'ordre, empreinte de chaque fichier publié.
"""

import argparse
import hashlib
import json
import random
import sys
import tempfile
import zlib
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

START = 1_798_588_800 - 86_400 + 72_000  # 20:00 UTC : une simulation de 27 h passe minuit
VENUES = ("MEXC", "OKX", "BITGET", "GATE", "KUCOIN", "HTX")
_NAMES = {"MEXC": "{}_USDT", "OKX": "{}-USDT-SWAP", "BITGET": "{}USDT", "GATE": "{}_USDT", "KUCOIN": "{}USDTM", "HTX": "{}-USDT"}
_STEPS = {
    "Min1": 60, "Min15": 900, "1m": 60, "15m": 900, "1min": 60, "15min": 900, "1": 60, "15": 900,
}  # fmt: skip


def draw(*key) -> random.Random:
    return random.Random("|".join(map(str, key)))


def dice(sides: int, *key) -> int:
    """Même usage que ``draw``, pour un seul tirage, bien plus vite."""
    return zlib.crc32(zlib.crc32("|".join(map(str, key)).encode()).to_bytes(4, "big") + b"cat") % sides


@lru_cache(maxsize=1000)
def _price_of(seed: int, coin: str) -> tuple:
    rng = draw(seed, coin)
    tick = rng.choice([Decimal("0.00000001"), Decimal("0.0001"), Decimal("0.01"), Decimal("0.5")])
    return tick, tick * rng.randrange(40_000, 900_000)


@lru_cache(maxsize=2_000_000)
def _price(seed: int, coin: str, at: int) -> Decimal:
    tick, base = _price_of(seed, coin)
    moved = base * (100_000 + dice(801, seed, coin, at // 60) - 400) / 100_000
    return (moved / tick).to_integral_value() * tick


@lru_cache(maxsize=1_000_000)
def _bar(seed: int, venue: str, coin: str, at: int) -> tuple:
    o, c = _price(seed, coin, at), _price(seed, coin, at + 60)
    amount = Decimal(1 + dice(10**9, seed, venue, coin, at, "v")).scaleb(-(0, 2, 4)[dice(3, seed, venue, coin, at, "s")])
    if not dice(33, seed, venue, coin, at, "z"):
        amount = Decimal(0)
    return o, max(o, c) * Decimal("1.0001"), min(o, c) * Decimal("0.9999"), c, amount


class World:
    """``lost`` : minute absente tant que l'heure n'a pas atteint la valeur. ``changed`` : montant corrigé à partir d'une heure."""

    def __init__(self, seed: int = 1, now_ms: int = START * 1000):
        self.seed, self.now_ms, self.urls = seed, now_ms, {name: [] for name in VENUES}
        self.lost: dict = {}
        self.changed: dict = {}
        self.answers: dict = {}  # (exchange, crypto) : "down", "empty", "dup", "disorder", "late", "cut"
        self.zeros = True  # le même nombre s'écrit parfois avec un zéro de plus d'une lecture à l'autre

    def minute(self, venue: str, coin: str, at: int, whole: bool = False) -> tuple | None:
        now = self.now_ms // 1000
        if at > now or (not whole and now < self.lost.get((venue, coin, at), 0)):
            return None
        o, high, low, c, amount = _bar(self.seed, venue, coin, at)
        if now < at + 65:  # encore en formation
            part = Decimal(max(1, min(60, now - at)))
            return o, max(o, high * part / 60), min(o, low), o, (amount * part / 60).quantize(Decimal("0.0001"))
        since, extra = self.changed.get((venue, coin, at), (None, 0))
        if since is not None and now >= since:
            amount += extra
        if venue == "KUCOIN" and amount == 0:
            return None
        return o, high, low, c, amount

    def merged(self, venue: str, coin: str, at: int, step: int) -> tuple | None:
        # la source connaît son quart d'heure même quand elle a perdu une minute ; chez KuCoin, l'absence veut dire aucun échange
        rows = [self.minute(venue, coin, t, whole=venue != "KUCOIN") for t in range(at, at + step, 60)]
        rows = [r for r in rows if r]
        return (rows[0][0], max(r[1] for r in rows), min(r[2] for r in rows), rows[-1][3], sum(r[4] for r in rows)) if rows else None

    def number(self, value: Decimal, *key) -> Decimal:
        text = format(value, "f")
        more = self.zeros and not dice(20, self.seed, *key, self.now_ms // 60_000)
        return Decimal(text + ("0" if "." in text else ".0")) if more else Decimal(text)

    def get(self, url: str):
        parts = urlsplit(url)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        venue = next(n for n, h in zip(VENUES, ("mexc", "okx", "bitget", "gateio", "kucoin", "hbdm")) if h in parts.netloc)
        self.urls[venue].append(url.split("//", 1)[1])
        if parts.path.endswith("/ping"):
            return {"success": True, "data": self.now_ms}
        if parts.path.endswith("public/time"):
            return {"code": "0", "data": [{"ts": str(self.now_ms)}]}
        name = q.get("interval") or q.get("bar") or q.get("granularity") or q["period"]
        step = _STEPS[name]
        contract = q.get("instId") or q.get("symbol") or q.get("contract") or q.get("contract_code") or parts.path.rsplit("/", 1)[1]
        coin = contract.split("USDT")[0].strip("-_")
        if venue == "MEXC":
            low, high = int(q["start"]), int(q["end"])
        elif venue == "OKX":
            high = int(q["after"]) // 1000 - step
            low = high - (int(q["limit"]) - 1) * step
        elif venue == "BITGET":
            low, high = int(q["startTime"]) // 1000 + step, int(q["endTime"]) // 1000
        elif venue == "KUCOIN":
            low, high = int(q["from"]) // 1000, int(q["to"]) // 1000
        else:
            low, high = int(q["from"]), int(q["to"])
        how = self.answers.get((venue, coin))
        if how == "down":
            raise OSError("panne simulée")
        rows = []
        for at in range(-(-low // step) * step, high + 1, step):
            bar = self.minute(venue, coin, at) if step == 60 else self.merged(venue, coin, at, step)
            if bar and not (how == "late" and step == 60 and at > self.now_ms // 1000 - 400):
                rows.append((at, [self.number(v, venue, coin, at, i) for i, v in enumerate(bar)]))
        if how == "empty":
            rows = []
        if how == "dup" and rows:
            rows.append(rows[-1])
        if how == "disorder":
            draw(self.seed, venue, coin, self.now_ms).shuffle(rows)
        if how == "cut":
            rows = rows[: len(rows) // 2]
        return self.shape(venue, rows)

    def shape(self, venue: str, rows: list):
        ms = [(at * 1000, *map(str, b[:4]), "1", str(b[4]), str(b[4])) for at, b in rows]
        if venue == "MEXC":
            names = ("open", "high", "low", "close", "amount")
            columns = {n: [b[i] for _, b in rows] for i, n in enumerate(names)}
            return {"success": True, "data": {"time": [at for at, _ in rows], "vol": [Decimal(1)] * len(rows), **columns}}
        if venue == "OKX":
            return {"code": "0", "data": [[str(r[0]), *r[1:7], r[7]] for r in ms][::-1]}
        if venue == "BITGET":
            return {"code": "00000", "data": [[str(r[0]), *r[1:7]] for r in ms]}
        if venue == "GATE":
            return [{"t": at, **dict(zip(("o", "h", "l", "c", "sum"), map(str, b))), "v": 1} for at, b in rows]
        if venue == "KUCOIN":
            return {"code": "200000", "data": [[at * 1000, *b[:4], 1, b[4]] for at, b in rows]}
        fields = ("open", "high", "low", "close")
        return {"status": "ok", "data": [{"id": at, **dict(zip(fields, b)), "vol": 2, "trade_turnover": b[4] * 2} for at, b in rows]}


class Radar:
    """Les bougies d'une version du Radar, sur un ``World``. ``check`` : ``None`` pour le calcul habituel."""

    def __init__(self, world: World, folder: Path, check: int | None = None):
        from observability.scanner_radar import bars_collect, collect

        self.world, self.collect, self.source, self.check = world, collect, bars_collect, check
        self.live, self.notes = folder / "live", folder / "notes"
        self.live.mkdir(parents=True, exist_ok=True)
        self.notes.mkdir(exist_ok=True)

    def market(self, coin: str, venue: str, per: int = 1):
        return self.source.Market(f"{coin}_USDT", venue, _NAMES[venue].format(coin), per)

    def step(self, markets, prune: bool = True) -> dict:
        """Une passe ; ``markets`` : paires ``(crypto, exchange)``."""
        world, now = self.world, self.world.now_ms
        world.urls = {name: [] for name in VENUES}
        found = [self.market(*m) for m in markets]
        make, venues = self.collect.Client, self.collect.VENUES
        clients = {n: make(venues[n], get=world.get, clock=lambda: 0.0, sleep=lambda _: None) for n in VENUES}
        quick, more = None, {}
        if self.check is not None:
            from observability.scanner_radar import bars_index

            quick = bars_index.Incremental(self.notes, self.collect.encode, self.collect.store, self.check)
            more = {"incremental": quick}
        try:
            out = self.source.publish(clients, self.live, found, self.collect.write, 1, 60_000, lambda: now, **more)
        finally:
            if quick:
                quick.finish(self.live, now)
        if prune:
            for path in self.live.glob("*_USDT.json"):  # âge réel sans rapport avec l'heure simulée
                read = json.loads(path.read_bytes().split(b',"change', 1)[0] + b"}")["read_ms"]
                if path.stem not in {m.symbol for m in found} and now - read > self.source.DROP_AFTER_MS:
                    path.unlink()
        self.quick = quick
        return {"now": now, "out": out, "urls": {k: v for k, v in world.urls.items() if v}, "files": self.prints()}

    def prints(self) -> dict:
        return {p.stem: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(self.live.glob("*_USDT.json"))}


def events(world: World, coins: list, minute: int) -> list:
    """Accidents d'une minute, tirés d'avance ; rend les marchés suivis à cette minute."""
    now, markets = world.now_ms // 1000 // 60 * 60, []
    world.answers = {}
    for i, coin in enumerate(coins):
        venue = VENUES[i % 6] if (minute // 500 + i) % 7 else VENUES[(i + 1) % 6]  # change parfois de référence
        rng = draw(world.seed, "e", coin, minute)
        luck = rng.random()
        if luck < 0.004:
            world.lost[venue, coin, now + 60] = now + 60 * rng.choice([3, 8, 40, 10**6])
        elif luck < 0.02:
            world.changed[venue, coin, now - 60 * rng.randrange(1, 5)] = (now + 60, Decimal("7.25"))
        elif luck < 0.024:
            world.changed[venue, coin, now - 60 * rng.randrange(8, 1400)] = (now + 60, Decimal("3.5"))
        elif luck < 0.05:
            world.answers[venue, coin] = rng.choice(["down", "empty", "dup", "disorder", "disorder", "late", "cut"])
        away = draw(world.seed, "a", coin).randrange(100, 1200)
        if not (away <= minute < away + 25 or away + 200 <= minute < away + 340):  # sort, revient avant puis après l'oubli
            markets.append((coin, venue))
    return markets


def simulate(args) -> None:
    sys.path.insert(0, args.code)
    part, of = map(int, args.group.split("/"))
    coins = [f"C{n}" for n in range(args.coins)]
    world = World(args.seed)
    with tempfile.TemporaryDirectory() as folder, args.output.open("w") as stream:
        radar, at = Radar(world, Path(folder), args.check if args.incremental else None), START + 60 * args.first
        for minute in range(args.first, args.first + (args.minutes or args.hours * 60)):
            at += 60
            second = draw(args.seed, "s", minute).choice([2, 14.999, 15, 15.001, 30, 59.9])
            back = {700: -90, 701: -3600}.get(minute, 0)  # l'horloge recule, puis revient
            world.now_ms = int((at + second + back) * 1000)
            markets = [m for i, m in enumerate(events(world, coins, minute)) if i % of == part]
            row = radar.step(markets)
            row["urls"] = {k: hashlib.sha256("\n".join(v).encode()).hexdigest() for k, v in row["urls"].items()}
            quick = radar.quick
            note = {"counts": quick.counts, "why": quick.why, "divergent": quick.divergent} if quick else None
            stream.write(json.dumps({"minute": minute, **row, "note": note}) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--code", required=True)
    parser.add_argument("--hours", type=int, default=27)
    parser.add_argument("--first", type=int, default=0, help="minute de départ ; minuit UTC est la minute 239")
    parser.add_argument("--minutes", type=int, help="remplace --hours")
    parser.add_argument("--group", default="0/1")
    parser.add_argument("--coins", type=int, default=12)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--incremental", action="store_true")
    parser.add_argument("--check", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    simulate(parser.parse_args())
