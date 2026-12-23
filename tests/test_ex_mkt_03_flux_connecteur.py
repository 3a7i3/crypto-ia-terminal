"""
EX-MKT-03, lot 1 : connecteur MEXC et contrat commun.

Les references (B1, C1...) renvoient a docs/contracts/EX_MKT_03_FLUX.md.
Jeux de donnees synthetiques au format releve, voir MANIFEST.json.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from market_data.connectors.mexc import (
    ContractSpecification,
    MEXCFuturesConnector,
    SeriesRefusal,
)
from market_data.connectors.mexc_book import (
    APPLIED,
    BLOCKED,
    BUFFERED,
    DUPLICATE,
    MexcDepthBook,
)

DATA = Path(__file__).parent / "fixtures" / "ex_mkt_03_flux"
T0 = 1_800_000_000_000


def _rows(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines()]


@pytest.fixture
def conn(monkeypatch):
    specs = {
        "BTC_USDT": ContractSpecification(
            "BTC_USDT", 0.0001, "api", T0, quote="USDT", settle="USDT"
        ),
        "BTC_USD": ContractSpecification(
            "BTC_USD", 100.0, "api", T0, quote="USD", settle="BTC"
        ),
    }
    monkeypatch.setattr(MEXCFuturesConnector, "_CONTRACT_SPECS", specs)
    monkeypatch.setattr(MEXCFuturesConnector, "_CONTRACT_API_LOADED", True)
    connector = MEXCFuturesConnector()
    monkeypatch.setattr(connector, "_ensure_contract_sizes", lambda: None)
    return connector


class _WS:
    """Connexion simulee : rend les messages, puis reste muette."""

    def __init__(self, messages):
        self.messages = [m if isinstance(m, str) else json.dumps(m) for m in messages]
        self.sent: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def send(self, message):
        self.sent.append(message)

    async def recv(self):
        await asyncio.sleep(0)
        if self.messages:
            return self.messages.pop(0)
        await asyncio.sleep(3600)


def _collect(connector, method, messages, *, snapshot=None, timeout=0.05):
    """Consomme un flux jusqu'a son expiration. Rend (sorties, faits, ws)."""
    facts: list = []
    connector.coverage_sink = facts.append
    ws = _WS(messages)

    async def run():
        return [x async for x in getattr(connector, method)("BTCUSDT")]

    fetch = snapshot or (lambda *_: (_ for _ in ()).throw(OSError("hors ligne")))
    with (
        patch("market_data.connectors.mexc._RECV_TIMEOUT_S", timeout),
        patch("websockets.connect", return_value=ws),
        patch.object(connector, "_fetch_depth", side_effect=fetch),
    ):
        return asyncio.run(run()), facts, ws


def _deal(**changes) -> dict:
    deal = {"p": 100, "v": 5, "T": 1, "O": 3, "M": 2, "i": "17", "t": T0}
    deal.update(changes)
    return {k: v for k, v in deal.items() if v is not ...}


def _one(connector, **changes):
    trades, refused = connector._trades_from_batch(
        "BTC_USDT", [_deal(**changes)], batch_seq=0, mode="test"
    )
    return (trades[0] if trades else None), refused


# --------------------------------------------------------------------------
# Jeux de donnees
# --------------------------------------------------------------------------


def test_les_jeux_de_donnees_correspondent_a_leurs_empreintes():
    manifest = json.loads((DATA / "MANIFEST.json").read_text())
    found = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in DATA.iterdir()
        if p.name != "MANIFEST.json"
    }
    assert found == manifest["sha256"]


# --------------------------------------------------------------------------
# Transactions
# --------------------------------------------------------------------------


def test_b2_b3_b9_b10_flux_de_transactions(conn):
    trades, facts, ws = _collect(conn, "stream_trades", _rows("mexc_ws_deals.ndjson"))

    assert json.loads(ws.sent[0])["param"]["compress"] is False
    # Lot remis dans l'ordre, transaction seule lue, identifiants natifs.
    assert [t.trade_id for t in trades] == ["17", "19", "20", "24"]
    assert [t.timestamp_ms - T0 for t in trades] == [10, 20, 30, 40]
    assert [(t.batch_seq, t.batch_index) for t in trades] == [
        (0, 2),
        (0, 1),
        (0, 0),
        (1, 0),
    ]
    assert [t.side for t in trades] == ["buy", "sell", "buy", "sell"]
    assert [t.self_trade for t in trades] == [False, True, False, False]
    assert {t.side_basis for t in trades} == {"UNATTESTED"}
    assert {t.granularity for t in trades} == {"unknown"}
    assert {t.subscription_mode for t in trades} == {"compress=false"}
    assert [f.kind for f in facts] == [
        "CONNECTED",
        "SUBSCRIBED",
        "ALIVE",
        "DISCONNECTED",
    ]
    assert facts[-1].reason == "RECV_TIMEOUT"


@pytest.mark.parametrize("raw", [..., None, 7, "x", 0])
def test_b4_sens_invalide_reste_inconnu(conn, raw):
    trade, refused = _one(conn, T=raw)
    assert refused == []
    assert trade.side == "unknown"
    assert trade.signed_size is None
    assert trade.size == pytest.approx(0.0005)


@pytest.mark.parametrize("opening", [..., 3])
@pytest.mark.parametrize("source", ["rest", "ws"])
def test_b5_heure_source_absente_reste_inconnue(conn, source, opening):
    deal = _deal(t=..., O=opening)
    if source == "rest":
        with patch.object(conn, "_get_json", return_value={"data": [deal]}):
            trades = conn.fetch_trades("BTCUSDT")
    else:
        trades, _, _ = _collect(
            conn,
            "stream_trades",
            [{"symbol": "BTC_USDT", "channel": "push.deal", "data": [deal]}],
        )
    assert len(trades) == 1
    assert trades[0].timestamp_ms is None
    assert trades[0].raw_qty == "5"
    assert trades[0].received_ms is not None


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"p": "NaN"}, "INVALID_PRICE"),
        ({"p": 0}, "INVALID_PRICE"),
        ({"p": ...}, "INVALID_PRICE"),
        ({"v": -5}, "INVALID_QUANTITY"),
        ({"v": 0}, "INVALID_QUANTITY"),
        ({"v": "Infinity"}, "INVALID_QUANTITY"),
        ({"v": True}, "INVALID_QUANTITY"),
    ],
)
def test_transaction_inexploitable_refusee_et_signalee(conn, changes, reason):
    trade, refused = _one(conn, **changes)
    assert trade is None and refused == [reason]
    _, facts, _ = _collect(
        conn,
        "stream_trades",
        [
            {
                "symbol": "BTC_USDT",
                "channel": "push.deal",
                "data": _deal(
                    **{k: str(v) if v is not ... else v for k, v in changes.items()}
                ),
            }
        ],
    )
    assert ("LOSS", reason) in [(f.kind, f.reason) for f in facts]


def test_message_illisible_est_une_perte_demontree(conn):
    trades, facts, _ = _collect(
        conn, "stream_trades", ["{tronque", _rows("mexc_ws_deals.ndjson")[2]]
    )
    assert len(trades) == 1
    assert ("LOSS", "UNREADABLE_MESSAGE") in [(f.kind, f.reason) for f in facts]


def test_b3_marque_auto_transaction_trois_etats(conn):
    assert [_one(conn, M=m)[0].self_trade for m in (1, 2, 3, ...)] == [
        True,
        False,
        None,
        None,
    ]
    assert _one(conn, M=3)[0].self_trade_raw == "3"


def test_b2_identifiant_absent_n_est_pas_fabrique(conn):
    assert _one(conn, i=...)[0].trade_id == ""


def test_b10_identifiant_contraire_a_l_heure_signale(conn):
    trades, _ = conn._trades_from_batch(
        "BTC_USDT",
        [_deal(i="5", t=T0 + 2), _deal(i="9", t=T0 + 1)],
        batch_seq=0,
        mode="test",
    )
    assert [(t.trade_id, t.order_flag) for t in trades] == [
        ("9", ""),
        ("5", "ID_TIME_DISAGREE"),
    ]


# --------------------------------------------------------------------------
# Contrats
# --------------------------------------------------------------------------


def test_b7_multiplicateur_inconnu_ne_vaut_pas_un(conn):
    trades, _ = conn._trades_from_batch("ZZZ_USDT", [_deal()], batch_seq=0, mode="t")
    assert trades[0].size is None
    assert trades[0].value_usd is None
    assert trades[0].raw_qty == "5"
    assert trades[0].conversion == "REFUSED:NO_MULTIPLIER"
    assert "ZZZ_USDT" in conn.contract_provenance()["degraded_symbols"]


def test_b7b_repli_statique_marque_degrade(conn):
    trades, _ = conn._trades_from_batch("ETH_USDT", [_deal()], batch_seq=0, mode="t")
    assert trades[0].conversion == "DEGRADED"
    assert trades[0].contract_source == "fallback"


def test_b7c_conversion_appliquee_une_seule_fois(conn):
    trade, _ = _one(conn, v="3")
    assert trade.size == 0.0003  # 3 x 0,0001 en decimal exact
    assert (trade.raw_qty, trade.raw_unit, trade.contract_size) == (
        "3",
        "contracts",
        "0.0001",
    )


def test_b8_contrat_inverse_non_converti(conn):
    trades, _ = conn._trades_from_batch("BTC_USD", [_deal()], batch_seq=0, mode="t")
    assert trades[0].product_type == "inverse"
    assert trades[0].size is None
    assert trades[0].raw_qty == "5"
    assert trades[0].conversion == "REFUSED:UNSUPPORTED_PRODUCT"


# --------------------------------------------------------------------------
# Bougies
# --------------------------------------------------------------------------


def _candles(conn, limit=3, **changes):
    payload = _rows("mexc_kline.json")[0]
    payload["data"].update(changes)
    with patch.object(conn, "_get_json", return_value=payload):
        return conn.fetch_candles("BTCUSDT", limit=limit)


def test_b6_bougies_recentes_et_cloture_prouvee(conn):
    candles = _candles(conn)
    assert [c.open for c in candles] == [107, 108, 109]
    assert [c.is_closed for c in candles] == [True, True, None]


def test_b6b_repartition_absente_reste_inconnue(conn):
    candle = _candles(conn)[0]
    assert candle.raw_volume == "17"
    assert candle.volume == pytest.approx(0.0017)
    assert candle.buy_volume is None and candle.sell_volume is None
    assert candle.delta is None and candle.delta_pct is None


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"close": [1, 2]}, "SERIES_MISALIGNED"),
        ({"vol": []}, "SERIES_MISALIGNED"),
        ({"time": [T0 // 1000] * 10}, "SERIES_TIME_INVALID"),
        ({"high": [None] * 10}, "SERIES_VALUE_INVALID"),
    ],
)
def test_b6c_serie_incoherente_refusee(conn, changes, reason):
    with pytest.raises(SeriesRefusal, match=reason):
        _candles(conn, **changes)


# --------------------------------------------------------------------------
# Carnet : colonnes et machine a etats
# --------------------------------------------------------------------------


def _snapshot() -> dict:
    return _rows("mexc_depth_rest.json")[0]["data"]


def _increments() -> list[dict]:
    return [row["data"] for row in _rows("mexc_ws_depth.ndjson")]


def test_colonne_deux_baisse_de_la_quantite_executee():
    """Une execution partielle retire ses contrats de la deuxieme colonne."""
    case = _rows("colonnes_carnet.json")[0]
    book = MexcDepthBook()
    book.on_snapshot({"version": 1, "bids": [case["avant"]], "asks": [[200, 9, 1]]})
    before = dict(book.top(5)[0])[100.0]
    book.on_increment({"begin": 2, "end": 2, "bids": [case["apres"]], "asks": []})
    after = dict(book.top(5)[0])[100.0]
    assert before - after == case["execution"]["v"]


@pytest.mark.parametrize("level", [[100, 1, 5], [100, 0, 3]])
def test_colonnes_inversees_bloquent_le_carnet(level):
    book = MexcDepthBook()
    book.on_snapshot(_snapshot())
    assert book.on_increment({"begin": 101, "end": 101, "bids": [level]}) == BLOCKED
    assert book.status == "COLUMN_ORDER_VIOLATION"


def test_b11_b11b_deroulement_du_carnet():
    book = MexcDepthBook()
    old, three, removal, twin, two, after_gap = _increments()
    assert book.on_increment(old) == BUFFERED
    assert book.on_snapshot(_snapshot()) is True
    assert dict(book.top(20)[0])[100.0] == 20  # l'ancien increment est ignore
    assert book.on_increment(three) == APPLIED
    assert dict(book.top(20)[0])[100.0] == 8
    assert book.on_increment(removal) == APPLIED
    assert book.top(20)[1][0] == (102.0, 40.0)
    assert book.on_increment(twin) == DUPLICATE
    assert book.on_increment(two) == APPLIED
    assert (book.first_version, book.version, book.source_ms) == (105, 106, T0 + 30)
    assert book.on_increment(after_gap) == BLOCKED
    assert (book.status, book.is_valid) == ("VERSION_GAP", False)
    assert book.top(20) == ([], [], False)

    # Reprise : un instantane plus recent, le message garde est rejoue.
    fresh = dict(_snapshot(), version=108)
    assert book.on_snapshot(fresh) is True
    assert (book.version, book.epoch) == (110, 2)
    # Un instantane trop ancien ne masque pas le trou.
    book.block("TEST", after_gap)
    assert book.on_snapshot(_snapshot()) is False
    assert book.status == "VERSION_GAP"


def test_meme_version_contenu_different_bloque():
    book = MexcDepthBook()
    book.on_snapshot(_snapshot())
    first = {"begin": 101, "end": 101, "bids": [[100, 7, 1]], "asks": []}
    assert book.on_increment(first) == APPLIED
    assert book.on_increment(dict(first)) == DUPLICATE
    assert book.on_increment(dict(first, bids=[[100, 6, 1]])) == BLOCKED
    assert book.status == "VERSION_CONFLICT"


def test_carnet_croise_bloque():
    book = MexcDepthBook()
    book.on_snapshot(_snapshot())
    crossed = {"begin": 101, "end": 101, "bids": [[101, 5, 1]], "asks": []}
    assert book.on_increment(crossed) == BLOCKED
    assert book.status == "CROSSED"


def test_profondeur_garantie_d_un_instantane_tronque():
    book = MexcDepthBook(snapshot_limit=3)  # l'instantane en rend 3 : bord inconnu
    book.on_snapshot(_snapshot())
    assert book.top(3)[2] is True
    assert book.top(4)[2] is False
    # Un niveau au-dela du bord n'est pas garanti complet.
    book.on_increment({"begin": 101, "end": 101, "bids": [[97, 9, 1]], "asks": []})
    assert [p for p, _ in book.top(4)[0]] == [100.0, 99.0, 98.0]


def test_tampon_d_attente_borne():
    book = MexcDepthBook(max_buffer=10)
    for v in range(1000):
        book.on_increment({"begin": v, "end": v, "bids": [], "asks": []})
        assert len(book._buffer) <= 10


# --------------------------------------------------------------------------
# Carnet : flux publie
# --------------------------------------------------------------------------


def _depth_rows() -> list[dict]:
    return _rows("mexc_ws_depth.ndjson")


def test_b12_un_doublon_ne_publie_rien(conn):
    rows = _depth_rows()[:5]
    without = rows[:3] + rows[4:]
    published = []
    for messages in (rows, without):
        books, _, _ = _collect(
            conn, "stream_orderbook", messages, snapshot=lambda *_: _snapshot()
        )
        published.append([(b.last_version, b.bids, b.asks) for b in books])
    # Memes publications avec et sans le doublon, une seule par version.
    assert published[0][-1] == published[1][-1]
    versions = [v for v, _, _ in published[0]]
    assert len(versions) == len(set(versions))
    assert versions[-1] == 106


def test_doublons_en_rafale_aucune_publication_de_plus(conn):
    """Instantane installe d'abord, puis chaque increment envoye trois fois."""
    installed = asyncio.Event()
    rows = [r for r in _depth_rows()[1:5] for _ in range(3)]

    async def run():
        ws = _WS(rows)
        recv = ws.recv

        async def gated():
            await installed.wait()
            return await recv()

        ws.recv = gated
        books = []
        with (
            patch("market_data.connectors.mexc._RECV_TIMEOUT_S", 0.05),
            patch("websockets.connect", return_value=ws),
            patch.object(conn, "_fetch_depth", return_value=_snapshot()),
        ):
            async for book in conn.stream_orderbook("BTCUSDT"):
                books.append(book)
                installed.set()
        return books

    books = asyncio.run(run())
    assert [b.last_version for b in books] == [100, 103, 104, 106]
    assert [b.timestamp_ms - T0 for b in books] == [0, 10, 20, 30]
    assert books[-1].bids[0] == (100.0, pytest.approx(0.0008))
    assert {b.status for b in books} == {"VALID"}
    assert {b.session_id for b in books} == {conn.session_id}


def test_rien_n_est_publie_sans_instantane(conn):
    books, facts, _ = _collect(conn, "stream_orderbook", _depth_rows())
    assert books == []
    assert "BOOK_SYNCED" not in [f.kind for f in facts]


def test_trou_bloque_puis_reprise_dans_une_nouvelle_epoque(conn):
    snapshots = [_snapshot(), dict(_snapshot(), version=108)]
    with patch("market_data.connectors.mexc._MAX_SNAPSHOT_DELAY_S", 0.0):
        books, facts, _ = _collect(
            conn,
            "stream_orderbook",
            _depth_rows(),
            snapshot=lambda *_: (
                snapshots.pop(0) if len(snapshots) > 1 else snapshots[0]
            ),
        )
    broken = [f.reason for f in facts if f.kind == "BOOK_BROKEN"]
    assert "VERSION_GAP" in broken
    assert books[-1].last_version == 110
    assert books[-1].epoch > 1
    # Aucune publication entre la rupture (106) et la reprise (110).
    assert not {107, 108, 109} & {b.last_version for b in books}


def test_tentatives_de_reprise_bornees(conn):
    calls = []

    def broken(*_):
        calls.append(1)
        return {"version": None}

    with patch("market_data.connectors.mexc._MAX_SNAPSHOT_DELAY_S", 0.0):
        books, facts, _ = _collect(
            conn, "stream_orderbook", [], snapshot=broken, timeout=2.0
        )
    assert books == [] and len(calls) == 8
    assert facts[-1].reason == "SNAPSHOT_ATTEMPTS_EXHAUSTED"


def test_b1_carnet_rest_lisible_et_converti(conn):
    with patch.object(conn, "_get_json", return_value=_rows("mexc_depth_rest.json")[0]):
        book = conn.fetch_orderbook("BTCUSDT", depth=2)
    assert book.bids == [(100.0, 0.002), (99.0, 0.0025)]
    assert book.asks[0] == (101.0, 0.003)
    assert (book.timestamp_ms, book.last_version) == (T0, 100)


def test_carnet_sans_multiplicateur_refuse(conn):
    conn._CONTRACT_SPECS["BTC_USDT"] = ContractSpecification(
        "BTC_USDT", None, "unknown", T0
    )
    with patch.object(conn, "_get_json", return_value=_rows("mexc_depth_rest.json")[0]):
        book = conn.fetch_orderbook("BTCUSDT")
    assert book.bids == [] and not book.is_usable


def test_niveau_nul_d_un_instantane_n_est_pas_un_niveau():
    book = MexcDepthBook()
    assert book.on_snapshot(dict(_snapshot(), bids=[[100, 0, 0], [99, 25, 5]]))
    assert book.top(5)[0] == [(99.0, 25.0)]
