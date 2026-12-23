"""
EX-MKT-03 R2, lot 1 : champs controles, conversion du carnet, precision exacte.

References GPT-03, GPT-04 et GPT-05 de la contre-expertise de la PR 709.
"""

from __future__ import annotations

import json
import random
from decimal import Decimal, Inexact
from fractions import Fraction
from unittest.mock import patch

import pytest

import market_data.connectors.mexc as mexc
from market_data.connectors.mexc_book import MexcDepthBook
from market_data.exact import EXACT, exact_decimal
from market_data.metrics.flow import (
    AbsorptionTracker,
    PersistenceTracker,
    SweepDetector,
    VolumeSums,
)
from market_data.models import (
    MarketEvent,
    NormalizedCandle,
    NormalizedCoverage,
    NormalizedLiquidityEvent,
    NormalizedOrderBook,
    NormalizedTrade,
)
from market_data.replay_engine import ReplayEngine

H = 1_700_000_040_000
# Provenance d'une conversion prouvee : fiche de la source, recue avant l'evenement.
SPEC = dict(
    conversion="OK",
    contract_size="0.0001",
    contract_source="api",
    contract_fetched_at_ms=H - 3_600_000,
)
# Entrees de R2 : une conversion annoncee sans dire d'ou elle vient, ou tue.
UNPROVEN = dict(contract_size=None, contract_source="", contract_fetched_at_ms=None)
UNSAID = dict(UNPROVEN, conversion="")
BIDS, ASKS = [(99.0, 1000.0), (98.0, 1.0)], [(101.0, 1.0), (102.0, 1.0)]


def trade(ts, price=100.0, size=20.0, side="buy", **extra) -> NormalizedTrade:
    fields = {**SPEC, "received_ms": H + ts, **extra}
    return NormalizedTrade("mexc", "BTCUSDT", H + ts, price, size, side, **fields)


def book(ts, bids=None, asks=None, **extra) -> NormalizedOrderBook:
    fields = dict(SPEC, status="VALID", epoch=1, received_ms=H + ts)
    fields.update(extra)
    return NormalizedOrderBook(
        "mexc", "BTCUSDT", H + ts, bids or BIDS, asks or ASKS, **fields
    )


def fact(ts, kind, channel="orderbook", reason="VERSION_GAP") -> NormalizedCoverage:
    return NormalizedCoverage(
        "mexc", "BTCUSDT", H + ts, kind, channel, reason, received_ms=H + ts
    )


def event(item) -> MarketEvent:
    return {
        NormalizedTrade: MarketEvent.from_trade,
        NormalizedOrderBook: MarketEvent.from_orderbook,
        NormalizedCoverage: MarketEvent.from_coverage,
        NormalizedCandle: MarketEvent.from_candle,
        NormalizedLiquidityEvent: MarketEvent.from_liquidity,
    }[type(item)](item)


@pytest.fixture
def replay(tmp_path):
    def run(items, **options):
        path = tmp_path / "flux.jsonl"
        lines = [
            (
                i
                if isinstance(i, str)
                else json.dumps(i if isinstance(i, dict) else event(i).as_dict())
            )
            for i in items
        ]
        path.write_text("".join(line + "\n" for line in lines))
        options.setdefault("snapshot_interval_ms", 0)
        engine = ReplayEngine(path, **options)
        return engine, [s.as_dict() for s in engine.replay()]

    return run


# --------------------------------------------------------------------------
# GPT-03 : aucune ligne n'arrete le rejeu
# --------------------------------------------------------------------------


def test_gpt03_version_mal_typee(replay):
    engine, snaps = replay(
        [book(50, last_version=1), book(60, last_version="2"), trade(100)]
    )
    assert dict(engine.stats.fates) == {"ACCEPTED": 2, "INVALID_FIELD": 1}
    assert snaps[0]["qualified"] is False
    assert "UNREADABLE_LINES" in snaps[0]["quality_flags"]


def test_gpt03_auto_transaction_mal_formee(replay):
    engine, snaps = replay([trade(100, self_trade=[]), trade(2000)])
    assert dict(engine.stats.fates) == {"INVALID_FIELD": 1, "ACCEPTED": 1}
    assert [s["timestamp_ms"] for s in snaps] == [H + 2000]


BAD = (None, True, "x", "", -1, 1.5, 10**400, 2**70, [], {}, [1], {"a": 1}, 0)
ROWS = (
    trade(100, raw_qty="20", contract_size="1", conversion="OK", self_trade=False),
    book(100, first_version=2, last_version=2),
    fact(100, "BOOK_BROKEN"),
    NormalizedCandle("mexc", "BTCUSDT", H, "1m", 1.0, 1.0, 1.0, 1.0, 1.0),
    NormalizedLiquidityEvent("mexc", "BTCUSDT", H, "liquidation", "buy", 1.0, 1.0),
)


@pytest.mark.parametrize("row", ROWS, ids=lambda r: type(r).__name__)
def test_gpt03_aucune_valeur_mal_formee_n_arrete_le_rejeu(replay, row):
    good = event(row).as_dict()
    lines = []
    for where, names in ((None, set(good) - {"data"}), ("data", good["data"])):
        for name in sorted(names):
            for value in BAD:
                bad = json.loads(json.dumps(good))
                (bad if where is None else bad[where])[name] = value
                lines += [bad, bad]
    lines.append(trade(10_000))
    engine, snaps = replay(lines, wall_min_usd=1.0, sweep_min_vol_usd=1.0)
    json.dumps([snaps, engine.tail], allow_nan=False)
    assert engine.stats.lines == len(lines) == sum(engine.stats.fates.values())
    assert snaps[-1]["timestamp_ms"] == H + 10_000


def test_gpt03_lignes_aleatoires(replay):
    rng = random.Random(3)
    rows = [event(r).as_dict() for r in ROWS]
    lines = []
    for _ in range(600):
        bad = json.loads(json.dumps(rng.choice(rows)))
        for _ in range(rng.randint(1, 4)):
            target = rng.choice((bad, bad["data"]))
            if isinstance(target, dict):
                target[rng.choice(sorted(set(target) - {"data"}))] = rng.choice(BAD)
        lines.append(bad)
    engine, _ = replay([*lines, trade(10_000)])
    assert engine.stats.lines == sum(engine.stats.fates.values()) == 601


@pytest.mark.parametrize(
    "first, second",
    [
        (dict(self_trade=True), dict(self_trade=False)),
        (dict(self_trade=True), dict(self_trade=None)),
        (dict(conversion="OK"), dict(conversion="DEGRADED")),
        (dict(is_liquidation=False), dict(is_liquidation=True)),
        (dict(raw_unit="contracts"), dict(raw_unit="base")),
        (dict(side_basis="ATTESTED"), dict(side_basis="UNATTESTED")),
        (dict(contract_source="api"), dict(contract_source="")),
    ],
)
def test_gpt03_identifiant_identique_mais_fait_contradictoire(replay, first, second):
    engine, snaps = replay(
        [trade(100, trade_id="a", **first), trade(100, trade_id="a", **second)]
        + [trade(200, trade_id="b")]
    )
    assert dict(engine.stats.fates) == {"ACCEPTED": 2, "CONFLICT": 1}
    assert snaps[-1]["volume_1m"]["total"] == "40.0"  # jamais compte deux fois
    assert "CONFLICTING_TRADES" in snaps[-1]["quality_flags"]
    assert snaps[-1]["qualified"] is False


def test_gpt03_vrai_doublon_et_identifiants_distincts(replay):
    same = dict(trade_id="a", self_trade=True, contract_size="1", raw_qty="20")
    again = dict(same, contract_size="1.0", batch_seq=9, batch_index=3)
    engine, snaps = replay(
        [
            trade(100, **same),
            trade(100, received_ms=H + 400, **again),
            trade(100, **{**same, "trade_id": "b"}),
        ]
    )
    assert dict(engine.stats.fates) == {"ACCEPTED": 2, "DUPLICATE": 1}
    assert "CONFLICTING_TRADES" not in snaps[-1]["quality_flags"]


@pytest.mark.parametrize(
    "change",
    [
        dict(status="UNATTESTED"),
        dict(guaranteed_levels=1),
        dict(conversion="DEGRADED"),
        dict(asks=[(101.0, 2.0)]),
    ],
)
def test_gpt03_meme_version_de_carnet_mais_fait_different(replay, change):
    base = dict(last_version=5, guaranteed_levels=2)
    engine, snaps = replay(
        [book(50, **base), book(50, **{**base, **change}), trade(90)]
    )
    assert engine.stats.fates["CONFLICT"] == 1
    assert snaps[0]["book_status"] == "BLOCKED:VERSION_CONFLICT"
    assert snaps[0]["book_imbalance"] is None


def test_gpt03_entete_et_donnees_doivent_s_accorder(replay):
    row = event(trade(100)).as_dict()
    row["data"]["timestamp_ms"] += 1
    engine, _ = replay([row])
    assert dict(engine.stats.fates) == {"HEADER_MISMATCH": 1}


# --------------------------------------------------------------------------
# GPT-04 : conversion du carnet
# --------------------------------------------------------------------------

SNAPSHOT = {
    "version": 1,
    "timestamp": H,
    "bids": [[99, 100, 1]],
    "asks": [[101, 200, 1]],
}


def _connector_book(spec, snapshot=SNAPSHOT):
    connector = mexc.MEXCFuturesConnector()
    depth = MexcDepthBook()
    assert depth.on_snapshot(snapshot)
    with patch.object(connector, "_spec_for", return_value=spec):
        return connector._book_event("BTC_USDT", depth, 1, H)


@pytest.mark.parametrize(
    "source, conversion", [("api", "OK"), ("fallback", "DEGRADED")]
)
def test_gpt04_le_carnet_porte_sa_conversion(replay, source, conversion):
    spec = mexc.ContractSpecification("BTC_USDT", 0.0001, source, 77)
    result = _connector_book(spec)
    assert result.status == "VALID"  # la continuite ne depend pas des unites
    row = event(result).as_dict()["data"]
    assert row["conversion"] == conversion
    assert row["contract_size"] == "0.0001"
    assert row["contract_source"] == source
    assert row["contract_fetched_at_ms"] == 77
    extra = dict(product_type="linear", quote="USDT", settle="USDT")
    _, snaps = replay([result, trade(100, session_id=result.session_id, **extra)])
    flagged = "BOOK_CONVERSION_DEGRADED" in snaps[0]["quality_flags"]
    assert flagged == (conversion == "DEGRADED")
    assert snaps[0]["spread_bps"] is not None  # le prix ne depend pas des unites
    if flagged:
        assert snaps[0]["qualified"] is False


def test_gpt04_conversion_absente_n_est_pas_ok(replay):
    _, snaps = replay([book(50, conversion=""), trade(100)])
    assert "BOOK_CONVERSION_UNKNOWN" in snaps[0]["quality_flags"]
    assert snaps[0]["qualified"] is False


# --------------------------------------------------------------------------
# GPT-05 : precision
# --------------------------------------------------------------------------


def _deal(text, size=0.0001, size_text=""):
    connector = mexc.MEXCFuturesConnector()
    spec = mexc.ContractSpecification(
        "BTC_USDT", size, "api", H, contract_size_text=size_text
    )
    deals = mexc._load_message(text)["data"]
    with patch.object(connector, "_spec_for", return_value=spec):
        trades, refused = connector._trades_from_batch(
            "BTC_USDT", deals, batch_seq=0, mode="x"
        )
    return trades, refused


@pytest.mark.parametrize("quote", ["", '"'])
def test_gpt05_du_message_au_rejeu_sans_perte(replay, quote):
    price, contracts = "100.000000000000001", "9007199254740993"
    trades, _ = _deal(
        '{"data":[{"p":%s,"v":%s,"T":1,"t":%d,"i":"1"}]}'
        % (quote + price + quote, contracts, H)
    )
    exact = Decimal(contracts) * Decimal("0.0001")
    notional = Fraction(price) * Fraction(exact)  # juge sans arrondi
    assert trades[0].price_text == price
    assert Decimal(trades[0].size_text) == exact
    sums = VolumeSums()
    sums.add(trades[0])
    assert Fraction(sums.as_dict()["notional_total"]) == notional
    engine, _ = replay([trades[0]])
    volume = engine.tail[0]["session_volume"]
    assert Decimal(volume["buy"]) == exact
    assert Fraction(volume["notional_buy"]) == notional


def test_gpt05_multiplicateur_garde_son_texte():
    trades, _ = _deal(
        '{"data":[{"p":1,"v":3,"T":1,"t":%d,"i":"1"}]}' % H,
        size=0.1,
        size_text="0.10000000000000000001",
    )
    assert trades[0].size_text == "0.30000000000000000003"


@pytest.mark.parametrize("bad", ["1e999999999", "1e-999999999", "0." + "1" * 80])
def test_gpt05_precision_hors_contrat_refusee(replay, bad):
    trades, refused = _deal('{"data":[{"p":%s,"v":1,"T":1,"t":%d}]}' % (bad, H))
    assert (trades, refused) == ([], ["INVALID_PRICE"])
    line = json.dumps(event(trade(100)).as_dict()).replace(
        '"price": 100.0', f'"price": {bad}'
    )
    engine, _ = replay([line])
    assert set(engine.stats.fates) <= {"PRECISION_OUT_OF_CONTRACT", "NON_FINITE"}


def test_gpt05_nombre_json_long_garde_au_rejeu(replay):
    line = json.dumps(event(trade(100)).as_dict())
    long = line.replace('"price": 100.0', '"price": 100.000000000000001')
    engine, _ = replay([long])
    assert engine.tail[0]["session_volume"]["notional_buy"] == "2000.0000000000000200"
    with_id = json.dumps(event(trade(100, trade_id="7")).as_dict())
    other = with_id.replace('"price": 100.0', '"price": 100.00000000000000001')
    engine, _ = replay([with_id, other])
    assert dict(engine.stats.fates) == {"ACCEPTED": 1, "CONFLICT": 1}


def test_gpt05_controle_de_conversion_exact(replay):
    exact = dict(raw_qty="12345678901234567.89", contract_size="0.0001")
    size = float(Decimal("1234567890123.456789"))
    engine, _ = replay([trade(100, size=size, **exact)])
    assert engine.tail[0]["session_volume"]["buy"] == "1234567890123.456789"
    engine, _ = replay(
        [trade(100, size=size, size_text="1234567890123.45679", **exact)]
    )
    assert dict(engine.stats.fates) == {"CONVERSION_MISMATCH": 1}
    engine, _ = replay([trade(100, price_text="100.5")])
    assert dict(engine.stats.fates) == {"PRECISION_MISMATCH": 1}


def test_gpt05_prix_de_carnet_confondus_carnet_refuse(replay):
    """Deux niveaux distincts qui deviennent le meme flottant."""
    levels = '[["100.00000000000000001",5,1],["100.00000000000000002",7,1]]'
    message = json.loads(
        '{"version":1,"timestamp":%d,"bids":%s,"asks":[]}' % (H, levels)
    )
    depth = MexcDepthBook()
    assert depth.on_snapshot(message) is False
    assert depth.status == "PRICE_PRECISION_LOSS"
    assert (
        MexcDepthBook().on_snapshot({**message, "bids": [[9, 5, 1], [9, 7, 1]]})
        is False
    )
    line = json.dumps(event(book(50)).as_dict()).replace(
        "99.0", "99.000000000000000001"
    )
    engine, _ = replay([line, trade(100)])
    assert engine.stats.fates["PRICE_PRECISION_LOSS"] == 1


def test_gpt05_quantite_de_carnet_arrondie_signalee(replay):
    spec = mexc.ContractSpecification("BTC_USDT", 0.0001, "api", H)
    big = {**SNAPSHOT, "bids": [[99, 2**53 + 1, 1]]}
    assert _connector_book(spec).precision == "EXACT"
    assert _connector_book(spec, big).precision == "LOSSY"
    line = json.dumps(event(book(50)).as_dict()).replace(
        "1000.0", "1000.00000000000000001"
    )
    _, snaps = replay([line, trade(100)])
    assert "BOOK_PRECISION_LOSS" in snaps[0]["quality_flags"]
    assert snaps[0]["qualified"] is False


def test_gpt05_un_arrondi_ne_tranche_pas_un_seuil():
    # 0,7 x 0,1 vaut 0,07 en exact et un peu moins en flottant.
    assert 0.7 * 0.1 < 0.07
    tracker = PersistenceTracker(min_wall_usd=0.07)
    levels = [(0.7, 0.1), (0.6, 0.0001), (0.5, 0.0001)]
    tracker.update(book(0, bids=levels, asks=[(0.8, 0.0001)]))
    assert tracker.active_wall_count == 1
    absorption = AbsorptionTracker(window_ms=1000, min_volume_usd=0.07)
    sweep = SweepDetector(min_volume_usd=0.14, min_move_bps=0.0)
    for ts in (0, 100):
        absorption.update(trade(ts, price=0.7, size=0.05))
        found = sweep.update(trade(ts, price=0.7, size=0.1))
    assert found is not None
    assert absorption.update(trade(1000, price=0.7, size=0.05)) is not None


# --------------------------------------------------------------------------
# Gardes propres aux decimaux et a la version du schema
# --------------------------------------------------------------------------


def test_un_calcul_exact_refuse_d_arrondir():
    with pytest.raises(Inexact):
        EXACT.divide(Decimal(1), Decimal(3))


@pytest.mark.parametrize("text", ["1e41", "1e-41", "9e60"])
def test_ordre_de_grandeur_hors_domaine_refuse(text):
    assert exact_decimal(text) is None
    assert exact_decimal("1e40") == Decimal("1e40")


@pytest.mark.parametrize("version", [2.0, 1.0, True, "2", None])
def test_version_de_schema_du_mauvais_type_refusee(replay, version):
    row = {**event(trade(100)).as_dict(), "schema_version": version}
    engine, snaps = replay([row])
    assert dict(engine.stats.fates) == {"UNSUPPORTED_SCHEMA": 1}
    assert snaps == []
