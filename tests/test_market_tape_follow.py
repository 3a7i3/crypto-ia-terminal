"""EX-MKT-15 : la lecture des transactions suit les premières cryptos du Radar, sans réseau."""

import json
from decimal import Decimal as D

import pytest

from observability.market_tape import cells, collect, follow, sources
from observability.scanner_radar.venues import Listing

DAY = 1_798_156_800_000  # minuit UTC
HOUR = DAY + 10 * cells.HOUR_MS
MIN = cells.MINUTE_MS
BTC = Listing("BTC_USDT", "BTC", D(1), D("0.001"))


def trade(key, at, price=100.0, usdt=10.0, buy=True):
    return sources.Trade(str(key), at, price, usdt, buy)


@pytest.fixture
def folders(tmp_path):
    state, live = tmp_path / "state", tmp_path / "live"
    state.mkdir()
    live.mkdir()
    return state, live


QUARTER = 15 * MIN


def ranking(end, *assets, multiple=5.0):
    rows = [{"symbol": f"{name}_USDT", "rank": i + 1, "multiple": multiple} for i, name in enumerate(assets)]
    return {"window": {"end_ms": end}, "rows": [*rows, {"symbol": "CALME_USDT", "rank": None, "multiple": None}]}


def test_followed_enter_from_the_top_and_leave_an_hour_later():
    held = follow.update({}, ranking(HOUR, "AAA", "BTC", "BBB"), ("BTC",), HOUR + MIN)
    assert {name: row["rank"] for name, row in held.items()} == {"AAA": 1, "BBB": 3}
    assert follow.update(held, ranking(HOUR, "CCC"), (), HOUR + 2 * MIN) is held  # même quart d'heure
    for i in range(1, 4):
        held = follow.update(held, ranking(HOUR + i * QUARTER, "BBB"), (), HOUR + i * QUARTER + MIN)
        assert set(held) == {"AAA", "BBB"}
    since = held["BBB"]["since_ms"]
    held = follow.update(held, ranking(HOUR + 4 * QUARTER, "BBB"), (), HOUR + 4 * QUARTER + MIN)
    assert set(held) == {"BBB"} and held["BBB"]["since_ms"] == since == HOUR + MIN


def test_followed_ignore_a_calm_an_old_or_a_low_ranking_and_stay_bounded():
    assert follow.update({}, ranking(HOUR, "AAA", multiple=1.9), (), HOUR) == {}
    assert follow.update({}, ranking(HOUR, "AAA"), (), HOUR + follow.OLD_MS + 1) == {}
    assert len(follow.update({}, ranking(HOUR, *(f"A{i}" for i in range(20))), (), HOUR)) == follow.TOP
    many = {f"O{i}": {"since_ms": HOUR, "seen_ms": HOUR - i, "rank": 1, "window_ms": HOUR} for i in range(follow.MOST)}
    held = follow.update(many, ranking(HOUR + QUARTER, "NEW"), (), HOUR + QUARTER)
    assert len(held) == follow.MOST and "NEW" in held and f"O{follow.MOST - 1}" not in held


def test_a_followed_asset_comes_and_goes_without_losing_its_hours(folders, monkeypatch):
    now, radar = HOUR + 30 * MIN, folders[0] / "radar.json"
    monkeypatch.setattr(collect, "now_ms", lambda: now)
    tape = collect.Tape(*folders, assets=("BTC",), radar=radar)
    tape._listings["OKX"] = {"BTC": BTC, "AAA": Listing("AAA-USDT-SWAP", "AAA", D(1), D(1))}
    tape.read_radar()
    assert tape.radar_error and list(tape.books) == ["BTC"]
    radar.write_text(json.dumps(ranking(HOUR + 15 * MIN, "AAA")))
    tape.read_radar()
    feeds = tape.feeds("OKX", {})
    assert set(feeds) == {"BTC", "AAA"} and tape.radar_error is None
    assert tape.status["OKX"]["contracts"]["AAA_USDT"] == "AAA-USDT-SWAP"
    # À l'entrée, l'heure d'avant est gardée si l'exchange la rend.
    book = tape.books["AAA"]
    book.take(feeds["AAA"], [trade(1, HOUR - 10 * MIN), trade(2, HOUR + 5 * MIN)], False, now)
    assert sorted(book.hours) == [HOUR - cells.HOUR_MS, HOUR]
    tape.flush()
    # Un autre exchange rend son passé plus tard : l'heure déjà écrite garde les deux.
    book.take(collect.Feed("GATE", BTC, book), [trade(3, HOUR - 5 * MIN)], False, now)
    tape.flush()
    before = json.loads((folders[0] / "heures" / "AAA_USDT" / f"{HOUR - cells.HOUR_MS}.json").read_text())
    assert set(before["venues"]) == {"OKX", "GATE"}
    now += 5 * MIN
    book.changed = True
    tape.flush()
    assert list(book.hours) == [HOUR]
    state = json.loads((folders[1] / "etat.json").read_text())
    assert state["symbols"] == ["BTC_USDT", "AAA_USDT"] and state["followed"]["AAA_USDT"]["rank"] == 1
    # Un redémarrage reprend la même liste.
    assert list(collect.Tape(*folders, assets=("BTC",), radar=radar).books) == ["BTC", "AAA"]
    now += 70 * MIN
    radar.write_text(json.dumps(ranking(HOUR + 90 * MIN, "BBB")))
    tape.read_radar()
    assert set(tape.books) == {"BTC", "BBB"} and set(tape.feeds("OKX", feeds)) == {"BTC"}
    assert not list(folders[1].glob("*AAA*"))
    assert len(list((folders[0] / "heures" / "AAA_USDT").glob("*.json"))) == 2
    # De retour, la crypto repart d'un lecteur neuf et ne recompte rien.
    now += 15 * MIN
    radar.write_text(json.dumps(ranking(HOUR + 105 * MIN, "AAA")))
    tape.read_radar()
    assert tape.feeds("OKX", feeds)["AAA"] is not feeds["AAA"] and tape.books["AAA"].tick == book.tick


def test_first_reading_goes_back_one_hour_at_most():
    class Pages:
        limit, pages, numbered = 1, 60, False

        def page(self, _client, _item, before):
            key = int(before or 100) - 1
            return [trade(key, HOUR + key * MIN)]

    trades, joined = collect.catch_up(Pages(), None, BTC, set(), HOUR + 95 * MIN)
    assert not joined and [t.key for t in trades] == ["94", "95", "96", "97", "98", "99"]
    assert len(collect.catch_up(Pages(), None, BTC, set(), HOUR)[0]) == collect.BACK_PAGES
    assert len(collect.catch_up(Pages(), None, BTC, set())[0]) == 1
