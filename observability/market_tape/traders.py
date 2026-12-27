"""Positions publiques d'adresses Hyperliquid. Lecture seule : ni clé, ni ordre, ni lien avec une identité.

Une adresse est découverte quand elle échange un des actifs suivis ; son compte public donne ensuite ses positions et
leur prix de liquidation, calculé par Hyperliquid. Le relevé est donc un échantillon d'adresses actives, jamais tout le
marché. Une adresse qui n'a rien échangé depuis le début de la lecture n'y figure pas.
"""

from __future__ import annotations

import bisect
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

SCHEMA = "market-tape-traders/1"
FLOW_SCHEMA = "market-tape-trader-flows/1"
HOST = "api.hyperliquid.xyz"
ADDRESS = re.compile(r"0x[0-9a-f]{40}")
KEPT = 400  # adresses gardées, par plus grosse position sur un actif suivi
SMALLEST_USD = 25_000  # position minimale pour garder une adresse
QUEUE = 5_000
AGAIN_MS = 3 * 3_600_000  # délai avant de relire une adresse trop petite
CLOSED_MS = 24 * 3_600_000  # une position fermée reste visible un jour
MARKS_EVERY_S, TRADES_EVERY_S, RECORD_EVERY_S = 30.0, 6.0, 10.0
RECORD_AGAIN_MS = 6 * 3_600_000  # résultats passés d'une adresse, relus quatre fois par jour
REREADS = 3  # une découverte pour deux relectures : une position à jour vaut mieux qu'une adresse de plus
SLOT_MS = 5 * 60_000
FLOW_DAYS = 60
LONGEST_GAP_MS = 15 * 60_000
FAST = 30.0  # volume d'un mois divisé par les positions du moment : l'adresse échange chaque jour autant qu'elle détient
SMALL_MOVE_USD = 1_000  # en dessous, le mouvement change la position gardée sans être noté
WEIGHT_PER_MIN = 700  # Hyperliquid accepte 1 200 par minute et par adresse IP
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


def positions(answer: dict, assets) -> tuple[float | None, dict[str, dict]]:
    """Valeur du compte et positions sur les actifs suivis."""
    found = {}
    for entry in answer["assetPositions"]:
        row = entry["position"]
        quantity = _float(row["szi"])
        if row["coin"] not in assets or not quantity:
            continue
        found[row["coin"]] = {
            "quantity": quantity, "entry": _float(row["entryPx"]), "usd": _float(row["positionValue"]),
            "pnl": _float(row["unrealizedPnl"]), "leverage": int(row["leverage"]["value"]),
            "cross": row["leverage"]["type"] == "cross", "liquidation": _float(row.get("liquidationPx")),
            "margin": _float(row.get("marginUsed")),
        }  # fmt: skip
    return _float(answer["marginSummary"]["accountValue"]), found


def result(answer: list) -> dict:
    """Résultat en dollars sur les contrats perpétuels, publié par Hyperliquid, et volume échangé en un mois."""
    periods = dict(answer)

    def total(name: str) -> float | None:
        rows = periods[name]["pnlHistory"]
        return _float(rows[-1][1]) if rows else None

    return {
        "week": total("perpWeek"), "month": total("perpMonth"), "all": total("perpAllTime"),
        "volume_month": _float(periods["perpMonth"]["vlm"]),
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
        self.marks: dict[str, dict] = {}
        self.queue: dict[str, float] = {}  # adresse à découvrir → plus gros échange vu
        self.small: dict[str, int] = {}  # adresse trop petite → heure de lecture
        self.since_ms: int | None = None
        self.checked = 0
        self.read_ms: int | None = None
        self.error: list | None = None
        self.flows_since: int | None = None  # premier relevé des mouvements
        self.moves: list[list] = []  # mouvements pas encore écrits
        # Actif → tranche → achats, ventes, mouvements, puis achats et ventes des seules adresses rapides.
        self.flows: dict[str, dict[int, list]] = {asset: {} for asset in self.assets}

    # ── Lecture ──────────────────────────────────────────────────────────────
    def read_marks(self) -> None:
        meta, contexts = self.info.ask(20, type="metaAndAssetCtxs")
        for row, context in zip(meta["universe"], contexts, strict=True):
            if row["name"] in self.assets:
                self.marks[row["name"]] = {"price": _float(context["markPx"]), "max_leverage": int(row["maxLeverage"]),
                                             "oi_usd": _float(context["openInterest"]) * _float(context["markPx"])}  # fmt: skip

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
        equity, found = positions(answer, self.assets)
        with self.lock:
            self.keep(address, equity, found, at_ms, _float(answer["marginSummary"].get("totalNtlPos")))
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
                self.accounts[address]["record"] = {**found, "at": at_ms}

    def note(self, address: str, asset: str, kind: str, before: dict | None, now: dict | None, read_ms: int, at_ms: int):
        """Garde un mouvement : une ligne pour l'étude, et la somme de sa tranche de cinq minutes."""
        usd = moved(before, now)
        if abs(usd) >= SMALL_MOVE_USD:
            old, new = (row["quantity"] if row else 0.0 for row in (before, now))
            self.moves.append([at_ms, read_ms, address, asset, kind, old, new, round(usd)])
            if at_ms - read_ms <= LONGEST_GAP_MS:  # après un arrêt, l'heure du mouvement n'est pas connue
                slot = self.flows[asset].setdefault(at_ms // SLOT_MS * SLOT_MS, [0] * 5)
                slot[0 if usd > 0 else 1] += round(abs(usd))
                slot[2] += 1
                if (turnover(self.accounts.get(address, {})) or 0.0) >= FAST:
                    slot[3 if usd > 0 else 4] += round(abs(usd))
        return usd

    def keep(self, address: str, equity: float | None, found: dict[str, dict], at_ms: int, total: float | None = None) -> None:
        held = self.accounts.get(address)
        if held is None:
            self.checked += address not in self.small  # une adresse trop petite est relue, pas recomptée
            if not any(row["usd"] >= SMALLEST_USD for row in found.values()):
                self.small[address] = at_ms
                return
            held = {"since_ms": at_ms, "positions": {}}
        before = held["positions"]
        merged = {}
        for asset in {*before, *found}:
            old, now = before.get(asset), found.get(asset)
            # Au premier relevé, ce qui précédait est inconnu : aucune évolution n'est annoncée.
            kind = changed(old, now) if address in self.accounts else None
            if kind in ("increase", "reduce") and abs(moved(old, now)) < SMALL_MOVE_USD:
                kind = None
            row = now or {**old, "quantity": 0.0, "usd": 0.0, "pnl": None, "liquidation": None, "margin": None}
            if kind:
                known = old if old and old["quantity"] else None
                event = [kind, at_ms, round(self.note(address, asset, kind, known, now, held["read_ms"], at_ms))]
            else:
                event = (old or {}).get("event")
            if now is None and at_ms - event[1] > CLOSED_MS:
                continue
            merged[asset] = {**row, "event": event}
        self.accounts[address] = {**held, "read_ms": at_ms, "equity": equity, "total_usd": total, "positions": merged}
        if not merged:
            del self.accounts[address]
            self.small[address] = at_ms
        elif len(self.accounts) > KEPT:
            self.small[(least := min(self.accounts, key=self._size))] = at_ms
            del self.accounts[least]

    def _size(self, address: str) -> float:
        return max((row["usd"] for row in self.accounts[address]["positions"].values()), default=0.0)

    def next_address(self) -> str | None:
        """Alterne la découverte des plus gros échanges et la relecture de l'adresse lue depuis le plus longtemps."""
        oldest = min(self.accounts, key=lambda name: self.accounts[name]["read_ms"], default=None)
        largest = max(self.queue, key=self.queue.__getitem__, default=None)
        self._turn = (getattr(self, "_turn", -1) + 1) % REREADS
        return oldest or largest if self._turn else largest or oldest

    def follow(self, now_ms, failures) -> None:
        marks_due = trades_due = record_due = 0.0
        turn = 0
        while not self.stop.is_set():
            try:
                if time.monotonic() >= marks_due:
                    marks_due = time.monotonic() + MARKS_EVERY_S
                    self.read_marks()
                if time.monotonic() >= trades_due:
                    trades_due = time.monotonic() + TRADES_EVERY_S
                    turn += 1
                    self.discover(self.assets[turn % len(self.assets)], now_ms())
                if time.monotonic() >= record_due:
                    record_due = time.monotonic() + RECORD_EVERY_S
                    self.read_record(now_ms())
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
            accounts = dict(self.accounts)
        return {
            "schema": SCHEMA, "written_ms": at_ms, "read_ms": self.read_ms, "since_ms": self.since_ms, "checked": self.checked,
            "smallest_usd": SMALLEST_USD, "marks": dict(self.marks), "accounts": accounts, "error": self.error,
        }  # fmt: skip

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
            "distance_pct": None if liquidation is None else (liquidation / price - 1) * 100,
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
        at = bisect.bisect_right(BANDS_PCT, abs(row["distance_pct"])) - 1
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
