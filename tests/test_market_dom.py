"""EX-MKT-18 : DOM + Tape calculé à la lecture de l'historique continu, sans réseau."""

import json
from pathlib import Path

import pytest

from observability.market_books import record
from observability.operator_api import market_dom_reader as dom

NOW = 1_798_326_600_000  # dix minutes après l'heure
HOUR = NOW // record.HOUR_MS * record.HOUR_MS
VENUES = ("MEXC", "OKX", "BITGET", "GATE", "KUCOIN", "HTX")


def book(at, venue="OKX", first=100, buy=None, sell=None, bid=110.0, ask=110.5, push=0):
    """Tranches de 1 : achats de 100 à 109, ventes de 110 à 119 (dans ]110, 120])."""
    buy = [10] * 10 + [0] * 10 if buy is None else buy
    sell = [0] * 10 + [10] * 10 if sell is None else sell
    return ["b", at, venue, at - 50, bid, 1000, ask, 3000, push, 4, first, buy, sell]


@pytest.fixture()
def place(tmp_path, monkeypatch):
    dom._tails.clear()
    live = tmp_path / "live"
    live.mkdir()
    (tmp_path / "carnets").mkdir()
    journal = record.Journal(tmp_path / "carnets" / "BTC_USDT", {"symbol": "BTC_USDT", "unit": 1.0, "slices": 40})
    monkeypatch.setenv(dom.ROOT_ENV, str(tmp_path))
    monkeypatch.setenv(dom.LIVE_ENV, str(live))

    def state(at=NOW, off=(), full=False):
        doc = {"schema": "market-books-state/1", "written_ms": at, "disk_full": full, "venues": {v: {"connected": v not in off} for v in VENUES}}
        (live / "etat.json").write_text(json.dumps(doc))

    state()
    journal.state = state
    return journal


def ask(now=NOW, **params):
    return dom.read({"symbol": "BTC_USDT", **params}, now)


def by_rank(rows):
    return {row["rank"]: row for row in rows}


def test_one_venue_shows_real_prices_and_unread_rows_are_not_zero(place):
    place.write(NOW - 500, [book(NOW - 500)])
    doc = ask(source="OKX")
    # Une vente est rangée au bord haut de sa tranche, un achat au bord bas.
    assert [row["price"] for row in doc["asks"][:2]] == [111, 112] and [row["price"] for row in doc["bids"][:2]] == [110, 109]
    assert doc["asks"][0]["usdt"] == 10 and doc["bids"][1]["usdt"] == 10
    assert doc["bids"][0]["usdt"] == 0  # tranche lue, sans ordre
    far = doc["asks"][10]
    assert far["price"] == 121 and far["usdt"] is None and far["partial"] and far["total_partial"] and far["total"] == 100
    assert doc["balance"] == {"buy_pct": pytest.approx(100 * 90 / 190), "reach": 10}
    assert doc["measures"]["spread_bp"] == pytest.approx(0.5 / 110.25 * 1e4)
    assert doc["measures"]["micro_bp"] < 0  # plus de ventes que d'achats au meilleur prix
    assert doc["missing"] == [] and doc["late"] is False


def test_grouping_keeps_the_amounts(place):
    place.write(NOW - 500, [book(NOW - 500)])
    doc = ask(source="OKX", step="5")
    assert [(row["price"], row["usdt"]) for row in doc["asks"][:3]] == [(115, 50), (120, 50), (125, None)]
    assert [(row["price"], row["usdt"]) for row in doc["bids"][:3]] == [(110, 0), (105, 50), (100, 50)]


def test_all_venues_are_aligned_on_their_own_middle(place):
    # KuCoin cote 50 plus haut : additionner les prix bruts mélangerait ses achats aux ventes des autres.
    place.write(NOW - 500, [book(NOW - 500), book(NOW - 500, "KUCOIN", first=150, bid=160.0, ask=160.5)])
    doc = ask()
    assert doc["aligned"] and doc["asks"][0]["price"] == 1 and doc["bids"][0]["price"] == -1
    assert [row["usdt"] for row in doc["asks"][:3]] == [20, 20, 20]
    # Un cumul ne contient que des ordres vraiment à cette distance.
    assert [row["usdt"] for row in doc["bids"][:3]] == [0, 20, 20]
    assert set(doc["missing"]) == {"MEXC", "BITGET", "GATE", "HTX"}


def test_an_old_book_is_missing_not_current(place):
    place.write(NOW - 500, [book(NOW - dom.FRESH_MS - 1), book(NOW - 500, "GATE")])
    doc = ask()
    assert "OKX" in doc["missing"] and "GATE" not in doc["missing"]
    assert ask(source="OKX")["asks"] == [] and ask(source="OKX")["measures"]["spread_bp"] is None


def wall_books(times, size, rest=10):
    return [book(at, sell=[0] * 10 + [10, 10, amount] + [10] * 7) for at, amount in zip(times, size)]


@pytest.mark.parametrize("traded, fate", [(0, "withdrawn"), (90, "executed"), (30, "mixed")])
def test_a_wall_lives_then_is_executed_or_withdrawn(place, traded, fate):
    times = [NOW - 4000 + 1000 * i for i in range(4)]
    fills = [["t", times[3] - 200, "OKX", 112.6, traded, 1, 1]] if traded else []
    # Un achat à 112,6 consomme la ligne 113, celle du mur.
    place.write(NOW - 500, [*wall_books(times, [100, 110, 100, 0]), *fills])
    doc = ask(source="OKX")
    [gone] = doc["walls_gone"]
    assert (gone["side"], gone["price"], gone["usdt"], gone["fate"], gone["lasted_ms"]) == ("sell", 113, 110, fate, 3000)
    assert gone["least"]  # déjà là au premier relevé : durée minimale
    assert not any(row["wall"] for row in doc["asks"])


def test_a_standing_wall_has_an_age_and_a_cut_forgets_it(place):
    times = [NOW - 3000, NOW - 2000, NOW - 1000]
    place.write(NOW - 500, wall_books(times, [10, 100, 100]))
    row = by_rank(ask(source="OKX")["asks"])[113]
    assert row["wall"] and row["wall_ms"] == 2000 and not row["wall_least"]
    dom._tails.clear()
    (Path(place.folder) / f"{HOUR}.jsonl").unlink()
    place.close()
    place.write(NOW - 500, wall_books([NOW - 20_000, NOW - 19_000, NOW - 1000], [100, 100, 10]))
    assert ask(source="OKX")["walls_gone"] == []  # carnet coupé : sort inconnu, rien n'est affirmé


def test_tape_merges_one_order_and_filters_by_size(place):
    fills = [["t", NOW - 900, "OKX", 110.5, 5, 1, 1], ["t", NOW - 900, "OKX", 110.6, 7, 1, 2], ["t", NOW - 900, "OKX", 110.0, 4, 0, 1]]
    fills += [["t", NOW - 30_000 + i, "GATE", 110.5, 1, 1, 1] for i in range(20)]
    place.write(NOW - 500, [book(NOW - 500), *fills])
    doc = ask()
    assert len(doc["orders"]) == 22 and doc["measures"]["bought_60s"] == 32 and doc["measures"]["sold_60s"] == 4
    assert sorted((row["usdt"], row["count"]) for row in ask(size="huge")["orders"]) == [(4, 1), (12, 3)]
    assert doc["measures"]["orders_per_s"] == 0.2
    one = ask(source="OKX")
    assert len(one["orders"]) == 2 and by_rank(one["asks"])[111]["bought"] == 12 and by_rank(one["bids"])[110]["sold"] == 4


def test_a_cut_of_the_trades_makes_minimums(place):
    place.write(NOW - 500, [book(NOW - 500), ["x", NOW - 30_000, "GATE", "transactions", "coupure"], ["o", NOW - 20_000, "GATE", "transactions"]])
    place.state(off=("HTX",))
    assert ask()["trades_partial"] == ["GATE", "HTX"]
    assert ask(source="OKX")["trades_partial"] == []


def test_the_newer_lines_give_the_same_answer(place):
    fill = ["t", NOW - 900, "OKX", 110.5, 5, 1, 1]
    place.write(NOW - 500, [book(NOW - 500), fill])
    first = ask(source="OKX")
    dom._tails.clear()
    place.close()
    (Path(place.folder) / f"{HOUR}.jsonl").unlink()
    more = [["m", NOW - 600, "OKX", "carnet", "relevé sauté", 3], ["c", NOW - 600, "OKX", -20, 40]]
    place.write(NOW - 500, [[*book(NOW - 500), NOW - 510], [*fill, NOW - 800, "7", None], *more])
    assert ask(source="OKX") == first


def test_a_book_read_late_is_missing_and_its_trades_are_minimums(place):
    late = book(NOW - 500)
    late[3] = NOW - 33_000
    place.write(NOW - 500, [late, book(NOW - 500, "GATE")])
    doc = ask()
    assert "OKX" in doc["missing"] and doc["trades_partial"] == ["OKX"] and "GATE" not in doc["missing"]


def test_only_new_lines_are_read_and_a_cut_line_waits(place):
    place.write(NOW - 500, [book(NOW - 500, push=7)])
    path = Path(place.folder) / f"{HOUR}.jsonl"
    assert ask(source="OKX")["measures"]["pressure_10s"] == 7
    line = json.dumps(book(NOW + 500, push=5)).encode() + b"\n"
    with path.open("ab") as stream:
        stream.write(line[:40])
    assert ask(NOW + 600, source="OKX")["measures"]["pressure_10s"] == 7
    with path.open("ab") as stream:
        stream.write(line[40:])
    assert ask(NOW + 700, source="OKX")["measures"]["pressure_10s"] == 12
    # Même réponse en relisant tout.
    first = ask(NOW + 700, source="OKX")
    dom._tails.clear()
    assert ask(NOW + 700, source="OKX") == first


def test_the_window_crosses_the_hour(place):
    place.write(HOUR - 1000, [book(HOUR - 1000)])
    place.write(HOUR + 500, [book(HOUR + 500)])
    place.state(HOUR + 900)
    ask(HOUR + 900)
    [tail] = dom._tails.values()
    assert [row[1] for row in tail.books["OKX"]] == [HOUR - 1000, HOUR + 500]


def test_refusals(place, monkeypatch, tmp_path):
    def code(**params):
        with pytest.raises(dom.DomUnavailable) as caught:
            ask(**params)
        return caught.value.code, caught.value.status

    assert code() == ("TAPE_DOM_EMPTY", 503)
    place.write(NOW - 500, [book(NOW - 500)])
    assert code(symbol="XRP_USDT") == ("TAPE_DOM_NOT_READ", 404)
    for bad in ({"symbol": "../x"}, {"source": "BINANCE"}, {"step": "3"}, {"size": "x"}, {"autre": "1"}):
        assert code(**bad) == ("TAPE_BAD_REQUEST", 400)
    place.state(at=NOW - dom.LATE_MS - 1)
    assert ask()["late"] is True
    place.state(at=NOW, full=True)
    assert ask()["late"] is True  # disque plein : plus rien n'est écrit
    place.state(at=NOW + dom.CLOCK_MS + 1)
    assert code() == ("TAPE_INVALID", 503)
    monkeypatch.delenv(dom.ROOT_ENV)
    assert code() == ("TAPE_DOM_NOT_INSTALLED", 503)


def test_the_route_is_get_only_and_the_switch_sets_its_folders(place, monkeypatch):
    from fastapi.testclient import TestClient

    from observability.operator_api import app as api

    monkeypatch.setattr(api.time, "time_ns", lambda: NOW * 1_000_000)
    place.write(NOW - 500, [book(NOW - 500)])
    client, url = TestClient(api.app), "/api/operator/v1/market/tape/dom"
    answer = client.get(url, params={"symbol": "BTC_USDT"})
    assert answer.status_code == 200 and answer.json()["schema"] == "market-tape-dom/1"
    assert client.post(url).status_code == 405
    assert client.get(url, params={"symbol": "XRP_USDT"}).json() == {"error_code": "TAPE_DOM_NOT_READ"}
    switch = Path("deploy/market_radar/bascule.sh").read_text(encoding="utf-8")
    for text in ("BOOKS=/var/lib/cat-market-books", "OPERATOR_MARKET_BOOKS_DIR=$BOOKS", "OPERATOR_MARKET_BOOKS_LIVE_DIR=$BOOKS_LIVE"):
        assert text in switch
