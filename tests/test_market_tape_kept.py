"""SYS-02-A2 : les textes gardés des carnets et des portefeuilles donnent les octets d'un recalcul complet. Sans réseau."""

import json
import random

import pytest

from observability.market_tape import collect, orders, traders
from observability.market_tape.texts import Texts, encode

HOUR, MIN = 1_798_192_800_000, 60_000


def full(doc):
    """Copie figée de l'écriture d'avant (0e8a490a)."""
    return json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()


def test_only_a_replaced_object_is_written_again(monkeypatch):
    done, texts = [], Texts()
    monkeypatch.setattr("observability.market_tape.texts.encode", lambda value: done.append(value) or encode(value))
    a, b = {"x": 1.5}, [1, None]
    assert texts.of([("a", a), ("b", b)]) == [b'{"x":1.5}', b"[1,null]"] == texts.of([("a", a), ("b", b)]) and len(done) == 2
    assert texts.of([("a", {"x": 1.5}), ("b", [2])]) == [b'{"x":1.5}', b"[2]"] and len(done) == 4
    texts.of([("b", b)])
    assert list(texts.held) == ["b"]  # ce qui est parti est oublié


def test_a_refused_number_keeps_the_previous_texts():
    texts = Texts()
    texts.of([("a", {"x": 1})])
    with pytest.raises(ValueError):
        texts.of([("a", {"x": float("nan")})])
    assert texts.of([("a", {"x": 2})]) == [b'{"x":2}']


@pytest.fixture
def tape(tmp_path, monkeypatch):
    for name in ("state", "live"):
        (tmp_path / name).mkdir()
    clock = [HOUR]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    found = collect.Tape(tmp_path / "state", tmp_path / "live", assets=("BTC", "ETH"))
    found.clock = clock
    return found


def book(rng, at):
    first = rng.randrange(900, 1_100)
    side = [round(rng.uniform(0, 1e6), 2) for _ in range(400)]
    return {"at": at, "first": first, "buy": side, "sell": side[::-1], "bid": 1_100.0, "ask": 1_101.0, "bands": {}}


def test_minute_books_are_the_same_bytes_for_two_hours(tape):
    """Entrée et sortie de la fenêtre, exchange absent, redémarrage, unité changée."""
    rng, live = random.Random(1), tape.live / "carnets-BTC_USDT.json"
    held = tape.orders["BTC"]
    held["unit"] = 1.0
    for minute in range(2 * orders.MINUTES):
        at = tape.clock[0] = HOUR + minute * MIN + 7_000
        held["venues"] = {name: book(rng, at) for name in ("OKX", "GATE", "HTX") if rng.random() < 0.9}
        if minute == 70:
            tape = collect.Tape(tape.state, tape.live, assets=("BTC", "ETH"))
            tape.clock, held["minutes"] = [at], tape.orders["BTC"]["minutes"]
            held = tape.orders["BTC"] = {**held}
        tape.write_orders("BTC", at)
        if held["venues"]:
            head = {"schema": orders.SCHEMA, "symbol": "BTC_USDT", "unit": held["unit"]}
            assert live.read_bytes() == full({**head, "minutes": tape.orders["BTC"]["minutes"]})
    assert len(tape._order_texts["BTC"].held) == len(tape.orders["BTC"]["minutes"]) <= orders.MINUTES


def test_an_asset_that_leaves_takes_its_texts_with_it(tape):
    row = {"since_ms": HOUR, "seen_ms": HOUR, "rank": 1, "window_ms": HOUR}
    tape._follow({"NEW": row})
    tape.orders["NEW"].update(unit=1.0, venues={"OKX": book(random.Random(2), HOUR)})
    tape.write_orders("NEW", HOUR)
    assert "NEW" in tape._order_texts
    tape._follow({})
    assert "NEW" not in tape._order_texts


class Answers:
    """Réponses simulées d'Hyperliquid, différentes à chaque appel."""

    def __init__(self, rng):
        self.rng, self.at = rng, HOUR

    def ask(self, weight, **body):
        rng = self.rng
        if body["type"] == "portfolio":
            curve = [[self.at + n, str(rng.uniform(-1e5, 1e5))] for n in range(5)]
            return [[name, {"pnlHistory": curve, "vlm": "1000.5"}] for name in ("perpWeek", "perpMonth", "perpAllTime")]
        if body["type"] == "frontendOpenOrders":
            return [{"coin": "BTC", "isTrigger": False, "orderType": "Limit", "limitPx": str(rng.uniform(90, 110)), "sz": "3.5", "side": "B", "reduceOnly": False}]
        if body["type"] == "clearinghouseState":
            return {"marginSummary": {"accountValue": "1000", "totalNtlPos": "100000"}, "assetPositions": [
                {"position": {"coin": "BTC", "szi": str(rng.choice([-1, 1]) * rng.uniform(900, 1_100)), "entryPx": "99", "positionValue": "100000", "unrealizedPnl": "5",
                              "liquidationPx": str(rng.uniform(80, 120)), "leverage": {"value": 10, "type": "cross"}, "cumFunding": {"sinceOpen": "1"}}}]}  # fmt: skip
        return []

    def charge(self, weight):
        pass


def test_wallets_are_the_same_bytes_through_every_reading(tape):
    rng, found = random.Random(3), tape.traders
    found.info, names = Answers(rng), [f"0x{n:040x}" for n in range(12)]
    found.marks["BTC"] = {"price": 100.0, "max_leverage": 40, "oi_usd": 1e9}
    for turn in range(150):
        at = HOUR + turn * 400_000
        found.prices["BTC"] = rng.uniform(80, 120)
        found.read(rng.choice(names), at)
        rng.choice([found.read_record, found.read_side, found.read_fills])(at)
        with found.lock:
            for name in list(found.accounts):
                found.watch(name, at)
        if turn == 100:
            found.accounts.pop(next(iter(found.accounts)))
        if turn == 120:  # reprise après un arrêt
            found.restore_details(json.loads(found.details_text(at)))
        assert found.details_text(at) == full(found.details(at))
    doc = found.details(at)["accounts"]
    assert {key for row in doc.values() for key in row} == set(traders.DETAILS)
    assert len(found._texts.held) == sum(map(len, doc.values()))
