"""Positions publiques d'adresses Hyperliquid. Lecture seule : ni clé, ni ordre, ni lien avec une identité.

Une adresse est découverte quand elle échange un des actifs suivis ; son compte public donne ensuite ses positions et
leur prix de liquidation, calculé par Hyperliquid. Le relevé est donc un échantillon d'adresses actives, jamais tout le
marché. Une adresse qui n'a rien échangé depuis le début de la lecture n'y figure pas.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import re
import ssl
import threading
import time
import urllib.parse

from observability.scanner_radar.compute import SourceInvalid

from .texts import Texts, encode

SCHEMA = "market-tape-traders/1"
FLOW_SCHEMA = "market-tape-trader-flows/1"
CHART_SCHEMA = "market-tape-wallet-chart/1"
DETAIL_SCHEMA = "market-tape-trader-details/1"
DETAILS = ("fills", "alerts", "curve", "side")
HOST = "api.hyperliquid.xyz"
ADDRESS = re.compile(r"0x[0-9a-f]{40}")
KEPT = 400  # adresses gardées, par plus grosse position sur un actif suivi
SMALLEST_USD = 25_000  # position minimale pour garder une adresse
QUEUE = 5_000
AGAIN_MS = 3 * 3_600_000  # délai avant de relire une adresse trop petite
CLOSED_MS = 24 * 3_600_000  # une position fermée reste visible un jour
MARKS_EVERY_S, TRADES_EVERY_S, RECORD_EVERY_S, FILLS_EVERY_S, SIDE_EVERY_S = 30.0, 8.0, 10.0, 12.0, 12.0
CHART_EVERY_S, CHART_BARS, HOUR_MS = 20.0, 240, 3_600_000  # bougies d'une heure, dix jours, pour chaque actif détenu
FIRST = 100  # les plus gros comptes, dont les ordres sont relus une fois sur deux
ORDERS_KEPT, ORDER_COINS = 8, 60  # par crypto, puis par compte : les plus gros
THIRD = "xyz"  # marché tiers d'Hyperliquid (actions, matières premières) ; les autres pèsent moins de 3 % des positions tierces
FILLS = 2_000  # exécutions rendues au plus par appel ; au-delà de vingt, l'appel coûte plus cher
FILLS_KEPT, FILL_DAYS, FILLS_AGAIN_MS = 40, 31, 10 * 60_000
DISTANCES_PCT = (10.0, 5.0, 2.0)  # distance à la liquidation dont le franchissement est signalé
HEALTHS = (2.0, 1.25)  # valeur du compte divisée par la marge de maintien : liquidation à 1
EXPOSED_PCT = 1.0  # part des montants lus, au bord de leur liquidation, à partir de laquelle une crypto est signalée
REARM = 1.2  # un seuil franchi n'est signalé de nouveau qu'après s'en être éloigné de 20 %
ALERTS, ALERTS_MS, FRAGILE_AGAIN_MS = 30, 7 * 86_400_000, 45_000
RECORD_AGAIN_MS = 6 * 3_600_000  # résultats passés d'une adresse, relus quatre fois par jour
REREADS = 3  # une découverte pour deux relectures : une position à jour vaut mieux qu'une adresse de plus
SLOT_MS = 5 * 60_000
FLOW_DAYS = 60
LONGEST_GAP_MS = 15 * 60_000
FAST = 30.0  # volume d'un mois divisé par les positions du moment : l'adresse échange chaque jour autant qu'elle détient
SMALL_MOVE_USD = 1_000  # en dessous, le mouvement change la position gardée sans être noté
WEIGHT_PER_MIN = 850  # Hyperliquid accepte 1 200 par minute et par adresse IP
MAX_RESPONSE = 8_000_000
TIMEOUT_S = 10


class Info:
    """Adresse publique ``/info`` ; chaque appel paie son poids avant de partir."""

    def __init__(self, stop: threading.Event, post=None):
        self._stop, self._post, self._link, self._next = stop, post or self._send, None, 0.0
        self._context = ssl.create_default_context()

    def ask(self, weight: int, **body):
        at = max(time.monotonic(), self._next)
        self._next = at + weight * 60 / WEIGHT_PER_MIN
        if self._stop.wait(max(0.0, at - time.monotonic())):
            raise InterruptedError("arrêt demandé")
        return self._post(body)

    def charge(self, weight: float) -> None:
        """Poids connu seulement après la réponse."""
        self._next += weight * 60 / WEIGHT_PER_MIN

    def slow_down(self, seconds: float) -> None:
        self._next = max(self._next, time.monotonic() + seconds)

    def _send(self, body: dict):
        try:
            if self._link is None:
                proxy = urllib.parse.urlsplit(os.environ.get("HTTPS_PROXY", ""))  # absent en production
                host, port = (proxy.hostname, proxy.port) if proxy.hostname else (HOST, 443)
                self._link = http.client.HTTPSConnection(host, port, timeout=TIMEOUT_S, context=self._context)
                if proxy.hostname:
                    self._link.set_tunnel(HOST)
            headers = {"Content-Type": "application/json", "User-Agent": "market-tape"}
            self._link.request("POST", "/info", json.dumps(body), headers)
            answer = self._link.getresponse()
            raw = answer.read(MAX_RESPONSE + 1)
            if answer.status != 200 or len(raw) > MAX_RESPONSE:
                if answer.status == 429:
                    self.slow_down(30.0)
                raise OSError(f"HTTP {answer.status}")
            return json.loads(raw)
        except BaseException:
            if self._link:
                self._link.close()
            self._link = None
            raise


def _float(value) -> float | None:
    """``None`` : absent ; un nombre illisible ou infini est refusé."""
    if value is None:
        return None
    value = float(value)
    if not math.isfinite(value):
        raise SourceInvalid("nombre")
    return value


def positions(answer: dict) -> tuple[float | None, dict[str, dict]]:
    """Valeur du compte et toutes ses positions."""
    found = {}
    for entry in answer["assetPositions"]:
        row = entry["position"]
        quantity = _float(row["szi"])
        if not quantity:
            continue
        found[row["coin"]] = {
            "quantity": quantity, "entry": _float(row["entryPx"]), "usd": _float(row["positionValue"]),
            "pnl": _float(row["unrealizedPnl"]), "leverage": int(row["leverage"]["value"]),
            "cross": row["leverage"]["type"] == "cross", "liquidation": _float(row.get("liquidationPx")),
            "margin": _float(row.get("marginUsed")),
        }  # fmt: skip
    return _float(answer["marginSummary"]["accountValue"]), found


def margins(answer: dict) -> dict:
    """Marge du compte telle que publiée. ``cross`` : valeur qui garantit les positions croisées."""
    return {
        "free": _float(answer.get("withdrawable")), "used": _float(answer["marginSummary"].get("totalMarginUsed")),
        "maintenance": _float(answer.get("crossMaintenanceMarginUsed")),
        "cross": _float((answer.get("crossMarginSummary") or {}).get("accountValue")),
    }  # fmt: skip


def health(margin: dict | None) -> float | None:
    """Valeur qui garantit les positions croisées, divisée par la marge de maintien. À 1, Hyperliquid liquide."""
    if not margin or margin["cross"] is None or not margin["maintenance"]:
        return None
    return margin["cross"] / margin["maintenance"]


def executions(answer: list, address: str) -> list[list]:
    """Exécutions des contrats principaux, de la plus récente à la plus ancienne, réunies par minute, crypto et sens :
    ``[heure, crypto, sens publié, quantité, prix moyen, PnL réalisé avant frais, nombre, liquidation subie]``."""
    out: dict[tuple, list] = {}
    for row in sorted(answer, key=lambda row: -row["time"]):
        coin = row["coin"]
        if not _main(coin):
            continue
        size, price = _float(row["sz"]), _float(row["px"])
        held = out.setdefault((row["time"] // 60_000, coin, row["dir"]), [row["time"], coin, row["dir"], 0.0, 0.0, 0.0, 0, False])
        held[4] = (held[4] * held[3] + price * size) / (held[3] + size) if held[3] + size else price
        held[3] += size
        held[5] += _float(row["closedPnl"])
        held[6] += 1
        held[7] = held[7] or ((row.get("liquidation") or {}).get("liquidatedUser") or "").lower() == address
    return list(out.values())


def _main(coin: str) -> bool:
    """Contrat principal d'Hyperliquid : ni comptant, ni marché tiers."""
    return not coin.startswith("@") and "/" not in coin and ":" not in coin


def orders(answer: list) -> dict:
    """Ordres en attente par crypto. Une limite attend dans le carnet ; un ordre à seuil (``stop``, ``take``) ne part qu'à son prix.
    ``rows`` : ``[genre, achat, prix, dollars, ne fait que réduire]``, les plus gros ; dollars nuls : toute la position."""
    out: dict[str, dict] = {}
    for row in answer:
        coin, trigger = row["coin"], bool(row["isTrigger"])
        if not _main(coin) and not coin.startswith(f"{THIRD}:"):
            continue
        kind = "limit" if not trigger else "take" if row["orderType"].startswith("Take") else "stop"
        price, size, buy = _float(row["triggerPx"] if trigger else row["limitPx"]), _float(row["sz"]), row["side"] == "B"
        held = out.setdefault(coin, {"count": 0, "buy": 0.0, "sell": 0.0, "stops": 0, "rows": []})
        held["count"] += 1
        if trigger:
            held["stops"] += 1
        else:
            held["buy" if buy else "sell"] += price * size
        held["rows"].append([kind, buy, price, price * size or None, bool(row["reduceOnly"])])
    for held in out.values():
        # Les seuils puis les sorties d'abord : ils disent où le compte coupe ou encaisse.
        held["rows"] = sorted(held["rows"], key=lambda row: (row[0] == "limit", not row[4], -(row[3] or math.inf)))[:ORDERS_KEPT]
    kept = sorted(out, key=lambda coin: (-out[coin]["stops"], -out[coin]["buy"] - out[coin]["sell"]))[:ORDER_COINS]
    return {coin: out[coin] for coin in kept}


def result(answer: list) -> dict:
    """Résultat en dollars sur les contrats perpétuels, publié par Hyperliquid, et volume échangé en un mois."""
    periods = dict(answer)

    def total(name: str) -> float | None:
        rows = periods[name]["pnlHistory"]
        return _float(rows[-1][1]) if rows else None

    return {
        "week": total("perpWeek"), "month": total("perpMonth"), "all": total("perpAllTime"),
        "volume_month": _float(periods["perpMonth"]["vlm"]),
        "curve": [[int(at), round(_float(value))] for at, value in periods["perpMonth"]["pnlHistory"]],
    }  # fmt: skip


def turnover(account: dict) -> float | None:
    """Nombre de fois où l'adresse échange en un mois la valeur de ses positions du moment."""
    volume, total = (account.get("record") or {}).get("volume_month"), account.get("total_usd")
    return volume / total if volume is not None and total else None


def real_leverage(account: dict) -> float | None:
    """Toutes les positions du compte, divisées par sa valeur. Le levier choisi n'est qu'un plafond."""
    total, equity = account.get("total_usd"), account["equity"]
    return total / equity if total is not None and equity and equity > 0 else None


def moved(before: dict | None, now: dict | None) -> float:
    """Dollars achetés (positif) ou vendus entre deux lectures, au prix de la dernière position connue."""
    row = now or before
    price = row["usd"] / abs(row["quantity"])
    return ((now["quantity"] if now else 0.0) - (before["quantity"] if before else 0.0)) * price


def changed(before: dict | None, now: dict | None) -> str | None:
    """Ce qui a changé entre deux lectures ; ``None`` : rien."""
    old, new = before["quantity"] if before else 0.0, now["quantity"] if now else 0.0
    if old == new:
        return None
    if not new:
        return "close"
    if not old:
        return "open"
    if old * new < 0:
        return "flip"
    return "increase" if abs(new) > abs(old) else "reduce"


class Traders:
    def __init__(self, assets, stop: threading.Event, post=None):
        self.assets, self.stop, self.info = tuple(assets), stop, Info(stop, post)
        self.lock = threading.Lock()
        self.accounts: dict[str, dict] = {}
        self._texts = Texts()  # textes de ``portefeuilles.json``, lus par le seul fil qui écrit
        self.marks: dict[str, dict] = {}
        self.queue: dict[str, float] = {}  # adresse à découvrir → plus gros échange vu
        self.small: dict[str, int] = {}  # adresse trop petite → heure de lecture
        self.since_ms: int | None = None
        self.checked = 0
        self.read_ms: int | None = None
        self.prices: dict[str, float] = {}  # dernier prix de chaque contrat, suivi ou non
        self.error: list | None = None
        self.flows_since: int | None = None  # premier relevé des mouvements
        self.charted: dict[str, int] = {}  # actif → heure de lecture de ses bougies
        self.charts: list[dict] = []  # bougies pas encore écrites
        self.moves: list[list] = []  # mouvements pas encore écrits
        # Actif → tranche → achats, ventes, mouvements, puis achats et ventes des seules adresses rapides.
        self.flows: dict[str, dict[int, list]] = {asset: {} for asset in self.assets}

    # ── Lecture ──────────────────────────────────────────────────────────────
    def read_marks(self, at_ms: int) -> None:
        meta, contexts = self.info.ask(20, type="metaAndAssetCtxs")
        for row, context in zip(meta["universe"], contexts, strict=True):
            if (price := _float(context.get("markPx"))) is not None:
                self.prices[row["name"]] = price
            if row["name"] in self.assets:
                self.marks[row["name"]] = {"price": _float(context["markPx"]), "max_leverage": int(row["maxLeverage"]),
                                             "oi_usd": _float(context["openInterest"]) * _float(context["markPx"])}  # fmt: skip

        with self.lock:
            for address in self.accounts:
                self.watch(address, at_ms)

    def discover(self, asset: str, at_ms: int) -> None:
        for trade in self.info.ask(20, type="recentTrades", coin=asset):
            usdt = float(trade["px"]) * float(trade["sz"])
            for address in trade["users"]:
                address = address.lower()
                if ADDRESS.fullmatch(address) is None or address in self.accounts:
                    continue
                if at_ms - self.small.get(address, 0) >= AGAIN_MS:
                    self.queue[address] = max(usdt, self.queue.get(address, 0.0))
        if len(self.queue) > QUEUE:
            self.queue = dict(sorted(self.queue.items(), key=lambda entry: -entry[1])[: QUEUE // 2])
        self.since_ms = self.since_ms or at_ms

    def read(self, address: str, at_ms: int) -> None:
        self.queue.pop(address, None)
        answer = self.info.ask(2, type="clearinghouseState", user=address)
        equity, found = positions(answer)
        with self.lock:
            self.keep(address, equity, found, at_ms, _float(answer["marginSummary"].get("totalNtlPos")), margins(answer))
            if address in self.accounts:
                self.watch(address, at_ms)
        self.read_ms = at_ms
        self.flows_since = self.flows_since or at_ms

    def read_record(self, at_ms: int) -> None:
        """Résultats de l'adresse dont le relevé est le plus ancien, s'il est à refaire."""
        with self.lock:
            address = min(self.accounts, key=lambda name: (self.accounts[name].get("record") or {}).get("at", 0), default=None)
            held = (self.accounts[address].get("record") or {}).get("at", 0) if address else at_ms
        if at_ms - held < RECORD_AGAIN_MS:
            return
        try:
            found = result(self.info.ask(20, type="portfolio", user=address))
        except (KeyError, IndexError, TypeError, ValueError):
            found = {}  # réponse illisible : rien n'est affirmé, et l'adresse suivante passe
        with self.lock:
            if address in self.accounts:
                self.accounts[address]["curve"] = found.pop("curve", [])
                self.accounts[address]["record"] = {**found, "at": at_ms}

    def read_fills(self, at_ms: int) -> int:
        """Exécutions de l'adresse qui a bougé depuis sa dernière lecture, la plus en retard d'abord. Rend le nombre lu."""
        with self.lock:
            waiting = [
                ((held or {}).get("at", 0), -self._size(name), name)
                for name, account in self.accounts.items()
                if (held := account.get("fills")) is None
                or at_ms - held["at"] >= FILLS_AGAIN_MS and (held["behind"] or account.get("moved_ms", 0) > held["at"])
            ]
            if not waiting:
                return 0
            address = min(waiting)[2]
            held = self.accounts[address].get("fills")
        if held is None:
            answer = self.info.ask(20, type="userFills", user=address, aggregateByTime=True)
        else:
            answer = self.info.ask(20, type="userFillsByTime", user=address, startTime=held["until_ms"] + 1, aggregateByTime=True)
        self.info.charge(len(answer) / 20)
        found = executions(answer, address)
        times = [row["time"] for row in answer]
        if held is None:
            full = len(answer) >= FILLS  # liste pleine : ce qui précède n'est pas connu
            held = {"from_ms": min(times) if full else None, "until_ms": at_ms, "rows": [], "days": {}}
        days = {int(day): value for day, value in held["days"].items() if int(day) > at_ms - FILL_DAYS * 86_400_000}
        for row in found:
            day = row[0] // 86_400_000 * 86_400_000
            if day > at_ms - FILL_DAYS * 86_400_000:
                days[day] = days.get(day, 0.0) + row[5]
        behind = "at" in held and len(answer) >= FILLS  # la suite viendra à la prochaine lecture
        with self.lock:
            if address in self.accounts:
                self.accounts[address]["fills"] = {
                    "at": at_ms, "from_ms": held["from_ms"], "until_ms": max(times, default=held["until_ms"]), "behind": behind,
                    "rows": [*found, *held["rows"]][:FILLS_KEPT], "days": days,
                }  # fmt: skip
        return len(answer)

    def read_side(self, at_ms: int) -> None:
        """Ordres en attente et positions du marché tiers : une fois sur deux un des plus gros comptes, sinon le plus en retard."""
        with self.lock:
            self._side = not getattr(self, "_side", False)
            names = sorted(self.accounts, key=lambda name: -(self.accounts[name].get("total_usd") or 0.0))[: FIRST if self._side else None]
            address = min(names, key=lambda name: (self.accounts[name].get("side") or {}).get("at", 0), default=None)
        if address is None:
            return
        found = self.info.ask(20, type="frontendOpenOrders", user=address)
        third = positions(self.info.ask(2, type="clearinghouseState", user=address, dex=THIRD))[1]
        if third:
            found = [*found, *self.info.ask(20, type="frontendOpenOrders", user=address, dex=THIRD)]
        with self.lock:
            if address in self.accounts:
                self.accounts[address]["side"] = {"at": at_ms, "count": sum(_main(row["coin"]) or row["coin"].startswith(f"{THIRD}:") for row in found), "orders": orders(found), "third": third}

    def read_chart(self, at_ms: int) -> bool:
        """Bougies d'un actif détenu : d'abord ceux jamais lus, du plus gros au plus petit, puis le plus ancien.
        ``True`` : il en reste à lire une première fois."""
        held: dict[str, float] = {}
        with self.lock:
            for account in self.accounts.values():
                for coin, row in [*account["positions"].items(), *(account.get("side") or {}).get("third", {}).items()]:
                    if row["quantity"]:
                        held[coin] = held.get(coin, 0.0) + row["usd"]
        coin = min(held, key=lambda name: (self.charted.get(name, 0), -held[name]), default=None)
        if coin is None or at_ms - self.charted.get(coin, 0) < HOUR_MS // 4:
            return False
        self.charted[coin] = at_ms  # un actif illisible passe son tour
        start = (at_ms // HOUR_MS - CHART_BARS + 1) * HOUR_MS
        answer = self.info.ask(24, type="candleSnapshot", req={"coin": coin, "interval": "1h", "startTime": start, "endTime": at_ms})
        rows = [[int(row["t"]), *(_float(row[key]) for key in "ohlc")] for row in answer]
        self.charts.append({"schema": CHART_SCHEMA, "coin": coin, "at": at_ms, "rows": rows})
        return any(name not in self.charted for name in held)

    def take_charts(self) -> list[dict]:
        taken, self.charts = self.charts, []
        return taken

    def watch(self, address: str, at_ms: int) -> None:
        """Signale un seuil franchi, une fois : distance à la liquidation d'une position, puis marge du compte."""
        account = self.accounts[address]
        checks = {"": (health(account.get("margin")), HEALTHS)}
        for coin, row in account["positions"].items():
            price = self.prices.get(coin)
            if row["liquidation"] is not None and price:
                checks[coin] = (abs(row["liquidation"] / price - 1) * 100, DISTANCES_PCT)
        old, levels = account.get("levels", {}), {}
        for coin, (value, limits) in checks.items():
            if value is None:
                continue
            level, before = sum(value <= limit for limit in limits), old.get(coin)
            if before is not None and level < before:
                level = max(level, min(before, sum(value <= limit * REARM for limit in limits)))
            elif before is not None and level > before:
                usd = account["positions"][coin]["usd"] if coin else account.get("total_usd")
                self.alert(account, [at_ms, "liquidation" if coin else "margin", coin or None, limits[level - 1], value, usd])
            levels[coin] = level
        account["levels"] = levels

    @staticmethod
    def alert(account: dict, row: list) -> None:
        kept = [held for held in account.get("alerts", []) if held[0] > row[0] - ALERTS_MS]
        account["alerts"] = [row, *kept][:ALERTS]

    def note(self, address: str, asset: str, kind: str, before: dict | None, now: dict | None, read_ms: int, at_ms: int):
        """Garde un mouvement : une ligne pour l'étude, et la somme de sa tranche de cinq minutes."""
        usd = moved(before, now)
        if abs(usd) >= SMALL_MOVE_USD:
            old, new = (row["quantity"] if row else 0.0 for row in (before, now))
            self.moves.append([at_ms, read_ms, address, asset, kind, old, new, round(usd)])
            if asset in self.flows and at_ms - read_ms <= LONGEST_GAP_MS:  # après un arrêt, l'heure du mouvement n'est pas connue
                slot = self.flows[asset].setdefault(at_ms // SLOT_MS * SLOT_MS, [0] * 5)
                slot[0 if usd > 0 else 1] += round(abs(usd))
                slot[2] += 1
                if (turnover(self.accounts.get(address, {})) or 0.0) >= FAST:
                    slot[3 if usd > 0 else 4] += round(abs(usd))
        return usd

    def keep(self, address: str, equity: float | None, found: dict[str, dict], at_ms: int, total: float | None = None, margin=None) -> None:
        held = self.accounts.get(address)
        if held is None:
            self.checked += address not in self.small  # une adresse trop petite est relue, pas recomptée
            if not any(row["usd"] >= SMALLEST_USD for asset, row in found.items() if asset in self.assets):
                self.small[address] = at_ms
                return
            held = {"since_ms": at_ms, "positions": {}}
        before = held["positions"]
        # Une version précédente ne gardait que les actifs suivis : les autres positions n'y étaient pas « fermées ».
        whole = address in self.accounts and "margin" in held
        merged, moves = {}, []
        for asset in {*before, *found}:
            old, now = before.get(asset), found.get(asset)
            # Au premier relevé, ce qui précédait est inconnu : aucune évolution n'est annoncée.
            kind = changed(old, now) if whole or address in self.accounts and asset in self.assets else None
            if kind in ("increase", "reduce") and abs(moved(old, now)) < SMALL_MOVE_USD:
                kind = None
            row = now or {**old, "quantity": 0.0, "usd": 0.0, "pnl": None, "liquidation": None, "margin": None}
            if kind:
                known = old if old and old["quantity"] else None
                event = [kind, at_ms, round(self.note(address, asset, kind, known, now, held["read_ms"], at_ms))]
                moves.append([at_ms, kind, asset, None, None, abs(event[2])])
            else:
                event = (old or {}).get("event")
            if now is None and at_ms - event[1] > CLOSED_MS:
                continue
            merged[asset] = {**row, "event": event}
        self.accounts[address] = {**held, "read_ms": at_ms, "equity": equity, "total_usd": total, "margin": margin, "positions": merged}
        if moves:
            self.accounts[address]["moved_ms"] = at_ms
        for row in moves:
            if row[1] in ("open", "close", "flip") and row[5] >= SMALLEST_USD:
                self.alert(self.accounts[address], row)
        if not any(asset in self.assets for asset in merged):
            del self.accounts[address]
            self.small[address] = at_ms
        elif len(self.accounts) > KEPT:
            self.small[(least := min(self.accounts, key=self._size))] = at_ms
            del self.accounts[least]

    def _size(self, address: str) -> float:
        return max((row["usd"] for asset, row in self.accounts[address]["positions"].items() if asset in self.assets), default=0.0)

    def next_address(self) -> str | None:
        """Alterne une découverte, l'adresse lue depuis le plus longtemps, et une adresse proche de sa liquidation."""
        oldest = min(self.accounts, key=lambda name: self.accounts[name]["read_ms"], default=None)
        largest = max(self.queue, key=self.queue.__getitem__, default=None)
        self._turn = (getattr(self, "_turn", -1) + 1) % REREADS
        if self._turn == 1 and oldest:
            newest = max(account["read_ms"] for account in self.accounts.values())
            near = [
                name for name, account in self.accounts.items()
                if account["read_ms"] < newest - FRAGILE_AGAIN_MS and account["positions"]
                and any(level == len(DISTANCES_PCT if coin else HEALTHS) for coin, level in account.get("levels", {}).items())
            ]  # fmt: skip
            return min(near, key=lambda name: self.accounts[name]["read_ms"], default=oldest)
        return oldest or largest if self._turn else largest or oldest

    def follow(self, now_ms, failures) -> None:
        marks_due = trades_due = record_due = fills_due = side_due = chart_due = 0.0
        turn = 0
        while not self.stop.is_set():
            try:
                if time.monotonic() >= marks_due:
                    marks_due = time.monotonic() + MARKS_EVERY_S
                    self.read_marks(now_ms())
                if time.monotonic() >= trades_due:
                    trades_due = time.monotonic() + TRADES_EVERY_S
                    turn += 1
                    self.discover(self.assets[turn % len(self.assets)], now_ms())
                if time.monotonic() >= record_due:
                    record_due = time.monotonic() + RECORD_EVERY_S
                    self.read_record(now_ms())
                if time.monotonic() >= fills_due:
                    fills_due = time.monotonic() + FILLS_EVERY_S
                    if self.read_fills(now_ms()) >= FILLS // 2:
                        fills_due += 2 * FILLS_EVERY_S  # première lecture d'un gros historique : elle coûte six fois plus
                if time.monotonic() >= side_due:
                    side_due = time.monotonic() + SIDE_EVERY_S
                    self.read_side(now_ms())
                if time.monotonic() >= chart_due:
                    chart_due = time.monotonic() + CHART_EVERY_S
                    if self.read_chart(now_ms()):
                        chart_due -= CHART_EVERY_S / 2  # après l'installation, remplir deux fois plus vite
                if address := self.next_address():
                    self.read(address, now_ms())
                else:
                    self.stop.wait(1.0)
            except InterruptedError:
                return
            except failures as exc:
                self.error = [now_ms(), f"{type(exc).__name__}: {exc}"[:160]]
                self.stop.wait(5.0)
            oldest = now_ms() - AGAIN_MS
            if len(self.small) > 4 * QUEUE:
                self.small = {name: at for name, at in self.small.items() if at > oldest}

    # ── Publication ──────────────────────────────────────────────────────────
    def document(self, at_ms: int) -> dict | None:
        if self.read_ms is None or not self.marks:
            return None
        with self.lock:
            accounts = {name: {key: value for key, value in row.items() if key not in DETAILS} for name, row in self.accounts.items()}
        return {
            "schema": SCHEMA, "written_ms": at_ms, "read_ms": self.read_ms, "since_ms": self.since_ms, "checked": self.checked,
            "smallest_usd": SMALLEST_USD, "marks": dict(self.marks), "prices": dict(self.prices), "accounts": accounts, "error": self.error,
        }  # fmt: skip

    def details(self, at_ms: int) -> dict:
        """Ce que seule la fiche d'un portefeuille montre, à part pour ne pas alourdir l'autre document."""
        with self.lock:
            accounts = {name: {key: row[key] for key in DETAILS if key in row} for name, row in self.accounts.items()}
        return {"schema": DETAIL_SCHEMA, "written_ms": at_ms, "accounts": accounts}

    def details_text(self, at_ms: int) -> bytes:
        """Les octets exacts de ``encode(self.details(at_ms))``.

        ``fills``, ``alerts``, ``curve`` et ``side`` sont toujours remplacés, jamais modifiés sur place : seuls ceux qui
        viennent d'être relus sont remis en texte."""
        doc = self.details(at_ms)
        accounts = doc.pop("accounts")
        texts = iter(self._texts.of(((name, key), value) for name, row in accounts.items() for key, value in row.items()))
        rows = [encode(name) + b":{" + b",".join(encode(key) + b":" + next(texts) for key in row) + b"}" for name, row in accounts.items()]
        return encode(doc)[:-1] + b',"accounts":{' + b",".join(rows) + b"}}"

    def restore_details(self, doc: dict) -> None:
        if doc["schema"] != DETAIL_SCHEMA:
            raise ValueError("schéma")
        for name, row in doc["accounts"].items():
            if name in self.accounts:
                self.accounts[name].update({key: row[key] for key in DETAILS if key in row})

    def take_moves(self) -> list[list]:
        """Mouvements à écrire, rendus une seule fois."""
        with self.lock:
            out, self.moves = self.moves, []
        return out

    def flow_document(self, asset: str, at_ms: int) -> dict:
        with self.lock:
            oldest = at_ms - FLOW_DAYS * 86_400_000
            slots = self.flows[asset] = {at: row for at, row in self.flows[asset].items() if at >= oldest}
            rows = [[at, *row] for at, row in sorted(slots.items())]
        return {"schema": FLOW_SCHEMA, "symbol": f"{asset}_USDT", "since_ms": self.flows_since, "written_ms": at_ms, "slots": rows}

    def restore_flows(self, asset: str, doc: dict) -> None:
        if doc["schema"] != FLOW_SCHEMA or doc["symbol"] != f"{asset}_USDT":
            raise ValueError("schéma")
        self.flows[asset] = {int(at): [int(value) for value in row] for at, *row in doc["slots"]}
        if doc["since_ms"]:
            self.flows_since = min(self.flows_since or doc["since_ms"], doc["since_ms"])

    def restore(self, doc: dict) -> None:
        if doc["schema"] != SCHEMA:
            raise ValueError("schéma")
        accounts = {name: row for name, row in doc["accounts"].items() if ADDRESS.fullmatch(name) and row["positions"]}
        since, checked = doc["since_ms"], int(doc["checked"])
        for row in accounts.values():
            row["read_ms"] = int(row["read_ms"])
        self.accounts, self.since_ms, self.checked = accounts, since, checked


# ── Lecture pour l'écran ─────────────────────────────────────────────────────
BANDS_PCT = (0, 2, 5, 10, 15, 20, 30, 50)  # distance au prix ; la dernière réunit tout ce qui est plus loin


def listed(doc: dict, asset: str) -> list[dict]:
    """Une ligne par adresse ayant, ou ayant eu depuis un jour, une position sur l'actif."""
    price, out = doc["marks"][asset]["price"], []
    for address, account in doc["accounts"].items():
        row = account["positions"].get(asset)
        if row is None:
            continue
        liquidation = row["liquidation"]
        out.append({
            "address": address, "read_ms": account["read_ms"], "since_ms": account["since_ms"], "equity": account["equity"],
            "side": "long" if row["quantity"] > 0 else "short" if row["quantity"] < 0 else None, **row,
            "event": [*row["event"], None][:3] if row["event"] else None, "real_leverage": real_leverage(account),
            "record": account.get("record"), "turnover": (pace := turnover(account)), "fast": None if pace is None else pace >= FAST,
            "distance_pct": (away := None if liquidation is None else (liquidation / price - 1) * 100),
            "tone": tone(None if away is None else abs(away), DISTANCES_PCT[-2:]),
        })  # fmt: skip
    return sorted(out, key=lambda row: (-row["usd"], row["address"]))


def entries(found: list[dict], low: float, high: float, count: int) -> dict:
    """Montants par prix d'entrée, entre deux prix ; ce qui tombe dehors est compté à part."""
    height = (high - low) / count
    out = {"long": [0.0] * count, "short": [0.0] * count, "above": 0.0, "below": 0.0, "outside": 0}
    for row in found:
        at = math.floor((row["entry"] - low) / height)
        if 0 <= at < count:
            out[row["side"]][at] += row["usd"]
        else:
            out["above" if at >= count else "below"] += row["usd"]
            out["outside"] += 1
    return out


def zones(found: list[dict], side: str, price: float) -> list[list]:
    """Cinq plus gros groupes de prix d'entrée, par tranches de 0,5 % du prix actuel : ``[prix moyen, USD, adresses]``."""
    groups: dict[int, list[float]] = {}
    for row in found:
        if row["side"] == side:
            held = groups.setdefault(math.floor(row["entry"] / (price * 0.005)), [0.0, 0.0, 0])
            held[0] += row["usd"] * row["entry"]
            held[1] += row["usd"]
            held[2] += 1
    best = sorted(groups.values(), key=lambda held: -held[1])[:5]
    return [[total / usd, usd, count] for total, usd, count in best if usd]


def bands(found: list[dict], price: float) -> list[dict]:
    """Prix de liquidation par tranches de distance, de chaque côté du prix."""
    out = {}
    for row in found:
        if row["distance_pct"] is None:
            continue
        at = sum(limit <= abs(row["distance_pct"]) for limit in BANDS_PCT) - 1
        key = (1 if row["distance_pct"] >= 0 else -1, at)
        far = BANDS_PCT[at + 1] if at + 1 < len(BANDS_PCT) else None
        held = out.setdefault(key, {"side": key[0], "from_pct": BANDS_PCT[at], "to_pct": far, "usd": 0.0, "count": 0})
        held["usd"] += row["usd"]
        held["count"] += 1
    for held in out.values():
        held["near"] = price * (1 + held["side"] * held["from_pct"] / 100)
        held["far"] = None if held["to_pct"] is None else price * (1 + held["side"] * held["to_pct"] / 100)
    return sorted(out.values(), key=lambda held: -held["side"] * (held["from_pct"] + 1))


def lean(first: float, second: float) -> int | None:
    """1 : le premier montant fait 60 % du total ou plus ; -1 : le second ; 0 : partagés ; ``None`` : rien."""
    total = first + second
    return None if not total else 1 if first / total >= 0.6 else -1 if second / total >= 0.6 else 0


def split(found: list[dict]) -> dict:
    """Deux camps d'un groupe d'adresses : montants, nombres, prix d'entrée moyen et résultat en cours."""
    out = {}
    for side in ("long", "short"):
        rows = [row for row in found if row["side"] == side]
        usd = sum(row["usd"] for row in rows)
        size = sum(abs(row["quantity"]) for row in rows)
        out[side] = {
            "usd": usd, "count": len(rows), "largest_usd": max((row["usd"] for row in rows), default=0.0),
            "entry": sum(row["entry"] * abs(row["quantity"]) for row in rows) / size if size else None,
            "pnl": sum(row["pnl"] or 0.0 for row in rows), "winning": sum((row["pnl"] or 0.0) > 0 for row in rows),
        }  # fmt: skip
    long, short = out["long"], out["short"]
    total, count = long["usd"] + short["usd"], long["count"] + short["count"]
    return {
        **out, "count": count, "lean": lean(long["usd"], short["usd"]), "long_pct": 100 * long["usd"] / total if total else None,
        "long_count_pct": 100 * long["count"] / count if count else None,
        "largest_pct": 100 * max(long["largest_usd"], short["largest_usd"]) / total if total else None,
    }  # fmt: skip


def groups(found: list[dict]) -> dict:
    """Les mêmes camps chez les gagnantes et les perdantes du mois, puis chez les rapides et les lentes."""

    def month(row: dict) -> float | None:
        return (row["record"] or {}).get("month")

    return {
        "winners": split([row for row in found if (month(row) or 0) > 0]),
        "losers": split([row for row in found if (month(row) or 0) < 0]),
        "fast": split([row for row in found if row["fast"]]),
        "slow": split([row for row in found if row["fast"] is False]),
        "unknown": sum(month(row) is None for row in found),
    }  # fmt: skip


def within(found: list[dict], pct: float) -> dict:
    """Montant de chaque camp liquidé si le prix bouge de ``pct`` contre lui."""
    near = [row for row in found if row["distance_pct"] is not None and abs(row["distance_pct"]) <= pct]
    long, short = (sum(row["usd"] for row in near if row["side"] == side) for side in ("long", "short"))
    return {"pct": pct, "long": long, "short": short, "lean": lean(long, short)}


def tone(value: float | None, limits: tuple[float, float]) -> str | None:
    """Couleur d'un seuil : ``red`` au second, ``amber`` au premier, ``green`` au-delà ; ``None`` : rien à mesurer."""
    return None if value is None else "red" if value <= limits[1] else "amber" if value <= limits[0] else "green"


def _camp(key: str, found: dict) -> dict:
    side = {1: "long", -1: "short", 0: "split", None: "none"}[found["lean"]]
    return {"key": key, "state": side, "tone": None, "value": found["long_pct"], "count": found["count"]}


def _nearest(found: list[dict]) -> dict:
    """Position la plus proche de sa liquidation. Seuils des alertes : 5 et 2 %."""
    rows = [row for row in found if row["side"] and row["distance_pct"] is not None]
    row = min(rows, key=lambda row: abs(row["distance_pct"]), default=None)
    away = abs(row["distance_pct"]) if row else None
    color = tone(away, DISTANCES_PCT[-2:])
    state = {"red": "danger", "amber": "watch", "green": "ok", None: "none"}[color]
    near = sum(abs(item["distance_pct"]) <= DISTANCES_PCT[-2] for item in rows)
    return {"key": "liquidation", "state": state, "tone": color, "value": away, "count": near, "side": row["side"] if row else None, "coin": row.get("coin") if row else None}


def _exposed(found: list[dict]) -> dict:
    """Part des montants lus qu'un mouvement de 5 % liquiderait. Pesée en dollars : une petite position au bord n'alarme pas."""
    total = sum(row["usd"] for row in found)
    parts = [sum(row["usd"] for row in found if row["distance_pct"] is not None and abs(row["distance_pct"]) <= pct) for pct in DISTANCES_PCT[-2:]]
    wide, tight = (100 * part / total if total else 0.0 for part in parts)
    color = None if not total else "red" if tight >= EXPOSED_PCT else "amber" if wide >= EXPOSED_PCT else "green"
    count = sum(row["distance_pct"] is not None and abs(row["distance_pct"]) <= DISTANCES_PCT[-2] for row in found)
    return {"key": "exposure", "state": {"red": "danger", "amber": "watch", "green": "ok", None: "none"}[color], "tone": color, "value": wide if total else None, "count": count}


def signals(held: list[dict], spans: dict | None) -> list[dict]:
    """Les constats d'une crypto, courts et toujours dans le même ordre. ``unknown`` : pas encore mesuré ; jamais un ordre d'achat ou de vente."""
    hours = next((key for key in ("4", "1") if (spans or {}).get(key)), None)
    span = spans[hours] if hours else None
    state = {1: "buy", -1: "sell", 0: "split", None: "none"}[span["lean"]] if span else "unknown"
    total = span["buy"] + span["sell"] if span else 0
    known = groups(held)
    winners = _camp("winners", known["winners"])
    if winners["count"] == 0 and known["unknown"]:
        winners["state"] = "unknown"
    flow = {"key": "flow", "state": state, "tone": None, "value": 100 * span["buy"] / total if total else None, "count": span["moves"] if span else None}
    return [
        _camp("bias", split(held)),
        {**flow, "hours": int(hours) if hours else None, "net_usd": span["net"] if span else None},
        winners,
        _exposed(held),
    ]  # fmt: skip


def wallet_signals(held: list[dict], value: float | None, danger: float | None) -> list[dict]:
    """Les constats d'un portefeuille : camp, marge, position la plus proche de sa liquidation."""
    color = tone(value, HEALTHS)
    state = {"red": "danger", "amber": "watch", "green": "ok", None: "none"}[color]
    return [_camp("bias", split(held)), {"key": "margin", "state": state, "tone": color, "value": danger, "count": None}, _nearest(held)]


def journal(doc: dict, asset: str, flow: dict | None, at_ms: int) -> dict:
    """Une ligne d'historique : les constats du moment et les montants dont ils viennent, pour mesurer plus tard s'ils annoncent le prix."""
    held = [row for row in listed(doc, asset) if row["side"]]
    spans, camps, mark = (flows(flow, SLOT_MS, at_ms) or {}).get("spans"), split(held), doc["marks"][asset]
    return {
        "at": at_ms, "read_ms": doc["read_ms"], "asset": asset, "price": mark["price"], "oi_usd": mark.get("oi_usd"),
        **{side: [round(camps[side]["usd"]), camps[side]["count"], round(camps[side]["pnl"])] for side in ("long", "short")},
        "near": [round(within(held, 5)[side]) for side in ("long", "short")],
        "signals": {row["key"]: [row["state"], None if row["value"] is None else round(row["value"], 2)] for row in signals(held, spans)},
        "net_usd": {hours: span and span["net"] for hours, span in (spans or {}).items()},
    }  # fmt: skip


def flows(doc: dict | None, step: int, now: int, hours=(1, 4, 24), most: int = 1_500) -> dict | None:
    """Achats et ventes des adresses déjà connues, par bougie et sur des durées ; une durée non couverte est ``None``."""
    if doc is None or doc["since_ms"] is None:
        return None
    step, held = max(step, SLOT_MS), {}
    for at, *row in doc["slots"]:
        slot = held.setdefault(at // step * step, [0] * 5)
        for k, value in enumerate(row):
            slot[k] += value
    spans = {}
    for hour in hours:
        start = (now - hour * 3_600_000) // SLOT_MS * SLOT_MS
        rows = [row for at, *row in doc["slots"] if at >= start]
        buy, sell, moves, fast_buy, fast_sell = (sum(row[k] for row in rows) for k in range(5))
        spans[str(hour)] = None if doc["since_ms"] > start + SLOT_MS else {
            "buy": buy, "sell": sell, "moves": moves, "lean": lean(buy, sell), "net": buy - sell,
            "slow_net": (buy - fast_buy) - (sell - fast_sell),
        }  # fmt: skip
    return {"since_ms": doc["since_ms"], "step_ms": step, "spans": spans, "bars": [[at, *row] for at, row in sorted(held.items())][-most:]}


def realized(fills: dict | None, now: int) -> dict | None:
    """PnL réalisé, avant frais, par jours UTC. Une durée que les exécutions lues ne couvrent pas vaut ``None``."""
    if fills is None:
        return None
    today = now // 86_400_000 * 86_400_000
    days = {int(day): value for day, value in fills["days"].items()}
    since = fills["from_ms"]

    def over(count: int) -> float | None:
        start = today - (count - 1) * 86_400_000
        return sum(value for day, value in days.items() if day >= start) if since is None or since <= start else None

    first = max(since // 86_400_000 * 86_400_000 if since else 0, today - 29 * 86_400_000)
    return {
        "day": over(1), "week": over(7), "month": over(30), "covered": sum(value for day, value in days.items() if day >= first),
        "from_ms": since, "at": fills["at"], "bars": [[day, days.get(day, 0.0)] for day in range(first, today + 1, 86_400_000)],
    }  # fmt: skip


def exits(orders: dict | None, side: str | None) -> list[list] | None:
    """Où ce compte sort de la position : ``["tp" ou "sl", prix, dollars]``. Une limite qui ne fait que réduire compte comme objectif.
    ``None`` : ordres pas encore lus."""
    if orders is None:
        return None
    closing = [row for row in orders.get("rows", []) if row[1] is (side == "short") and row[4]]
    return [["sl" if row[0] == "stop" else "tp", row[2], row[3]] for row in closing]


def portfolio(doc: dict, address: str, details: dict, now: int) -> dict:
    """Un portefeuille : marge, camp, toutes ses positions, seuils franchis, exécutions et PnL réalisé."""
    account, prices = doc["accounts"][address], {**doc.get("prices", {}), **{name: mark["price"] for name, mark in doc["marks"].items()}}
    rows = []
    for coin, row in account["positions"].items():
        price, side = prices.get(coin), "long" if row["quantity"] > 0 else "short" if row["quantity"] < 0 else None
        rows.append({
            **row, "coin": coin, "side": side, "price": price, "event": [*row["event"], None][:3] if row["event"] else None,
            "distance_pct": (row["liquidation"] / price - 1) * 100 if row["liquidation"] is not None and price else None,
        })  # fmt: skip
    held = sorted((row for row in rows if row["side"]), key=lambda row: -row["usd"])
    total = sum(row["usd"] for row in held)
    margin, record, side = account.get("margin"), account.get("record") or {}, details.get("side")
    waiting = side["orders"] if side else {}
    value = health(margin)
    danger = min(100.0, 100 / value) if value and value > 0 else None
    return {
        # Lus plus rarement que les positions : l'heure est donnée, et ``None`` veut dire pas encore lus.
        "waiting": side and {"at": side["at"], "count": side["count"], "coins": [{"coin": coin, **row} for coin, row in waiting.items()]},
        "third": side and sorted(({
            **row, "coin": coin, "exits": exits(waiting.get(coin, {}), "long" if row["quantity"] > 0 else "short"), "side": "long" if row["quantity"] > 0 else "short", "price": (price := row["usd"] / abs(row["quantity"])), "event": None,
            "distance_pct": (away := (row["liquidation"] / price - 1) * 100 if row["liquidation"] is not None else None), "tone": tone(abs(away) if away is not None else None, DISTANCES_PCT[-2:]),
        } for coin, row in side["third"].items()), key=lambda row: -row["usd"]),
        "signals": wallet_signals(held, value, danger),
        "address": address, "read_ms": account["read_ms"], "since_ms": account["since_ms"], "equity": account["equity"], "margin": margin,
        "health": value, "danger_pct": danger, "real_leverage": real_leverage(account), "turnover": turnover(account), "camps": split(held),
        "positions": [{
            **row, "share_pct": 100 * row["usd"] / total if total else None, "tone": tone(abs(row["distance_pct"]) if row["distance_pct"] is not None else None, DISTANCES_PCT[-2:]),
            "exits": exits(waiting.get(row["coin"], {}) if side else None, row["side"]),
        } for row in held],
        "closed": sorted((row for row in rows if not row["side"]), key=lambda row: -row["event"][1]),
        "record": {key: record.get(key) for key in ("week", "month", "all")} if record else None, "curve": details.get("curve", []),
        "alerts": details.get("alerts", []), "realized": realized(details.get("fills"), now),
        "fills": (details.get("fills") or {}).get("rows", [])[:40], "limits": {"distance_pct": DISTANCES_PCT, "health": HEALTHS},
    }  # fmt: skip
