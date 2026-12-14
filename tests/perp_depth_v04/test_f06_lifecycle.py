"""F06 — one writer, reads during replacement, real SIGTERM in an isolated subprocess, and cancellation
at the three phases (connect, wait, close) for the eight real ccxt.pro adapters, offline."""
import asyncio
import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from observability import perp_depth as pd
from observability.operator_api.depth_health import Unavailable, assess
from tests.perp_depth_v04.fakes import Feeds, Script

ROOT = Path(__file__).resolve().parents[2]


def spawn(path, *, blocked=False, **cfg):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM}) if blocked else None
    try:      # the child inherits the parent's signal mask, whatever it is
        return subprocess.Popen([sys.executable, "-m", "tests.perp_depth_v04.fake_collector", str(path),
                                 json.dumps(cfg)], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
    finally:
        if blocked:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def wait_publication(path, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            return assess(path)
        except Unavailable:
            time.sleep(0.02)
    raise AssertionError("no valid publication")


def stop(proc, sig=signal.SIGTERM, timeout=30):
    start = time.monotonic()
    proc.send_signal(sig)
    out, err = proc.communicate(timeout=timeout)
    return time.monotonic() - start, out, err


# ── one writer ───────────────────────────────────────────────────────────────

async def test_second_launch_on_the_same_target_is_refused_before_any_network(tmp_path):
    path = tmp_path / "books.json"
    first = asyncio.create_task(pd.collect(path, 0, feeds=Feeds({v: Script() for v in pd.VENUES}),
                                           foreign_wait=0.01, period=0.02))
    await asyncio.sleep(0.2)
    plan = {v: Script() for v in pd.VENUES}
    with pytest.raises(SystemExit, match="un autre collecteur"):
        await pd.collect(path, 0, feeds=Feeds(plan), foreign_wait=0.01, period=0.02)
    assert sum(s.created for s in plan.values()) == 0
    assert assess(path)["published_ms"] > 0          # the first writer is untouched
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first


async def test_legacy_writer_without_lock_is_detected(tmp_path):
    path = tmp_path / "books.json"
    stop_flag = threading.Event()

    def legacy():                                     # main@d5049bd style: replace without any lock
        while not stop_flag.is_set():
            tmp = tmp_path / "tmpLEGACY"
            tmp.write_text('{"published_ms": 1, "assets": {}}')
            os.replace(tmp, path)
            time.sleep(0.05)
    t = threading.Thread(target=legacy)
    t.start()
    try:
        plan = {v: Script() for v in pd.VENUES}
        with pytest.raises(SystemExit, match="encore remplacé"):
            await pd.collect(path, 0, feeds=Feeds(plan), foreign_wait=0.3, period=0.02)
        assert sum(s.created for s in plan.values()) == 0
    finally:
        stop_flag.set()
        t.join()


def test_two_processes_one_writer(tmp_path):
    path = tmp_path / "books.json"
    a = spawn(path, period=0.05)
    try:
        wait_publication(path)
        b = spawn(path, period=0.05)
        out, err = b.communicate(timeout=20)
        assert b.returncode != 0 and "un autre collecteur écrit déjà" in err
        assert sum(v["created"] for v in json.loads(out).values()) == 0
    finally:
        stop(a)


# ── reads during replacement, SIGTERM, SIGKILL ──────────────────────────────

def test_reads_during_replacement_and_sigterm(tmp_path):
    path = tmp_path / "books.json"
    proc = spawn(path, period=0.005)                  # 200 replacements/s, far above the 1 Hz target
    wait_publication(path)
    causes = {}
    reads = 0
    end = time.monotonic() + 3
    while time.monotonic() < end:
        reads += 1
        try:
            doc = assess(path)
            assert doc["coverage"]["universe"] == 40
        except Unavailable as exc:
            causes[exc.cause] = causes.get(exc.cause, 0) + 1
    assert reads > 500
    # Retry once when the inode changed: no false "no producer" observed under this rate.
    assert causes.get("UNLOCKED", 0) <= reads * 0.001, causes
    assert "INVALID" not in causes
    elapsed, out, err = stop(proc)
    counters = json.loads(out)
    assert proc.returncode == 0 and "arrêt demandé" in err, err
    assert elapsed < 5, elapsed
    assert all(v["open_sessions"] == 0 and v["closes_done"] == v["created"] for v in counters.values())
    assert not list(tmp_path.glob(".books.json.*.tmp"))
    with pytest.raises(Unavailable) as gone:
        assess(path)
    assert gone.value.cause == "UNLOCKED"
    fd = os.open(tmp_path / ".books.json.writer", os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)    # writer lock released
    os.close(fd)
    print(json.dumps({"reads": reads, "unavailable": causes, "sigterm_exit_s": round(elapsed, 3)}))


def test_sigterm_with_slow_close_is_bounded_and_close_failure_is_visible(tmp_path):
    path = tmp_path / "books.json"
    slow = spawn(path, period=0.05, venues={v: {"close_delay": 0.5} for v in pd.VENUES})
    wait_publication(path)
    elapsed, out, _ = stop(slow)
    assert slow.returncode == 0 and 0.5 <= elapsed < 5
    assert all(v["closes_done"] == v["created"] for v in json.loads(out).values())

    hang = spawn(path, period=0.05, CLOSE_TIMEOUT=1, venues={"okx": {"close_delay": 60}})
    wait_publication(path)
    elapsed, out, err = stop(hang)
    assert hang.returncode != 0 and "fermeture : TimeoutError" in err
    assert 1 <= elapsed < 6, elapsed
    counters = json.loads(out.strip().splitlines()[-1])
    assert counters["okx"]["closes_done"] == 0 and counters["bitget"]["closes_done"] == counters["bitget"]["created"]


def test_sigkill_leftovers_are_refused_then_cleaned_by_the_next_writer(tmp_path):
    path = tmp_path / "books.json"
    proc = spawn(path, period=0.005)
    wait_publication(path)
    stop(proc, signal.SIGKILL)
    (tmp_path / ".books.json.orphan.tmp").write_text("{}")   # what a kill between write and replace leaves
    with pytest.raises(Unavailable) as err:
        assess(path)
    assert err.value.cause == "UNLOCKED"                       # the old snapshot is never served as fresh
    proc = spawn(path, period=0.05)
    doc = wait_publication(path)
    assert not list(tmp_path.glob(".books.json.*.tmp")) or all(
        p.name != ".books.json.orphan.tmp" for p in tmp_path.glob(".books.json.*.tmp"))
    assert doc["coverage"]["ok"] <= 40
    stop(proc)


# ── cancellation at three phases, real ccxt.pro adapters, offline ───────────

def real_adapter(venue, phase, log):
    import ccxt.pro as feeds
    base = getattr(feeds, venue)
    if venue == "bitfinex":
        base = pd._bitfinex_adapter(base)

    class Probe(base):
        async def load_markets(self, reload=False, params=None):
            self.open()                                # real aiohttp session, no request
            log["opened"].append(self)
            if phase == "connect":
                log["reached"].set()
                await asyncio.Event().wait()
            return {}

        def market(self, symbol):
            return {"active": True, "linear": True, "swap": True, "contractSize": 1.0}

        async def watch_order_book(self, symbol, limit=None, params=None):
            log["reached"].set() if phase == "wait" else None
            await asyncio.Event().wait()

        async def close(self, clean_instance_data=False):
            log["close_started"] += 1
            if phase == "close":
                log["reached"].set()
                await asyncio.sleep(0.3)
            await super().close()
            log["close_done"] += 1

    Probe.__name__ = venue
    return Probe


@pytest.mark.parametrize("venue", pd.VENUES)
@pytest.mark.parametrize("phase", ["connect", "wait", "close"])
async def test_cancel_at_each_phase_releases_the_real_ccxt_client(venue, phase, monkeypatch):
    monkeypatch.setattr(pd, "CONNECT_DELAYS", (0.01, 0.01))
    log = {"opened": [], "reached": asyncio.Event(), "close_started": 0, "close_done": 0}
    feeds = type("F", (), {venue: real_adapter(venue, phase, log)})
    board = pd.Board(("BTC",), (venue,))
    task = asyncio.create_task(pd._venue(feeds, venue, ("BTC",), board, pd.now_ms))
    if phase == "close":
        await asyncio.sleep(0.05)                      # observe() is waiting; first cancel starts close
        task.cancel()
    await asyncio.wait_for(log["reached"].wait(), 5)
    started = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - started < pd.CLOSE_TIMEOUT
    assert log["close_started"] == log["close_done"] == 1
    client = log["opened"][0]
    assert client.session is None and client.closed_by_user
    leftovers = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    assert not leftovers, leftovers
    assert board.rows["BTC"][venue]["status"] != "ok"


def test_read_racing_a_replacement_is_retried_not_reported_as_no_producer(tmp_path, monkeypatch):
    """Injected interleaving: the reader opened inode A; before it tests the lock, the producer publishes
    B and releases A (its normal sequence). R4 would report "no collector"; V04 re-reads once."""
    scope = assess.__globals__        # the module that `assess` really uses, even after a reload elsewhere
    path = tmp_path / "books.json"
    t = time.time_ns() // 1_000_000

    def publish(name):
        doc = {"published_ms": t, "assets": {}}
        tmp = tmp_path / name
        tmp.write_text(json.dumps(doc))
        f = open(tmp, "rb")  # noqa: SIM115
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.replace(tmp, path)
        return f
    held = publish("a")
    real, calls = scope["_locked"], []

    def racing(stream):
        calls.append(1)
        if len(calls) == 1:
            nonlocal held
            successor = publish("b")
            held.close()                      # A released only after B is visible
            held = successor
        return real(stream)
    monkeypatch.setitem(scope, "_locked", racing)
    assert assess(path)["published_ms"] == t
    assert len(calls) == 2                    # first look saw A unlocked, second read B locked
    held.close()


def test_sigterm_still_works_when_the_parent_blocked_it(tmp_path):
    """Found in the full suite: a parent with SIGTERM blocked made the child deaf to SIGTERM."""
    path = tmp_path / "books.json"
    proc = spawn(path, blocked=True, period=0.05)
    wait_publication(path)
    elapsed, _, err = stop(proc)
    assert proc.returncode == 0 and "arrêt demandé" in err and elapsed < 5



def _plan(**special):
    out = {v: Script(period=0.0005) for v in pd.VENUES}
    out.update(special)
    return out


def _isolated(scenario, limit=60):
    """Run ``scenario`` on its own loop in a daemon thread: a regression fails the test instead of
    hanging the whole suite (on CI the hang lasted until the 6 h job timeout)."""
    box = {}

    def target():
        try:
            box["result"] = asyncio.run(scenario())
        except BaseException as exc:  # noqa: BLE001 — surfaced below, in the test thread
            box["error"] = exc
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(limit)
    assert not thread.is_alive(), "the collector stop hung"
    if "error" in box:
        raise box["error"]
    return box["result"]


async def _cancel_after(path, plan, delay):
    task = asyncio.create_task(pd.collect(path, 0, feeds=Feeds(plan), foreign_wait=0.0, period=0.01))
    await asyncio.sleep(delay)
    task.cancel()
    done, _ = await asyncio.wait({task}, timeout=5)
    orphans = asyncio.all_tasks() - {asyncio.current_task()}
    return bool(done) and task.cancelled() and not orphans


def test_stop_is_bounded_when_a_venue_consumes_the_cancellation(tmp_path):
    """A client that swallows one cancellation (seen on CI: Python 3.11 wait_for) must not hang the stop."""
    plan = _plan(okx=Script(period=0.0005, swallow_cancels=1))
    assert _isolated(lambda: _cancel_after(tmp_path / "books.json", plan, 0.1))
    assert plan["okx"].swallowed == 1
    assert all(s.open_sessions == 0 for s in plan.values())


def test_stop_never_hangs_whatever_the_cancel_instant(tmp_path):
    """Before the fix 3 stops out of 16 hung (cancel landing in the iteration where a watch completed)."""
    import random
    rng = random.Random(1)

    async def scenario():
        for i in range(60):
            plan = _plan()
            stopped = await _cancel_after(tmp_path / f"books{i}.json", plan, 0.02 + rng.random() * 0.03)
            assert stopped, f"stop {i} hung"
            assert all(s.open_sessions == 0 for s in plan.values())
        return True
    assert _isolated(scenario)
