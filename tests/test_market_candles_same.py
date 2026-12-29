"""SYS-02-A3 : le calcul allégé des bougies rend exactement ce que rendait l'ancien (0e8a490a), refus compris. Sans réseau."""

import json
import random
import re
from decimal import Decimal

import pytest

from observability.scanner_radar import bars, bars_collect
from observability.scanner_radar.contract import ContractError

READ = 1_798_554_440_000
_OLD = re.compile(r"\d{1,20}(\.\d{1,24})?")


# Copies figées de l'ancien calcul.
def old_aggregate(parts, part_s, step, read_ms):
    groups = {}
    for at in sorted(parts):
        groups.setdefault(at // step * step, []).append(at)
    out = {}
    for start, found in groups.items():
        ended = [at for at in range(start, start + step, part_s) if (at + part_s) * 1000 <= read_ms]
        if not set(ended) <= set(found):
            continue
        rows = [parts[at] for at in found]
        high, low = max(r[1] for r in rows), min(r[2] for r in rows)
        out[start] = (rows[0][0], high, low, rows[-1][3], sum(r[4] for r in rows))
    return out


def old_rows(found, step, keep, read_ms):
    first = read_ms // 1000 // step * step - (keep - 1) * step
    return [[at * 1000, *(format(v, "f") for v in found[at]), bars.closed(at, step, read_ms)] for at in sorted(found) if at >= first]


def old_series(rows, name, read_ms):
    def need(ok, what):
        if not ok:
            raise ContractError(what)

    step = bars.STEP_S[name]
    need(isinstance(rows, list) and len(rows) <= bars.KEEP[name], f"{name}.rows")
    before = 0
    for row in rows:
        need(isinstance(row, list) and len(row) == 7, f"{name}.row")
        at, *values, done = row
        need(type(at) is int and at % (step * 1000) == 0 and before < at <= read_ms, f"{name}.open_ms")
        need(all(isinstance(v, str) and _OLD.fullmatch(v) for v in values), f"{name}.values")
        o, high, low, c, _ = map(Decimal, values)
        need(0 < low <= min(o, c) and max(o, c) <= high, f"{name}.ohlc")
        need(done is bars.closed(at // 1000, step, read_ms), f"{name}.closed")
        before = at


def verdict(check, *args):
    try:
        return check(*args)
    except ContractError as exc:
        return str(exc)


def candles(rng, step, count, read_ms, holes=0.0):
    """Exposants variés : l'égalité de deux prix ne dit pas lequel des deux textes est gardé."""
    out, price = {}, Decimal(rng.choice(["0.00001234", "97.10", "87432.5"]))
    last = read_ms // 1000 // step * step
    for at in range(last - (count - 1) * step, last + step, step):
        if rng.random() < holes:
            continue
        o, c = (price * rng.choice([Decimal("1"), Decimal("1.0"), Decimal("1.001"), Decimal("0.999")]) for _ in "oc")
        out[at] = (o, max(o, c) * Decimal("1.0"), min(o, c), c, Decimal(rng.randrange(10**9)).scaleb(-rng.randrange(9)))
        price = c.quantize(price)
    return out


@pytest.mark.parametrize("seed", range(12))
def test_sums_and_rows_are_the_same_text(seed):
    rng = random.Random(seed)
    read_ms = READ + rng.choice([0, 1, 3_999, 20_000, 460_000, 3_000_000])
    for part, step, name in ((60, 300, "5m"), (60, 900, "15m"), (900, 3_600, "1h")):
        parts = candles(rng, part, 700, read_ms, rng.choice([0, 0.02, 0.3]))
        new = bars.aggregate(parts, part, step, read_ms)
        assert repr(new) == repr(old_aggregate(parts, part, step, read_ms))
        rows = bars._rows(new, step, bars.KEEP[name], read_ms)
        assert json.dumps(rows) == json.dumps(old_rows(new, step, bars.KEEP[name], read_ms))
        bars._series(rows, name, read_ms)
        old_series(rows, name, read_ms)


def test_a_part_out_of_step_changes_nothing():
    """Autant de parties qu'attendu, mais pas les bonnes : le groupe reste refusé."""
    start = READ // 300_000 * 300 - 3_600
    parts = {start + 60 * n: (Decimal(1),) * 5 for n in range(4)} | {start + 90: (Decimal(1),) * 5}
    assert bars.aggregate(parts, 60, 300, READ) == old_aggregate(parts, 60, 300, READ) == {}


def test_amounts_are_added_in_time_order():
    """Au-delà de 28 chiffres, une somme de ``Decimal`` est arrondie : l'ordre compte."""
    start = READ // 300_000 * 300 - 3_600
    amounts = ["0." + "4" * 24, "0." + "9" * 24, "1" + "0" * 19 + ".5", "3", "0." + "7" * 24]
    parts = {start + 60 * n: (*[Decimal(1)] * 4, Decimal(text)) for n, text in enumerate(amounts)}
    new = bars.aggregate(parts, 60, 300, READ)
    assert repr(new) == repr(old_aggregate(parts, 60, 300, READ)) and new[start][4] != sum(map(Decimal, amounts[::-1]))


BAD = [None, 5, "", "1,2", "1.", ".5", "-1", "1e3", " 1", "1\n", "0", "0.0", "٣", "9" * 20, "9" * 21, "1." + "9" * 24, "1." + "9" * 25, "nan", True, Decimal(1), b"1"]


def test_every_refusal_is_the_same():
    rng = random.Random(7)
    good = bars._rows(candles(rng, 60, 8, READ), 60, 1_500, READ)
    seen = set()
    for line in range(len(good)):
        for column in range(7):
            for value in [*BAD, *good[line], False, good[line][0] + 1, good[0][0], READ + 60_000]:
                rows = [list(row) for row in good]
                rows[line][column] = value
                found = verdict(old_series, rows, "1m", READ)
                assert verdict(bars._series, rows, "1m", READ) == found, (line, column, value)
                seen.add(found)
    for rows in (None, (), [[]], [good[0][:6]], [tuple(good[0])], good * 200, good[::-1], [good[0], good[0]], []):
        found = verdict(old_series, rows, "1m", READ)
        assert verdict(bars._series, rows, "1m", READ) == found
        seen.add(found)
    assert seen == {None, "1m.rows", "1m.row", "1m.open_ms", "1m.values", "1m.ohlc", "1m.closed"}


def test_the_end_of_a_candle_is_judged_at_the_same_millisecond():
    at = READ // 60_000 * 60
    for read_ms in range((at + 60) * 1000 + bars.SETTLE_MS - 3, (at + 60) * 1000 + bars.SETTLE_MS + 3):
        found = {at: (Decimal(1),) * 5}
        assert bars._rows(found, 60, 1_500, read_ms) == old_rows(found, 60, 1_500, read_ms)
        for done in (True, False):
            rows = [[at * 1000, *["1"] * 5, done]]
            assert verdict(bars._series, rows, "1m", read_ms) == verdict(old_series, rows, "1m", read_ms)


def test_known_quarters_are_read_once(monkeypatch):
    calls, held = [], bars.held
    monkeypatch.setattr(bars, "held", lambda doc, name: calls.append(name) or held(doc, name))
    doc = {"venue": "MEXC", "contract": "BTC_USDT", "read_ms": READ, "series": {"1m": [], "15m": []}}
    assert bars_collect._known(doc, ("BTC_USDT", "MEXC", "BTC_USDT"), READ) == ({}, {}) and calls == ["15m", "1m"]
    assert bars_collect._known(doc, ("BTC_USDT", "OKX", "BTC-USDT-SWAP"), READ) == ({}, {}) and len(calls) == 2
