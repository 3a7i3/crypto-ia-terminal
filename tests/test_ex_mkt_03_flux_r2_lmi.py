"""
EX-MKT-03 R2, lot 3 : LMI, rupture, repli et direct.

Reference GPT-01 : aucune liquidite posterieure, non recue, rompue, d'un autre
marche ou en unites degradees ne mene a un etat, dans aucun chemin de lecture.
"""

from __future__ import annotations

import asyncio
import json
import random
from dataclasses import replace

import pytest

from market_data.models import (
    MarketEvent,
    NormalizedCoverage,
    NormalizedTrade,
    market_identity,
)
from market_data.stream import MultiExchangeStream
from tests.test_ex_mkt_03_flux_r2_lecture import H, book, event, fact, trade
from trade_analysis import observatory
from trade_analysis.liquidity_tracker import LiquidityTracker
from trade_analysis.lmi_engine import LMIEngine
from trade_analysis.observatory import LiveStateStore, Observatory

ABSORPTION = "absorption_buy"


def feed(items, engine=None):
    engine = engine or LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=100)
    last = None
    for item in items:
        last = engine.process_event(event(item)) or last
    return engine, last


def flow(start=0, n=29, **extra):
    extra.setdefault("conversion", "OK")
    return [trade(start + i * 100, **extra) for i in range(n)]


def value(state):
    return None if state is None else state.value


def assert_no_state(engine, field, reason):
    assert field.liquidity is None
    assert field.state is None and field.state_confidence is None
    assert engine.last_state is None
    row = json.loads(json.dumps(field.as_dict()))
    assert row["liquidity"] is None and row["state"] is None
    assert row["liquidity_status"] == "UNAVAILABLE"
    assert row["liquidity_reason"] == reason
    assert row["liquidity_age_ms"] is None


# --------------------------------------------------------------------------
# GPT-01 : cas de la contre-expertise
# --------------------------------------------------------------------------


def test_gpt01_temoin_valide():
    items = [*flow(n=27), book(2_700), book(2_800)]
    engine, field = feed([*items, trade(2_900, conversion="OK")])
    assert value(field.state) == value(engine.last_state) == ABSORPTION
    row = field.as_dict()
    assert (row["liquidity_status"], row["liquidity_age_ms"]) == ("CURRENT", 100)
    assert row["assessment"] == {
        "structure": "VALID",
        "conversion": {"trades": "OK", "book": "OK"},
        "scope": ["flow", "acceleration", "liquidity", "state"],
        "families": {
            name: {"status": "QUALIFIED_WITH_RESERVATIONS", "reasons": []}
            for name in ("flow", "acceleration", "liquidity", "state")
        },
        "causality": "ATTESTED",
        "causality_reasons": [],
        "scientific": "QUALIFIED_WITH_RESERVATIONS",
        "reasons": [],
    }


@pytest.mark.parametrize("ahead", [1, 100, 900, 4_999])
def test_gpt01_mesure_posterieure_refusee(ahead):
    items = [*flow(), book(2_700), book(2_900 + ahead), trade(2_900)]
    assert_no_state(*feed(items), "NOT_YET_KNOWN")


@pytest.mark.parametrize("which", [0, 1])
def test_gpt01_les_deux_carnets_doivent_etre_recus(which):
    """Une mesure n'existe qu'une fois ses deux carnets recus."""
    late = [dict(), dict()]
    late[which] = dict(received_ms=H + 9_000)
    items = [*flow(), book(2_700, **late[0]), book(2_800, **late[1])]
    assert_no_state(*feed([*items, trade(2_900)]), "NOT_YET_KNOWN")


@pytest.mark.parametrize("kind", ["BOOK_BROKEN", "DISCONNECTED"])
def test_gpt01_rupture_invalide_aussitot(kind):
    items = [*flow(), book(2_700), book(2_800), fact(2_850, kind)]
    engine, _ = feed(items)
    assert engine.last_state is None  # avant meme la transaction suivante
    assert_no_state(*feed([trade(2_900)], engine), f"{kind}:VERSION_GAP")


def test_gpt01_deux_nouveaux_carnets_apres_une_rupture():
    engine, _ = feed([*flow(), book(2_700), book(2_800), fact(2_810, "BOOK_BROKEN")])
    _, field = feed([book(2_820, epoch=2), trade(2_900)], engine)
    assert_no_state(engine, field, "ONLY_ONE_BOOK")
    _, field = feed([book(2_910, epoch=2), trade(3_000)], engine)
    assert field.liquidity.epoch == 2
    assert field.liquidity.previous_timestamp_ms == H + 2_820  # rien d'avant
    assert value(field.state) == ABSORPTION


def test_gpt01_aucune_resurrection_apres_rupture():
    """Ni l'historique, ni un carnet attarde de l'epoque rompue."""
    engine, _ = feed(
        [*flow(), *(book(2_000 + i * 100, last_version=i + 1) for i in range(5))]
    )
    items = [fact(2_810, "BOOK_BROKEN")]
    items += [book(2_820, last_version=8), book(2_830, last_version=9)]
    _, field = feed([*items, trade(2_900)], engine)
    assert_no_state(engine, field, "BOOK_BROKEN:VERSION_GAP")
    items = [book(2_910, epoch=2), book(2_920, epoch=2), book(2_930), trade(3_000)]
    assert feed(items, engine)[1].liquidity.epoch == 2  # l'epoque 1 ne revient pas


def test_deconnexion_des_transactions_signalee_sans_toucher_au_carnet():
    items = [*flow(), book(2_700), book(2_800), fact(2_850, "DISCONNECTED", "trade")]
    _, field = feed([*items, trade(2_900)])
    assert field.liquidity is not None
    assert field.assessment["reasons"] == ["TRADE_DISCONNECTED"]
    assert field.assessment["scientific"] == "NOT_QUALIFIED"


# --------------------------------------------------------------------------
# Repli
# --------------------------------------------------------------------------


def test_repli_sur_la_derniere_mesure_anterieure():
    items = [*flow(), book(2_500, last_version=1), book(2_600, last_version=2)]
    items += [book(2_700, last_version=3), book(2_950, last_version=4)]
    engine, field = feed([*items, trade(2_900, conversion="OK")])
    row = field.as_dict()
    assert row["liquidity_status"] == "FALLBACK"
    assert row["liquidity_age_ms"] == 200
    liquidity = row["liquidity"]
    assert (liquidity["previous_version"], liquidity["version"]) == (2, 3)
    assert (liquidity["epoch"], liquidity["available_ms"]) == (1, H + 2_700)
    assert value(field.state) == value(engine.last_state) == ABSORPTION


@pytest.mark.parametrize(
    "name, other",
    [
        ("session_id", "autre"),
        ("quote", "USDC"),
        ("settle", "BTC"),
        ("product_type", "inverse"),
    ],
)
def test_repli_exige_le_meme_marche_et_la_meme_session(name, other):
    items = [*flow(), book(2_700, **{name: other}), book(2_800, **{name: other})]
    assert_no_state(*feed([*items, trade(2_900)]), "OTHER_MARKET_OR_SESSION")


def test_repli_refuse_au_dela_de_cinq_secondes():
    items = [book(0), book(100), *flow(200), book(9_000), *flow(5_200, 3)]
    assert_no_state(*feed(items), "STALE")


def test_changement_d_epoque_sans_fait_de_rupture():
    items = [*flow(), book(2_600), book(2_700), book(2_950, epoch=2)]
    assert_no_state(*feed([*items, trade(2_900)]), "ONLY_ONE_BOOK")


def test_nouvelle_session_repart_de_zero():
    engine, _ = feed([*flow(), book(2_700), book(2_800)])
    _, field = feed([trade(2_900, session_id="s2")], engine)
    assert field.flow.buy_count == 1  # aucune fenetre ne traverse la limite
    assert field.liquidity is None


def test_carnets_non_comparables_ou_en_retard():
    engine, _ = feed(
        [*flow(), book(2_600, last_version=5), book(2_700, last_version=6)]
    )
    late = [book(2_650, last_version=7), book(2_800, last_version=6)]
    _, field = feed([*late, trade(2_900)], engine)
    assert (field.liquidity.previous_version, field.liquidity.version) == (5, 6)


# --------------------------------------------------------------------------
# Consommation, unites, precision
# --------------------------------------------------------------------------


def test_une_transaction_posterieure_n_explique_pas_le_carnet():
    before = trade(100, price=101.0, size=1.0)
    after = trade(300, price=101.0, size=7.0, received_ms=H + 150)
    items = [book(0), before, after, book(200, received_ms=H + 250)]
    _, field = feed([*items, trade(400)])
    assert field.liquidity.ask_consumed_usd == 101.0


@pytest.mark.parametrize(
    "change, reason",
    [
        (dict(conversion="DEGRADED"), "BOOK_CONVERSION_DEGRADED"),
        (dict(precision="LOSSY"), "BOOK_PRECISION_LOSS"),
    ],
)
@pytest.mark.parametrize("which", [0, 1])
def test_gpt04_carnet_douteux_aucun_classement(change, reason, which):
    changes = [dict(), dict()]
    changes[which] = change
    items = [*flow(), book(2_700, **changes[0]), book(2_800, **changes[1])]
    engine, field = feed([*items, trade(2_900)])
    assert_no_state(engine, field, reason if which else "ONLY_ONE_BOOK")


@pytest.mark.parametrize(
    "change, reason",
    [
        (dict(conversion="DEGRADED"), "TRADE_CONVERSION_DEGRADED"),
        (dict(price_text="100.0000000000000001"), "TRADE_PRECISION_LOSS"),
    ],
)
def test_transaction_douteuse_aucun_etat_meme_quiet(change, reason):
    for size in (20.0, 0.001):
        items = [trade(0, size=size, **change), *flow(100, 28, size=size)]
        engine, field = feed(
            [*items, book(2_700), book(2_800), trade(2_900, size=size)]
        )
        assert field.liquidity is not None
        assert field.state is None and engine.last_state is None
        assert field.assessment["reasons"] == [reason]
        assert field.assessment["scientific"] == "NOT_QUALIFIED"
    # Sortie des fenetres de 10 s, elle ne pese plus.
    _, field = feed([*flow(11_000), book(13_800), book(13_850), trade(13_900)], engine)
    assert field.state is not None


def test_provenance_inconnue_classee_mais_jamais_qualifiee():
    items = [*flow(), book(2_700, conversion=""), book(2_800), trade(2_900)]
    _, field = feed(items)
    assert value(field.state) == ABSORPTION
    assert field.assessment["conversion"]["book"] == "UNKNOWN"
    assert field.assessment["scientific"] == "NOT_QUALIFIED"


def test_reception_inconnue_ou_desordonnee_non_attestee():
    items = [*flow(), book(2_700, received_ms=None), book(2_800), trade(2_900)]
    _, field = feed(items)
    assert field.liquidity.available_ms is None
    assert field.assessment["causality"] == "NOT_ATTESTED"
    items = [*flow(), book(2_700), book(2_800), trade(2_900, received_ms=H + 2_801)]
    _, field = feed([*items, trade(3_000, received_ms=H + 2_800)])
    assert field.assessment["causality"] == "NOT_ATTESTED"


# --------------------------------------------------------------------------
# Direct
# --------------------------------------------------------------------------


class _Connector:
    """Connecteur simule : memes faits et meme ordre que le vrai."""

    exchange_name = "mexc"

    def __init__(self, script):
        self.script = script
        self.coverage_sink = None
        self.step = 0

    async def _play(self, wanted):
        while self.step < len(self.script):
            item = self.script[self.step]
            if isinstance(item, NormalizedCoverage):
                if wanted == "orderbook":
                    self.coverage_sink(item)
                    self.step += 1
            elif isinstance(item, NormalizedTrade) == (wanted == "trade"):
                self.step += 1
                yield item
            await asyncio.sleep(0)
        await asyncio.sleep(9)

    def stream_trades(self, symbol):
        return self._play("trade")

    def stream_orderbook(self, symbol, depth=20):
        return self._play("orderbook")


def _live(script, engine):
    async def run():
        stream = MultiExchangeStream()
        stream.add_connector(_Connector(script))
        fields = []
        live = engine.run_live(stream)
        with pytest.raises((asyncio.TimeoutError, TimeoutError)):
            while True:
                fields.append(await asyncio.wait_for(live.__anext__(), 0.3))
        await live.aclose()
        return fields

    return asyncio.run(run())


def test_gpt01_en_direct_la_rupture_arrive_jusqu_au_moteur():
    script = [*flow(), book(2_700), book(2_800), trade(2_900)]
    script += [fact(2_950, "BOOK_BROKEN"), trade(3_000)]
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=100)
    fields = _live(script, engine)
    assert [value(f.state) for f in fields[-2:]] == [ABSORPTION, None]
    assert engine.last_state is None


def test_l_etat_publie_tombe_a_la_rupture(tmp_path):
    """Le fichier d'etat n'attend pas la transaction suivante."""
    store = LiveStateStore(path=tmp_path / "etat.json")
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=100)
    engine.on_break(lambda reason: store.invalidate("BTCUSDT", reason))
    store.update(feed([*flow(), book(2_700), book(2_800), trade(2_900)], engine)[1])
    assert store.snapshot()["symbols"]["BTCUSDT"]["state"] == ABSORPTION
    feed([fact(2_950, "BOOK_BROKEN")], engine)
    state = store.snapshot()["symbols"]["BTCUSDT"]
    assert (state["state"], state["liquidity"]) == (None, None)
    assert state["liquidity_reason"] == "BOOK_BROKEN:VERSION_GAP"
    assert state["flow"]["buy_count"] == 30  # le flux reste une mesure


def test_l_observatoire_relie_moteur_et_etat(tmp_path, monkeypatch):
    script = [*flow(), book(2_700), book(2_800), trade(4_900)]
    connector = _Connector([*script, fact(4_950, "BOOK_BROKEN")])
    monkeypatch.setattr(
        observatory, "_resolve_live_state_file", lambda: tmp_path / "etat.json"
    )
    watcher = Observatory(record=False)
    monkeypatch.setattr(watcher, "_make_connector", lambda: connector)
    seen = []
    update, invalidate = watcher.store.update, watcher.store.invalidate
    monkeypatch.setattr(
        watcher.store, "update", lambda f: (seen.append(value(f.state)), update(f))
    )
    monkeypatch.setattr(
        watcher.store,
        "invalidate",
        lambda sym, why: (seen.append(why), invalidate(sym, why)),
    )

    async def run():
        task = asyncio.create_task(watcher._run_symbol("BTCUSDT"))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert seen[-3:] == [ABSORPTION, "BOOK_BROKEN:VERSION_GAP", "STREAM_ENDED"]
    assert watcher.store.snapshot()["symbols"]["BTCUSDT"]["state"] is None


# --------------------------------------------------------------------------
# Juge
# --------------------------------------------------------------------------


def _expected(items, last):
    """Recherche directe, sans etat : la mesure permise pour cette transaction."""
    books, broken = [], -1
    for item in items:
        if isinstance(item, NormalizedCoverage):
            broken = max([broken, *(b.epoch for b in books)])
            books = []
        elif not isinstance(item, NormalizedTrade) and item.epoch > broken:
            books.append(item)
    if not books:
        return None
    books = [b for b in books if b.epoch == books[-1].epoch]
    for before, after in reversed(list(zip(books, books[1:]))):
        received = max(before.received_ms, after.received_ms)
        age = last.timestamp_ms - after.timestamp_ms
        if age >= 0 and received <= last.received_ms:
            return (before.last_version, after.last_version) if age <= 5_000 else None
    return None


@pytest.mark.parametrize("seed", range(8))
def test_mesure_retenue_egale_a_la_recherche_directe(seed):
    rng = random.Random(seed)
    engine = LMIEngine(symbol="BTCUSDT", snapshot_interval_ms=0)
    now, clock, version, epoch, items, statuses = 20_000, 0, 0, 1, [], set()
    for _ in range(400):
        now += rng.choice((1, 30, 120, 900, 5_500))
        ts = max(clock, now - rng.choice((0, 40, 300)))
        kind = rng.random()
        if kind < 0.5:
            clock, version = ts, version + 1
            item = book(ts, last_version=version, epoch=epoch, received_ms=H + now)
        elif kind < 0.55:
            item = fact(now, "BOOK_BROKEN")
            epoch += bool(version)
        else:
            item = trade(now - rng.choice((0, 40, 300)), received_ms=H + now)
        items.append(item)
        field = engine.process_event(event(item))
        if field is None:
            continue
        used = field.liquidity
        found = used and (used.previous_version, used.version)
        assert found == _expected(items, item)
        assert used is None or used.identity == market_identity(item)
        statuses.add(field.liquidity_status)
    assert statuses == {"CURRENT", "FALLBACK", "UNAVAILABLE"}


def test_evenement_de_couverture_d_un_autre_symbole_ignore():
    engine, _ = feed([*flow(), book(2_700), book(2_800)])
    other = NormalizedCoverage("mexc", "ETHUSDT", H, "BOOK_BROKEN", "orderbook")
    engine.process_event(MarketEvent.from_coverage(other))
    assert engine.last_state is not None


# --------------------------------------------------------------------------
# Continuite du carnet, une garde a la fois
# --------------------------------------------------------------------------


def test_rupture_sans_numero_d_epoque():
    """Sans epoque, seule la rupture separe les deux carnets."""
    items = [*flow(), book(2_700, epoch=0), fact(2_750, "BOOK_BROKEN")]
    engine, field = feed([*items, book(2_800, epoch=0), trade(2_900)])
    assert_no_state(engine, field, "ONLY_ONE_BOOK")


def test_carnet_d_une_epoque_passee_laisse_la_mesure_en_cours():
    items = [*flow(), book(2_700, epoch=2), book(2_800, epoch=2)]
    _, field = feed([*items, book(2_850, epoch=1), trade(2_900)])
    assert (field.liquidity.epoch, field.liquidity_status) == (2, "CURRENT")


def test_version_ancienne_datee_plus_tard_n_entre_dans_aucune_difference():
    versions = [(2_600, 1), (2_700, 2), (2_750, 1), (2_800, 3)]
    items = [*flow(), *(book(ts, last_version=v) for ts, v in versions)]
    _, field = feed([*items, trade(2_900)])
    assert (field.liquidity.previous_version, field.liquidity.version) == (2, 3)


@pytest.mark.parametrize("unknown", ["trade", "book"])
def test_reception_inconnue_descriptif_seulement(unknown):
    lost = {"received_ms": None}
    books = [book(ts, **(lost if unknown == "book" else {})) for ts in (2_700, 2_800)]
    last = trade(2_900, conversion="OK", **(lost if unknown == "trade" else {}))
    _, field = feed([*flow(n=27), *books, last])
    assert field.assessment["causality"] == "NOT_ATTESTED"
    assert field.assessment["scientific"] == "DESCRIPTIVE_ONLY"
    assert field.assessment["reasons"] == []


@pytest.mark.parametrize("session, kept", [("B", True), ("A", False)])
def test_rupture_d_une_autre_session_sans_effet(session, kept):
    items = [*flow(session_id="A")]
    items += [book(ts, session_id="A") for ts in (2_700, 2_800)]
    items.append(replace(fact(2_850, "BOOK_BROKEN"), session_id=session))
    _, field = feed([*items, trade(2_900, session_id="A")])
    assert (field.liquidity is not None) is kept


def test_mesure_disponible_quand_tout_ce_qui_la_fonde_est_recu():
    tracker = LiquidityTracker()
    tracker.on_trade(trade(50, received_ms=H + 900))
    assert tracker.on_book(book(100)) is None
    assert tracker.on_book(book(200)).available_ms == H + 900


@pytest.mark.parametrize("field", ["symbol", "exchange", "session_id", "quote"])
def test_deux_carnets_de_marches_differents_sans_difference(field):
    tracker = LiquidityTracker()
    assert tracker.on_book(book(100)) is None
    assert tracker.on_book(replace(book(200), **{field: "AUTRE"})) is None
    assert tracker.on_book(replace(book(300), **{field: "AUTRE"})) is not None
