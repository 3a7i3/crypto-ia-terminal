"""Adresses publiques lues par le collecteur : ni clé, ni ordre. Complète ``scanner_radar.venues``.

Chaque lecteur rend des transactions ``Trade`` : montant en USDT, compté une fois, et sens de l'agresseur. Vérifié le
2026-12-25 sur une minute de SOL : la somme des transactions égale le volume de la bougie sur MEXC, OKX, Bitget et HTX.
HTX compte l'achat et la vente de chaque échange, dans ses transactions comme dans ses bougies : la moitié est gardée.
Le sens publié par MEXC (``T``) n'est pas documenté comme celui de l'agresseur ; il a été observé, pas attesté.
"""

from __future__ import annotations

from typing import NamedTuple

from observability.scanner_radar.compute import SourceInvalid
from observability.scanner_radar.venues import Listing, number


class Trade(NamedTuple):
    key: str
    at_ms: int
    price: float
    usdt: float
    buy: bool
    forced: bool | None = None  # vrai : un long sorti de force ; faux : un short ; nul : échange ordinaire


class Liquidation(NamedTuple):
    at_ms: int
    long: bool  # vrai : une position longue a été fermée de force
    price: float
    usdt: float


class Snapshot(NamedTuple):
    price: float | None
    oi_usdt: float | None
    rate_pct: float | None  # taux de la période en cours, en %
    hours: int | None  # durée de la période
    next_ms: int | None


def _side(value, buy, sell) -> bool:
    if value == buy:
        return True
    if value == sell:
        return False
    raise SourceInvalid("sens")


def _num(value) -> float | None:
    """``None`` : absent ou illisible, jamais zéro."""
    try:
        return float(number(value))
    except (SourceInvalid, ArithmeticError):
        return None


def _rows(data) -> list:
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise SourceInvalid("liste")
    return data


class Reader:
    limit = 100  # transactions par appel
    pages = 1  # appels au plus pour rejoindre la dernière transaction connue
    liquidations_published = False
    liquidations_traded = False  # marquées dans les transactions, sans adresse à part
    streamed = False  # transactions reçues par une connexion continue
    numbered = False  # numéros de transaction qui se suivent : une transaction absente se voit

    def page(self, client, item: Listing, before: str | None) -> list[Trade]:
        """Du plus récent au plus ancien. ``before`` : clé de la plus ancienne transaction déjà lue."""
        try:
            found = [self.trade(row, item) for row in _rows(self.rows(client, item.contract, before))]
            return sorted(found, key=lambda trade: -trade.at_ms)  # tri stable : l'ordre de l'exchange départage
        except (KeyError, IndexError, TypeError, OverflowError) as exc:
            raise SourceInvalid("transaction") from exc

    def rows(self, client, contract: str, before: str | None):
        raise NotImplementedError

    def trade(self, row: dict, item: Listing) -> Trade:
        raise NotImplementedError

    def snapshots(self, client, items: dict[str, Listing]) -> dict[str, Snapshot]:
        raise NotImplementedError

    def liquidations(self, client, item: Listing) -> list[Liquidation]:
        return []

    def orders(self, client, item: Listing, unit: float) -> dict:
        """Réponse portant ``bids`` et ``asks``, à regrouper par tranches de ``unit``."""
        raise NotImplementedError


def _trade(item: Listing, key, at_ms, price, quantity, buy: bool) -> Trade:
    """``quantity`` en contrats ; un contrat vaut ``size`` unités cotées."""
    price, quantity, at_ms = number(price), abs(number(quantity)), int(number(at_ms))
    if price <= 0 or quantity <= 0 or at_ms <= 0 or not key:
        raise SourceInvalid("transaction")
    return Trade(str(key), at_ms, float(price / item.per), float(price * quantity * item.size), buy)


def _held(quantity, item: Listing, price) -> float | None:
    quantity, price = _num(quantity), _num(price)
    return None if quantity is None or price is None else quantity * float(item.size) * price


def _pct(rate) -> float | None:
    rate = _num(rate)
    return None if rate is None else rate * 100


def _int(value) -> int | None:
    value = _num(value)
    return None if value is None or value <= 0 else int(value)


def _price(value, item: Listing) -> float | None:
    value = _num(value)
    return None if value is None or value <= 0 else value / float(item.per)


class Mexc(Reader):
    def rows(self, client, contract, before):
        return client.data(f"deals/{contract}?limit=100")

    def orders(self, client, item, unit):
        return client.data(f"depth/{item.contract}?limit=1000")

    def trade(self, row, item):
        return _trade(item, row["i"], row["t"], row["p"], row["v"], _side(row["T"], 1, 2))

    def snapshots(self, client, items):
        prices = {row.get("symbol"): row for row in _rows(client.data("ticker"))}
        rates = {row.get("symbol"): row for row in _rows(client.data("funding_rate"))}
        out = {}
        for asset, item in items.items():
            row, rate = prices.get(item.contract, {}), rates.get(item.contract, {})
            last = row.get("lastPrice")
            out[asset] = Snapshot(
                _price(last, item), _held(row.get("holdVol"), item, last), _pct(rate.get("fundingRate")),
                _int(rate.get("collectCycle")), _int(rate.get("nextSettleTime")),
            )  # fmt: skip
        return out


class Okx(Reader):
    limit, pages, liquidations_published, numbered = 500, 60, True, True

    def orders(self, client, item, unit):
        return _rows(client.data(f"market/books-full?instId={item.contract}&sz=2000"))[0]

    def rows(self, client, contract, before):
        if before is None:
            return client.data(f"market/trades?instId={contract}&limit=500")
        return client.data(f"market/history-trades?instId={contract}&limit=100&type=1&after={before}")

    def trade(self, row, item):
        return _trade(item, row["tradeId"], row["ts"], row["px"], row["sz"], _side(row["side"], "buy", "sell"))

    def snapshots(self, client, items):
        held = {row.get("instId"): row for row in _rows(client.data("public/open-interest?instType=SWAP"))}
        rates = {row.get("instId"): row for row in _rows(client.data("public/funding-rate?instId=ANY"))}
        prices = {row.get("instId"): row for row in _rows(client.data("market/tickers?instType=SWAP"))}
        out = {}
        for asset, item in items.items():
            rate, last = rates.get(item.contract, {}), prices.get(item.contract, {}).get("last")
            due, after = _int(rate.get("fundingTime")), _int(rate.get("nextFundingTime"))
            hours = round((after - due) / 3_600_000) if due and after and after > due else None
            quantity = held.get(item.contract, {}).get("oi")
            out[asset] = Snapshot(
                _price(last, item), _held(quantity, item, last), _pct(rate.get("fundingRate")), hours, due
            )
        return out

    def liquidations(self, client, item):
        family = item.contract.removesuffix("-SWAP")
        out = []
        for group in _rows(client.data(f"public/liquidation-orders?instType=SWAP&uly={family}&state=filled&limit=100")):
            if group.get("instId") != item.contract:
                continue
            for row in _rows(group.get("details")):
                # Ordre d'achat : il ferme un short. ``bkPx`` est le prix de faillite, le seul publié.
                price = number(row.get("bkPx"))
                amount = float(price * number(row.get("sz")) * item.size)
                long = _side(row.get("side"), "sell", "buy")
                out.append(Liquidation(int(number(row.get("ts"))), long, float(price / item.per), amount))
        return out


class Bitget(Reader):
    limit, pages, liquidations_published, liquidations_traded = 1000, 10, True, True  # sorties de force : ``more.BitgetForced``

    def __init__(self):
        self._scales: dict[tuple[str, float], str] = {}

    def orders(self, client, item, unit):
        """Cent lignes au plus : prend le plus grand arrondi publié qui tombe juste dans une tranche."""
        path = f"merge-depth?productType=usdt-futures&symbol={item.contract}&limit=max&precision="
        key = (item.contract, unit)
        if key in self._scales:
            return client.data(path + self._scales[key])
        for name in ("scale3", "scale2", "scale1"):
            book = client.data(path + name)
            parts = unit * float(item.per) / float(number(book["scale"]))
            if parts >= 0.999 and abs(parts - round(parts)) < 1e-6:
                break
        else:
            name = "scale0"
            book = client.data(path + name)
        self._scales[key] = name
        return book

    def rows(self, client, contract, before):
        older = "" if before is None else f"&idLessThan={before}"
        return client.data(f"fills-history?symbol={contract}&productType=usdt-futures&limit=1000{older}")

    def trade(self, row, item):
        return _trade(item, row["tradeId"], row["ts"], row["price"], row["size"], _side(row["side"].lower(), "buy", "sell"))

    def snapshots(self, client, items):
        prices = {row.get("symbol"): row for row in _rows(client.data("tickers?productType=usdt-futures"))}
        rates = {row.get("symbol"): row for row in _rows(client.data("current-fund-rate?productType=usdt-futures"))}
        out = {}
        for asset, item in items.items():
            row, rate = prices.get(item.contract, {}), rates.get(item.contract, {})
            last = row.get("lastPr")
            out[asset] = Snapshot(
                _price(last, item), _held(row.get("holdingAmount"), item, last), _pct(rate.get("fundingRate")),
                _int(rate.get("fundingRateInterval")), _int(rate.get("nextUpdate")),
            )  # fmt: skip
        return out


class Gate(Reader):
    limit, pages, liquidations_published = 1000, 10, True

    def orders(self, client, item, unit):
        return client.data(f"order_book?contract={item.contract}&limit=300&interval=0")

    def rows(self, client, contract, before):
        older = "" if before is None else f"&last_id={before}"
        return client.data(f"trades?contract={contract}&limit=1000{older}")

    def trade(self, row, item):
        quantity = number(row["size"])  # positif : l'agresseur achète
        at_ms = number(row["create_time_ms"]) * 1000
        return _trade(item, row["id"], at_ms, row["price"], quantity, quantity > 0)

    def snapshots(self, client, items):
        # La liste des contrats porte aussi le financement, sa période et les positions ouvertes d'un côté.
        rows = {row.get("name"): row for row in _rows(client.data("contracts"))}
        out = {}
        for asset, item in items.items():
            row = rows.get(item.contract, {})
            last, seconds, due = row.get("last_price"), _int(row.get("funding_interval")), _int(row.get("funding_next_apply"))
            out[asset] = Snapshot(
                _price(last, item), _held(row.get("position_size"), item, last), _pct(row.get("funding_rate")),
                seconds // 3600 if seconds else None, due * 1000 if due else None,
            )  # fmt: skip
        return out

    def liquidations(self, client, item):
        out = []
        for row in _rows(client.data(f"liq_orders?contract={item.contract}&limit=100")):
            order, price = number(row.get("order_size")), number(row.get("fill_price"))
            if not order or price <= 0:
                continue
            amount = float(abs(order) * item.size * price)
            out.append(Liquidation(int(number(row.get("time"))) * 1000, order < 0, float(price / item.per), amount))
        return out


class Kucoin(Reader):
    def rows(self, client, contract, before):
        return client.data(f"trade/history?symbol={contract}")

    def orders(self, client, item, unit):
        return client.data(f"level2/snapshot?symbol={item.contract}")

    def trade(self, row, item):
        at_ms = int(number(row["ts"])) // 1_000_000
        return _trade(item, row["tradeId"], at_ms, row["price"], row["size"], _side(row["side"], "buy", "sell"))

    def snapshots(self, client, items):
        rows = {row.get("symbol"): row for row in _rows(client.data("contracts/active"))}
        out = {}
        for asset, item in items.items():
            row = rows.get(item.contract, {})
            last, span = row.get("lastTradePrice"), _int(row.get("fundingRateGranularity"))
            due = _int(row.get("nextFundingRateDateTime"))
            out[asset] = Snapshot(
                _price(last, item), _held(row.get("openInterest"), item, last), _pct(row.get("fundingFeeRate")),
                span // 3_600_000 if span else None, due,
            )  # fmt: skip
        return out


class Htx(Reader):
    limit, liquidations_published = 2000, True

    def orders(self, client, item, unit):
        return client.data(f"linear-swap-ex/market/depth?contract_code={item.contract}&type=step0", plain=True)["tick"]

    def rows(self, client, contract, before):
        data = client.data(f"linear-swap-ex/market/history/trade?contract_code={contract}&size=500")
        # ``cancel`` : échange annulé par HTX, qui ne compte ni comme achat ni comme vente.
        found = [row for group in _rows(data) for row in _rows(group.get("data")) if row.get("direction") != "cancel"]
        return found[::-1]  # seul HTX publie du plus ancien au plus récent

    def trade(self, row, item):
        half = number(row["amount"]) / 2
        return _trade(item, row["id"], row["ts"], row["price"], half, _side(row["direction"], "buy", "sell"))

    def snapshots(self, client, items):
        held = {row.get("contract_code"): row for row in _rows(client.data("linear-swap-api/v1/swap_open_interest"))}
        rates = {row.get("contract_code"): row for row in _rows(client.data("linear-swap-api/v1/swap_batch_funding_rate"))}
        prices = {row.get("contract_code"): row for row in _rows(client.data("linear-swap-ex/market/detail/batch_merged?business_type=swap"))}
        out = {}
        for asset, item in items.items():
            rate, last = rates.get(item.contract, {}), prices.get(item.contract, {}).get("close")
            out[asset] = Snapshot(
                _price(last, item), _held(held.get(item.contract, {}).get("volume"), item, last),
                _pct(rate.get("funding_rate")), None, _int(rate.get("funding_time")),
            )  # fmt: skip
        return out

    def liquidations(self, client, item):
        path = f"linear-swap-api/v3/swap_liquidation_orders?contract={item.contract}&trade_type=0"
        out = []
        for row in _rows(client.data(path, plain=True).get("data")):
            price, amount = number(row.get("price")), number(row.get("volume")) * item.size
            long = _side(row.get("direction"), "sell", "buy")
            out.append(Liquidation(int(number(row.get("created_at"))), long, float(price / item.per), float(price * amount)))
        return out


READERS: dict[str, Reader] = {"MEXC": Mexc(), "OKX": Okx(), "BITGET": Bitget(), "GATE": Gate(), "KUCOIN": Kucoin(), "HTX": Htx()}
