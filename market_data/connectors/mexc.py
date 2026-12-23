"""
market_data/connectors/mexc.py — Connecteur MEXC Futures (USDT-M).

REST  : https://contract.mexc.com/api/v1/contract/
WS    : wss://contract.mexc.com/edge

Particularites MEXC :
  - API Futures differente du Spot (contract.mexc.com vs api.mexc.com)
  - Timestamp en secondes (pas ms) pour certains endpoints -> normaliser * 1000
  - ``O`` d'une transaction est un drapeau d'ouverture, pas une heure
  - Une heure source absente reste inconnue : jamais ``O``, jamais l'horloge locale
  - Symboles format "BTC_USDT" -> normaliser vers "BTCUSDT"
  - Volume en contrats (pas en base asset) -> convertir selon contractSize ;
    sans multiplicateur valide, seule la quantite brute est publiee
  - ``push.depth`` est un increment : voir mexc_book.py
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import AsyncGenerator, Callable, Optional

from market_data.connectors.base import BaseConnector
from market_data.connectors.mexc_book import (
    APPLIED,
    BLOCKED,
    SNAPSHOT_LIMIT,
    LevelRefusal,
    MexcDepthBook,
    source_time_ms,
)
from market_data.exact import (
    EXACT,
    LossyFloat,
    exact_decimal,
    exact_text,
    parse_json_float,
    to_float,
)
from market_data.models import (
    UNKNOWN_SIDE,
    NormalizedCandle,
    NormalizedCoverage,
    NormalizedOrderBook,
    NormalizedTrade,
)

_BASE = "https://contract.mexc.com/api/v1/contract"
# Endpoint WS Futures MEXC : l'ancien /ws redirige desormais vers une page
# 404 (scheme https), ce qui casse la lib websockets. Le point d'entree
# courant est /edge. Keepalive applicatif obligatoire (ping toutes les ~15s)
# sinon le serveur ferme la connexion inactive.
_WS = "wss://contract.mexc.com/edge"
_PING_INTERVAL_S = 15.0
# Délai maximal d'inactivité sur ws.recv() avant de terminer le stream.
# MEXC peut fermer silencieusement une session longue durée (FIN TCP)
# sans que la connexion TCP soit immédiatement visible comme morte côté client.
# Sans ce timeout, _feed_trades/_feed_orderbook bloquent indéfiniment en
# CLOSE_WAIT : le feeder reste "vivant" mais ne produit plus d'événement.
_RECV_TIMEOUT_S = 60.0

# Resynchronisation du carnet : essais consecutifs, delai doublant jusqu'au plafond.
_MAX_SNAPSHOT_ATTEMPTS = 8
_MAX_SNAPSHOT_DELAY_S = 30.0

# T : 1 = achat, 2 = vente. La documentation MEXC ne dit pas s'il s'agit du taker.
# La comparaison avec le carnet le soutient, sans l'attester.
_SIDES = {"1": "buy", "2": "sell"}
_SIDE_BASIS = "UNATTESTED"
_SELF_TRADE = {"1": True, "2": False}

_TF_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}

_TF_MAP = {
    "1m": "Min1",
    "5m": "Min5",
    "15m": "Min15",
    "30m": "Min30",
    "1h": "Min60",
    "4h": "Hour4",
    "1d": "Day1",
}

# Taille d'un contrat (base asset par contrat) — FALLBACK UNIQUEMENT.
#
# Ce n'est PAS la source d'autorite : la source primaire est l'API MEXC
# contract/detail (voir _ensure_contract_sizes). Cette table ne sert que de
# defense de continuite si l'API est injoignable. Toute conversion basee sur
# elle est marquee source="fallback" et loggee en ERROR (donnee degradee).
#
# Valeurs verifiees le 2026-08-26 contre contract/detail. A ne pas prendre
# pour une verite permanente — MEXC peut changer un contractSize.
_CONTRACT_VALUE: dict[str, float] = {
    "BTC_USDT": 0.0001,
    "ETH_USDT": 0.01,
    "SOL_USDT": 0.1,
    "BNB_USDT": 0.01,
    "AVAX_USDT": 0.1,
    "XRP_USDT": 1.0,
    "DOGE_USDT": 100.0,
}


def _now_ms() -> int:
    """Horloge locale : date les receptions, jamais les evenements."""
    return time.time_ns() // 1_000_000


@dataclass
class ContractSpecification:
    """
    Identite scientifique d'un contrat : sa taille et sa provenance.

    source = "api"      : contractSize lu depuis MEXC contract/detail (autorite)
    source = "fallback" : table statique de continuite (donnee DEGRADEE)
    source = "unknown"  : aucun multiplicateur connu, contract_size = None
    """

    symbol: str
    contract_size: Optional[float]
    source: str  # "api" | "fallback" | "unknown"
    fetched_at_ms: int
    quote: str = ""
    settle: str = ""
    contract_size_text: str = ""  # nombre recu de l'API, sans arrondi

    @property
    def exact_size(self) -> Optional[Decimal]:
        if self.contract_size is None:
            return None
        return Decimal(self.contract_size_text or str(self.contract_size))

    def provenance(self) -> dict:
        """Champs de conversion portes par une transaction ou un carnet."""
        size = self.exact_size
        return {
            "conversion": self.conversion,
            "contract_size": None if size is None else exact_text(size),
            "contract_source": self.source,
            "contract_fetched_at_ms": self.fetched_at_ms,
        }

    @property
    def product_type(self) -> str:
        """Lineaire si le reglement est dans la devise de cotation."""
        quote = self.quote or self.symbol.rpartition("_")[2]
        settle = self.settle or (quote if quote in ("USDT", "USDC") else "")
        if not settle:
            return "inverse" if quote == "USD" else ""
        return "linear" if settle == quote else "inverse"

    @property
    def conversion(self) -> str:
        if self.product_type != "linear":
            return "REFUSED:UNSUPPORTED_PRODUCT"
        if self.contract_size is None:
            return "REFUSED:NO_MULTIPLIER"
        return "DEGRADED" if self.is_degraded else "OK"

    @property
    def is_degraded(self) -> bool:
        return self.source != "api"

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "contract_size": self.contract_size,
            "source": self.source,
            "fetched_at_ms": self.fetched_at_ms,
        }


class DealRefusal(ValueError):
    """Transaction inexploitable (prix ou quantite absents, nuls, non finis)."""


class SeriesRefusal(ValueError):
    """Serie de bougies incoherente : refusee entiere, avec son motif."""


class MEXCFuturesConnector(BaseConnector):

    exchange_name = "mexc"
    base_url = _BASE
    ws_url = _WS

    def __init__(self, timeout_s: int = 10) -> None:
        super().__init__(timeout_s)
        # Une session par instance : transactions et carnet d'un meme connecteur
        # partagent leur cle, deux connecteurs ne la partagent jamais.
        self.session_id = f"mexc-{uuid.uuid4().hex[:16]}"
        self.coverage_sink: Optional[Callable[[NormalizedCoverage], None]] = None

    def _identity(self, symbol_mexc: str) -> dict:
        spec = self._spec_for(symbol_mexc)
        quote = spec.quote or symbol_mexc.rpartition("_")[2]
        return {
            "product_type": spec.product_type,
            "quote": quote,
            "settle": spec.settle or (quote if spec.product_type == "linear" else ""),
            "session_id": self.session_id,
        }

    def _cover(
        self,
        sym: str,
        channel: str,
        kind: str,
        reason: str = "",
        source_ms: Optional[int] = None,
    ) -> None:
        """Publie un fait de collecte si quelqu'un l'ecoute."""
        if self.coverage_sink is None:
            return
        now = _now_ms()
        self.coverage_sink(
            NormalizedCoverage(
                exchange=self.exchange_name,
                symbol=self._normalize_symbol(sym),
                timestamp_ms=source_ms if source_ms is not None else now,
                kind=kind,
                channel=channel,
                reason=reason,
                received_ms=now,
                **self._identity(sym),
            )
        )

    def _control_message(self, sym: str, channel: str, payload: dict) -> bool:
        """Traite pong et accuses d'abonnement ; False pour une donnee de marche."""
        name = str(payload.get("channel", ""))
        ts = source_time_ms(payload.get("ts"))
        if name == "pong":
            self._cover(sym, channel, "ALIVE", source_ms=ts)
        elif name == "rs.error":
            self._cover(
                sym, channel, "SUBSCRIPTION_FAILED", str(payload.get("data"))[:200], ts
            )
            self._log.error("[mexc] %s subscription refused: %s", sym, payload.get("data"))
        elif name.startswith("rs.sub."):
            ok = payload.get("data") == "success"
            self._cover(
                sym, channel, "SUBSCRIBED" if ok else "SUBSCRIPTION_FAILED", source_ms=ts
            )
        else:
            return False
        return True

    def _mexc_symbol(self, symbol: str) -> str:
        """Convertit "BTCUSDT" -> "BTC_USDT" pour MEXC Futures."""
        s = symbol.upper()
        # Insere le _ avant USDT/USDC si absent
        for quote in ("USDT", "USDC", "BTC", "ETH"):
            if s.endswith(quote) and "_" not in s:
                return s[: -len(quote)] + "_" + quote
        return s

    def _normalize_symbol(self, mexc_sym: str) -> str:
        """Inverse : "BTC_USDT" -> "BTCUSDT"."""
        return mexc_sym.replace("_", "").upper()

    # Registre partage (classe) des specifications de contrat, avec provenance.
    _CONTRACT_SPECS: dict[str, ContractSpecification] = {}
    _CONTRACT_API_LOADED: bool = False
    _FALLBACK_LOGGED: set[str] = set()

    def _ensure_contract_sizes(self) -> None:
        """
        Charge contractSize par symbole depuis l'API MEXC (source d'autorite).

        Rempli une seule fois par process (cache classe). Chaque entree est
        marquee source="api". Si l'API echoue, on logge en ERROR : les
        conversions retomberont sur le fallback (donnee degradee, tracee).

        Idempotent et sur-appelable : REST et WS l'invoquent tous les deux.
        """
        if MEXCFuturesConnector._CONTRACT_API_LOADED:
            return
        try:
            resp = self._get_json(f"{_BASE}/detail")
            data = resp.get("data", []) if isinstance(resp, dict) else []
            now = int(time.time() * 1000)
            specs: dict[str, ContractSpecification] = {}
            for c in data:
                sym = c.get("symbol")
                size = c.get("contractSize")
                number = exact_decimal(size)
                if sym and number is not None and number > 0:
                    specs[str(sym)] = ContractSpecification(
                        symbol=str(sym),
                        contract_size=float(size),
                        source="api",
                        fetched_at_ms=now,
                        quote=str(c.get("quoteCoin") or ""),
                        settle=str(c.get("settleCoin") or ""),
                        contract_size_text=exact_text(number),
                    )
            if specs:
                MEXCFuturesConnector._CONTRACT_SPECS = specs
                MEXCFuturesConnector._CONTRACT_API_LOADED = True
            else:
                self._log.error(
                    "MEXC contract/detail returned no usable contractSize — "
                    "conversions will use DEGRADED fallback values"
                )
        except Exception as exc:
            self._log.error(
                "MEXC contract/detail fetch FAILED (%s) — conversions will use "
                "DEGRADED fallback values",
                exc,
            )

    def _spec_for(self, symbol_mexc: str) -> ContractSpecification:
        """
        Retourne la ContractSpecification d'un symbole.

        Priorite : registre API. Sinon fallback statique (source="fallback",
        loggue une fois en ERROR par symbole) — la donnee est alors degradee
        mais scientifiquement identifiable comme telle.
        """
        spec = MEXCFuturesConnector._CONTRACT_SPECS.get(symbol_mexc)
        if spec is not None and spec.source == "api":
            return spec
        if spec is not None and spec.contract_size is None:
            return spec
        size = _CONTRACT_VALUE.get(symbol_mexc)
        spec = ContractSpecification(
            symbol=symbol_mexc,
            contract_size=size,
            source="unknown" if size is None else "fallback",
            fetched_at_ms=int(time.time() * 1000),
        )
        MEXCFuturesConnector._CONTRACT_SPECS[symbol_mexc] = spec
        if symbol_mexc not in MEXCFuturesConnector._FALLBACK_LOGGED:
            MEXCFuturesConnector._FALLBACK_LOGGED.add(symbol_mexc)
            self._log.error(
                "contract size FALLBACK for %s = %s (no API metadata) — "
                "downstream USD metrics for this symbol are DEGRADED or refused",
                symbol_mexc,
                size,
            )
        return spec

    def _contract_to_base(
        self, symbol_mexc: str, contracts: object, price: float
    ) -> Optional[float]:
        """
        Convertit un volume en contrats -> quantite BASE ASSET.

        INVARIANT : la valeur retournee est toujours en actif de base
        (BTC, ETH, SOL...), jamais un nombre brut de contrats.
        base = contracts * contract_size, en decimal exact.

        None si le multiplicateur est inconnu ou si le produit n'est pas
        lineaire : un contrat inverse vaut un montant fixe de devise de
        cotation, cette formule ne s'y applique pas.
        """
        exact = self._base_exact(symbol_mexc, contracts)
        if exact is None:
            return None
        base = to_float(exact)
        return LossyFloat(base) if isinstance(contracts, LossyFloat) else base

    def _base_exact(self, symbol_mexc: str, contracts: object) -> Optional[Decimal]:
        """La meme conversion, sans arrondi."""
        spec = self._spec_for(symbol_mexc)
        number = exact_decimal(contracts)
        if spec.conversion.startswith("REFUSED") or number is None:
            return None
        return EXACT.multiply(number, spec.exact_size)

    @classmethod
    def contract_provenance(cls) -> dict:
        """
        Resume de provenance des contractSize utilises (pour le sidecar/audit).

        source globale : "api" (tout API), "fallback" (tout fallback),
        "mixed" (les deux), "unknown" (rien encore charge).
        """
        specs = cls._CONTRACT_SPECS
        n_api = sum(1 for s in specs.values() if s.source == "api")
        n_fb = sum(1 for s in specs.values() if s.is_degraded)
        if not specs:
            source = "unknown"
        elif n_fb == 0:
            source = "api"
        elif n_api == 0:
            known = any(s.source == "fallback" for s in specs.values())
            source = "fallback" if known else "unknown"
        else:
            source = "mixed"
        return {
            "source": source,
            "api_loaded": cls._CONTRACT_API_LOADED,
            "n_api": n_api,
            "n_fallback": n_fb,
            "degraded_symbols": sorted(
                s.symbol for s in specs.values() if s.is_degraded
            ),
        }

    def fetch_supported_symbols(self) -> set[str]:
        """Retourne le catalogue Futures MEXC public courant, normalisé.

        Cette lecture est volontairement fraîche et indépendante du cache
        ``_CONTRACT_SPECS`` : le cache sert à la conversion d'unités, tandis
        que cette méthode sert à prouver qu'un instrument existe *maintenant*
        avant d'ouvrir ses WebSockets. Aucun fallback statique ne peut prouver
        l'existence d'un marché.
        """
        resp = self._get_json(f"{_BASE}/detail")
        data = resp.get("data", []) if isinstance(resp, dict) else []
        symbols = {
            self._normalize_symbol(str(contract.get("symbol")))
            for contract in data
            if contract.get("symbol")
        }
        if not symbols:
            raise RuntimeError("MEXC contract/detail returned no symbols")
        return symbols

    # ------------------------------------------------------------------
    # REST
    # ------------------------------------------------------------------

    def _trade_from_deal(
        self,
        sym: str,
        deal: object,
        *,
        received_ms: int,
        batch_seq: Optional[int],
        batch_index: int,
        mode: str,
    ) -> NormalizedTrade:
        """Une transaction MEXC, sans rien inventer de ce qu'elle ne dit pas."""
        if not isinstance(deal, dict):
            raise DealRefusal("NOT_AN_OBJECT")
        price, contracts = exact_decimal(deal.get("p")), exact_decimal(deal.get("v"))
        if price is None or price <= 0:
            raise DealRefusal("INVALID_PRICE")
        if contracts is None or contracts <= 0:
            raise DealRefusal("INVALID_QUANTITY")
        spec = self._spec_for(sym)
        flag = None if deal.get("M") is None else str(deal["M"])
        native_id = deal.get("i")
        base = self._base_exact(sym, contracts)
        return NormalizedTrade(
            exchange=self.exchange_name,
            symbol=self._normalize_symbol(sym),
            timestamp_ms=source_time_ms(deal.get("t")),
            price=float(price),
            size=None if base is None else float(base),
            side=_SIDES.get(str(deal.get("T")), UNKNOWN_SIDE),
            trade_id="" if native_id is None else str(native_id),
            raw=deal,
            raw_qty=exact_text(contracts),
            raw_unit="contracts",
            **spec.provenance(),
            price_text=exact_text(price),
            size_text=None if base is None else exact_text(base),
            side_basis=_SIDE_BASIS,
            self_trade=_SELF_TRADE.get(flag) if flag is not None else None,
            self_trade_raw=flag,
            subscription_mode=mode,
            received_ms=received_ms,
            batch_seq=batch_seq,
            batch_index=batch_index,
            **self._identity(sym),
        )

    def _trades_from_batch(
        self, sym: str, deals: list, *, batch_seq: Optional[int], mode: str
    ) -> tuple[list[NormalizedTrade], list[str]]:
        """
        Transactions d'un message, de la plus ancienne a la plus recente, et
        motifs de refus. MEXC envoie chaque lot du plus recent au plus ancien ;
        le rang d'origine reste dans ``batch_index``. Le tri ne depasse jamais
        le lot : il ne depend d'aucun message futur.
        """
        received = _now_ms()
        trades, refused = [], []
        for index, deal in enumerate(deals):
            try:
                trades.append(
                    self._trade_from_deal(
                        sym,
                        deal,
                        received_ms=received,
                        batch_seq=batch_seq,
                        batch_index=index,
                        mode=mode,
                    )
                )
            except DealRefusal as exc:
                refused.append(str(exc))

        def native(trade: NormalizedTrade) -> int:
            return int(trade.trade_id) if trade.trade_id.isdigit() else -1

        # Sans heure source : en fin de lot, jamais intercalee arbitrairement.
        trades.sort(
            key=lambda t: (
                t.timestamp_ms is None,
                t.timestamp_ms or 0,
                native(t),
                -(t.batch_index or 0),
            )
        )
        for before, after in zip(trades, trades[1:]):
            if (
                after.timestamp_ms is not None
                and native(after) != -1
                and native(before) > native(after)
            ):
                after.order_flag = "ID_TIME_DISAGREE"
        return trades, refused

    def fetch_trades(self, symbol: str, limit: int = 100) -> list[NormalizedTrade]:
        self._ensure_contract_sizes()  # charge la spec contrat (REST aussi)
        sym = self._mexc_symbol(symbol)
        data = self._get_json(f"{_BASE}/deals/{sym}", {"limit": min(limit, 100)})
        result_data = data.get("data", {})
        deals = (
            result_data.get("resultList", [])
            if isinstance(result_data, dict)
            else result_data
        )
        trades, refused = self._trades_from_batch(
            sym, deals[:limit], batch_seq=None, mode="rest"
        )
        if refused:
            self._log.warning("[mexc] %s: %d deals refused: %s", sym, len(refused), refused[:5])
        return trades

    def _book_event(
        self, sym: str, book: MexcDepthBook, depth: int, received_ms: int
    ) -> NormalizedOrderBook:
        """Etat publiable du carnet. Vide et motive s'il n'est pas utilisable."""
        spec = self._spec_for(sym)
        bids, asks, enough = book.top(depth) if book.is_valid else ([], [], False)
        status = book.status
        if book.is_valid and spec.conversion.startswith("REFUSED"):
            status = "CONVERSION_" + spec.conversion.replace(":", "_")
        elif book.is_valid and not enough:
            status = "INSUFFICIENT_DEPTH"
        if status != "VALID":
            bids, asks = [], []
        bids = [(p, self._contract_to_base(sym, q, p)) for p, q in bids]
        asks = [(p, self._contract_to_base(sym, q, p)) for p, q in asks]
        lossy = any(isinstance(size, LossyFloat) for _, size in bids + asks)
        return NormalizedOrderBook(
            exchange=self.exchange_name,
            symbol=self._normalize_symbol(sym),
            timestamp_ms=book.source_ms,
            bids=bids,
            asks=asks,
            sequence=book.version or 0,
            is_snapshot=True,
            status=status,
            first_version=book.first_version,
            last_version=book.version,
            epoch=book.epoch,
            guaranteed_levels=min(len(bids), len(asks)),
            received_ms=received_ms,
            **self._identity(sym),
            **spec.provenance(),
            precision="LOSSY" if lossy else "EXACT",
        )

    def _fetch_depth(self, sym: str, limit: int) -> dict:
        payload = self._get_json(f"{_BASE}/depth/{sym}", {"limit": limit})
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise LevelRefusal("SNAPSHOT_WITHOUT_DATA")
        return data

    def fetch_orderbook(self, symbol: str, depth: int = 20) -> NormalizedOrderBook:
        self._ensure_contract_sizes()  # charge la spec contrat (REST aussi)
        sym = self._mexc_symbol(symbol)
        limit = max(1, min(depth, SNAPSHOT_LIMIT))
        book = MexcDepthBook(snapshot_limit=limit)
        book.on_snapshot(self._fetch_depth(sym, limit))
        return self._book_event(sym, book, limit, _now_ms())

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str = "1m",
        limit: int = 100,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
    ) -> list[NormalizedCandle]:
        """
        Les ``limit`` bougies les plus recentes de la reponse, dans l'ordre.

        Une bougie n'est declaree close que si une bougie posterieure figure
        dans la meme reponse ; la derniere n'est donc jamais certifiee.
        """
        self._ensure_contract_sizes()
        sym = self._mexc_symbol(symbol)
        tf = _TF_MAP.get(timeframe, "Min1")
        params: dict = {"interval": tf}
        if start_ms:
            params["start"] = start_ms // 1000  # MEXC attend des secondes
        if end_ms:
            params["end"] = end_ms // 1000

        data = self._get_json(f"{_BASE}/kline/{sym}", params)
        klines = data.get("data") or {}
        names = ("time", "open", "high", "low", "close", "vol")
        lengths = {n: len(klines.get(n) or []) for n in names}
        if klines.get("buyVol") is not None:
            lengths["buyVol"] = len(klines["buyVol"])
        if len(set(lengths.values())) != 1:
            raise SeriesRefusal(f"SERIES_MISALIGNED {sym}: {lengths}")
        times = [source_time_ms(t) for t in klines.get("time") or []]
        if any(t is None for t in times) or any(b <= a for a, b in zip(times, times[1:])):
            raise SeriesRefusal(f"SERIES_TIME_INVALID {sym}")

        conversion = self._spec_for(sym).conversion
        step = _TF_MS.get(timeframe, 60_000)
        candles = []
        for i in range(max(0, len(times) - limit), len(times)):
            prices = [exact_decimal(klines[n][i]) for n in ("open", "high", "low", "close")]
            volume = exact_decimal(klines["vol"][i])
            if any(p is None or p <= 0 for p in prices) or volume is None or volume < 0:
                raise SeriesRefusal(f"SERIES_VALUE_INVALID {sym}: index {i}")
            buys = exact_decimal(klines["buyVol"][i]) if "buyVol" in lengths else None
            if buys is not None and not 0 <= buys <= volume:
                buys = None
            closed = i + 1 < len(times) and times[i + 1] >= times[i] + step
            candles.append(
                NormalizedCandle(
                    exchange=self.exchange_name,
                    symbol=self._normalize_symbol(sym),
                    timestamp_ms=times[i],
                    timeframe=timeframe,
                    open=float(prices[0]),
                    high=float(prices[1]),
                    low=float(prices[2]),
                    close=float(prices[3]),
                    volume=self._contract_to_base(sym, volume, 0.0),
                    buy_volume=(
                        None if buys is None else self._contract_to_base(sym, buys, 0.0)
                    ),
                    sell_volume=(
                        None
                        if buys is None
                        else self._contract_to_base(sym, volume - buys, 0.0)
                    ),
                    is_closed=True if closed else None,
                    raw_volume=exact_text(volume),
                    raw_unit="contracts",
                    conversion=conversion,
                )
            )
        return candles

    # ------------------------------------------------------------------
    # WebSocket
    # ------------------------------------------------------------------

    async def _keepalive(self, ws) -> None:
        """Ping applicatif MEXC toutes les ~15s (sinon le serveur ferme)."""
        try:
            while True:
                await asyncio.sleep(_PING_INTERVAL_S)
                await ws.send(json.dumps({"method": "ping"}))
        except asyncio.CancelledError:
            raise
        except Exception:  # connexion fermee : le stream s'arrete de lui-meme
            return

    def _parse_book_side(self, sym: str, levels: list) -> list[tuple[float, float]]:
        """
        Parse un cote du book MEXC Futures (/edge).

        Format contrat : chaque niveau = [price, volume_contrats, nb_ordres].
        Le volume est converti en base asset. Tolerant aux niveaux malformes.
        """
        out: list[tuple[float, float]] = []
        for lvl in levels:
            try:
                price = float(lvl[0])
                vol_contracts = float(lvl[1])
            except (TypeError, ValueError, IndexError):
                continue
            out.append((price, self._contract_to_base(sym, vol_contracts, price)))
        return out

    async def stream_trades(self, symbol: str) -> AsyncGenerator[NormalizedTrade, None]:
        """Stream trades MEXC Futures. Necessite `pip install websockets`."""
        import websockets  # type: ignore

        await asyncio.get_event_loop().run_in_executor(
            None, self._ensure_contract_sizes
        )
        sym = self._mexc_symbol(symbol)
        sub = json.dumps(
            {"method": "sub.deal", "param": {"symbol": sym, "compress": False}}
        )
        batch_seq = 0
        ended = "CONNECTION_ERROR"

        async with websockets.connect(_WS) as ws:
            await ws.send(sub)
            self._cover(sym, "trade", "CONNECTED")
            ping_task = asyncio.create_task(self._keepalive(ws))
            try:
                while True:
                    try:
                        msg = await asyncio.wait_for(
                            ws.recv(), timeout=_RECV_TIMEOUT_S
                        )
                    except asyncio.TimeoutError:
                        ended = "RECV_TIMEOUT"
                        self._log.warning(
                            "[%s] stream_trades recv timeout after %.0fs for %s"
                            " — session stale, terminating stream",
                            self.exchange_name,
                            _RECV_TIMEOUT_S,
                            sym,
                        )
                        return
                    except asyncio.CancelledError:
                        ended = "CANCELLED"
                        raise
                    payload = _load_message(msg)
                    if payload is None:
                        self._cover(sym, "trade", "LOSS", "UNREADABLE_MESSAGE")
                        continue
                    if self._control_message(sym, "trade", payload):
                        continue
                    if payload.get("channel") != "push.deal":
                        continue
                    if payload.get("symbol", sym) != sym:
                        continue
                    # Liste par defaut, objet seul avec compress=false,
                    # {"deals": [...]} dans l'ancien format.
                    deals = payload.get("data")
                    mode = "compress=false"
                    if isinstance(deals, dict):
                        deals = deals["deals"] if "deals" in deals else [deals]
                    if not isinstance(deals, list):
                        self._cover(sym, "trade", "LOSS", "UNREADABLE_MESSAGE")
                        continue
                    trades, refused = self._trades_from_batch(
                        sym, deals, batch_seq=batch_seq, mode=mode
                    )
                    batch_seq += 1
                    for reason in refused:
                        self._cover(sym, "trade", "LOSS", reason)
                    for trade in trades:
                        yield trade
            except GeneratorExit:
                ended = "CONSUMER_CLOSED"
                raise
            finally:
                ping_task.cancel()
                self._cover(sym, "trade", "DISCONNECTED", ended)

    async def stream_orderbook(
        self, symbol: str, depth: int = 20
    ) -> AsyncGenerator[NormalizedOrderBook, None]:
        """
        Carnet complet MEXC Futures, un evenement par nouvelle version.

        Rien n'est publie avant l'instantane, pendant une rupture, ni pour un
        doublon. Necessite `pip install websockets`.
        """
        import websockets  # type: ignore

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._ensure_contract_sizes)
        sym = self._mexc_symbol(symbol)
        sub = json.dumps({"method": "sub.depth", "param": {"symbol": sym}})
        book = MexcDepthBook()
        attempts = 0
        next_try = loop.time()
        ended = "CONNECTION_ERROR"
        recv_task: Optional[asyncio.Future] = None
        snap_task: Optional[asyncio.Future] = None

        async with websockets.connect(_WS) as ws:
            await ws.send(sub)
            self._cover(sym, "orderbook", "CONNECTED")
            ping_task = asyncio.create_task(self._keepalive(ws))
            last_message = loop.time()
            try:
                while True:
                    now = loop.time()
                    if not book.is_valid and snap_task is None and now >= next_try:
                        if attempts >= _MAX_SNAPSHOT_ATTEMPTS:
                            ended = "SNAPSHOT_ATTEMPTS_EXHAUSTED"
                            self._log.warning(
                                "[%s] stream_orderbook: %d snapshots failed for %s (%s)",
                                self.exchange_name,
                                attempts,
                                sym,
                                book.status,
                            )
                            return
                        attempts += 1
                        next_try = now + min(2.0**attempts, _MAX_SNAPSHOT_DELAY_S)
                        snap_task = asyncio.ensure_future(
                            loop.run_in_executor(
                                None, self._fetch_depth, sym, SNAPSHOT_LIMIT
                            )
                        )
                    if recv_task is None:
                        recv_task = asyncio.ensure_future(ws.recv())
                    limit = last_message + _RECV_TIMEOUT_S - loop.time()
                    if not book.is_valid and snap_task is None:
                        limit = min(limit, next_try - loop.time())
                    waiting = {t for t in (recv_task, snap_task) if t is not None}
                    done, _ = await asyncio.wait(
                        waiting,
                        timeout=max(0.0, limit),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    changed = False
                    if recv_task in done:
                        msg, recv_task = recv_task.result(), None
                        last_message = loop.time()
                        payload = _load_message(msg)
                        if payload is None:
                            book.block("UNREADABLE_MESSAGE")
                            self._cover(sym, "orderbook", "BOOK_BROKEN", book.status)
                        elif not self._control_message(sym, "orderbook", payload) and (
                            payload.get("channel") == "push.depth"
                            and payload.get("symbol", sym) == sym
                        ):
                            data = payload.get("data")
                            outcome = book.on_increment(
                                data if isinstance(data, dict) else {}
                            )
                            if outcome == BLOCKED:
                                next_try = max(next_try, loop.time())
                                self._cover(
                                    sym, "orderbook", "BOOK_BROKEN", book.status
                                )
                            changed = outcome == APPLIED
                    elif loop.time() - last_message >= _RECV_TIMEOUT_S:
                        ended = "RECV_TIMEOUT"
                        self._log.warning(
                            "[%s] stream_orderbook recv timeout after %.0fs for %s"
                            " — session stale, terminating stream",
                            self.exchange_name,
                            _RECV_TIMEOUT_S,
                            sym,
                        )
                        return
                    if snap_task is not None and snap_task.done():
                        task, snap_task = snap_task, None
                        try:
                            synced = book.on_snapshot(task.result())
                        except Exception as exc:  # reseau, JSON, format
                            self._log.warning("[mexc] %s depth snapshot failed: %s", sym, exc)
                        else:
                            if synced:
                                self._cover(
                                    sym, "orderbook", "BOOK_SYNCED", source_ms=book.source_ms
                                )
                                changed = True
                            else:
                                self._cover(
                                    sym, "orderbook", "BOOK_BROKEN", book.status
                                )
                    if not changed:
                        continue
                    event = self._book_event(sym, book, depth, _now_ms())
                    if event.status == "INSUFFICIENT_DEPTH":
                        # La profondeur garantie est epuisee : repartir d'un
                        # instantane plutot que publier un carnet partiel.
                        book.block("INSUFFICIENT_DEPTH")
                        self._cover(sym, "orderbook", "BOOK_BROKEN", book.status)
                        continue
                    if not event.is_usable:
                        ended = event.status
                        self._log.error(
                            "[mexc] %s order book refused: %s", sym, event.status
                        )
                        return
                    attempts = 0
                    yield event
            except asyncio.CancelledError:
                ended = "CANCELLED"
                raise
            except GeneratorExit:
                ended = "CONSUMER_CLOSED"
                raise
            finally:
                ping_task.cancel()
                for task in (recv_task, snap_task):
                    if task is not None and not task.done():
                        task.cancel()
                self._cover(sym, "orderbook", "DISCONNECTED", ended)


def _load_message(msg: object) -> Optional[dict]:
    """Message JSON objet, None s'il est illisible."""
    try:
        payload = json.loads(msg, parse_float=parse_json_float)  # type: ignore[arg-type]
    except (TypeError, ValueError, RecursionError):
        return None
    return payload if isinstance(payload, dict) else None
