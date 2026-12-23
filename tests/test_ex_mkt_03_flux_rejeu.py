"""
EX-MKT-03, lot 3 : rejeu, isolation, causalite et bout en bout.

References A4 a A6, F3 a F10 et Q1 a Q4 de docs/contracts/EX_MKT_03_FLUX.md.
"""

from __future__ import annotations

import json
import random
from decimal import Decimal

import pytest

from market_data.models import (
    MarketEvent,
    NormalizedCoverage,
    NormalizedOrderBook,
    NormalizedTrade,
)
from market_data.replay_engine import ReplayEngine
from observability.market_flow.trades import (
    SideConvention,
    TradeFlow,
    TradeLedger,
    build_bars,
)
from tests.test_ex_mkt_03_flux_connecteur import (  # noqa: F401 (conn : fixture)
    T0,
    _collect,
    _rows,
    _snapshot,
    conn,
)

S0 = 1_700_000_000_000 - 1_700_000_000_000 % 60_000


# Provenance d'une conversion prouvee : fiche de la source, recue avant l'evenement.
SPEC = dict(
    conversion="OK",
    contract_size="0.0001",
    contract_source="api",
    contract_fetched_at_ms=S0 - 3_600_000,
)


def _t(ts, tid="", price=100.0, size=1.0, side="buy", **extra) -> dict:
    # Une ligne sans heure de reception n'est plus qualifiee : la dire recue.
    extra = {**SPEC, "received_ms": None if ts is None else S0 + ts, **extra}
    trade = NormalizedTrade(
        extra.pop("exchange", "mexc"),
        extra.pop("symbol", "BTCUSDT"),
        None if ts is None else S0 + ts,
        price,
        size,
        side,
        trade_id=tid,
        **extra,
    )
    return MarketEvent.from_trade(trade).as_dict()


def _b(ts, version=None, bid=(99.0, 3.0), ask=(101.0, 1.0), **extra) -> dict:
    fields = dict(status="VALID", epoch=1, last_version=version)
    fields.update(extra)
    book = NormalizedOrderBook(
        fields.pop("exchange", "mexc"),
        fields.pop("symbol", "BTCUSDT"),
        S0 + ts,
        [bid] if bid else [],
        [ask] if ask else [],
        **fields,
    )
    return MarketEvent.from_orderbook(book).as_dict()


def _c(ts, kind, reason="", channel="trade", **extra) -> dict:
    return MarketEvent.from_coverage(
        NormalizedCoverage("mexc", "BTCUSDT", S0 + ts, kind, channel, reason, **extra)
    ).as_dict()


@pytest.fixture
def replay(tmp_path):
    """Ecrit des lignes puis les rejoue ; rend (moteur, instantanes en dict)."""

    def run(lines, **options):
        path = tmp_path / "flux.jsonl"
        path.write_text(
            "".join(
                (ln if isinstance(ln, str) else json.dumps(ln)) + "\n" for ln in lines
            )
        )
        options.setdefault("snapshot_interval_ms", 0)
        engine = ReplayEngine(path, **options)
        return engine, [s.as_dict() for s in engine.replay()]

    return run


# --------------------------------------------------------------------------
# Sort de chaque ligne
# --------------------------------------------------------------------------


def _bad(**data) -> dict:
    line = _t(1)
    line["data"].update(data)
    return line


def test_a4_f3_f4_f5_f6_chaque_ligne_a_un_sort(replay):
    old = _t(5)
    del old["schema_version"]
    old["data"] = {"price": 100, "size": 1, "side": "buy"}
    lines = [
        _t(0, "a"),
        "{casse",
        "[1, 2]",
        "",
        '{"event_type": "trade", "timestamp_ms": 1, "data": {"price": NaN}}',
        _bad(price="1e999"),
        _bad(price=0),
        _bad(size=-5),
        _bad(size=None),
        _bad(price=True),
        _t(0, "a"),  # doublon
        _t(0, "a", price=101.0),  # meme identite, autre contenu
        _t(None, "b"),
        _t(2, "c"),
        _t(1, "d"),  # en retard
        _t(3, "e", size=None, conversion="REFUSED:NO_MULTIPLIER", raw_qty="5"),
        dict(_t(4), schema_version=99),
        dict(_t(4), event_type="heartbeat"),
        _t(4, "f", size=5.0, raw_qty="5", contract_size="0.1"),  # deja reconverti
        old,
        _t(6, "g"),
    ]
    engine, snaps = replay(lines)
    assert engine.stats.fates == {
        "ACCEPTED": 3,
        "ACCEPTED_LEGACY": 1,
        "INVALID_JSON": 1,
        "NOT_AN_OBJECT": 1,
        "BLANK": 1,
        "NON_FINITE": 2,
        "INVALID_FIELD": 4,
        "DUPLICATE": 1,
        "CONFLICT": 1,
        "UNTIMED": 1,
        "LATE": 1,
        "UNCONVERTED": 1,
        "UNSUPPORTED_SCHEMA": 1,
        "UNSUPPORTED_TYPE": 1,
        "CONVERSION_MISMATCH": 1,
    }
    assert sum(engine.stats.fates.values()) == engine.stats.lines == len(lines)
    assert engine.stats.first_ts_ms == S0  # l'heure absente ne vaut pas 0
    assert engine.stats.trade_count == 4 and len(snaps) == 4
    assert snaps[-1]["delta_1m"] == 4.0
    # Les volumes ecartes restent visibles.
    excluded = engine.tail[0]["excluded_volume"]
    assert {k: v["trades"] for k, v in excluded.items()} == {
        "UNTIMED": 1,
        "LATE": 1,
        "UNCONVERTED": 1,
    }
    assert excluded["UNCONVERTED"]["raw"] == {"buy": "5"}
    assert snaps[-1]["qualified"] is False
    assert set(snaps[-1]["quality_flags"]) == {
        "CONFLICTING_TRADES",
        "LATE_TRADES",
        "LEGACY_SCHEMA",
        "UNCONVERTED_TRADES",
        "UNREADABLE_LINES",
        "UNTIMED_TRADES",
    }


def test_a4b_transactions_jumelles(replay):
    engine, snaps = replay([_t(0, "1"), _t(0, "2"), _t(0), _t(0)])
    assert engine.stats.trade_count == 4
    assert engine.stats.unidentified_trades == 2
    assert snaps[-1]["volume_1m"]["total"] == "4.0"


def test_flux_propre_qualifie_avec_reserves(replay):
    _, snaps = replay([_t(0, "1", side_basis="UNATTESTED")])
    assert snaps[0]["qualified"] is True
    assert snaps[0]["side_basis"] == "UNATTESTED"
    assert snaps[0]["reservations"] == [
        "TRADE_EXHAUSTIVENESS_NOT_ATTESTED",
        "SIDE_CONVENTION_NOT_ATTESTED",
    ]


# --------------------------------------------------------------------------
# Isolation
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field,left,right",
    [
        ("exchange", "mexc", "okx"),
        ("symbol", "BTCUSDT", "DOGEUSDT"),
        ("product_type", "linear", "inverse"),
        ("quote", "USDT", "USDC"),
        ("settle", "USDT", "BTC"),
        ("session_id", "s1", "s2"),
    ],
)
def test_a5_rejeu_intercale_egal_aux_rejeux_separes(replay, field, left, right):
    def lines(value, seed):
        rng, out = random.Random(seed), []
        for i in range(60):
            identity = {field: value}
            if i % 7 == 0:
                bid = 90.0 + rng.random()
                out.append(_b(i * 400, i + 1, bid=(bid, 2.0), **identity))
            out.append(
                _t(
                    i * 400,
                    str(i),
                    100.0 + rng.random(),
                    rng.randint(1, 9) / 10,
                    rng.choice(("buy", "sell")),
                    **identity,
                )
            )
        return out

    options = dict(
        absorption_min_vol_usd=10.0, sweep_min_vol_usd=10.0, wall_min_usd=1.0
    )
    a, b = lines(left, 1), lines(right, 2)
    alone_a, alone_b = replay(a, **options)[1], replay(b, **options)[1]
    mixed = replay([x for pair in zip(a, b) for x in pair], **options)[1]
    name = {"symbol": "symbol"}.get(field, field)
    if field == "settle":  # non repete dans l'instantane : comparer l'ensemble
        key = json.dumps
        assert sorted(map(key, mixed)) == sorted(map(key, alone_a + alone_b))
        return
    assert [s for s in mixed if s[name] == left] == alone_a
    assert [s for s in mixed if s[name] == right] == alone_b


@pytest.mark.parametrize(
    "books,status",
    [
        ([], "NO_BOOK"),
        ([_b(1_000, 1, symbol="DOGEUSDT")], "NO_BOOK"),
        ([_b(1_000, 1)], "STALE"),
        ([_b(10_500, 1)], "NOT_YET_KNOWN"),
        ([_b(9_000, 1, received_ms=S0 + 10_100)], "NOT_YET_KNOWN"),
        ([_b(9_000, 1, ask=None)], "ONE_SIDED"),
        ([_b(9_000, 1), _b(9_100, 2, status="VERSION_GAP")], "BLOCKED:VERSION_GAP"),
        ([_b(9_000, 1, is_snapshot=False)], "BLOCKED:NOT_A_FULL_BOOK"),
        (
            [_b(9_000, 1), _c(9_500, "BOOK_BROKEN", "CROSSED", "orderbook")],
            "BLOCKED:CROSSED",
        ),
    ],
)
def test_a5b_carnet_inutilisable_donne_un_motif(replay, books, status):
    _, snaps = replay([*books, _t(10_000, "1", received_ms=S0 + 10_050)])
    assert snaps[0]["book_status"] == status
    for name in ("book_imbalance", "book_pressure_imbalance", "spread_bps"):
        assert snaps[0][name] is None


def test_a5b_dernier_carnet_connu_a_l_instant(replay):
    _, snaps = replay(
        [_b(9_000, 1), _b(10_500, 2, bid=(99.0, 1.0)), _t(10_000, "1"), _t(10_500, "2")]
    )
    assert [s["book_age_ms"] for s in snaps] == [1_000, 0]
    assert snaps[0]["book_imbalance"] > 0 > snaps[1]["book_imbalance"]


def test_carnet_en_double_en_retard_ou_contradictoire(replay):
    engine, snaps = replay(
        [
            _b(0, 5),
            _b(0, 5),
            _b(1, 4),
            _t(2, "1"),
            _b(3, 5, bid=(98.0, 1.0)),
            _t(4, "2"),
        ]
    )
    assert engine.stats.orderbook_count == 1
    assert engine.stats.fates == {
        "ACCEPTED": 3,
        "DUPLICATE": 1,
        "LATE": 1,
        "CONFLICT": 1,
    }
    assert [s["book_status"] for s in snaps] == ["VALID", "BLOCKED:VERSION_CONFLICT"]


# --------------------------------------------------------------------------
# Repetition et expiration
# --------------------------------------------------------------------------


def test_a6_deux_passages_identiques(replay):
    lines = [_t(i * 1_000, str(i), size=5.0) for i in range(8)]
    engine, first = replay(lines, absorption_min_vol_usd=1.0)
    second = [s.as_dict() for s in engine.replay()]
    assert len(first) == len(second) == 8
    assert first == second
    assert first[-1]["delta_1m"] == 40.0
    assert engine.stats.fates == {"ACCEPTED": 8}


def test_a6a_une_detection_expire(replay):
    lines = [_t(0, "1"), _t(5_000, "2"), _t(8_000, "3"), _t(12_000, "4")]
    engine, snaps = replay(lines, absorption_min_vol_usd=1.0, event_ttl_ms=2_000)
    shown = [s.get("absorption", {}).get("start_ms") for s in snaps]
    # Detecte a 5 000, expire a 8 000 ; la fenetre [5000, 10000) est sue a 12 000.
    assert shown == [None, S0, None, S0 + 5_000]
    assert engine.stats.absorptions == 2


def test_a6a_une_detection_sue_tard_n_est_pas_recente(replay):
    engine, snaps = replay([_t(0, "1"), _t(1_000_000, "2")], absorption_min_vol_usd=1.0)
    assert engine.stats.absorptions == 1
    assert "absorption" not in snaps[-1]


def test_reglages_et_motifs_ecrits(replay):
    _, snaps = replay([_t(0, "1")], absorption_min_vol_usd=10.0)
    detectors = snaps[0]["detectors"]
    assert detectors["absorption"]["status"] == "ENABLED"
    assert detectors["absorption"]["min_volume_usd"] == 10.0
    assert detectors["sweep"]["status"] == "THRESHOLD_NOT_CONFIGURED"
    assert detectors["walls"]["status"] == "THRESHOLD_NOT_CONFIGURED"
    assert snaps[0]["active_wall_count"] is None  # non mesure, pas zero


# --------------------------------------------------------------------------
# Silence, connexion, perte
# --------------------------------------------------------------------------


def test_f10_silence_connexion_vivante_et_perte_distincts(replay):
    hour = 3_600_000
    ends = [_t(1_000, "1"), _t(hour + 1_000, "2")]
    pings = [_c(ts, "ALIVE") for ts in range(15_000, hour + 1_000, 15_000)]
    subscribed = _c(0, "SUBSCRIBED")
    cases = {
        "SILENCE_NOT_ATTESTED": [],
        "NO_TRADE_RECEIVED_ON_LIVE_CONNECTION": [subscribed, *pings],
        "LOSS_DEMONSTRATED": [
            subscribed,
            *pings[:50],
            _c(760_000, "LOSS", "UNREADABLE_MESSAGE"),
            *pings[50:],
        ],
        "CONNECTION_LOST": [
            subscribed,
            *pings[:50],
            _c(760_000, "DISCONNECTED", "RECV_TIMEOUT"),
        ],
    }
    for expected, facts in cases.items():
        lines = sorted([*ends, *facts], key=lambda x: x["timestamp_ms"])
        _, snaps = replay(lines)
        empty = [w for w in snaps[-1]["windows"] if w["n_trades"] == 0]
        assert [w["coverage"] for w in empty] == [expected]
        assert empty[0]["volume"] is None
        assert snaps[-1]["coverage"]["trade_exhaustiveness"] == (
            "LOSS_DEMONSTRATED" if expected == "LOSS_DEMONSTRATED" else "NOT_ATTESTED"
        )


def test_a3b_memes_volumes_mais_couverture_distincte(replay):
    trades = [_t(i * 1_000, str(i)) for i in range(11)]
    facts = [_c(-10, "SUBSCRIBED")]
    clean = replay([*facts, *trades])[1]
    holed = replay(
        [*facts, *trades[:3], _c(2_500, "LOSS", "INVALID_PRICE"), *trades[3:]]
    )[1]
    window = [next(w for s in snaps for w in s["windows"]) for snaps in (clean, holed)]
    assert window[0]["volume"] == window[1]["volume"]
    assert [w["coverage"] for w in window] == ["OBSERVED", "LOSS_DEMONSTRATED"]
    assert (clean[-1]["qualified"], holed[-1]["qualified"]) == (True, False)


# --------------------------------------------------------------------------
# Bout en bout
# --------------------------------------------------------------------------


def _capture(conn):  # noqa: F811
    """Messages MEXC simules -> connecteur -> lignes JSONL, comme un collecteur."""
    snapshot = lambda *_: _snapshot()  # noqa: E731
    books, book_facts, _ = _collect(
        conn, "stream_orderbook", _rows("mexc_ws_depth.ndjson")[:5], snapshot=snapshot
    )
    trades, trade_facts, _ = _collect(
        conn, "stream_trades", _rows("mexc_ws_deals.ndjson")
    )
    events = [MarketEvent.from_orderbook(b) for b in books]
    events += [MarketEvent.from_trade(t) for t in trades]
    facts = [MarketEvent.from_coverage(f) for f in book_facts[:-1] + trade_facts[:-1]]
    ordered = sorted(events, key=lambda e: (e.timestamp_ms, e.event_type == "trade"))
    return [e.as_dict() for e in facts + ordered], trades, books


def test_q1_bout_en_bout_egal_au_calcul_manuel(conn, replay):  # noqa: F811
    lines, trades, books = _capture(conn)
    for line in lines:  # reception fixe : seule l'heure source compte ici
        line["data"]["received_ms"] = line["timestamp_ms"]
    lines.sort(key=lambda line: line["timestamp_ms"])  # stable : ordre de reception
    engine, snaps = replay(lines, symbol="BTCUSDT")
    assert engine.stats.fates == {"ACCEPTED": len(lines)}
    assert engine.stats.trade_count == 4
    last = snaps[-1]
    # Contrats : achats 5 + 4, ventes 10 + 7. Multiplicateur 0,0001.
    volume = last["volume_1m"]
    assert Decimal(volume["buy"]) == Decimal("0.0009")
    assert Decimal(volume["sell"]) == Decimal("0.0017")
    assert (
        Decimal(volume["delta_min"])
        == Decimal(volume["delta_max"])
        == Decimal("-0.0008")
    )
    assert Decimal(volume["self_trade"]) == Decimal("0.001")
    assert Decimal(volume["notional_total"]) == (
        Decimal("100.0") * 5
        + Decimal("100.1") * 10
        + Decimal("100.2") * 4
        + Decimal("100.3") * 7
    ) * Decimal("0.0001")
    # Carnet 106 : achats 100x8, 99x25, 98x60, 97x11 ; ventes 102x40, 103x50.
    assert (last["book_status"], last["book_age_ms"]) == ("VALID", 10)
    bids = 100 * 8 + 99 * 25 + 98 * 60 + 97 * 11
    asks = 102 * 40 + 103 * 50
    assert last["book_imbalance"] == round((bids - asks) / (bids + asks), 4)
    assert last["spread_bps"] == 200.0
    assert last["product_type"] == "linear" and last["qualified"] is True


def _long_flow(seed: int, n: int = 400) -> list[dict]:
    rng = random.Random(seed)
    ts, price, version, lines = 0, 100.0, 0, [_c(0, "SUBSCRIBED")]
    for i in range(n):
        ts += rng.choice((0, 1, 40, 900, 7_000))
        price = round(price + rng.choice((-0.1, 0, 0.1)), 1)
        kind = rng.random()
        if kind < 0.15:
            version += 1
            wall = rng.choice((1.0, 40.0))
            lines.append(
                _b(
                    ts,
                    version,
                    bid=(round(price - 0.1, 1), wall),
                    ask=(price + 0.1, 1.0),
                )
            )
        elif kind < 0.18:
            lines.append(_c(ts, rng.choice(("ALIVE", "LOSS")), "TEST"))
        elif kind < 0.20:
            lines.append("{illisible")
        else:
            side = rng.choice(("buy", "sell", "sell", "unknown"))
            flag = rng.choice((True, False, None))
            when = ts - 500 if rng.random() < 0.02 else ts
            size = rng.randint(1, 50) / 10
            lines.append(_t(when, str(i), price, size, side, self_trade=flag))
    return lines


OPTIONS = dict(absorption_min_vol_usd=50.0, sweep_min_vol_usd=50.0, wall_min_usd=100.0)


def test_q2_ajouter_la_suite_ne_change_aucune_sortie_passee(replay):
    lines = _long_flow(5, 200)
    full = replay(lines, **OPTIONS)[1]
    assert any("absorption" in s for s in full) and any("sweep" in s for s in full)
    for cut in range(len(lines) + 1):
        prefix = replay(lines[:cut], **OPTIONS)[1]
        assert prefix == full[: len(prefix)], f"prefixe de {cut} lignes"


def test_q3_memes_octets_apres_redemarrage(tmp_path):
    source = tmp_path / "in.jsonl"
    source.write_text(
        "".join(
            (x if isinstance(x, str) else json.dumps(x)) + "\n" for x in _long_flow(7)
        )
    )
    outputs = []
    for name in ("a", "b"):
        ReplayEngine(source, **OPTIONS).snapshots_to_jsonl(tmp_path / name)
        outputs.append((tmp_path / name).read_bytes())
    assert outputs[0] == outputs[1] and outputs[0]


@pytest.mark.parametrize("seed", range(6))
def test_q4_volumes_egaux_au_juge_independant(replay, seed):
    """
    ``build_bars`` (observability.market_flow) recalcule les memes fenetres sans
    partager de code de sommation. Il n'accepte que le spot : seule son
    arithmetique sert ici, pas sa qualification du produit.
    """
    lines = [
        x
        for x in _long_flow(seed)
        if isinstance(x, dict) and x["event_type"] == "trade"
    ]
    clock, kept = -1, []
    for line in lines:
        if line["timestamp_ms"] >= clock:
            clock = line["timestamp_ms"]
            kept.append(line)
    side = SideConvention((("buy", "BUY"), ("sell", "SELL")), False, "test")
    flow = TradeFlow("mexc", "BTCUSDT", "BTC", "USDT", "SPOT", "SESSION", side)
    ledger = TradeLedger(flow)
    ms = 1_000_000
    for i, line in enumerate(kept):
        data = line["data"]
        record = {
            "trade_id": data["trade_id"],
            "quote": "USDT",
            "instrument": "BTCUSDT",
            "price": str(data["price"]),
            "size": str(data["size"]),
            "side": data["side"],
            "event_ns": line["timestamp_ms"] * ms,
        }
        fate = ledger.ingest(
            record, session_id="s", received_ns=line["timestamp_ms"] * ms, arrival_seq=i
        )
        assert fate == "ACCEPTED"
    end = clock - clock % 5_000 + 5_000
    bars = build_bars(
        ledger,
        anchor_ns=S0 * ms,
        bar_ns=5_000 * ms,
        as_of_ns=end * ms,
        coverage=[(S0 * ms, end * ms)],
    )
    bars = bars["bars"] if isinstance(bars, dict) else bars

    engine, snaps = replay(lines)
    windows = [w for s in snaps for w in s["windows"]] + engine.tail[0]["windows"]
    seen = {w["start_ms"]: w for w in windows if w["n_trades"]}
    judged = {int(b["start_ns"]) // ms: b for b in bars if b["trade_count"]}
    assert seen.keys() == judged.keys()
    for start, bar in judged.items():
        volume = seen[start]["volume"]
        assert seen[start]["n_trades"] == bar["trade_count"]
        for ours, theirs in (
            ("buy", "buy_volume"),
            ("sell", "sell_volume"),
            ("unknown", "unknown_volume"),
            ("notional_buy", "buy_notional"),
            ("notional_sell", "sell_notional"),
            ("notional_unknown", "unknown_notional"),
        ):
            assert Decimal(volume[ours]) == Decimal(bar[theirs]), (start, ours)
    total = sum(Decimal(str(x["data"]["size"])) for x in lines)
    late = engine.tail[0]["excluded_volume"].get("LATE", {"base": {}})["base"]
    counted = Decimal(engine.tail[0]["session_volume"]["total"])
    assert counted + sum(map(Decimal, late.values())) == total
