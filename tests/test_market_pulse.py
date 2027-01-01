"""MKT-PULSE-01 : calcul, trous, bases, cache et route. Sans réseau."""

import json
import os
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observability.market_pulse import index as pulse
from observability.operator_api import app as api_app
from observability.operator_api import market_pulse_reader as reader
from observability.scanner_radar import bars

DAY = pulse.DAY_S
MONDAY = 1_798_416_000  # 2026-12-28 00:00 UTC
NOW = MONDAY + 4 * DAY + 18 * 3600 + 130  # vendredi 1er janvier 2027, 18:02:10 UTC
URL = "/api/operator/v1/market/pulse"


def price(k: int, at: int) -> D:
    """Clôture reproductible de la minute ouverte à ``at``."""
    n = at // 60
    return D(100 * (k + 1)) + D((n * (k + 3)) % 17) / 10


def amount(k: int, at: int) -> D:
    return D((at // 60 * 7 + k) % 23 + 1) * 1000


def row(k: int, at: int) -> tuple:
    o, c = price(k, at - 60), price(k, at)
    return (o, max(o, c), min(o, c), c, amount(k, at))


def write(folder, k: int, item, now: int, lost=(), changed=None, at=None, **other) -> None:
    minutes = {m: row(k, m) for m in range(bars.covered_from(now * 1000), now, 60) if m not in lost}
    minutes.update(changed or {})
    first = now // 900 * 900 - 950 * 900
    quarters = bars.aggregate({m: row(k, m) for m in range(first, now // 900 * 900, 60)}, 60, 900, now * 1000)
    for quarter in {m // 900 * 900 for m in (*lost, *(changed or {}))}:
        quarters.pop(quarter, None)
    doc = bars.document(item.symbol, item.venue, item.contract, minutes, quarters, now * 1000, True)
    path = Path(folder) / f"{item.symbol}.json"
    path.with_suffix(".tmp").write_text(json.dumps({**doc, **other}))
    written = (now + 3 if at is None else at) * 1_000_000_000
    os.utime(path.with_suffix(".tmp"), ns=(written, written))
    os.replace(path.with_suffix(".tmp"), path)


@pytest.fixture
def folder(tmp_path):
    for k, item in enumerate(pulse.BASKET.instruments):
        write(tmp_path, k, item, NOW)
    return tmp_path


def served(folder, interval="15m", mode="equal", now=NOW, engine=None):
    engine = engine or reader.Engine(folder)
    engine.refresh(now * 1000)
    return engine.document(interval, mode, now * 1000)


def test_index_is_the_weighted_sum_of_normalised_prices(folder):
    doc = served(folder)
    last, assets = doc["bars"][-1], doc["basket"]["instruments"]
    assert doc["decision_allowed"] is False and last["state"] == "COMPLETE" and last["usable"] == 8
    assert (last["start_ms"], last["end_ms"]) == ((NOW // 900 - 1) * 900_000, NOW // 900 * 900_000)
    start, end = last["start_ms"] // 1000, last["end_ms"] // 1000

    def at(t):
        return sum(D(100) / 8 * price(k, t - 60) / price(k, MONDAY - 60) for k in range(8))

    levels = [at(t) for t in range(start, end + 1, 60)]
    assert len(levels) == 16
    assert last["ohlc"] == pytest.approx([float(v) for v in (levels[0], max(levels), min(levels), levels[-1])], abs=1e-9)
    assert sum(last["contributions_pts"]) == pytest.approx(last["ohlc"][3] - last["ohlc"][0], abs=1e-9)
    volumes = [sum(amount(k, t) for t in range(start, end, 60)) for k in range(8)]
    assert last["volume_usdt"] == float(sum(volumes))
    assert last["top3_share_pct"] == pytest.approx(float(100 * sum(sorted(volumes)[-3:]) / sum(volumes)), abs=1e-5)
    assert last["up"] + last["down"] + last["flat"] == 8 and len(assets) == 8


def test_volume_weights_come_from_the_day_before_the_anchor(folder):
    base = served(folder, mode="volume")["basket"]["bases"][-1]
    day = [sum(amount(k, t) for t in range(MONDAY - DAY, MONDAY, 60)) for k in range(8)]
    assert base["at_ms"] == MONDAY * 1000 and base["retrospective"] is True
    assert base["weights"] == pytest.approx([float(v / sum(day)) for v in day], abs=1e-9)
    assert sum(base["weights"]) == pytest.approx(1)


@pytest.mark.parametrize("interval,count", [("1m", 480), ("5m", 288), ("15m", 96), ("30m", 48), ("1h", 24)])
def test_every_interval_ends_on_a_closed_bar(folder, interval, count):
    doc = served(folder, interval)
    step = pulse.STEP_S[interval] * 1000
    assert len(doc["bars"]) == count and doc["end_ms"] % step == 0 and doc["end_ms"] <= NOW * 1000
    assert all(b["start_ms"] - a["start_ms"] == step for a, b in zip(doc["bars"], doc["bars"][1:]))
    for before, after in zip(doc["bars"], doc["bars"][1:]):
        assert before["ohlc"][3] == after["ohlc"][0]  # même base : une clôture est l'ouverture suivante
    if interval == "1m":
        assert all(b["ohlc"][1] == max(b["ohlc"][0], b["ohlc"][3]) for b in doc["bars"])


def test_a_missing_minute_breaks_the_index_and_is_never_zero(folder):
    hole = NOW // 900 * 900 - 1800 + 300
    write(folder, 2, pulse.BASKET.instruments[2], NOW, lost={hole})
    rows = served(folder)["bars"]
    broken = rows[-2]
    assert broken["state"] == "INCOMPLETE" and broken["ohlc"] is None and broken["volume_usdt"] is None
    assert broken["volume_read_usdt"] > 0 and broken["top3_share_pct"] is None and broken["top3"] == []
    assert broken["reasons"] == {"SOL": "MINUTE_MISSING"} and broken["usable"] == 7
    assert broken["contributions_pts"][2] is not None  # ses deux bornes sont connues
    assert rows[-3]["state"] == rows[-1]["state"] == "COMPLETE"


def test_a_missing_bound_leaves_direction_and_leader_unknown(folder):
    write(folder, 2, pulse.BASKET.instruments[2], NOW, lost={NOW // 900 * 900 - 60})
    last = served(folder)["bars"][-1]
    assert last["contributions_pts"][2] is None and last["unknown"] == 1 and last["leader"] is None
    assert last["ohlc"] is None


def test_an_absent_source_is_named_not_replaced(folder):
    (folder / "ADA_USDT.json").unlink()
    write(folder, 5, replace(pulse.BASKET.instruments[5], venue="OKX", contract="XRP-USDT-SWAP"), NOW)
    doc = served(folder)
    faults = {item["asset"]: item["fault"] for item in doc["sources"]}
    assert faults["ADA"] == "FILE_MISSING" and faults["XRP"] == "SOURCE_CHANGED" and doc["late"] is True
    last = doc["bars"][-1]
    assert last["ohlc"] is None and last["usable"] == 6 and last["contributions_pts"][0] is None
    assert doc["basket"]["bases"][-1]["missing"] == {"ADA": "ANCHOR_MISSING", "XRP": "ANCHOR_MISSING"}
    assert last["reasons"] == {"ADA": "FILE_MISSING", "XRP": "SOURCE_CHANGED"}


def test_zero_volume_is_a_real_zero_and_has_no_share():
    assets = ("A", "B")
    closes = {a: {at: (D(10), D(0)) for at in range(-60, 900, 60)} for a in assets}
    base = pulse.base_of(assets, 0, "equal", {a: D(10) for a in assets}, {})
    found = pulse.bar(base, assets, closes, 0, 900, {})
    assert found["volume"] == 0 and found["top3_share"] is None and found["flat"] == 2
    assert pulse.leader(found["contributions"]) is None  # personne n'a bougé
    unknown = pulse.base_of(assets, 0, "volume", {a: D(10) for a in assets}, {a: D(0) for a in assets})
    assert not unknown.usable and pulse.bar(unknown, assets, closes, 0, 900, {})["ohlc"] is None


def test_base_changes_on_monday_and_is_marked(tmp_path):
    now = MONDAY + 2 * 3600 + 130
    for k, item in enumerate(pulse.BASKET.instruments):
        write(tmp_path, k, item, now)
    doc = served(tmp_path, now=now)
    at = [b["start_ms"] for b in doc["bars"]].index(MONDAY * 1000)
    before, first = doc["bars"][at - 1], doc["bars"][at]
    assert before["base_ms"] == (MONDAY - 7 * DAY) * 1000 and first["base_ms"] == MONDAY * 1000
    assert first["ohlc"][0] == 100 and before["ohlc"][3] != 100
    assert [b["at_ms"] for b in doc["basket"]["bases"]] == [before["base_ms"], first["base_ms"]]


def test_anchor_is_always_monday_utc():
    assert pulse.anchor_of(MONDAY) == MONDAY and pulse.anchor_of(MONDAY - 1) == MONDAY - 7 * DAY
    assert pulse.anchor_of(1_798_804_800) == MONDAY  # passage d'année : même semaine


def test_only_new_minutes_are_computed_and_shared(folder):
    engine = reader.Engine(folder)
    served(folder, engine=engine)
    assert engine.stats == {"files_read": 8, "bars_computed": 96}
    served(folder, now=NOW + 6, engine=engine)
    assert engine.stats == {"files_read": 8, "bars_computed": 96}  # rien de neuf : rien de relu, rien de refait
    later = NOW + 900
    for k, item in enumerate(pulse.BASKET.instruments):
        write(folder, k, item, later)
    doc = served(folder, now=later, engine=engine)
    assert engine.stats == {"files_read": 16, "bars_computed": 97}
    assert [item["observed_at_start"] for item in doc["bars"][-2:]] == [True, False]
    assert doc["bars"][-1]["first_observed_ms"] == later * 1000


TIMES = ("collector_read_ms", "published_ms", "first_observed_ms", "observed_at_start", "corrected_ms")


def times(item):
    return tuple(item[name] for name in TIMES)


def publish(folder, now, at=None, changed=None):
    """Une passe du collecteur : lecture à ``now``, fichier écrit à ``at`` ; ``changed`` ne vise que BTC."""
    for k, item in enumerate(pulse.BASKET.instruments):
        write(folder, k, item, now, at=at, changed=changed if k == 0 else None)


def test_a_file_already_there_is_never_dated_before_the_server_read_it(folder):
    """Le collecteur a lu et publié bien avant : le serveur ne s'attribue pas cette avance."""
    doc = served(folder, now=NOW + 200)
    assert {times(item) for item in doc["bars"]} == {(NOW * 1000, (NOW + 3) * 1000, (NOW + 200) * 1000, True, None)}
    assert {(s["collector_read_ms"], s["published_ms"], s["observed_ms"]) for s in doc["sources"]} == {
        (NOW * 1000, (NOW + 3) * 1000, (NOW + 200) * 1000)
    }


def test_a_delay_between_collector_publication_and_server_stays_visible(tmp_path):
    """Base et bougie arrivent après le démarrage : les quatre heures restent distinctes malgré les retards."""
    start = MONDAY - 600
    publish(tmp_path, start)
    engine = reader.Engine(tmp_path)
    served(tmp_path, now=start + 10, engine=engine)
    edge = MONDAY + 900
    publish(tmp_path, edge + 30, at=edge + 75)  # 45 s d'écriture
    last = served(tmp_path, now=edge + 200, engine=engine)["bars"][-1]  # 125 s avant que le serveur ne regarde
    assert last["end_ms"] == edge * 1000
    assert times(last) == ((edge + 30) * 1000, (edge + 75) * 1000, (edge + 200) * 1000, False, None)
    publish(tmp_path, edge + 240)
    again = served(tmp_path, now=edge + 300, engine=engine)["bars"][-1]
    assert times(again) == times(last)  # republiée sans changement : la première observation ne bouge pas


def test_a_restart_forgets_what_the_previous_process_saw(folder):
    engine = reader.Engine(folder)
    first = served(folder, now=NOW + 10, engine=engine)["bars"][-1]
    after = served(folder, now=NOW + 180, engine=reader.Engine(folder))["bars"][-1]
    assert after["ohlc"] == first["ohlc"] and after["observed_at_start"] is True
    assert after["first_observed_ms"] == (NOW + 180) * 1000 > first["first_observed_ms"]


def test_a_correction_is_dated_when_seen_and_keeps_the_first_observation(folder):
    engine = reader.Engine(folder)
    before = served(folder, now=NOW + 10, engine=engine)["bars"][-1]
    at, later = NOW // 900 * 900 - 300, NOW + 60
    o, h, low, c, v = row(0, at)
    publish(folder, later, changed={at: (o, h, low, c, v + 1)})
    rows = served(folder, now=later + 90, engine=engine)["bars"]
    assert rows[-1]["volume_usdt"] == before["volume_usdt"] + 1
    assert rows[-1]["corrected_ms"] == (later + 90) * 1000 and times(rows[-1])[:4] == times(before)[:4]
    assert rows[-2]["corrected_ms"] is None
    # Après un redémarrage, l'ancienne valeur n'est plus connue : rien ne permet d'annoncer une correction.
    assert served(folder, now=later + 120)["bars"][-1]["corrected_ms"] is None


def test_a_corrected_base_price_rebuilds_and_dates_every_bar_that_uses_it(folder):
    engine = reader.Engine(folder)
    before = served(folder, now=NOW + 10, engine=engine)["bars"]
    path = folder / "BTC_USDT.json"
    doc = json.loads(path.read_text())
    for item in doc["series"]["15m"]:
        if item[0] == (MONDAY - 900) * 1000:
            item[2] = item[4] = str(D(item[2]) * 2)
    path.write_text(json.dumps(doc))
    os.utime(path, ns=((NOW + 20) * 10**9,) * 2)
    after = served(folder, now=NOW + 60, engine=engine)
    assert after["bars"][-1]["ohlc"][3] < before[-1]["ohlc"][3]
    assert {item["corrected_ms"] for item in after["bars"] if item["base_ms"] == MONDAY * 1000} == {(NOW + 60) * 1000}


@pytest.mark.parametrize("written", [NOW - 60, NOW + 500])
def test_an_impossible_publication_time_is_unknown(folder, written):
    """Fichier copié : son heure précède la lecture du collecteur, ou suit celle du serveur."""
    publish(folder, NOW, at=written)
    last = served(folder, now=NOW + 200)["bars"][-1]
    assert last["published_ms"] is None and last["first_observed_ms"] == (NOW + 200) * 1000


def test_an_incomplete_bar_has_no_observation_time(folder):
    write(folder, 2, pulse.BASKET.instruments[2], NOW, lost={NOW // 900 * 900 - 300})
    assert times(served(folder)["bars"][-1]) == (None,) * 5


def test_the_observation_is_dated_after_the_file_is_read(folder):
    """Une lecture lente ne donne pas l'heure de la demande."""
    ticks = iter(range((NOW + 100) * 1000, (NOW + 200) * 1000, 1000))
    engine = reader.Engine(folder)
    engine.refresh(NOW * 1000, lambda: next(ticks))
    last = engine.document("15m", "equal", (NOW + 120) * 1000)["bars"][-1]
    assert last["first_observed_ms"] == (NOW + 107) * 1000  # la huitième source, lue en dernier


def test_an_older_publication_changes_nothing(folder):
    engine = reader.Engine(folder)
    first = served(folder, engine=engine)
    write(folder, 0, pulse.BASKET.instruments[0], NOW - 120)
    second = served(folder, now=NOW + 10, engine=engine)
    assert second["bars"] == first["bars"]


def test_the_newest_bar_waits_for_slow_sources_then_says_it(folder):
    edge = NOW // 900 * 900 + 900
    for k, item in enumerate(pulse.BASKET.instruments):
        write(folder, k, item, edge - 20 if k == 3 else edge + 30)
    engine = reader.Engine(folder)
    assert served(folder, now=edge + 40, engine=engine)["end_ms"] == (edge - 900) * 1000
    doc = served(folder, now=edge + 250, engine=engine)
    assert doc["end_ms"] == edge * 1000 and doc["bars"][-1]["reasons"] == {"DOGE": "LATE"} and doc["late"] is True


def test_route(folder, monkeypatch):
    client = TestClient(api_app.app)
    monkeypatch.delenv(reader.PATH_ENV, raising=False)
    assert client.get(URL).json() == {"error_code": "PULSE_NOT_CONFIGURED"}
    monkeypatch.setenv(reader.PATH_ENV, str(folder))
    monkeypatch.setattr(reader.time, "time_ns", lambda: NOW * 1_000_000_000)
    answer = client.get(URL, params={"interval": "30m", "weights": "volume"})
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    assert answer.json()["interval"] == "30m" and answer.json()["weights"] == "volume"
    assert client.get(URL, params={"interval": "4h"}).status_code == 400
    assert client.post(URL).status_code == 405
    monkeypatch.setattr(reader.time, "time_ns", lambda: (NOW + 3 * 3600) * 1_000_000_000)
    assert client.get(URL).json() == {"error_code": "PULSE_TOO_OLD"}


def test_an_agent_can_read_the_published_example():
    """L'exemple du contrat se lit sans connaître l'écran, et ne donne aucun droit de décision."""
    doc = json.loads(Path("docs/contracts/examples/market_pulse_1.json").read_text(encoding="utf-8"))
    assert doc["schema"] == pulse.SCHEMA and doc["decision_allowed"] is False
    names = doc["basket"]["instruments"]
    for item in doc["bars"]:
        assert len(item["contributions_pts"]) == len(names)
        if item["state"] == "COMPLETE":
            assert sum(item["contributions_pts"]) == pytest.approx(item["ohlc"][3] - item["ohlc"][0], abs=1e-8)
            points = dict(zip(names, item["contributions_pts"]))
            assert item["leader"] == max(points, key=lambda name: abs(points[name]))
        else:
            assert item["reasons"]
