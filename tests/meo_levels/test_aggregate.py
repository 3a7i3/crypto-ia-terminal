"""I3 — levels store, aggregation (GPT-I3-01), levels.json from the collector, join rule."""
import asyncio
import json

import pytest

from observability import meo_levels as ml
from observability import perp_depth as pd
from tests.perp_depth_v04.fakes import Feeds, Script

ACTIVE = ("okx", "bitget", "gate")
VENUES = ("okx", "bitget", "gate", "bitfinex")


def book(bid_qty=1.0, ask_qty=1.0, mid=100.0, levels=2000):
    tick = mid / 10000
    return {"bids": [[mid - tick * (i + .5), bid_qty] for i in range(levels)],
            "asks": [[mid + tick * (i + .5), ask_qty] for i in range(levels)], "timestamp": 1}


def ref(gen, seq, session="s"):
    return json.dumps(["book/1", "v", "BTC/USDT:USDT", session, gen, seq, None])


class Mono:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def store(now=10_000, mono=None):
    return ml.Levels(("BTC",), VENUES, ACTIVE, lambda: now, mono or Mono())


def offer(lv, venue, *, rcv=10_000, src=9_900, gen=1, seq=1, b=1.0, a=1.0, levels=2000):
    lv.offer("BTC", venue, book(b, a, levels=levels), 1.0, ref(gen, seq), {"received_ms": rcv, "exchange_ms": src},
             "BTC/USDT:USDT")


def agg(doc, bp=5):
    return next(x for x in doc["assets"]["BTC"]["aggregate"] if x["bp"] == bp)


def test_ratio_of_sums_over_one_set_identical_for_both_sides():
    lv = store()
    offer(lv, "okx", b=2.0, a=1.0)
    offer(lv, "bitget", b=1.0, a=1.0)
    offer(lv, "gate", b=1.0, a=1.0, levels=8)              # covers 5 bp only
    offer(lv, "bitfinex", b=9.0, a=0.0001)                  # policy-excluded, never counted
    doc = lv.document(10_100)
    a5, a25 = agg(doc, 5), agg(doc, 25)
    assert a5["included"] == ["okx", "bitget", "gate"] and a5["excluded"]["bitfinex"] == "EXCLUDED_POLICY"
    assert a5["pressure"] == pytest.approx((a5["bid_notional"] - a5["ask_notional"]) /
                                           (a5["bid_notional"] + a5["ask_notional"]))
    assert a25["included"] == ["okx", "bitget"] and a25["excluded"]["gate"] == "NOT_COVERED"


def test_freshness_is_reevaluated_at_each_aggregation():
    lv = store()
    offer(lv, "okx")
    assert agg(lv.document(10_500))["included"] == ["okx"]
    later = lv.document(12_100)                              # same computed row, now older than 2 s
    assert agg(later)["included"] == [] and agg(later)["excluded"]["okx"] == "SILENT"
    assert agg(later)["pressure"] is None and agg(later)["state"] == "NO_ELIGIBLE_VENUE"
    offer(lv, "bitget", rcv=12_000, src=9_000)
    assert agg(lv.document(12_100))["excluded"]["bitget"] == "LAGGED_SOURCE"


def test_rows_keep_three_times_and_trace_carried_values_and_dispersion():
    lv = store()
    offer(lv, "okx", rcv=10_000, src=9_900, seq=1)
    offer(lv, "okx", rcv=10_400, src=10_300, seq=2)          # < 1 s later: not recomputed, carried
    offer(lv, "bitget", rcv=10_200, src=9_500)
    doc = lv.document(10_500)
    row = doc["assets"]["BTC"]["venues"]["okx"]
    assert (row["source_ms"], row["received_ms"], row["computed_ms"]) == (9_900, 10_000, 10_000)
    assert row["carried"] is True and row["carried_ms"] == 500 and lv.computations == 2
    assert agg(doc)["carried"] == ["okx"] and agg(doc)["source_spread_ms"] == 400


def test_generation_break_invalidates_the_row():
    mono = Mono()
    lv = store(mono=mono)
    offer(lv, "okx", gen=1, seq=1)
    lv.current["BTC"]["okx"] = ref(2, 2)                     # the pair moved to a new generation, no row yet
    assert agg(lv.document(10_100))["excluded"]["okx"] == "GENERATION_BROKEN"
    offer(lv, "okx", rcv=10_200, gen=2, seq=3)                # new generation inside the second: no recompute
    assert lv.rows["BTC"]["okx"]["status"] == "THROTTLED" and lv.computations == 1
    assert agg(lv.document(10_300))["excluded"]["okx"] == "THROTTLED"
    mono.t = 1.0
    offer(lv, "okx", rcv=11_000, src=10_950, gen=2, seq=4)
    assert agg(lv.document(11_100))["included"] == ["okx"] and lv.computations == 2
    lv.fail("BTC", "okx", "NetworkError")
    assert lv.rows["BTC"]["okx"] == {"status": "NetworkError"}
    assert agg(lv.document(11_200))["excluded"]["okx"] == "NetworkError"


def test_gpt_i3_03_ten_generations_in_90_ms_give_one_computation():
    mono = Mono()
    lv = store(mono=mono)
    for g in range(10):
        mono.t = g * 0.01
        offer(lv, "okx", rcv=10_000 + g * 10, gen=g + 1, seq=g + 1)
    assert lv.computations == 1 and lv.throttled == 9
    row = lv.rows["BTC"]["okx"]
    assert row["status"] == "THROTTLED" and ml.generation(row["book_ref"]) == ["s", 10]
    mono.t = 0.5
    lv.fail("BTC", "okx", "NetworkError")                      # a failure does not reset the interval
    offer(lv, "okx", rcv=10_500, gen=11, seq=11)
    assert lv.computations == 1
    mono.t = 1.0
    offer(lv, "okx", rcv=11_000, src=10_990, gen=11, seq=12)
    assert lv.computations == 2 and lv.rows["BTC"]["okx"]["status"] == "ok"


@pytest.mark.parametrize("rcv,src,now,why", [
    (10_000, 70_000, 10_100, "SOURCE_AFTER_RECEIPT"),          # GPT-I3-02 counter-example
    (20_000, 19_900, 10_100, "FUTURE_ROW"),                     # reception in the future of the publication
])
def test_gpt_i3_02_incoherent_times_are_excluded(rcv, src, now, why):
    lv = store()
    offer(lv, "okx", rcv=rcv, src=src)
    a = agg(lv.document(now))
    assert a["included"] == [] and a["excluded"]["okx"] == why and a["pressure"] is None
    assert lv.document(now)["assets"]["BTC"]["venues"]["okx"]["time_state"] == why


def test_gpt_i3_02_clock_regression_is_excluded():
    lv = ml.Levels(("BTC",), VENUES, ACTIVE, lambda: 10_500, Mono())   # computed at 10 500
    offer(lv, "okx", rcv=10_000, src=9_900)
    a = agg(lv.document(10_200))                                     # publication clock went back
    assert a["excluded"]["okx"] == "CLOCK_REGRESSION" and a["included"] == []


def test_zero_denominator_and_composition_change():
    lv = store()
    wide = {"bids": [[99.0, 1.0], [90.0, 1.0]], "asks": [[101.0, 1.0], [110.0, 1.0]]}
    lv.offer("BTC", "okx", wide, 1.0, ref(1, 1), {"received_ms": 10_000, "exchange_ms": 9_900}, "BTC/USDT:USDT")
    first = agg(lv.document(10_100))
    assert first["included"] == ["okx"] and first["pressure"] is None and first["state"] == "EMPTY_BOTH_SIDES"
    assert first["composition_changed"] is False
    offer(lv, "bitget")
    assert agg(lv.document(10_200))["composition_changed"] is True


def test_join_only_on_the_same_book_ref():
    row = {"status": "ok", "book_ref": ref(1, 5)}
    assert ml.join_ok(row, {"status": "ok", "book_ref": ref(1, 5)})
    assert not ml.join_ok(row, {"status": "ok", "book_ref": ref(1, 6)})
    assert not ml.join_ok(row, {"status": "ok"}) and not ml.join_ok({"status": "ok"}, {"status": "ok"})


def test_document_is_strict_json():
    lv = store()
    offer(lv, "okx")
    json.dumps(lv.document(10_100), allow_nan=False)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(pd, "RETRY_DELAY", 0.02)
    monkeypatch.setattr(pd, "WATCH_TIMEOUT", 5.0)          # no stall in these scenarios: robust to slow runners


async def test_collector_publishes_levels_from_the_same_validated_version(tmp_path, fast):
    path = tmp_path / "books.json"
    plan = {v: Script(period=0.05, levels=200) for v in pd.VENUES}
    plan["gate"] = Script(period=0.05, levels=200, break_after=40, break_count=10**6)
    task = asyncio.create_task(pd.collect(path, 0, feeds=Feeds(plan), foreign_wait=0.01, period=0.02))
    pairs, joined, computed, seen = 0, 0, {}, {}
    for _ in range(150):
        await asyncio.sleep(0.02)
        try:
            books, levels = json.loads(path.read_text()), json.loads(path.with_name("levels.json").read_text())
        except (FileNotFoundError, ValueError):
            continue
        assert levels["schema"] == "meo-levels/1"
        for a in pd.ASSETS:
            for v in pd.VENUES:
                brow = books["assets"][a][v]
                if brow["status"] == "ok":
                    seen[brow["book_ref"]] = (brow["bid"], brow["ask"])
                row = levels["assets"][a]["venues"][v]
                if row["status"] != "ok":
                    continue
                pairs += 1
                assert row["received_ms"] <= row["computed_ms"]
                computed.setdefault((a, v), set()).add(row["received_ms"])
                if row["book_ref"] in seen:                    # same version: same best prices, exactly
                    joined += 1
                    assert (row["bid"], row["ask"]) == seen[row["book_ref"]]
                    assert ml.join_ok(row, {"status": "ok", "book_ref": row["book_ref"]})
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert pairs > 100 and joined > 0
    for stamps in computed.values():                      # effective 1 Hz, whatever the generation
        stamps = sorted(stamps)
        for t0, t1 in zip(stamps, stamps[1:]):
            assert t1 - t0 >= ml.MIN_INTERVAL_MS - 20


async def test_levels_rows_never_survive_a_failure_of_the_pair(tmp_path, fast):
    path = tmp_path / "books.json"
    plan = {v: Script(period=0.01) for v in pd.VENUES}
    plan["okx"] = Script(period=0.01, break_after=5, break_count=10**6)
    task = asyncio.create_task(pd.collect(path, 0, feeds=Feeds(plan), foreign_wait=0.01, period=0.02))
    trail = []
    for _ in range(150):
        await asyncio.sleep(0.01)
        try:
            row = json.loads(path.with_name("levels.json").read_text())["assets"]["BTC"]["venues"]["okx"]
        except (FileNotFoundError, ValueError):
            continue
        trail.append((row["status"], ml.generation(row["book_ref"])[1] if row["status"] == "ok" else None))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert any(s != "ok" for s, _ in trail) and any(s == "ok" for s, _ in trail)
    last_ok, broke = None, False
    for status, gen in trail:
        if status != "ok":
            broke = True
        else:
            if broke and last_ok is not None:
                assert gen > last_ok                    # after a break, never the pre-break row again
            last_ok, broke = gen, False


async def test_i2_i3_recreation_never_leaves_old_epoch_depth_eligible(tmp_path, monkeypatch):
    """I2 recreates kucoinfutures' client (stalled pair) while its depth rows are available: no row of the old
    epoch is ever eligible after the invalidation."""
    for name, value in (("WATCH_TIMEOUT", 0.3), ("RETRY_DELAY", 0.02), ("BACKOFF_BASE", 0.05),
                        ("BACKOFF_CAP", 0.2), ("SUPERVISE_PERIOD", 0.02), ("RECREATE_WINDOW", 0.0),
                        ("CONNECT_DELAYS", (0.02, 0.04))):
        monkeypatch.setattr(pd, name, value)
    monkeypatch.setattr(ml, "MIN_INTERVAL_MS", 50)
    path = tmp_path / "books.json"
    plan = {v: Script(period=0.01) for v in pd.VENUES}
    plan["kucoinfutures"] = Script(period=0.01, hang_symbols={"SUI"}, hang_after=3, swallow_cancels=10**6)
    task = asyncio.create_task(pd.collect(path, 0, feeds=Feeds(plan), foreign_wait=0.01, period=0.01))
    trail = []
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 30
    while loop.time() < deadline and len({e for e, *_ in trail}) < 4:    # stop on the condition, not a duration
        await asyncio.sleep(0.01)
        try:
            levels = json.loads(path.with_name("levels.json").read_text())
            rec = json.loads(path.with_name("recovery.json").read_text())
        except (FileNotFoundError, ValueError):
            continue
        k = rec["venues"]["kucoinfutures"]
        row = levels["assets"]["BTC"]["venues"]["kucoinfutures"]
        included = "kucoinfutures" in levels["assets"]["BTC"]["aggregate"][0]["included"]
        trail.append((k["epoch"], row["status"], ml.generation(row.get("book_ref")) if row["status"] == "ok"
                      else None, included))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    epochs = {e for e, *_ in trail}
    assert len(epochs) >= 3                                  # several recreations happened
    gen_by_epoch = {}
    for epoch, status, gen, included in trail:
        if status == "ok" and included:
            gen_by_epoch.setdefault(epoch, set()).add(gen[1])
    ordered = [gen_by_epoch[e] for e in sorted(gen_by_epoch)]
    for older, newer in zip(ordered, ordered[1:]):
        assert max(older) < min(newer)                       # an old-epoch generation never reappears
    assert any(s == "EPOCH_INVALIDATED" for _, s, _, _ in trail) or len(gen_by_epoch) >= 2
