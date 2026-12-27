"""Exchanges ajoutés aux six du Radar : Hyperliquid, Coinbase et Kraken. Lecture publique, ni clé ni ordre.

Coinbase : depuis le 1er octobre 2026, ses contrats perpétuels sont ceux de Deribit ; c'est Deribit qui publie. BTC et
ETH y sont lus sur le contrat coté en dollars (``BTC-PERPETUAL``), de loin le plus échangé, dont les quantités sont déjà
des dollars. Les autres cryptos y sont cotées en USDC, celles de Kraken en dollars, celles d'Hyperliquid en USDC : un
dollar, un USDC et un USDT comptent ici pour un.

Un même nom peut désigner deux cryptos : une crypto de ces exchanges n'est lue qu'après comparaison de son prix avec les
autres (``agree``). Vérifié le 2026-12-27 depuis le serveur : Binance (HTTP 451) et Bybit (HTTP 403) refusent son pays.
"""

from __future__ import annotations

import calendar
import json
import math
from statistics import median

from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import VENUES as RADAR
from observability.scanner_radar.venues import Listing, Venue, number

from .sources import READERS as BASE_READERS
from .sources import (
    Liquidation,
    Reader,
    Snapshot,
    _held,
    _int,
    _pct,
    _price,
    _rows,
    _side,
    _trade,
)

AGREE = 0.03  # écart de prix au-delà duquel ce n'est pas la même crypto
HOUR_MS = 3_600_000
DEPTH = 600  # lignes de carnet gardées de chaque côté, des plus proches du prix


def agree(price: float | None, others: list[float]) -> bool | None:
    """``None`` : rien à comparer, donc rien n'est affirmé."""
    if price is None or not others:
        return None
    return abs(price / median(others) - 1) <= AGREE


def iso_ms(text: str) -> int:
    """``2026-12-27T09:39:55.490891408Z`` en millisecondes."""
    if not isinstance(text, str) or len(text) < 20 or text[10] != "T" or text[-1] != "Z":
        raise SourceInvalid("heure")
    try:
        fields = [int(text[a:b]) for a, b in ((0, 4), (5, 7), (8, 10), (11, 13), (14, 16), (17, 19))]
        part = int((text[20:-1] + "000")[:3]) if text[19] == "." else 0
    except ValueError:
        raise SourceInvalid("heure") from None
    return calendar.timegm((*fields, 0, 0, 0)) * 1000 + part


# ── Hyperliquid ──────────────────────────────────────────────────────────────
class HyperVenue(Venue):
    """Une seule adresse, interrogée par ``POST`` : le chemin est le corps de la demande."""

    name, base, posts = "HYPERLIQUID", "https://api.hyperliquid.xyz/info", True
    interval_s = 0.75  # laisse à la lecture des adresses l'essentiel du quota par adresse IP

    def unwrap(self, answer):
        return answer

    def listed(self, client):
        for item in _rows(client.data(json.dumps({"type": "meta"}))["universe"]):
            name = item.get("name")
            if item.get("isDelisted") or not isinstance(name, str):
                continue
            yield name, f"1000{name[1:]}" if name[:1] == "k" and name[1:].isupper() else name, 1


class Hyper(Reader):
    streamed = True  # l'adresse publique ne rend que dix transactions : elles arrivent par connexion continue

    def __init__(self):
        self._last: dict[str, float] = {}

    def trade(self, row, item):
        return _trade(item, row["tid"], row["time"], row["px"], row["sz"], _side(row["side"], "B", "A"))

    @staticmethod
    def rounding(price: float, unit: float) -> dict:
        """Plus grand arrondi publié qui tombe juste dans une tranche de prix : vingt lignes couvrent alors plus loin."""
        power = math.floor(math.log10(price))
        for figures, by in ((2, 1), (3, 1), (4, 1), (5, 5), (5, 2), (5, 1)):
            parts = unit / (by * 10.0 ** (power - figures + 1))
            if parts >= 0.999 and abs(parts - round(parts)) < 1e-6:
                return {"nSigFigs": figures, **({"mantissa": by} if by > 1 else {})}
        return {}

    def orders(self, client, item, unit):
        last = self._last.get(item.contract)
        body = {"type": "l2Book", "coin": item.contract, **(self.rounding(last, unit * item.per) if last else {})}
        bids, asks = client.data(json.dumps(body))["levels"]
        if bids:
            self._last[item.contract] = float(number(bids[0]["px"]))
        return {name: [(row["px"], row["sz"]) for row in _rows(side)] for name, side in (("bids", bids), ("asks", asks))}

    def snapshots(self, client, items):
        meta, states = client.data(json.dumps({"type": "metaAndAssetCtxs"}))
        rows = {item["name"]: state for item, state in zip(meta["universe"], states)}
        out = {}
        for asset, item in items.items():
            row = rows.get(item.contract, {})
            mark = row.get("markPx")
            out[asset] = Snapshot(_price(mark, item), _held(row.get("openInterest"), item, mark), _pct(row.get("funding")), 1, None)
        return out


# ── Coinbase, par Deribit ────────────────────────────────────────────────────
class CoinbaseVenue(Venue):
    name, base = "COINBASE", "https://www.deribit.com/api/v2/public/"
    interval_s = 0.2

    def unwrap(self, answer):
        if not isinstance(answer, dict) or "result" not in answer:
            raise SourceInvalid("refus")
        return answer["result"]

    def listed(self, client):
        rows = [row for row in _rows(client.data("get_instruments?currency=any&kind=future"))
                if row.get("settlement_period") == "perpetual" and row.get("underlying_type") == "crypto" and row.get("is_active") is True]  # fmt: skip
        dollars = {row.get("base_currency") for row in rows if row.get("instrument_type") == "reversed"}
        for row in rows:
            if row.get("instrument_type") == "reversed" or row.get("base_currency") not in dollars:
                yield row.get("instrument_name"), row.get("base_currency"), 1


def _dollars(item: Listing) -> bool:
    return item.contract.endswith("-PERPETUAL") and "_" not in item.contract


class Coinbase(Reader):
    limit, pages, liquidations_published, liquidations_traded = 200, 15, True, True

    def rows(self, client, contract, before):
        older = "" if before is None else f"&end_seq={before}"
        return client.data(f"get_last_trades_by_instrument?instrument_name={contract}&count={self.limit}&sorting=desc{older}")["trades"]

    def trade(self, row, item):
        price, amount, buy = number(row["price"]), number(row["amount"]), _side(row["direction"], "buy", "sell")
        found = _trade(item, row["trade_seq"], row["timestamp"], price, amount / price if _dollars(item) else amount, buy)
        # ``liquidation`` : M, T ou MT selon que l'ordre en attente, l'agresseur ou les deux ferment une position de force.
        who = row.get("liquidation")
        if who in ("T", "MT"):
            return found._replace(forced=not buy)
        return found._replace(forced=buy) if who == "M" else found

    def orders(self, client, item, unit):
        book = client.data(f"get_order_book?instrument_name={item.contract}&depth=1000")
        if not _dollars(item):
            return book
        return {side: [(number(price), number(usd) / number(price)) for price, usd in book[side]] for side in ("bids", "asks")}

    def snapshots(self, client, items):
        rows = {}
        kinds = {item.contract.split("-")[0] if _dollars(item) else "USDC" for item in items.values()}
        for kind in sorted(kinds):
            rows.update({row.get("instrument_name"): row for row in _rows(client.data(f"get_book_summary_by_currency?currency={kind}&kind=future"))})
        out = {}
        for asset, item in items.items():
            row = rows.get(item.contract, {})
            last, held = row.get("mark_price"), row.get("open_interest")
            if _dollars(item):
                value = None if held is None else float(number(held))
            else:
                value = _held(held, item, last)
            # ``funding_8h`` : taux des huit dernières heures, payé en continu ; il n'y a pas d'échéance.
            out[asset] = Snapshot(_price(last, item), value, _pct(row.get("funding_8h")), 8, None)
        return out


# ── Kraken ───────────────────────────────────────────────────────────────────
class KrakenVenue(Venue):
    name, base = "KRAKEN", "https://futures.kraken.com/derivatives/api/v3/"
    interval_s = 0.2
    _OTHER = {"xStocks", "Equities", "Commodities", "Forex", "Pre-IPO", "Indices"}

    def unwrap(self, answer):
        if not isinstance(answer, dict) or answer.get("result") != "success":
            raise SourceInvalid("refus")
        return answer

    def listed(self, client):
        for row in _rows(client.data("instruments")["instruments"]):
            contract = row.get("symbol")
            if not isinstance(contract, str) or not contract.startswith("PF_") or row.get("quote") != "USD":
                continue
            if row.get("tradeable") is not True or row.get("tradfi") or row.get("category") in self._OTHER:
                continue
            yield contract, row.get("base"), row.get("contractSize")


class Kraken(Reader):
    limit, pages, liquidations_published, liquidations_traded = 100, 20, True, True

    def rows(self, client, contract, before):
        older = "" if before is None else f"&lastTime={before.split('|')[0]}"
        rows = _rows(client.data(f"history?symbol={contract}{older}")["history"])
        # Une position reprise par un autre compte (``assignment``, ``termination``) n'est pas un échange du marché.
        return [row for row in rows if row.get("type") in ("fill", "liquidation")][::-1]

    def trade(self, row, item):
        buy = _side(row["side"], "buy", "sell")
        found = _trade(item, f"{row['time']}|{row['uid']}", iso_ms(row["time"]), row["price"], row["size"], buy)
        return found._replace(forced=not buy) if row["type"] == "liquidation" else found

    def orders(self, client, item, unit):
        book = client.data(f"orderbook?symbol={item.contract}")["orderBook"]
        return {"bids": book["bids"][-DEPTH:], "asks": book["asks"][:DEPTH]}  # achats publiés du plus bas au plus haut

    def snapshots(self, client, items):
        rows = {row.get("symbol"): row for row in _rows(client.data("tickers")["tickers"])}
        out = {}
        for asset, item in items.items():
            row = rows.get(item.contract, {})
            mark = row.get("markPrice")
            out[asset] = Snapshot(_price(mark, item), _held(row.get("openInterest"), item, mark), _pct(row.get("relativeFundingRate")), 1, None)
        return out


MORE = {venue.name: venue for venue in (HyperVenue(), CoinbaseVenue(), KrakenVenue())}
VENUES = {**RADAR, **MORE}
READERS: dict[str, Reader] = {**BASE_READERS, "HYPERLIQUID": Hyper(), "COINBASE": Coinbase(), "KRAKEN": Kraken()}


# ── Connexions continues ─────────────────────────────────────────────────────
class HyperStream:
    """Transactions d'Hyperliquid, crypto par crypto."""

    venue, url, ping_s = "HYPERLIQUID", "wss://api.hyperliquid.xyz/ws", 30.0
    ping = {"method": "ping"}
    whole = False  # un abonnement par contrat

    def subscribe(self, contracts) -> list:
        return [{"method": "subscribe", "subscription": {"type": "trades", "coin": name}} for name in contracts]

    def read(self, message) -> list[tuple[str, dict]]:
        """``(contrat, ligne)`` de chaque transaction."""
        if not isinstance(message, dict) or message.get("channel") != "trades":
            return []
        return [(row["coin"], row) for row in _rows(message["data"])]


class BitgetForced:
    """Sorties de force de Bitget : la plus grosse de chaque côté, par contrat et par seconde. Un minimum, pas un total."""

    venue, url, ping_s = "BITGET", "wss://ws.bitget.com/v3/ws/public", 25.0
    ping = "ping"
    whole = True  # un seul abonnement pour tous les contrats

    def subscribe(self, contracts) -> list:
        return [{"op": "subscribe", "args": [{"instType": "usdt-futures", "topic": "liquidation"}]}]

    def read(self, message) -> list[tuple[str, dict]]:
        if isinstance(message, dict) and message.get("event") == "error":
            raise SourceInvalid("abonnement refusé")
        if not isinstance(message, dict) or (message.get("arg") or {}).get("topic") != "liquidation":
            return []
        return [(row["symbol"], row) for row in _rows(message.get("data") or [])]

    @staticmethod
    def forced(row: dict, item: Listing) -> Liquidation:
        price, amount, at_ms = number(row["price"]), number(row["amount"]), _int(row["ts"])
        if price <= 0 or amount <= 0 or at_ms is None:
            raise SourceInvalid("sortie de force")
        return Liquidation(at_ms, _side(row["side"], "buy", "sell"), float(price / item.per), float(amount))
