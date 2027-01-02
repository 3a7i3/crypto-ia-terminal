"""SYS-02-A1 : le texte gardé des minutes donne toujours les octets d'un recalcul complet. Sans réseau."""

import json
import random
import threading
import tracemalloc

import pytest

from observability.market_tape import cells, collect
from observability.market_tape.sources import Trade

DAY = 1_798_156_800_000  # minuit UTC
HOUR = DAY + 10 * cells.HOUR_MS
MIN = cells.MINUTE_MS


def reference(hour):
    """Copie figée de l'écriture d'avant (0e8a490a) : tout est recalculé, sans mémoire."""
    venues = {}
    for name, venue in hour.venues.items():
        minutes = {}
        for key, row in venue["minutes"].items():
            levels = [[at, round(buy, 2), round(sell, 2)] for at, (buy, sell) in sorted(row[5].items())]
            big = [[at, price, round(usdt, 2), side] for at, price, usdt, side in row[6]]
            minutes[key] = [*row[:5], levels, big]
        venues[name] = {"cover": venue["cover"], "minutes": minutes}
    doc = {"schema": cells.SCHEMA, "symbol": hour.symbol, "hour_ms": hour.hour_ms, "tick": hour.tick, "venues": venues}
    return json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()


def trade(key, at, price=100.0, usdt=10.0, buy=True):
    return Trade(str(key), at, price, usdt, buy)


class Bench:
    """Un actif : chaque lecture est suivie d'une comparaison des octets de toutes ses heures."""

    def __init__(self):
        self.book, self.feeds = collect.Book("BTC"), {}

    def take(self, at, trades, venue="OKX", joined=True):
        feed = self.feeds.setdefault(venue, collect.Feed(venue, None, self.book))
        self.book.take(feed, trades, joined, at)
        self.same()

    def same(self):
        with self.book.lock:
            for hour in self.book.hours.values():
                assert hour.text() == reference(hour) == cells.encode(hour.document())

    def minute(self, at, venue="OKX"):
        start = at // cells.HOUR_MS * cells.HOUR_MS
        return json.loads(self.book.hours[start].text())["venues"][venue]["minutes"].get(str((at - start) // MIN))


@pytest.fixture
def bench():
    found = Bench()
    found.take(HOUR + 10 * MIN, [trade(1, HOUR + 9 * MIN), trade(2, HOUR + 10 * MIN - 5, 101.0, 7.0, False)])
    return found


@pytest.fixture
def folders(tmp_path):
    for name in ("state", "live"):
        (tmp_path / name).mkdir()
    return tmp_path / "state", tmp_path / "live"


@pytest.fixture
def tape(folders, monkeypatch):
    clock = [HOUR + 30 * MIN]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    found = collect.Tape(*folders, assets=("BTC",))
    found.clock = clock
    return found


def feed_of(tape, venue="OKX"):
    return collect.Feed(venue, None, tape.books["BTC"])


def recomputed(monkeypatch):
    """Minutes recalculées depuis le dernier relevé."""
    done, real = [], cells.published
    monkeypatch.setattr(cells, "published", lambda row: done.append(1) or real(row))
    return done


# ── Minutes ──────────────────────────────────────────────────────────────────
def test_01_a_new_trade_recomputes_its_minute_only(bench, monkeypatch):
    done = recomputed(monkeypatch)
    hour = bench.book.hours[HOUR]
    feed = bench.feeds["OKX"]
    bench.book.take(feed, [trade(3, HOUR + 10 * MIN + 5)], True, HOUR + 11 * MIN)
    text = hour.text()
    assert len(done) == 1 and text == reference(hour)
    assert hour.text() == text and len(done) == 1  # rien de neuf : rien n'est recalculé


def test_02_a_late_trade_changes_a_closed_minute(bench):
    before = bench.minute(HOUR + 9 * MIN)
    bench.take(HOUR + 20 * MIN, [trade(3, HOUR + 9 * MIN - 1, 90.0, 5.0), trade(4, HOUR + 9 * MIN + 7, 120.0, 5.0)])
    after = bench.minute(HOUR + 9 * MIN)
    assert before[1] == 101.0 and after[1] == 120.0 and after[4] == before[4] + 1
    assert bench.minute(HOUR + 8 * MIN)[2] == 90.0


@pytest.mark.parametrize("change", [
    lambda hour, at: hour.add("OKX", at, 100.0, 3.0, True),
    lambda hour, at: hour.biggest("OKX", at, 100.0, 5e6, True),
    lambda hour, at: hour.covered("OKX", at, at + 5 * MIN),
])  # fmt: skip
def test_every_way_of_changing_an_hour_shows_at_once(bench, change):
    """Les trois seules méthodes qui modifient une heure, chacune seule, juste après une écriture."""
    hour = bench.book.hours[HOUR]
    before = hour.text()
    change(hour, HOUR + 9 * MIN + 30_000)
    assert before != hour.text() == reference(hour)


def test_03_a_duplicate_never_reaches_a_minute(tape):
    feed, rows = feed_of(tape), [trade(1, HOUR + 29 * MIN)]
    feed.remember(rows)

    class Source:
        limit, pages, numbered = 3, 1, False

        def page(self, client, item, before):
            return rows

    fresh, joined = collect.catch_up(Source(), None, None, feed.seen)
    assert (fresh, joined) == ([], True)  # la règle de déduplication, en amont, est inchangée
    tape.books["BTC"].take(feed, rows, False, tape.clock[0])
    hour = tape.books["BTC"].hours[HOUR]
    text = hour.text()
    tape.books["BTC"].take(feed, fresh, joined, tape.clock[0] + 5_000)
    assert json.loads(hour.text())["venues"]["OKX"]["minutes"] == json.loads(text)["venues"]["OKX"]["minutes"]
    assert hour.text() == reference(hour)


def test_04_a_correction_backwards_moves_the_opening_and_the_largest(bench):
    """Le collecteur n'efface jamais : une correction est une transaction plus ancienne, reçue plus tard."""
    at = HOUR + 9 * MIN
    bench.take(HOUR + 12 * MIN, [trade(3, at + 100, 100.0, 1_000.0)])
    bench.take(HOUR + 13 * MIN, [trade(4, at + 50, 80.0, 9_000.0, False)])
    row = bench.minute(at)
    assert row[0] == 100.0 and row[2] == 80.0 and [big[2] for big in row[6]] == [9_000.0, 1_000.0, 10.0, 7.0]


def test_05_and_06_cover_is_read_again_every_time(bench, monkeypatch):
    done, hour = recomputed(monkeypatch), bench.book.hours[HOUR]
    hour.text()
    before = len(done)
    bench.book.take(bench.feeds["OKX"], [], True, HOUR + 12 * MIN)  # prolongé, sans transaction
    assert json.loads(hour.text())["venues"]["OKX"]["cover"][-1][1] == HOUR + 12 * MIN - 1_000
    bench.feeds["OKX"] = collect.Feed("OKX", None, bench.book)  # connexion reprise : un trou s'ouvre
    bench.book.take(bench.feeds["OKX"], [], False, HOUR + 15 * MIN)
    bench.book.take(bench.feeds["OKX"], [], True, HOUR + 16 * MIN)
    text = hour.text()
    assert len(json.loads(text)["venues"]["OKX"]["cover"]) == 2 and text == reference(hour)
    assert len(done) == before  # aucune minute n'a changé


@pytest.mark.parametrize("edge", [HOUR + cells.HOUR_MS, DAY + 24 * cells.HOUR_MS])
def test_07_08_and_18_hour_and_day_change_with_a_trade_for_the_hour_before(edge):
    bench = Bench()
    bench.take(edge - 1_000, [trade(1, edge - 2_000)])
    bench.take(edge + 5_000, [trade(2, edge - 500, 99.0), trade(3, edge, 98.0), trade(4, edge + 10, 97.0)])
    assert sorted(bench.book.hours) == [edge - cells.HOUR_MS, edge]
    before = bench.book.hours[edge - cells.HOUR_MS].text()
    bench.take(edge + 40_000, [trade(5, edge - 100, 50.0, 3.0)])  # minute 59 de l'heure d'avant, déjà écrite
    assert bench.book.hours[edge - cells.HOUR_MS].text() != before
    assert bench.minute(edge - 100)[2] == 50.0


def test_11_each_instrument_and_venue_keeps_its_own_text(bench):
    other = Bench()
    other.take(HOUR + 10 * MIN, [trade(1, HOUR + 9 * MIN, 5.0)])
    bench.take(HOUR + 11 * MIN, [trade(1, HOUR + 9 * MIN, 100.0, 77.0)], venue="GATE")
    assert bench.minute(HOUR + 9 * MIN, "GATE") != bench.minute(HOUR + 9 * MIN, "OKX")
    assert other.book.hours[HOUR].texts is not bench.book.hours[HOUR].texts


def test_15_a_lost_or_empty_memory_gives_the_same_bytes(bench):
    hour = bench.book.hours[HOUR]
    text = hour.text()
    hour.texts.clear()
    assert hour.text() == text
    again = cells.Hour.restore(json.loads(text))
    assert again.texts == {} and again.text() == text == reference(again)


def test_16_a_period_without_trades_is_written_and_empty(bench):
    bench.take(HOUR + 11 * MIN, [], venue="GATE")
    bench.take(HOUR + 12 * MIN, [], venue="GATE")
    found = json.loads(bench.book.hours[HOUR].text())["venues"]["GATE"]
    assert found["minutes"] == {}
    empty = cells.Hour("BTC_USDT", HOUR, 0.1)
    assert empty.text() == reference(empty)


@pytest.mark.parametrize("seed", range(6))
def test_17_random_heavy_activity_always_matches(seed):
    """Transactions en désordre, en retard, entre plusieurs exchanges et à cheval sur deux heures."""
    rng, bench, at, key = random.Random(seed), Bench(), HOUR + cells.HOUR_MS - 3 * MIN, 0
    for _ in range(120):
        at += rng.randrange(200, 5_000)
        rows = []
        for _ in range(rng.choice([0, 1, 3, 60])):
            key += 1
            late = rng.choice([0, 0, 0, 70_000, 400_000])
            rows.append(trade(key, at - rng.randrange(1, 4_000) - late, round(rng.uniform(95, 105), 3), rng.uniform(1e-4, 1e6), rng.random() < 0.5))
        if rng.random() < 0.05:
            bench.feeds.clear()
        bench.take(at, sorted(rows, key=lambda row: row.at_ms), rng.choice(["OKX", "GATE", "HTX"]), rng.random() < 0.9)
    for hour in bench.book.hours.values():
        assert len(hour.texts) == sum(len(venue["minutes"]) for venue in hour.venues.values()) <= 60 * len(hour.venues)


# ── Fichiers ─────────────────────────────────────────────────────────────────
def test_09_and_10_restart_and_rebuild_give_the_same_file(tape, folders):
    feed = feed_of(tape)
    tape.books["BTC"].take(feed, [trade(1, HOUR + 28 * MIN), trade(2, HOUR + 29 * MIN, 101.123, 3.456)], True, tape.clock[0])
    tape.flush()
    live = folders[1] / f"BTC_USDT.{HOUR}.json"
    raw = live.read_bytes()
    tape.flush(everything=True)  # arrêt propre
    assert (folders[0] / "heures" / "BTC_USDT" / f"{HOUR}.json").read_bytes() == raw == live.read_bytes()
    again = collect.Tape(*folders, assets=("BTC",))
    again.flush(everything=True)
    assert live.read_bytes() == raw
    live.unlink()  # mémoire vive perdue : le disque suffit
    again = collect.Tape(*folders, assets=("BTC",))
    again.books["BTC"].take(collect.Feed("OKX", None, again.books["BTC"]), [trade(3, HOUR + 30 * MIN + 2_500)], True, tape.clock[0] + 3_000)
    hour = again.books["BTC"].hours[HOUR]
    assert hour.text() == reference(hour) and len(json.loads(hour.text())["venues"]["OKX"]["minutes"]) == 3


def test_11b_an_instrument_that_leaves_takes_its_text_with_it(tape, folders):
    row = {"since_ms": HOUR, "seen_ms": HOUR, "rank": 1, "window_ms": HOUR}
    tape._follow({"NEW": row})
    book = tape.books["NEW"]
    book.take(collect.Feed("OKX", None, book), [trade(1, HOUR + 29 * MIN)], True, tape.clock[0])
    text = book.hours[HOUR].text()
    tape._follow({})
    assert "NEW" not in tape.books
    assert (folders[0] / "heures" / "NEW_USDT" / f"{HOUR}.json").read_bytes() == text
    tape._follow({"NEW": row})  # revient dans l'heure
    assert tape.books["NEW"].hours[HOUR].text() == text


def test_12_a_file_never_covers_trades_it_does_not_hold(tape, folders, monkeypatch):
    """Une lecture arrive entre la photo et l'écriture : le fichier reste celui de la photo, couverture comprise."""
    book, feed, real = tape.books["BTC"], feed_of(tape), tape.write_text
    book.take(feed, [trade(1, HOUR + 29 * MIN)], True, tape.clock[0])
    held = reference(book.hours[HOUR])

    def slow(path, raw, durable=False):
        if path.name == f"BTC_USDT.{HOUR}.json" and feed.read_until < tape.clock[0]:
            book.take(feed, [trade(2, tape.clock[0] + 10)], True, tape.clock[0] + 5_000)
        real(path, raw, durable)

    monkeypatch.setattr(tape, "write_text", slow)
    tape.flush()
    live = folders[1] / f"BTC_USDT.{HOUR}.json"
    assert live.read_bytes() == held and book.changed  # la nouveauté attend le cycle suivant
    tape.flush()
    assert live.read_bytes() == reference(book.hours[HOUR]) != held


def test_12b_readers_and_writer_together(tape):
    book, failures, stop = tape.books["BTC"], [], threading.Event()

    def read(venue):
        feed = feed_of(tape, venue)
        for n in range(400):
            book.take(feed, [trade(n, HOUR + 20 * MIN + n * 400, 100 + n % 7, 1.5)], True, HOUR + 20 * MIN + n * 400 + 50)

    def write():
        while not stop.is_set():
            with book.lock:
                if any(hour.text() != reference(hour) for hour in book.hours.values()):
                    failures.append(1)

    writer, readers = threading.Thread(target=write), [threading.Thread(target=read, args=(name,)) for name in ("OKX", "GATE", "HTX")]
    writer.start()
    for thread in readers:
        thread.start()
    for thread in readers:
        thread.join()
    stop.set()
    writer.join()
    assert not failures


def test_13_a_refused_number_leaves_no_text_behind(tape, folders):
    book, feed = tape.books["BTC"], feed_of(tape)
    book.take(feed, [trade(1, HOUR + 29 * MIN)], True, tape.clock[0])
    tape.flush()
    live = folders[1] / f"BTC_USDT.{HOUR}.json"
    raw, hour = live.read_bytes(), book.hours[HOUR]
    hour.add("OKX", HOUR + 29 * MIN, 100.0, float("inf"), True)
    book.changed = True
    with pytest.raises(ValueError):
        tape.flush()
    assert live.read_bytes() == raw and ("OKX", "29") not in hour.texts  # ni fichier abîmé, ni texte ancien
    assert not list(folders[1].glob(".*"))
    hour.venues["OKX"]["minutes"]["29"][5] = {1000: [10.0, 0.0]}
    assert hour.text() == reference(hour)


def test_14_a_failed_write_changes_neither_the_file_nor_the_text(tape, folders, monkeypatch):
    book, feed = tape.books["BTC"], feed_of(tape)
    book.take(feed, [trade(1, HOUR + 28 * MIN)], True, tape.clock[0])
    tape.flush()
    live = folders[1] / f"BTC_USDT.{HOUR}.json"
    raw = live.read_bytes()
    book.take(feed, [trade(2, HOUR + 29 * MIN)], True, tape.clock[0] + 5_000)
    with monkeypatch.context() as broken:
        broken.setattr(collect.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("plein")))
        with pytest.raises(OSError):
            tape.flush()
    assert live.read_bytes() == raw and not list(folders[1].glob(".*"))
    book.changed = True
    tape.flush()
    assert live.read_bytes() == reference(book.hours[HOUR]) != raw


def test_memory_is_bounded_by_the_minutes_held(tape):
    """Une heure pleine, récrite cent fois : la mémoire ne grandit pas ; l'heure partie, elle est rendue."""
    book, feed = tape.books["BTC"], feed_of(tape)
    for minute in range(30):
        book.take(feed, [trade(minute, HOUR + minute * MIN + n, 100 + n / 10) for n in range(40)], True, HOUR + minute * MIN + 100)
    hour = book.hours[HOUR]
    hour.text()
    size = sum(map(len, hour.texts.values()))
    tracemalloc.start()
    for n in range(100):
        book.take(feed, [trade(n, HOUR + 29 * MIN + 50 + n, 100.0)], True, HOUR + 29 * MIN + 200 + n)
        hour.text()
    grown = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    assert len(hour.texts) == 30 and sum(map(len, hour.texts.values())) < size + 2_000 and grown < 200_000
    tape.clock[0] = HOUR + cells.HOUR_MS + collect.LATE_MS + 2 * MIN
    book.take(feed, [trade(999, tape.clock[0] - 1_500)], True, tape.clock[0])
    tape.flush()
    assert HOUR not in book.hours  # son texte part avec elle
