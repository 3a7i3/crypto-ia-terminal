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

SCHEMA = "market-tape-traders/1"
HOST = "api.hyperliquid.xyz"
ADDRESS = re.compile(r"0x[0-9a-f]{40}")
KEPT = 400  # adresses gardées, par plus grosse position sur un actif suivi
SMALLEST_USD = 25_000  # position minimale pour garder une adresse
QUEUE = 5_000
AGAIN_MS = 3 * 3_600_000  # délai avant de relire une adresse trop petite
CLOSED_MS = 24 * 3_600_000  # une position fermée reste visible un jour
MARKS_EVERY_S, TRADES_EVERY_S = 30.0, 3.0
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

    # ── Lecture ──────────────────────────────────────────────────────────────
    def read_marks(self) -> None:
        meta, contexts = self.info.ask(20, type="metaAndAssetCtxs")
        for row, context in zip(meta["universe"], contexts, strict=True):
            if row["name"] in self.assets:
                self.marks[row["name"]] = {"price": _float(context["markPx"]), "max_leverage": int(row["maxLeverage"])}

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
        equity, found = positions(self.info.ask(2, type="clearinghouseState", user=address), self.assets)
        with self.lock:
            self.keep(address, equity, found, at_ms)
        self.read_ms = at_ms

    def keep(self, address: str, equity: float | None, found: dict[str, dict], at_ms: int) -> None:
        held = self.accounts.get(address)
        if held is None:
            self.checked += 1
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
            row = now or {**old, "quantity": 0.0, "usd": 0.0, "pnl": None, "liquidation": None, "margin": None}
            event = [kind, at_ms] if kind else (old or {}).get("event")
            if now is None and at_ms - event[1] > CLOSED_MS:
                continue
            merged[asset] = {**row, "event": event}
        self.accounts[address] = {**held, "read_ms": at_ms, "equity": equity, "positions": merged}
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
        self._turn = not getattr(self, "_turn", False)
        return largest or oldest if self._turn else oldest or largest

    def follow(self, now_ms, failures) -> None:
        marks_due = trades_due = 0.0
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

    def restore(self, doc: dict) -> None:
        if doc["schema"] != SCHEMA:
            raise ValueError("schéma")
        accounts = {name: row for name, row in doc["accounts"].items() if ADDRESS.fullmatch(name) and row["positions"]}
        since, checked = doc["since_ms"], int(doc["checked"])
        for row in accounts.values():
            row["read_ms"] = int(row["read_ms"])
        self.accounts, self.since_ms, self.checked = accounts, since, checked


# ── Lecture pour l'écran ─────────────────────────────────────────────────────
BAND_PCT, BANDS = 5, 10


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
    """Prix de liquidation par tranches de 5 %, de chaque côté du prix ; la dernière réunit tout ce qui est plus loin."""
    out = {}
    for row in found:
        if row["distance_pct"] is None:
            continue
        at = min(BANDS - 1, int(abs(row["distance_pct"]) // BAND_PCT))
        key = (1 if row["distance_pct"] >= 0 else -1, at)
        held = out.setdefault(key, {"side": key[0], "from_pct": at * BAND_PCT, "open": at == BANDS - 1, "usd": 0.0, "count": 0})
        held["usd"] += row["usd"]
        held["count"] += 1
    for held in out.values():
        near, far = held["from_pct"], held["from_pct"] + BAND_PCT
        held["near"], held["far"] = price * (1 + held["side"] * near / 100), price * (1 + held["side"] * far / 100)
    return sorted(out.values(), key=lambda held: -held["side"] * (held["from_pct"] + 1))
