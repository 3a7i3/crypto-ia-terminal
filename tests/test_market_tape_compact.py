"""SYS-MEM-02 : dérivés rangés de façon compacte. L'ancien calcul, figé ici, sert de référence : mêmes octets, à chaque pas."""

from __future__ import annotations

import json
import random
import threading
from decimal import Decimal
from statistics import median

import pytest

from observability.market_tape import cells, collect, shared
from observability.market_tape.compact import Derivatives, Liquidations, Samples, encode_document
from observability.market_tape.sources import Liquidation

HOUR, MIN = cells.HOUR_MS, cells.MINUTE_MS
SLOT, KEEP = 5 * MIN, collect.KEEP_DAYS * 24 * HOUR
T0 = 1_799_000_100_000 // SLOT * SLOT


class Old:
    """Copie de l'écriture d'avant (0e8a490a) : listes ordinaires, tout relu et tout trié à chaque fois."""

    def __init__(self):
        self.doc = {"samples": [], "liquidations": [], "liquidations_since": {}}

    def sample(self, slot, fresh, at_ms):
        rows = self.doc["samples"]
        if rows and rows[-1][0] >= slot:
            return
        rows.append([slot, fresh])
        self.doc["samples"] = [row for row in rows if row[0] >= at_ms - KEEP]

    def fill(self, venue, opened, per, rate, rate_from_ms):
        for at, row in self.doc["samples"]:
            held = [value[0] for name, value in row.items() if name not in shared.VENUES and value[0]] if at in opened else []
            if not held:
                continue
            old, price = row.get(venue), median(held)
            row[venue] = [price, opened[at] * per * price, old[2] if old else rate if at >= rate_from_ms else None]

    def add(self, name, found, since):
        known = {tuple(row) for row in self.doc["liquidations"]}
        rows = {(x.at_ms, name, int(x.long), x.price, round(x.usdt, 2)) for x in found if x.at_ms >= since}
        self.doc["liquidations"].extend(list(row) for row in rows - known)
        self.doc["liquidations"] = sorted(row for row in self.doc["liquidations"] if row[0] >= since)

    def replace(self, venue, start, rows):
        self.doc["liquidations"] = sorted([row for row in self.doc["liquidations"] if row[1] != venue or row[0] < start] + rows)

    def text(self):
        return json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode()


def plain(doc):
    return json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()


@pytest.mark.parametrize("seed", range(6))
def test_every_step_writes_the_same_bytes_as_before(seed):
    rnd, old, new, seen = random.Random(seed), Old(), Derivatives(), []
    number = lambda: rnd.choice((rnd.random() * 10 ** rnd.randrange(-9, 10), 100.0, 1e-07, 0.1 + 0.2, float(rnd.randrange(10**6))))  # noqa: E731
    at = T0
    for _ in range(400):
        at += rnd.choice((SLOT, SLOT, SLOT, 20 * HOUR))  # la fenêtre de huit jours passe plusieurs fois
        slot, since = at // SLOT * SLOT, at - KEEP
        names = rnd.sample(("OKX", "MEXC", "HTX", "GATE"), rnd.randrange(1, 5))  # l'ordre des exchanges change et doit rester
        fresh = {name: [rnd.choice((number(), number(), 0.0, None)), number(), rnd.choice((number(), -number(), None, 0))] for name in names}
        old.sample(slot, json.loads(json.dumps(fresh)), at)
        new["samples"].append([slot, fresh])
        new["samples"].forget(since)
        opened = {slot - n * SLOT: number() for n in range(rnd.choice((3, 12, 400)))}
        asked = rnd.choice(tuple(shared.VENUES)), opened, rnd.choice((1, 1000)), rnd.choice((None, 0.01)), at - 2 * SLOT
        old.fill(*asked)
        new["samples"].fill(*asked)
        name = rnd.choice(("OKX", "GATE", "BITGET"))
        found = [Liquidation(at - rnd.randrange(KEEP + HOUR), rnd.random() < 0.5, number(), number()) for _ in range(rnd.randrange(6))]
        found += [Liquidation(at, True, 5.0, 1.0)] * 2 + rnd.sample(seen, min(len(seen), 4))
        seen = (seen + found)[-40:]
        old.add(name, found, since)
        new["liquidations"].add({(x.at_ms, name, int(x.long), x.price, round(x.usdt, 2)) for x in found if x.at_ms >= since}, since)
        venue, start = rnd.choice(tuple(shared.VENUES)), at - rnd.choice((30 * MIN, 24 * HOUR))
        rows = [[start + rnd.randrange(30) * MIN, venue, rnd.randrange(2), None, round(number(), 2)] for _ in range(rnd.randrange(5))]
        old.replace(venue, start, [list(row) for row in rows])
        new["liquidations"].replace(venue, start, rows)
        assert encode_document(new) == old.text()
        if rnd.random() < 0.05:  # arrêt et reprise : relu depuis le fichier
            new, old.doc = Derivatives(**json.loads(encode_document(new))), json.loads(old.text())
    assert len(new["samples"]) and len(new["liquidations"])


def test_numbers_keep_all_their_digits_and_their_kind():
    values = [0.1 + 0.2, 5e-324, 1.7976931348623157e308, -0.0, 0.0, 0, 7, 2**53, 1e16, 123456789.123456789, None]
    rows = [[T0 + n, "OKX", n % 2, value, 1.0 if value is None else value] for n, value in enumerate(values)]
    samples = [[T0 + n * SLOT, {"OKX": [value, value, value]}] for n, value in enumerate(values)]
    doc = Derivatives(samples=samples, liquidations=rows)
    assert encode_document(doc) == plain({"samples": samples, "liquidations": rows, "liquidations_since": {}})
    assert doc["samples"] == samples and doc["liquidations"] == rows and doc["liquidations"] != rows[1:]


def test_a_number_that_cannot_be_kept_is_refused_and_changes_nothing():
    doc = Derivatives(samples=[[T0, {"OKX": [1.0, 2.0, None]}]], liquidations=[[T0, "OKX", 1, 5.0, 9.0]])
    before = encode_document(doc)
    for wrong in (2**53 + 1, "5", True):
        with pytest.raises(ValueError):
            doc["liquidations"].replace("GATE", 0, [[T0, "GATE", 1, wrong, 9.0]])
    with pytest.raises(ValueError):
        doc["samples"].append([T0 + SLOT, {"OKX": [float("nan"), 2.0, None]}])
    assert encode_document(doc) == before


def test_the_same_liquidation_is_kept_once_and_only_eight_days():
    held = Liquidations()
    first, twin = (T0, "OKX", 1, 5.0, 9.0), (T0, "GATE", 1, 5.0, 9.0)
    held.add({first}, T0 - KEEP)
    held.add({first, twin, (T0 - 1, "OKX", 1, 5.0, 9.0)}, T0 - KEEP)
    assert held == [[T0 - 1, "OKX", 1, 5.0, 9.0], list(twin), list(first)]
    held.add(set(), T0)
    assert held == [list(twin), list(first)]  # la borne est gardée, la milliseconde d'avant est oubliée
    samples = Samples([[T0 + n * SLOT, {"OKX": [1.0, 1.0, None]}] for n in range(3)])
    samples.forget(T0 + SLOT)
    assert list(samples.at) == [T0 + SLOT, T0 + 2 * SLOT] and len(samples) == 2


def test_a_long_list_is_written_in_parts_without_a_seam():
    rows = [[T0 + n, "OKX", 0, 1.5, 2.5] for n in range(4_001)]
    for size in (0, 1, 1_999, 2_000, 2_001, 4_000, 4_001):
        assert Liquidations(rows[:size]).text() == plain(rows[:size])


def test_collector_keeps_eight_days_and_restarts_from_its_file(tmp_path, monkeypatch):
    clock = [T0]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    folders = tmp_path / "live", tmp_path / "state"
    for folder in folders:
        folder.mkdir()
    tape = collect.Tape(*folders, assets=("BTC",))
    count = KEEP // SLOT
    held = [[T0 - (count - n) * SLOT, {"OKX": [1.0, 2.0, None]}] for n in range(count)]
    tape.books["BTC"].derivatives["samples"] = held
    clock[0] = T0 + 80_000
    tape.latest["BTC"] = {"OKX": [clock[0], 3.0, 4.0, 0.01, 8, None]}
    tape.sample(clock[0])
    expected = held[1:] + [[T0, {"OKX": [3.0, 4.0, 0.01]}]]
    assert tape.books["BTC"].derivatives["samples"] == expected
    raw = next(folder for folder in folders if (folder / "derives").glob("*.json") and list((folder / "derives").glob("*.json")))
    raw = (raw / "derives" / "BTC_USDT.json").read_bytes()
    before = {"schema": "market-tape-derivatives/1", "symbol": "BTC_USDT", "samples": expected, "liquidations": [], "liquidations_since": {}}
    assert raw == plain({**before, "marks": [[T0, {}]]})  # F06 ajoute sa liste à la fin ; tout ce qui précède garde ses octets
    again = collect.Tape(*folders, assets=("BTC",)).books["BTC"].derivatives
    assert isinstance(again["samples"], Samples) and again["samples"] == expected


def test_a_sample_and_a_late_position_written_together_are_both_kept(tmp_path, monkeypatch):
    clock = [T0]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    for name in ("live", "state"):
        (tmp_path / name).mkdir()
    tape = collect.Tape(tmp_path / "live", tmp_path / "state", assets=("BTC",))
    tape._rates, tape.shared = {}, {"BINANCE": {}}
    book, item, failures = tape.books["BTC"], shared.Contract("BINANCE", "BTC", "X", 1), []

    def late():
        try:
            for n in range(1, 200):
                held = [{"t": at // 1000, "o": Decimal(2), "c": Decimal(2)} for at in list(book.derivatives["samples"].at)]
                tape.keep_shared(item, held, None, clock[0], 0, 0)
        except Exception as exc:  # noqa: BLE001 - rendu au fil principal
            failures.append(exc)

    thread = threading.Thread(target=late)
    thread.start()
    for n in range(200):
        clock[0] = T0 + n * SLOT + 80_000
        tape.latest["BTC"] = {"OKX": [clock[0], 3.0, 4.0, None, 8, None]}
        tape.sample(clock[0])
    thread.join()
    held = [{"t": at // 1000, "o": Decimal(2), "c": Decimal(2)} for at in book.derivatives["samples"].at]
    tape.keep_shared(item, held, None, clock[0], 0, 0)
    assert not failures and len(book.derivatives["samples"]) == 200
    assert [at for at, row in book.derivatives["samples"] if set(row) != {"OKX", "BINANCE"}] == []


@pytest.mark.parametrize("field, row", [("samples", []), ("samples", [2**70, {}]), ("liquidations", [2**70, "OKX", 1, 5.0, 9.0]), ("liquidations", [T0, "OKX"])])
def test_an_unreadable_file_never_stops_the_collector(tmp_path, monkeypatch, field, row):
    monkeypatch.setattr(collect, "now_ms", lambda: T0)
    for name in ("live", "state/derives"):
        (tmp_path / name).mkdir(parents=True)
    doc = {"samples": [], "liquidations": [], "liquidations_since": {}, field: [row]}
    (tmp_path / "state/derives/BTC_USDT.json").write_text(json.dumps(doc))
    tape = collect.Tape(tmp_path / "state", tmp_path / "live", assets=("BTC",))
    assert tape.books["BTC"].derivatives == Derivatives()
    tape.flush(everything=True)


def test_a_leaving_crypto_is_looked_at_under_its_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: T0)
    for name in ("live", "state"):
        (tmp_path / name).mkdir()
    tape = collect.Tape(tmp_path / "state", tmp_path / "live", assets=("BTC",))
    book, looks = tape.books["BTC"], []

    class Watched(Liquidations):  # ses colonnes sont vides un instant pendant un remplacement
        def __len__(self):
            looks.append(book.lock.locked())
            return super().__len__()

    book.derivatives["liquidations"] = Watched([[T0, "OKX", 1, 5.0, 9.0]])
    looks.clear()
    tape._leave(book)
    assert looks and all(looks)
    assert json.loads((tmp_path / "state/derives/BTC_USDT.json").read_text())["liquidations"] == [[T0, "OKX", 1, 5.0, 9.0]]


def test_memory_per_row_stays_small():
    names = [f"PLACE{n}" for n in range(9)]
    samples = Samples([[T0 + n * SLOT, {name: [48_336.5 + n, 1445794946.2908 + n, -0.0018] for name in names}] for n in range(500)])
    size = samples.at.itemsize + sum(len(text) + 33 + 8 for text in samples._texts) / len(samples)
    assert size < 600  # environ 2 000 avec des listes et des nombres Python
    rows = Liquidations([[T0 + n, "OKX", 1, 5.0, 9.0] for n in range(500)])
    assert sum(column.itemsize for column in rows._columns()) == 27


def test_a_crypto_that_leaves_writes_its_last_hour_and_its_derivatives_then_comes_back(tmp_path, monkeypatch):
    """A1 (textes des heures gardés) et rangement compact ensemble : dernière écriture, sortie, retour, même contenu."""
    clock = [T0 // HOUR * HOUR + 10 * MIN]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    for name in ("live", "state"):
        (tmp_path / name).mkdir()
    tape = collect.Tape(tmp_path / "state", tmp_path / "live", assets=("BTC",))
    tape._follow({"NEW": {"since_ms": 0, "seen_ms": 0, "rank": 1, "window_ms": 0}})
    book = tape.books["NEW"]
    book.tick, start = 0.5, clock[0] // HOUR * HOUR
    book._hour(clock[0]).add("OKX", clock[0], 100.0, 50.0, True)
    first = book.hours[start].text()
    book._hour(clock[0]).add("OKX", clock[0] + 1, 101.0, 70.0, False)  # après le premier texte : il ne doit pas resservir tel quel
    tape.add_liquidations(book, "OKX", [Liquidation(clock[0], True, 5.0, 9.0)])
    expected = plain(book.hours[start].document())
    assert expected != first
    tape._follow({})
    assert (tmp_path / f"state/heures/NEW_USDT/{start}.json").read_bytes() == expected
    assert not list((tmp_path / "live").glob("NEW_USDT*"))
    tape._follow({"NEW": {"since_ms": 0, "seen_ms": 0, "rank": 1, "window_ms": 0}})
    back = tape.books["NEW"]
    assert back is not book and back.hours[start].text() == expected
    assert back.derivatives["liquidations"] == [[clock[0], "OKX", 1, 5.0, 9.0]]


def test_a_damaged_derivatives_file_does_not_cost_the_open_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "now_ms", lambda: T0)
    for name in ("live", "state/derives"):
        (tmp_path / name).mkdir(parents=True)
    hour = cells.Hour("BTC_USDT", T0 // HOUR * HOUR, 0.5)
    hour.add("OKX", T0, 100.0, 50.0, True)
    (tmp_path / f"live/BTC_USDT.{hour.hour_ms}.json").write_bytes(hour.text())
    (tmp_path / "state/derives/BTC_USDT.json").write_bytes(b'{"samples":[[17990')
    book = collect.Tape(tmp_path / "state", tmp_path / "live", assets=("BTC",)).books["BTC"]
    assert book.hours[hour.hour_ms].text() == hour.text() and book.derivatives == Derivatives()


def mark_rows(count, start=T0 - KEEP):
    """Mesures de F06 : heure de lecture à la milliseconde, marque, indice, taux réglé, durée de la période ; certaines absentes."""
    return [
        [start + n * SLOT, {"OKX": [start + n * SLOT + 75_000 + n % 997, 100.1 + n / 7, None if n % 5 == 0 else 99.9 + n / 9, -0.0018, 8], "HTX": [start + n * SLOT + 61_003, None, 3e-07 * (n + 1), None, None]}]
        for n in range(count)
    ]


def test_marks_go_through_eight_days_and_restarts_without_losing_a_digit(tmp_path, monkeypatch):
    """La référence est l'écriture d'origine de F06 : des listes ordinaires, filtrées à huit jours."""
    count = KEEP // SLOT
    marks = mark_rows(count)
    samples = [[at, {"OKX": [1.0, 2.0, None]}] for at, _ in marks]
    clock = [T0]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    live, state = tmp_path / "live", tmp_path / "state"
    for folder in (live, state / "derives"):
        folder.mkdir(parents=True)
    head = {"schema": "market-tape-derivatives/1", "symbol": "BTC_USDT"}
    rest = {"liquidations": [[T0 - 5, "OKX", 1, 5.0, 9.0]], "liquidations_since": {"OKX": T0 - 5}, "liquidations_holes": [], "heard": {}}
    path = state / "derives/BTC_USDT.json"
    doc = {**head, "samples": samples, **rest, "marks": marks, "refused": [[T0 - 9, "HTX", "positions", 800, 1000]], "liquidations_until": {}}
    path.write_bytes(plain(doc))  # fichier laissé par la première version de F06
    tape = collect.Tape(state, live, assets=("BTC",))
    for n in range(40):
        clock[0] = T0 + n * SLOT + 76_000 + n
        value = [100.0 + n, 5.0, 0.01, 8, None, 7 / (n + 3), None if n % 4 == 0 else 1e-07 * (n + 1), 0.1 + 0.2]
        tape.latest["BTC"] = {"OKX": [clock[0] - 3, *value], "GATE": [clock[0] - 400_000, *value], "BINANCE": [clock[0], 1.0, 2.0, 0.01, 8, None]}
        tape.sample(clock[0])
        oldest = clock[0] - KEEP
        slot = T0 + n * SLOT
        doc["samples"] = [row for row in [*doc["samples"], [slot, {"OKX": value[:3]}]] if row[0] >= oldest]
        doc["marks"] = [row for row in [*doc["marks"], [slot, {"OKX": [clock[0] - 3, *value[5:8], 8]}]] if row[0] >= oldest]
        assert path.read_bytes() == plain(doc)
        if n % 8 == 7:  # arrêt et reprise
            tape.flush(everything=True)
            tape = collect.Tape(state, live, assets=("BTC",))
            assert isinstance(tape.books["BTC"].derivatives["marks"], Samples)
    held = tape.books["BTC"].derivatives["marks"]
    assert len(held) == count and held.at[0] == T0 + 40 * SLOT - KEEP  # huit jours pleins, ni plus ni moins
    assert list(held)[: count - 40] == marks[40:]  # aucune ligne d'origine perdue ni modifiée


def test_a_file_written_before_f06_gets_its_marks_without_touching_the_rest(tmp_path, monkeypatch):
    clock = [T0]
    monkeypatch.setattr(collect, "now_ms", lambda: clock[0])
    for name in ("live", "state/derives"):
        (tmp_path / name).mkdir(parents=True)
    path = tmp_path / "state/derives/BTC_USDT.json"
    doc = {"schema": "market-tape-derivatives/1", "symbol": "BTC_USDT", "samples": [[T0 - SLOT, {"OKX": [1.0, 2.0, None]}]], "liquidations": [], "liquidations_since": {}}
    path.write_bytes(plain(doc))
    tape = collect.Tape(tmp_path / "state", tmp_path / "live", assets=("BTC",))
    clock[0] += 76_000
    tape.latest["BTC"] = {"OKX": [clock[0], 3.0, 4.0, 0.01, 8, None, 3.5, 3.6, None]}
    tape.sample(clock[0])
    found = json.loads(path.read_bytes())
    assert found["samples"] == [*doc["samples"], [T0, {"OKX": [3.0, 4.0, 0.01]}]]
    assert found["marks"] == [[T0, {"OKX": [clock[0], 3.5, 3.6, None, 8]}]]  # rien n'est inventé pour le passé


@pytest.mark.parametrize("wrong", [[[]], [[2**70, {}]], [{}], 5, None])
def test_damaged_marks_cost_only_the_marks(tmp_path, monkeypatch, wrong):
    monkeypatch.setattr(collect, "now_ms", lambda: T0)
    for name in ("live", "state/derives"):
        (tmp_path / name).mkdir(parents=True)
    rows, until = [[T0 - SLOT, {"OKX": [1.0, 2.0, None]}]], {"BINANCE": T0 - MIN}
    doc = {"samples": rows, "liquidations": [[T0, "OKX", 1, 5.0, 9.0]], "liquidations_since": {"OKX": 1}, "marks": wrong, "refused": [[1, "HTX", "positions", 8, 9]], "liquidations_until": until}
    (tmp_path / "state/derives/BTC_USDT.json").write_text(json.dumps(doc))
    held = collect.Tape(tmp_path / "state", tmp_path / "live", assets=("BTC",)).books["BTC"].derivatives
    assert held["marks"] == [] and held["samples"] == rows and held["liquidations"] == doc["liquidations"]
    assert held["refused"] == doc["refused"] and held["liquidations_until"] == until


def test_marks_take_a_third_of_the_room():
    rows = Samples(mark_rows(500))
    assert rows.at.itemsize + sum(len(text) + 33 + 8 for text in rows._texts) / len(rows) < 250  # deux exchanges
