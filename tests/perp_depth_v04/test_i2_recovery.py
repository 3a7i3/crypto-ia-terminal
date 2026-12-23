"""EX-MKT-01 I2 — autonomous recovery of the depth collector, on offline fakes (no socket).

Scenarios A1–A9 of the I2 plan: a venue that comes back is resumed without the 6 h rotation, an isolated
failure never cuts the other pairs, no book_ref is reissued, no late book is published, attempts are bounded.
Delays are shortened by monkeypatch; the random source is seeded; time is simulated (simulated_time.py), so the
speed of the runner plays no part.
"""
import asyncio
import json
import random
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from observability import perp_depth as pd
from tests.perp_depth_v04 import fakes
from tests.perp_depth_v04.fakes import Feeds, Script
from tests.perp_depth_v04.simulated_time import simulated


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(pd, "CONNECT_DELAYS", (0.02, 0.04))
    monkeypatch.setattr(pd, "RETRY_DELAY", 0.02)
    # Tests that need a stall shorten it themselves (stall()).
    monkeypatch.setattr(pd, "WATCH_TIMEOUT", 5.0)
    monkeypatch.setattr(pd, "BACKOFF_BASE", 0.05)
    monkeypatch.setattr(pd, "BACKOFF_CAP", 0.2)
    monkeypatch.setattr(pd, "SUPERVISE_PERIOD", 0.02)
    monkeypatch.setattr(pd, "CLOSE_TIMEOUT", 1)


def stall(monkeypatch):
    monkeypatch.setattr(pd, "WATCH_TIMEOUT", 0.3)


def plan(**special):
    out = {v: Script(period=0.02) for v in pd.VENUES}
    out.update(special)
    return out


async def run(path, scripts, seconds, *, during=None, sample=0.01, until=None):
    """Collector on fakes, for simulated seconds. Returns raw books samples and the last recovery document."""
    loop = asyncio.get_running_loop()
    epoch_ms = pd.now_ms()

    def clock():
        return epoch_ms + round(loop.time() * 1000)

    # The fakes stamp their books with the same clock, otherwise simulated time would make them look lagged.
    with mock.patch.object(fakes, "time", SimpleNamespace(time_ns=lambda: clock() * 1_000_000)):
        return await _run(path, scripts, seconds, during, sample, until, clock)


async def _run(path, scripts, seconds, during, sample, until, clock):
    samples = []
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(pd.collect(path, 0, feeds=Feeds(scripts), foreign_wait=0.01, period=0.02,
                                          rng=random.Random(7), clock=clock, mono=loop.time))
    start = loop.time()
    while loop.time() - start < seconds:
        await asyncio.sleep(sample)
        if during and loop.time() - start > during[0]:
            during[1]()
            during = None
        try:
            samples.append(json.loads(path.read_text()))
            if until and until(json.loads(path.with_name("recovery.json").read_text())):
                break                                   # condition reached
        except (FileNotFoundError, ValueError):
            pass
    recovery = json.loads(path.with_name("recovery.json").read_text())
    stop = loop.time()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    recovery["stop_s"] = loop.time() - stop
    return samples, recovery


def refs(samples, asset, venue):
    out = []
    for s in samples:
        row = s["assets"][asset][venue]
        if row["status"] == "ok" and (not out or out[-1] != row["book_ref"]):
            out.append(row["book_ref"])
    return [json.loads(r) for r in out]


def no_reissue(rs):
    """Same session, never the same (generation, sequence) twice, sequence strictly increasing."""
    assert len({r[3] for r in rs}) <= 1
    seqs = [r[5] for r in rs]
    assert seqs == sorted(set(seqs))


# ── A1: more failures than the startup burst, then the venue comes back ──

@simulated
async def test_a1_venue_resumes_after_the_startup_burst(tmp_path):
    scripts = plan(okx=Script(period=0.02, load_failures=4))
    samples, rec = await run(tmp_path / "books.json", scripts, 1.5)
    last = samples[-1]["assets"]
    assert all(last[a]["okx"]["status"] == "ok" for a in pd.ASSETS)
    v = rec["venues"]["okx"]
    assert (v["connect_attempts"], v["connect_failures"], v["state"]) == (5, 4, "READY")
    assert scripts["okx"].created == 5 and scripts["okx"].open_sessions == 0     # every client closed
    for a in pd.ASSETS:
        assert v["pairs"][a]["time_to_first_valid_ms"] is not None
        assert v["pairs"][a]["time_to_first_fresh_ms"] is not None


@simulated
async def test_a1_main_before_i2_would_have_given_up(tmp_path):
    """Before/after reference: three failures were final. Now the fourth attempt happens."""
    scripts = plan(okx=Script(period=0.02, load_failures=3))
    samples, rec = await run(tmp_path / "books.json", scripts, 1.0)
    assert scripts["okx"].loads == 4 and samples[-1]["assets"]["BTC"]["okx"]["status"] == "ok"


# ── A2: prolonged failure, effective bound on attempts (GPT-I2-01) ──

def test_a2_attempts_bounded_in_every_sliding_hour_with_real_constants(monkeypatch):
    """Pure simulation with the production constants and a controlled clock: 6 h of failure."""
    for name, value in (("CONNECT_DELAYS", (1, 3)), ("BACKOFF_BASE", 5.0), ("BACKOFF_CAP", 300.0)):
        monkeypatch.setattr(pd, name, value)
    rng, now = random.Random(1), [0.0]
    window, backoff = pd.AttemptWindow(lambda: now[0]), pd.Backoff(rng)
    attempts, n = [], 0
    while now[0] < 6 * 3600:
        now[0] += window.delay()
        window.times.append(now[0])
        attempts.append(now[0])
        n += 1
        now[0] += pd.CONNECT_DELAYS[n - 1] if n <= len(pd.CONNECT_DELAYS) else backoff.next()
    worst = max(sum(1 for t in attempts if s <= t < s + 3600) for s in attempts)
    assert worst <= pd.ATTEMPTS_PER_HOUR == 12
    plateau = [b - a for a, b in zip(attempts[20:], attempts[21:])]
    assert min(plateau) >= pd.BACKOFF_CAP                     # jitter only lengthens: 12/h is the ceiling
    assert len([t for t in attempts if t >= 2 * 3600 and t < 3 * 3600]) <= 12


@simulated
async def test_a2_window_holds_even_with_tiny_delays(tmp_path, monkeypatch):
    monkeypatch.setattr(pd, "ATTEMPTS_PER_HOUR", 4)
    monkeypatch.setattr(pd, "ATTEMPT_WINDOW", 0.6)
    scripts = plan(okx=Script(period=0.02, load_failures=10**6))
    _, rec = await run(tmp_path / "books.json", scripts, 1.3)
    assert scripts["okx"].loads <= 4 * 3                     # ≤ 4 per 0.6 s window over 1.3 s
    assert rec["venues"]["okx"]["window_waits"] >= 1
    assert scripts["okx"].open_sessions == 0


# ── A3: market absent, then listed again: one shared catalogue check per venue ──

@simulated
async def test_a3_reappeared_market_is_resumed_by_the_shared_catalogue_check(tmp_path, monkeypatch):
    monkeypatch.setattr(pd, "CATALOG_PERIOD", 0.3)
    script = Script(period=0.02, absent={"SUI", "DOGE"})
    samples, rec = await run(tmp_path / "books.json", plan(gate=script), 1.4,
                             during=(0.5, lambda: script.absent.clear()))
    seq = [s["assets"]["SUI"]["gate"]["status"] for s in samples]
    assert "absent" in seq and seq[-1] == "ok"
    v = rec["venues"]["gate"]
    assert v["catalog_reloads"] >= 1 and script.loads == 1 + v["catalog_reloads"]
    assert script.created == 1 and v["client_recreations"] == 0          # no client recreated for this


# ── A4: one silent asset; healthy pairs undisturbed ──

@simulated
async def test_a4_one_stalled_pair_is_resubscribed_alone(tmp_path, monkeypatch):
    stall(monkeypatch)
    scripts = plan(okx=Script(period=0.02, hang_symbols={"SUI"}, hang_after=5))
    samples, rec = await run(tmp_path / "books.json", scripts, 2.5)
    v = rec["venues"]["okx"]
    assert v["client_recreations"] == 0 and scripts["okx"].created == 1
    assert scripts["okx"].unwatches >= 2
    assert v["pairs"]["SUI"]["errors"].get("TimeoutError", 0) >= 2
    for a in ("BTC", "ETH", "SOL", "DOGE"):
        assert samples[-1]["assets"][a]["okx"]["status"] == "ok"
        assert v["pairs"][a]["attempts"] == 0
        no_reissue(refs(samples, a, "okx"))


@simulated
async def test_a4_a_frozen_runner_is_not_a_stall(tmp_path, monkeypatch):
    """The process is really blocked for longer than WATCH_TIMEOUT: no healthy pair is blamed."""
    stall(monkeypatch)
    samples, rec = await run(tmp_path / "books.json", plan(), 1.0, during=(0.5, lambda: time.sleep(0.7)))
    for v in pd.VENUES:
        assert rec["venues"][v]["client_recreations"] == 0
        for a in pd.ASSETS:
            assert samples[-1]["assets"][a][v]["status"] == "ok"
            assert rec["venues"][v]["pairs"][a]["attempts"] == 0


@simulated
async def test_a4_venue_without_unwatch_recreates_at_most_once_per_window(tmp_path, monkeypatch):
    stall(monkeypatch)
    monkeypatch.setattr(pd, "RECREATE_WINDOW", 30.0)
    scripts = plan(kucoinfutures=Script(period=0.02, hang_symbols={"SUI"}, hang_after=5))
    samples, rec = await run(tmp_path / "books.json", scripts, 30.0,
                             until=lambda r: r["venues"]["kucoinfutures"]["recreations_deferred"] >= 1)
    v = rec["venues"]["kucoinfutures"]
    assert v["client_recreations"] == 1 and v["last_recreation_reason"] == "PAIR_STALLED"
    assert scripts["kucoinfutures"].unwatches == 0
    assert v["recreations_deferred"] >= 1                     # the stall continued, the window held
    assert scripts["kucoinfutures"].created == 2 and scripts["kucoinfutures"].open_sessions == 0
    for a in ("BTC", "ETH"):
        rs = refs(samples, a, "kucoinfutures")
        no_reissue(rs)
        assert samples[-1]["assets"][a]["kucoinfutures"]["status"] == "ok"


# ── A5: a lagged source is a state, never a reconnection ──

@simulated
async def test_a5_lagged_source_triggers_nothing(tmp_path, monkeypatch):
    scripts = plan(htx=Script(period=0.02, lag_ms=3000))
    samples, rec = await run(tmp_path / "books.json", scripts, 0.8)
    v = rec["venues"]["htx"]
    assert v["client_recreations"] == 0 and scripts["htx"].unwatches == 0 and scripts["htx"].created == 1
    assert all(p["attempts"] == 0 and p["time_to_first_fresh_ms"] is None for p in v["pairs"].values())
    assert samples[-1]["assets"]["BTC"]["htx"]["fresh_at_receipt"] is False


# ── A6 / A7: late deliveries during the replacement (GPT-I2-02) and repeated rotations ──

@simulated
async def test_a6_a7_late_books_of_a_replaced_client_are_never_published(tmp_path, monkeypatch):
    stall(monkeypatch)
    monkeypatch.setattr(pd, "RECREATE_WINDOW", 0.0)            # rotate as often as the stall allows
    script = Script(period=0.02, hang_symbols={"SUI"}, hang_after=0, swallow_cancels=10**6)
    samples, rec = await run(tmp_path / "books.json", plan(bitfinex=script), 30.0, sample=0.005,
                             until=lambda r: r["venues"]["bitfinex"]["client_recreations"] >= 3)
    v = rec["venues"]["bitfinex"]
    assert v["client_recreations"] >= 3
    assert v["late_rejected"] >= 1                              # delivered during the stop, rejected
    assert script.open_sessions <= 1 and script.closes_done >= v["client_recreations"]
    for a in ("BTC", "ETH", "SOL", "DOGE"):
        rs = refs(samples, a, "bitfinex")
        no_reissue(rs)
        gens = [r[4] for r in rs]
        assert gens == sorted(gens)
    assert len(asyncio.all_tasks()) < 60                        # no growing leak of tasks


# ── A8: stop while waiting for the next attempt ──

@simulated
async def test_a8_stop_during_backoff_is_prompt_and_clean(tmp_path, monkeypatch):
    monkeypatch.setattr(pd, "BACKOFF_BASE", 30.0)
    monkeypatch.setattr(pd, "BACKOFF_CAP", 300.0)
    scripts = plan(okx=Script(period=0.02, load_failures=10**6))
    _, rec = await run(tmp_path / "books.json", scripts, 0.5)
    assert rec["venues"]["okx"]["state"] == "BACKOFF" and rec["venues"]["okx"]["next_attempt_in_ms"] > 20_000
    assert rec["stop_s"] < 1.5 and all(s.open_sessions == 0 for s in scripts.values())


# ── A9: a neighbour's failure never touches healthy pairs ──

@simulated
async def test_a9_healthy_pairs_unaffected_by_neighbour_failures(tmp_path):
    scripts = plan(okx=Script(period=0.02, load_failures=10**6),
                   gate=Script(period=0.02, break_after=3, break_count=10**6))
    samples, rec = await run(tmp_path / "books.json", scripts, 1.0)
    for v in ("bitget", "htx", "mexc"):
        assert rec["venues"][v]["client_recreations"] == 0
        for a in pd.ASSETS:
            assert rec["venues"][v]["pairs"][a]["attempts"] == 0
            no_reissue(refs(samples, a, v))


def test_recovery_document_is_strict_json_and_separate(tmp_path):
    r = pd.Recovery(pd.ASSETS, pd.VENUES, rng=random.Random(1))
    doc = r.document(1)
    json.dumps(doc, allow_nan=False)
    assert doc["schema"] == "meo-recovery/1" and set(doc["venues"]) == set(pd.VENUES)
    pd._write_recovery(tmp_path / "books.json", doc)
    assert not (tmp_path / "books.json").exists() and (tmp_path / "recovery.json").exists()


# ── GPT-I2-03: an instrument that disappears from the catalogue never stops the supervisor ──

@simulated
async def test_gpt_i2_03_inactive_then_delisted_then_relisted(tmp_path, monkeypatch):
    monkeypatch.setattr(pd, "CATALOG_PERIOD", 0.2)
    script = Script(period=0.02, absent={"SUI"})
    steps = iter([lambda: script.delisted.add("SUI"),                     # SUI vanishes at the next reload
                  lambda: (script.delisted.clear(), script.absent.clear())])  # ... then is listed again
    samples, rec = await run(tmp_path / "books.json", plan(okx=script), 2.4,
                             during=(0.3, lambda: next(steps)()))
    mid = [s for s in samples if s["assets"]["SUI"]["okx"]["status"] == "absent"]
    btc = [s["assets"]["BTC"]["okx"]["status"] for s in samples]
    assert mid and "ok" in btc and set(btc[btc.index("ok"):]) == {"ok"}     # once live, BTC never interrupted
    v = rec["venues"]["okx"]
    assert v["catalog_reloads"] >= 2 and v["client_recreations"] == 0 and v["state"] == "READY"
    no_reissue(refs(samples, "BTC", "okx"))


@simulated
async def test_gpt_i2_03_absence_kept_then_reappearance(tmp_path, monkeypatch):
    monkeypatch.setattr(pd, "CATALOG_PERIOD", 0.2)
    script = Script(period=0.02, delisted={"SUI"})                         # missing from the start
    samples, rec = await run(tmp_path / "books.json", plan(okx=script), 1.0)
    assert samples[-1]["assets"]["SUI"]["okx"]["status"] == "absent"      # stays absent, rechecked
    assert rec["venues"]["okx"]["catalog_reloads"] >= 2
    assert all(samples[-1]["assets"][a]["okx"]["status"] == "ok" for a in ("BTC", "ETH", "SOL", "DOGE"))
    script2 = Script(period=0.02, delisted={"SUI"})
    samples, rec = await run(tmp_path / "b2.json", plan(okx=script2), 1.4,
                             during=(0.5, lambda: script2.delisted.clear()))
    assert samples[-1]["assets"]["SUI"]["okx"]["status"] == "ok"
    assert rec["venues"]["okx"]["client_recreations"] == 0 and script2.created == 1
