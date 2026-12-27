"""Contrats perpétuels crypto en USDT de six exchanges, lus par leurs adresses publiques : ni clé, ni ordre.

Chaque lecteur rend la même bougie ``(open, high, low, close, vol, amount)`` : ``vol`` en contrats, ``amount`` en USDT,
chaque échange compté une fois. Une réponse qui ne se laisse pas lire est refusée, jamais corrigée.

Exclus : Binance n'est pas joignable depuis le serveur et Bybit refuse les adresses des États-Unis, où il se trouve.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .compute import TRADFI_LABEL, SourceInvalid, candles, checked

# Un nom comme 1000BONK vaut 1 000 BONK. Le prix confirme ensuite qu'il s'agit bien de la même crypto.
_LOT = re.compile(r"(1000000|10000|1000|1M)(?=[A-Z0-9]{2})")
_LOTS = {"1000000": 1_000_000, "1M": 1_000_000, "10000": 10_000, "1000": 1_000}
_BASE = re.compile(r"[A-Z0-9]{1,24}")
# Noms différents d'une même crypto, relevés le 2026-12-25 : même prix à 0,5 % et volumes corrélés sur 7 jours. Si un nom
# change un jour de crypto, le contrôle de prix de ``compute.add_up`` l'écarte de l'addition.
ALIASES = {
    "AEON1": "AEON", "AIGENSYN": "AI", "BEAMX": "BEAM", "FILECOIN": "FIL", "LUNANEW": "LUNA", "MONAD": "MON",
    "NEIROCTO": "NEIRO", "OPENLEDGER": "OPEN", "PHAROS": "PROS", "PUMPFUN": "PUMP", "QUANT": "QNT",
    "SOONNETWORK": "SOON", "TRUMPOFFICIAL": "TRUMP", "ZKSYNC": "ZK",
}  # fmt: skip


@dataclass(frozen=True)
class Listing:
    contract: str
    asset: str
    per: int  # nombre d'unités de la crypto dans une unité cotée
    size: Decimal  # crypto cotée par contrat
    since_ms: int = 0


def listing(contract, base, size, since_ms: int = 0) -> Listing | None:
    """``None`` : nom ou taille illisible ; le contrat est compté à part."""
    if not isinstance(contract, str) or not isinstance(base, str) or _BASE.fullmatch(base) is None:
        return None
    lot = _LOT.match(base)
    try:
        size = number(size)
    except SourceInvalid:
        return None
    if size <= 0:
        return None
    asset = base[lot.end() :] if lot else base
    return Listing(contract, ALIASES.get(asset, asset), _LOTS[lot.group(1)] if lot else 1, size, since_ms)


def number(value) -> Decimal:
    if isinstance(value, str):
        try:
            value = Decimal(value)
        except InvalidOperation:
            raise SourceInvalid("nombre") from None
    if type(value) is int:
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise SourceInvalid("nombre")
    return value


def _seconds(value) -> int:
    value = number(value)
    if value != value.to_integral_value() or value % 1000:
        raise SourceInvalid("heure")
    return int(value) // 1000


def _rows(rows, read) -> dict[int, tuple]:
    if not isinstance(rows, list):
        raise SourceInvalid("bougies")
    out: dict[int, tuple] = {}
    for item in rows:
        try:
            at, values = read(item)
        except (KeyError, IndexError, TypeError):
            raise SourceInvalid("colonnes") from None
        if type(at) is not int or at in out:
            raise SourceInvalid("heure")
        out[at] = checked(tuple(number(v) for v in values))
    return out


def _items(data) -> list:
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise SourceInvalid("liste")
    return data


class Venue:
    name = base = ""
    interval_s = 0.07  # 14 appels par seconde ; les exchanges en documentent 20 ou plus
    settle_ms = 0  # attente supplémentaire après la fin du quart d'heure
    silent_gaps = False  # l'exchange ne publie pas de bougie quand rien ne s'échange
    wide_minutes = True  # une minute s'ouvre sur la clôture d'avant : son étendue dépasse parfois les échanges

    def unwrap(self, answer):
        """Données utiles de la réponse, ou refus."""
        raise NotImplementedError

    def contracts(self, client) -> tuple[list, int]:
        """Contrats retenus, et nombre de contrats crypto dont le nom ou la taille est illisible."""
        found = [listing(*fields) for fields in self.listed(client)]
        kept = [item for item in found if item is not None]
        return kept, len(found) - len(kept)

    def listed(self, client):
        raise NotImplementedError

    def bars(self, client, contract: str, step: int, start: int, end: int) -> dict[int, tuple]:
        """Bougies ouvertes de ``start`` à ``end`` compris, en secondes."""
        raise NotImplementedError

    def prices(self, client, read_ms: int) -> dict[str, tuple]:
        """``{contrat: (dernier prix, heure)}``."""
        out = {}
        for item in _items(client.data(self.tickers)):
            contract, price, at = self.ticker(item, read_ms)
            try:
                price, at = number(price), int(number(at))
            except SourceInvalid:
                continue
            if isinstance(contract, str) and price > 0 and 0 < at <= read_ms + 5_000:
                out[contract] = (price, at)
        return out

    tickers = ""

    def ticker(self, item: dict, read_ms: int) -> tuple:
        raise NotImplementedError

    def minutes(self, client, contract: str, per: int, step: int, start: int, read_s: int) -> dict:
        """Bougies ``(open, high, low, close, montant)`` par unité de crypto, de ``start`` jusqu'à la lecture.

        Un exchange muet sans échange laisse des trous : le prix y reste celui d'avant, avec un montant nul. Les
        ``settle_ms`` dernières millisecondes ne sont pas comblées, car la bougie peut encore être publiée."""
        found = self.bars(client, contract, step, start, read_s // step * step)
        out = {at: (*(value / per for value in bar[:4]), bar[5]) for at, bar in found.items() if at <= read_s}
        if self.silent_gaps and out:
            until = (read_s - self.settle_ms // 1000) // step * step
            for at in range(min(out) + step, until, step):
                if at not in out:
                    last = out[at - step][3]
                    out[at] = (last, last, last, last, Decimal(0))
        return out


class Mexc(Venue):
    name, base = "MEXC", "https://contract.mexc.com/api/v1/contract/"
    interval_s = 0.11  # MEXC documente 20 appels par 2 s
    tickers = "ticker"
    wide_minutes = False

    def unwrap(self, answer):
        if not isinstance(answer, dict) or answer.get("success") is not True:
            raise SourceInvalid("refus")
        return answer.get("data")

    def listed(self, client):
        for item in _items(client.data("detail")):
            if (item.get("quoteCoin"), item.get("settleCoin"), item.get("state")) != ("USDT", "USDT", 0):
                continue
            labels, contract = item.get("conceptPlate"), item.get("symbol")
            if item.get("isHidden") is True or isinstance(labels, list) and TRADFI_LABEL in labels:
                continue
            base = contract.removesuffix("_USDT") if isinstance(contract, str) and isinstance(labels, list) else None
            yield contract, base, item.get("contractSize")

    def bars(self, client, contract, step, start, end):
        name = {900: "Min15", 60: "Min1"}[step]
        return candles(client.data(f"kline/{contract}?interval={name}&start={start}&end={end}"))

    def ticker(self, item, read_ms):
        return item.get("symbol"), item.get("lastPrice"), item.get("timestamp")

    def clock(self, client) -> int:
        return int(number(client.data("ping")))


class Okx(Venue):
    name, base = "OKX", "https://www.okx.com/api/v5/"
    tickers = "market/tickers?instType=SWAP"

    def unwrap(self, answer):
        if not isinstance(answer, dict) or answer.get("code") != "0":
            raise SourceInvalid("refus")
        return answer.get("data")

    def listed(self, client):
        for item in _items(client.data("public/instruments?instType=SWAP")):
            contract = item.get("instId")
            if item.get("settleCcy") != "USDT" or item.get("state") != "live" or item.get("instCategory") != "1":
                continue
            base = contract.removesuffix("-USDT-SWAP") if isinstance(contract, str) else None
            size = number(item.get("ctVal")) * number(item.get("ctMult"))
            yield contract, base, size

    def bars(self, client, contract, step, start, end):
        name, out, after = {3600: "1H", 900: "15m", 300: "5m", 60: "1m"}[step], {}, end + step
        source, most = "candles", 300  # par page, de la plus récente à la plus ancienne
        while after > start:
            path = f"market/{source}?instId={contract}&bar={name}&limit={min(most, (after - start) // step)}"
            page = _rows(
                client.data(f"{path}&after={after}000"),
                lambda r: (_seconds(r[0]), (r[1], r[2], r[3], r[4], r[5], r[7])),
            )
            if page and min(page) < after:
                out.update(page)
                after = min(page)
            elif source == "candles" and out:
                source, most = "history-candles", 100  # au-delà des 1 440 dernières bougies
            else:
                break
        return out

    def ticker(self, item, read_ms):
        return item.get("instId"), item.get("last"), item.get("ts")

    def clock(self, client) -> int:
        return int(number(_items(client.data("public/time"))[0].get("ts")))


class Bitget(Venue):
    name, base = "BITGET", "https://api.bitget.com/api/v2/mix/market/"
    tickers = "tickers?productType=usdt-futures"

    def unwrap(self, answer):
        if not isinstance(answer, dict) or answer.get("code") != "00000":
            raise SourceInvalid("refus")
        return answer.get("data")

    def listed(self, client):
        for item in _items(client.data("contracts?productType=usdt-futures")):
            kind = (item.get("quoteCoin"), item.get("symbolStatus"), item.get("symbolType"), item.get("isRwa"))
            if kind == ("USDT", "normal", "perpetual", "NO"):
                yield item.get("symbol"), item.get("baseCoin"), 1  # volume déjà en crypto cotée

    def bars(self, client, contract, step, start, end):
        name = {900: "15m", 60: "1m"}[step]
        path = f"candles?productType=usdt-futures&symbol={contract}&granularity={name}&limit=1000"
        # La bougie de startTime n'est pas rendue : la demande commence une bougie plus tôt.
        data = client.data(f"{path}&startTime={start - step}000&endTime={end + step}000")
        found = _rows(data, lambda r: (_seconds(r[0]), r[1:7]))
        return {at: bar for at, bar in found.items() if start <= at <= end}

    def ticker(self, item, read_ms):
        return item.get("symbol"), item.get("lastPr"), item.get("ts")


class Gate(Venue):
    name, base = "GATE", "https://api.gateio.ws/api/v4/futures/usdt/"
    tickers = "tickers"

    def unwrap(self, answer):
        return answer

    def listed(self, client):
        for item in _items(client.data("contracts")):
            contract = item.get("name")
            if item.get("status") != "trading" or item.get("in_delisting") is not False or item.get("contract_type"):
                continue
            base = contract.removesuffix("_USDT") if isinstance(contract, str) else None
            yield contract, base, item.get("quanto_multiplier")

    def bars(self, client, contract, step, start, end):
        name = {3600: "1h", 900: "15m", 300: "5m", 60: "1m"}[step]
        # Une bougie demandée comme dernière revient à zéro, même close : la demande va une bougie plus loin. Si la dernière
        # est quand même vide sans que la suivante existe, rien ne dit que ce vide est vrai : elle manque.
        data = client.data(f"candlesticks?contract={contract}&interval={name}&from={start}&to={end + step}")
        found = _rows(data, lambda r: (r["t"], (r["o"], r["h"], r["l"], r["c"], r["v"], r["sum"])))
        if end in found and end + step not in found and found[end][5] == 0:
            del found[end]
        return {at: bar for at, bar in found.items() if start <= at <= end}

    def ticker(self, item, read_ms):
        return item.get("contract"), item.get("last"), read_ms  # sans heure de source : heure de la lecture


class Kucoin(Venue):
    name, base = "KUCOIN", "https://api-futures.kucoin.com/api/v1/"
    settle_ms = 60_000  # une bougie absente vaut « aucun échange » : lui laisser le temps d'être publiée
    silent_gaps = True
    tickers = "allTickers"

    def unwrap(self, answer):
        if not isinstance(answer, dict) or answer.get("code") != "200000":
            raise SourceInvalid("refus")
        return answer.get("data")

    def listed(self, client):
        for item in _items(client.data("contracts/active")):
            kind = (item.get("type"), item.get("settleCurrency"), item.get("status"), item.get("assetClass"))
            if kind != ("FFWCSX", "USDT", "Open", "CRYPTO"):
                continue
            base, since = item.get("displayBaseCurrency"), item.get("firstOpenDate")
            base = "BTC" if base == "XBT" else base
            yield item.get("symbol"), base, item.get("multiplier"), since if type(since) is int else 0

    def bars(self, client, contract, step, start, end):
        out: dict[int, tuple] = {}
        while start <= end:  # 200 bougies par page
            last = min(start + 199 * step, end)
            path = f"kline/query?symbol={contract}&granularity={step // 60}&from={start}000&to={last}000"
            page = _rows(client.data(path) or [], lambda r: (_seconds(r[0]), r[1:7]))
            out.update({at: bar for at, bar in page.items() if start <= at <= last})
            start = last + step
        return out

    def ticker(self, item, read_ms):
        at = item.get("ts")
        return item.get("symbol"), item.get("price"), at // 1_000_000 if type(at) is int else None


class Htx(Venue):
    name, base = "HTX", "https://api.hbdm.com/"
    tickers = "linear-swap-ex/market/detail/batch_merged?business_type=swap"
    _OTHER = {"stock", "tradfi", "indices", "commodities", "stockindex"}

    def unwrap(self, answer):
        if not isinstance(answer, dict) or answer.get("status") != "ok":
            raise SourceInvalid("refus")
        return answer.get("ticks", answer.get("data"))

    def listed(self, client):
        for item in _items(client.data("linear-swap-api/v1/swap_contract_info")):
            kind = (item.get("contract_status"), item.get("contract_type"), item.get("trade_partition"))
            labels = item.get("labels")
            if kind != (1, "swap", "USDT") or isinstance(labels, list) and self._OTHER & set(labels):
                continue
            yield item.get("contract_code"), item.get("symbol") if isinstance(labels, list) else None, item.get("contract_size")

    def bars(self, client, contract, step, start, end):
        name = {900: "15min", 60: "1min"}[step]
        path = f"linear-swap-ex/market/history/kline?contract_code={contract}&period={name}&from={start}&to={end}"
        fields = ("open", "high", "low", "close", "vol", "trade_turnover")
        found = _rows(client.data(path), lambda r: (r["id"], tuple(r[f] for f in fields)))
        # HTX additionne l'achat et la vente de chaque échange : la moitié est le volume échangé.
        return {at: (*bar[:4], bar[4] / 2, bar[5] / 2) for at, bar in found.items() if start <= at <= end}

    def ticker(self, item, read_ms):
        return item.get("contract_code"), item.get("close"), item.get("ts")


VENUES = {venue.name: venue for venue in (Mexc(), Okx(), Bitget(), Gate(), Kucoin(), Htx())}
