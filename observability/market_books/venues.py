"""WebSocket publics de six exchanges : abonnements, et messages ramenés à deux formes, carnet et transactions.

Formes observées sur les flux réels le 2026-12-26. Règles de suite : OKX ``prevSeqId``, Bitget ``pseq``, Gate ``U``/``u``,
HTX ``version``, KuCoin ``sequence``, MEXC ``begin``/``end``. KuCoin et MEXC ne donnent leur photo que par HTTPS.
"""

from __future__ import annotations

import json
import time
import urllib.request
from typing import NamedTuple

from observability.scanner_radar.venues import Listing


class Fill(NamedTuple):
    at_ms: int
    price: float  # prix de l'exchange, avant division par ``per``
    size: float  # crypto cotée
    buy: bool  # l'agresseur achète
    id: str | None = None  # numéro donné par l'exchange ; ``None`` : absent du message


def _id(value) -> str | None:
    return None if value is None or value == "" else str(value)


class Change(NamedTuple):
    """``first`` : numéro qui doit suivre le dernier appliqué, ou ce dernier numéro si ``after``. ``None`` : photo."""

    first: int | None
    last: int
    at_ms: int
    bids: list
    asks: list
    after: bool = False


_INF = float("inf")


def _side(value, buy, sell) -> bool:
    if value not in (buy, sell):
        raise ValueError("sens")
    return value == buy


class Feed:
    name = host = path = ""
    ping_s = 15.0
    photo_by_https = False
    clock_url = ""  # heure publique de l'exchange, en millisecondes

    def clock(self, doc: dict) -> int:
        raise NotImplementedError

    def address(self) -> tuple[str, str]:
        return self.host, self.path

    def subscriptions(self, contracts: list[str]) -> list[dict]:
        raise NotImplementedError

    def ping(self) -> bytes | None:
        """Message d'entretien ; ``None`` : un ping WebSocket ordinaire suffit."""
        return None

    def reply(self, doc: dict) -> dict | None:
        """Réponse exigée par l'exchange."""
        return None

    def refused(self, doc: dict) -> bool:
        return False

    def read(self, doc: dict, items: dict[str, Listing]) -> list[tuple[str, Change | list[Fill]]]:
        """``[(contrat, changement ou transactions)]`` ; vide pour les messages de service."""
        raise NotImplementedError

    @staticmethod
    def rows(rows, size: float) -> list[tuple[float, float]]:
        """Une quantité nulle retire un prix. Un prix ou une quantité impossibles refusent le message entier."""
        out = [(float(row[0]), float(row[1]) * size) for row in rows]
        for price, held in out:
            if not (0 <= held < _INF and (0 < price < _INF or held == 0)):
                raise ValueError("carnet")
        return out


class Okx(Feed):
    name, host, path = "OKX", "ws.okx.com:443", "/ws/v5/public"
    clock_url = "https://www.okx.com/api/v5/public/time"

    def clock(self, doc):
        return int(doc["data"][0]["ts"])

    def subscriptions(self, contracts):
        return [{"op": "subscribe", "args": [{"channel": c, "instId": i} for i in contracts for c in ("books", "trades")]}]

    def ping(self):
        return b"ping"

    def refused(self, doc):
        return doc.get("event") == "error"

    def read(self, doc, items):
        arg, data = doc.get("arg") or {}, doc.get("data")
        if not data or (item := items.get(arg.get("instId"))) is None:
            return []
        size = float(item.size)
        if arg["channel"] == "trades":
            return [(item.contract, [Fill(int(t["ts"]), float(t["px"]), float(t["sz"]) * size, _side(t["side"], "buy", "sell"), _id(t.get("tradeId"))) for t in data])]
        return [
            (item.contract, Change(None if doc["action"] == "snapshot" else int(b["prevSeqId"]), int(b["seqId"]), int(b["ts"]),
                                   self.rows(b["bids"], size), self.rows(b["asks"], size), after=True))
            for b in data
        ]  # fmt: skip


class Bitget(Feed):
    name, host, path = "BITGET", "ws.bitget.com", "/v2/ws/public"
    clock_url = "https://api.bitget.com/api/v2/public/time"

    def clock(self, doc):
        return int(doc["data"]["serverTime"])

    def subscriptions(self, contracts):
        return [{"op": "subscribe", "args": [{"instType": "USDT-FUTURES", "channel": c, "instId": i} for i in contracts for c in ("books", "trade")]}]

    def ping(self):
        return b"ping"

    def refused(self, doc):
        return doc.get("event") == "error"

    def read(self, doc, items):
        arg, data = doc.get("arg") or {}, doc.get("data")
        if not data or (item := items.get(arg.get("instId"))) is None:
            return []
        size = float(item.size)
        if arg["channel"] == "trade":
            if doc["action"] == "snapshot":
                return []  # transactions d'avant l'abonnement
            return [(item.contract, [Fill(int(t["ts"]), float(t["price"]), float(t["size"]) * size, _side(t["side"].lower(), "buy", "sell"), _id(t.get("tradeId"))) for t in data])]
        return [
            (item.contract, Change(None if doc["action"] == "snapshot" else int(b["pseq"]), int(b["seq"]), int(b["ts"]),
                                   self.rows(b["bids"], size), self.rows(b["asks"], size), after=True))
            for b in data
        ]  # fmt: skip


class Gate(Feed):
    name, host, path = "GATE", "fx-ws.gateio.ws", "/v4/ws/usdt"
    # Sans cet en-tête, Gate arrondit à zéro les quantités inférieures à un contrat.
    headers = {"X-Gate-Size-Decimal": "1"}
    clock_url = "https://api.gateio.ws/api/v4/spot/time"

    def clock(self, doc):
        return int(doc["server_time"])

    def subscriptions(self, contracts):
        now = int(time.time())
        return [{"time": now, "channel": "futures.obu", "event": "subscribe", "payload": [f"ob.{i}.400"]} for i in contracts] + [
            {"time": now, "channel": "futures.trades", "event": "subscribe", "payload": contracts}
        ]

    def refused(self, doc):
        return bool(doc.get("error"))

    def read(self, doc, items):
        found = doc.get("result")
        if doc.get("event") != "update" or not found:
            return []
        if doc["channel"] == "futures.trades":
            out: dict[str, list[Fill]] = {}
            for t in found:
                if (item := items.get(t["contract"])) and (quantity := float(t["size"])):
                    fill = Fill(int(float(t["create_time_ms"])), float(t["price"]), abs(quantity) * float(item.size), quantity > 0, _id(t.get("id")))
                    out.setdefault(item.contract, []).append(fill)
            return list(out.items())
        if (item := items.get(found["s"].split(".")[1])) is None:
            return []
        size = float(item.size)
        first = None if found.get("full") else int(found["U"])
        return [(item.contract, Change(first, int(found["u"]), int(found["t"]), self.rows(found.get("b") or (), size), self.rows(found.get("a") or (), size)))]


class Htx(Feed):
    name, host, path = "HTX", "api.hbdm.com", "/linear-swap-ws"
    clock_url = "https://api.hbdm.com/api/v1/timestamp"

    def clock(self, doc):
        return int(doc["ts"])

    def subscriptions(self, contracts):
        books = [{"sub": f"market.{i}.depth.size_150.high_freq", "data_type": "incremental", "id": f"b{i}"} for i in contracts]
        return books + [{"sub": f"market.{i}.trade.detail", "id": f"t{i}"} for i in contracts]

    def reply(self, doc):
        return {"pong": doc["ping"]} if "ping" in doc else None

    def refused(self, doc):
        return doc.get("status") == "error"

    def read(self, doc, items):
        if "ch" not in doc or (item := items.get(doc["ch"].split(".")[1])) is None:
            return []
        tick, size = doc["tick"], float(item.size)
        if doc["ch"].endswith("trade.detail"):
            # HTX compte l'achat et la vente de chaque échange : la moitié est gardée. ``cancel`` : échange annulé.
            fills = [
                Fill(int(t["ts"]), float(t["price"]), float(t["amount"]) * size / 2, _side(t["direction"], "buy", "sell"), _id(t.get("id")))
                for t in tick["data"] if t["direction"] != "cancel"
            ]  # fmt: skip
            return [(item.contract, fills)] if fills else []
        version = int(tick["version"])
        first = None if tick["event"] == "snapshot" else version
        return [(item.contract, Change(first, version, int(tick["ts"]), self.rows(tick.get("bids") or (), size), self.rows(tick.get("asks") or (), size)))]


class Kucoin(Feed):
    name, photo_by_https = "KUCOIN", True
    clock_url = "https://api-futures.kucoin.com/api/v1/timestamp"

    def clock(self, doc):
        return int(doc["data"])

    def address(self):
        ask = urllib.request.Request("https://api-futures.kucoin.com/api/v1/bullet-public", data=b"", headers={"User-Agent": "market-books"})
        with urllib.request.urlopen(ask, timeout=10) as answer:  # jeton public, sans compte
            data = json.loads(answer.read(100_000))["data"]
        host = data["instanceServers"][0]["endpoint"].removeprefix("wss://").rstrip("/")
        if not host.endswith(".kucoin.com"):
            raise ValueError("adresse inattendue")
        return host, f"/?token={data['token']}&connectId={time.time_ns()}"

    def subscriptions(self, contracts):
        topics = [f"/contractMarket/{kind}:{','.join(contracts)}" for kind in ("level2", "execution")]
        return [{"id": str(n), "type": "subscribe", "topic": topic, "response": True} for n, topic in enumerate(topics)]

    def ping(self):
        return json.dumps({"id": str(time.time_ns()), "type": "ping"}).encode()

    def refused(self, doc):
        return doc.get("type") == "error"

    def read(self, doc, items):
        if doc.get("type") != "message" or (item := items.get(doc["topic"].rpartition(":")[2])) is None:
            return []
        data, size = doc["data"], float(item.size)
        if doc["topic"].startswith("/contractMarket/execution:"):
            return [(item.contract, [Fill(int(data["ts"]) // 1_000_000, float(data["price"]), float(data["size"]) * size, _side(data["side"], "buy", "sell"), _id(data.get("tradeId")))])]
        price, side, quantity = data["change"].split(",")
        row = self.rows([(price, quantity)], size)
        bids, asks = (row, []) if _side(side, "buy", "sell") else ([], row)
        at = int(data["sequence"])
        return [(item.contract, Change(at, at, int(data["timestamp"]), bids, asks))]

    def photo(self, client, item: Listing) -> Change:
        book, size = client.data(f"level2/snapshot?symbol={item.contract}"), float(item.size)
        return Change(None, int(book["sequence"]), int(book["ts"]) // 1_000_000, self.rows(book["bids"], size), self.rows(book["asks"], size))


class Mexc(Feed):
    name, host, path, photo_by_https = "MEXC", "contract.mexc.com", "/edge", True
    clock_url = "https://contract.mexc.com/api/v1/contract/ping"

    def clock(self, doc):
        return int(doc["data"])

    def subscriptions(self, contracts):
        return [{"method": method, "param": {"symbol": i}} for i in contracts for method in ("sub.depth", "sub.deal")]

    def ping(self):
        return b'{"method":"ping"}'

    def refused(self, doc):
        return doc.get("channel") == "rs.error"

    def read(self, doc, items):
        channel, data = doc.get("channel"), doc.get("data")
        if channel not in ("push.depth", "push.deal") or (item := items.get(doc.get("symbol"))) is None:
            return []
        size = float(item.size)
        if channel == "push.deal":
            return [(item.contract, [Fill(int(t["t"]), float(t["p"]), float(t["v"]) * size, _side(t["T"], 1, 2), _id(t.get("i"))) for t in data])]
        at = int(data.get("cts") or doc["ts"])
        return [(item.contract, Change(int(data["begin"]), int(data["end"]), at, self.rows(data["bids"], size), self.rows(data["asks"], size)))]

    def photo(self, client, item: Listing) -> Change:
        book, size = client.data(f"depth/{item.contract}?limit=1000"), float(item.size)
        return Change(None, int(book["version"]), int(book["timestamp"]), self.rows(book["bids"], size), self.rows(book["asks"], size))


FEEDS: dict[str, Feed] = {feed.name: feed for feed in (Mexc(), Okx(), Bitget(), Gate(), Kucoin(), Htx())}
