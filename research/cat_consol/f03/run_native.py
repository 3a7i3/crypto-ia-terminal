"""Offline binding to pinned modules, one process per release. Never run collector services."""

import datetime
import json
import os
import resource
import statistics
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path
from bridge import Bridge, verify, current_boot
from journal import Session, pack, stamp, sha
from adapters import origin


def firewall(event, args):
    if event.startswith("socket."):
        raise RuntimeError("network disabled: " + event)


sys.addaudithook(firewall)
BASE = 1798415100000
BOOT = current_boot()
ASSETS = "BTC ETH SOL XRP DOGE ADA LINK".split()
NAMES = dict(
    OKX="{}-USDT-SWAP",
    MEXC="{}_USDT",
    GATE="{}_USDT",
    BITGET="{}USDT",
    KUCOIN="{}USDTM",
    HTX="{}-USDT",
    KRAKEN="PF_{}USD",
    HYPERLIQUID="{}",
    COINBASE="{}-PERPETUAL",
)


def catalog(v, a):
    name = NAMES[v].format("XBT" if a == "BTC" and v == "KUCOIN" else a)
    return dict(
        asset=a,
        native=name,
        venue=v,
        market="perpetual",
        quote="USDT"
        if v in ("OKX", "MEXC", "GATE", "BITGET", "KUCOIN", "HTX")
        else "USD",
        size=1,
        per=1,
        selector="fixture",
        from_ms=BASE - 500000,
        until_ms=BASE + 3600000,
    )


def trade(v, at, n):
    price = "100"
    if v == "MEXC":
        return dict(i=n, t=at, p=price, v=1, T=1)
    if v == "OKX":
        return dict(tradeId=str(n), ts=str(at), px=price, sz="1", side="buy")
    if v in ("BITGET", "KUCOIN"):
        return dict(
            tradeId=str(n),
            ts=at * (1000000 if v == "KUCOIN" else 1),
            price=price,
            size=1,
            side="buy",
        )
    if v == "HTX":
        return dict(id=n, ts=at, price=price, amount=2, direction="buy")
    if v == "GATE":
        return dict(id=n, create_time_ms=str(Decimal(at) / 1000), price=price, size=1)
    if v == "COINBASE":
        return dict(trade_seq=n, timestamp=at, price=price, amount=1, direction="buy")
    if v == "KRAKEN":
        iso = datetime.datetime.fromtimestamp(
            at / 1000, datetime.timezone.utc
        ).isoformat(timespec="milliseconds")
        return dict(
            uid=str(n),
            time=iso[:23] + "Z",
            price=price,
            size=1,
            side="buy",
            type="fill",
        )
    if v == "HYPERLIQUID":
        return dict(tid=n, time=at, px=price, sz=1, side="B")
    raise KeyError(v)


class Response:
    def __init__(self, v, rows):
        self.v, self.rows, self.pages = v, rows, 0
        self.received = None

    def data(self, *args, **kwargs):
        self.pages += 1
        rows = self.rows if self.pages == 1 else []
        if self.v == "HTX":
            rows = [dict(data=rows[::-1])]
        if self.v == "COINBASE":
            rows = {"trades": rows}
        if self.v == "KRAKEN":
            rows = {"history": rows[::-1]}
        self.received = stamp()
        return rows


class CaptureLock:
    def __init__(self, lock):
        self.lock = lock

    def __enter__(self):
        return self.lock.__enter__()

    def __exit__(self, *args):
        self.capture = stamp()
        return self.lock.__exit__(*args)


def state(cat, serial):
    s = Session(BOOT, str(serial), cat)
    s.replace(0)
    return s


def binding(s, clock, received, decoded, applied, captured, **extra):
    # Wall time is virtual in replay. Monotonic readings are real on this host.
    return s.snapshot(
        segment="integration",
        cycle=clock,
        receive=received,
        decode=decoded,
        apply=applied,
        capture=captured,
        sync=True,
        batch=str(clock),
        rank=0,
        **extra,
    )


def tape(root, side, mode):
    from observability.market_tape import collect as c
    from observability.scanner_radar.venues import Listing

    if hasattr(c, "shared"):
        c.shared.key = lambda: None
    readings = {}
    for line in Path("fixtures/synthetic56.txt").read_text().splitlines():
        a, w, e, f, p = line.split()
        readings.setdefault(int(w), {})[a] = int(e)
    cycles = (
        sorted(readings)
        if mode == "synthetic56"
        else [BASE + i * 5000 for i in range(26 if mode == "stall" else 8)]
    )
    histories = {}
    first = {}
    ticks = []
    count = 0
    (root / "state").mkdir()
    (root / "live").mkdir()
    for i, clock in enumerate(cycles):
        c.now_ms = lambda: clock
        if i == 0 or (mode == "restart" and i == 4):
            tape = c.Tape(root / "state", root / "live", assets=ASSETS)
            tape._traders_ms = clock
            feeds = {}
            states = {}
            for a, book in tape.books.items():
                if side.on:
                    book.lock = CaptureLock(book.lock)
                for v in c.READERS:
                    cat = catalog(v, a)
                    item = Listing(cat["native"], a, 1, Decimal(1))
                    feeds[a, v] = c.Feed(v, item, book)
                    states[a, v] = state(cat, i)
        starts = time.perf_counter_ns()
        events = {}
        for v, reader in c.READERS.items():
            queued = stamp()
            for a in ASSETS:
                feed = feeds[a, v]
                s = states[a, v]
                if mode == "stall" and i > 0 and v == "OKX" and a != "BTC":
                    # No call at all: other exchanges continue to tick.
                    if side.on:
                        q, req, recv, obs, n = first[a, v]
                        events[a, v] = (q, req, recv, dict(obs, fetched=None), 0)
                    continue
                hist = histories.setdefault((a, v), [])
                ts = clock - 150
                if v == "OKX":
                    if mode == "synthetic56":
                        ts = readings[clock][a]
                    if mode == "capture" and i == 0:
                        ts = (
                            clock
                            + 1800
                            - dict(
                                zip(
                                    ASSETS,
                                    [
                                        22300,
                                        124800,
                                        124400,
                                        123600,
                                        125600,
                                        125000,
                                        128800,
                                    ],
                                )
                            )[a]
                        )
                    if mode == "cold" and i < 2 or mode == "restart" and i in (4, 5):
                        ts = clock - 125000
                skip = mode == "slow" and v == "OKX" and a == "ETH" and i in (3, 4)
                if not skip and (not hist or ts > hist[-1][0]):
                    hist.append((ts, trade(v, ts, len(hist) + 1)))
                client = Response(v, [x[1] for x in hist[-2:][::-1]])
                request = stamp()
                if mode == "slow" and v == "OKX" and a == "ETH" and i in (3, 4):
                    time.sleep(0.02)
                if side.on:
                    take = feed.book.take
                    observed = {}

                    def measured(feed_arg, trades, joined, asked_ms):
                        observed["decoded"] = stamp()
                        observed["joined"] = joined
                        observed["fetched"] = max(
                            (x.at_ms for x in trades), default=None
                        )
                        take(feed_arg, trades, joined, asked_ms)
                        observed["applied"] = stamp()

                    feed.book.take = measured
                if getattr(reader, "streamed", False):
                    client.received = stamp()
                    tape.take_stream(
                        c.HyperStream(), feed, client.rows, BASE - 500000, clock
                    )
                else:
                    tape.poll(client, reader, feed.book, feed, time.monotonic())
                if side.on:
                    feed.book.take = take
                    observed["visible"] = max(
                        (x[0] for x in feed.book.recent if x[1] == v), default=None
                    )
                    s.applied(hist[-1][0], s.version, s.version + 1)
                    events[a, v] = (
                        queued,
                        request,
                        client.received,
                        observed,
                        client.pages,
                    )
        if i == 0:
            first.update(events)
        # Freeze the actual atomic live file immediately after its writer returns.
        dest = root / "native" / str(clock)
        dest.mkdir(parents=True)
        original = tape.write

        def record(path, doc):
            original(path, doc)
            if doc.get("schema") == "market-tape-hour/1":
                folder = root / "hours" / str(clock)
                folder.mkdir(parents=True, exist_ok=True)
                os.link(path, folder / path.name)
            if doc.get("schema") != "market-tape-live/1":
                return
            pub = stamp()
            os.link(path, dest / path.name)
            if not side.on:
                return
            a = doc["symbol"].split("_")[0]
            raw = path.read_bytes()
            captured = tape.books[a].lock.capture
            for v in c.READERS:
                s = states[a, v]
                q, req, recv, obs, n = events[a, v]
                tr = binding(
                    s,
                    clock,
                    recv,
                    obs["decoded"],
                    obs["applied"],
                    captured,
                    kind="trade",
                    queued_ns=q[1],
                    polled=not (
                        mode == "stall" and i > 0 and v == "OKX" and a != "BTC"
                    ),
                    local_cycle=local_cycle,
                    fetched=obs["fetched"],
                    joined=obs["joined"],
                    transport="stream" if v == "HYPERLIQUID" else "page",
                    request_ns=req[1],
                    pages=n,
                    holes=0,
                    recovery=(
                        mode == "cold" and i < 2 or mode == "restart" and i in (4, 5)
                    ),
                    last_event=obs["visible"],
                )
                side.send(dest / path.name, 0, raw, s.catalog, tr, pub)

        tape.write = record
        local_cycle = stamp()
        tape.flush()
        tape.write = original
        count += len(ASSETS) * len(c.READERS)
        ticks.append((time.perf_counter_ns() - starts) / 1e6)
    return ticks, count


def books(root, side, mode):
    from observability.market_books import collect as c
    from observability.scanner_radar.venues import Listing

    assets = ("BTC", "ETH", "SOL")
    rr = c.Recorder(root / "native", root, names=tuple(c.FEEDS))
    sessions = {}
    for r in rr.readers:
        for a in assets:
            cat = catalog(r.name, a)
            item = Listing(cat["native"], a, 1, Decimal(1))
            r.lines[item.contract] = c.Line(a, item)
            sessions[r.name, a] = Session(BOOT, "book", cat)
        if side.on:
            r.lock = CaptureLock(r.lock)
    offsets = {}
    counts = 0
    ticks = []
    for i in range(8):
        start = time.perf_counter_ns()
        clock = BASE + 1000 * i
        c.now_ms = lambda: clock
        pending = {}
        for r in rr.readers:
            for name, line in r.lines.items():
                a = line.asset
                v = r.name
                s = sessions[v, a]
                bids = [["99", "2"], ["1", "1"]]
                asks = [["101", "1"], ["200", "1"]]
                ts = clock - 90
                version = 100 + i
                action = "snapshot" if i in (0, 4) else "update"
                if v == "BITGET":
                    data = dict(
                        ts=str(ts), pseq=version - 1, seq=version, bids=bids, asks=asks
                    )
                    doc = dict(
                        arg=dict(instId=name, channel="books"),
                        action=action,
                        data=[data],
                    )
                elif v == "GATE":
                    data = dict(
                        s="ob." + name + ".400",
                        U=version,
                        u=version,
                        t=ts,
                        b=bids,
                        a=asks,
                        full=action == "snapshot",
                    )
                    doc = dict(event="update", channel="futures.obu", result=data)
                elif v == "HTX":
                    doc = dict(
                        ch="market." + name + ".depth.size_150.high_freq",
                        tick=dict(
                            event=action, version=version, ts=ts, bids=bids, asks=asks
                        ),
                    )
                    data = doc
                elif v == "OKX":
                    data = dict(
                        ts=str(ts),
                        prevSeqId=version - 1,
                        seqId=version,
                        bids=bids,
                        asks=asks,
                    )
                    doc = dict(
                        arg=dict(instId=name, channel="books"),
                        action="snapshot" if i in (0, 4) else "update",
                        data=[data],
                    )
                else:
                    doc = dict(
                        channel="push.depth",
                        symbol=name,
                        ts=ts,
                        data=dict(begin=version, end=version, bids=bids, asks=asks),
                    )
                    if i % 2 == 0:
                        doc["data"]["cts"] = ts
                    data = doc
                    if v == "KUCOIN":
                        data = dict(timestamp=ts, sequence=version, change="99,buy,2")
                        doc = dict(
                            type="message",
                            topic="/contractMarket/level2:" + name,
                            data=data,
                        )

                    class Photo:
                        def data(self, path):
                            return dict(
                                sequence=version - 1,
                                ts=(ts - 5) * 1000000,
                                version=version - 1,
                                timestamp=ts - 5,
                                bids=bids,
                                asks=asks,
                            )

                    r.client = Photo()
                    if i == 4:
                        # Force the existing near-edge REST path, without changing the subscription.
                        line.depth.near_edge = lambda: True
                    elif i == 5:
                        del line.depth.near_edge
                recv = stamp()
                found = r.feed.read(doc, {name: line.item})
                decoded = stamp()
                change = found[0][1]
                replacing = change.first is None or (
                    r.feed.photo_by_https
                    and (not line.depth.ready or line.depth.near_edge())
                )
                r.take(found)
                applied = stamp()
                if side.on:
                    if replacing:
                        s.replace(version - 1)
                    fields, src = origin(v, data)
                    assert line.depth.last == version and line.depth.source_ms == src
                    assert s.applied(src, version - 1, version)
                    pending[v, a] = (recv, decoded, applied, fields, r)
        local_cycle = stamp()
        rr.write(clock)
        pub = stamp()
        for a in assets:
            path = (
                root
                / "native"
                / "carnets"
                / (a + "_USDT")
                / (str(clock // 3600000 * 3600000) + ".jsonl")
            )
            with path.open("rb") as stream:
                stream.seek(offsets.get(a, 0))
                while True:
                    offset = stream.tell()
                    line = stream.readline()
                    if not line:
                        break
                    row = json.loads(line)
                    if not isinstance(row, list) or row[0] != "b":
                        continue
                    counts += 1
                    if side.on:
                        v = row[2]
                        s = sessions[v, a]
                        recv, decoded, applied, fields, r = pending[v, a]
                        tr = binding(
                            s,
                            clock,
                            recv,
                            decoded,
                            applied,
                            r.lock.capture,
                            kind="book",
                            local_cycle=local_cycle,
                            **fields,
                        )
                        side.send(path, offset, line, s.catalog, tr, pub)
                offsets[a] = stream.tell()
        ticks.append((time.perf_counter_ns() - start) / 1e6)
    for j in rr.journals.values():
        j.close()
    assert counts == 144
    return ticks, counts


if __name__ == "__main__":
    _, release, mode, enabled, folder = sys.argv
    assert release in ("six", "nine", "books")
    sys.path.insert(0, str(Path(release).resolve()))
    os.environ.pop("CREDENTIALS_DIRECTORY", None)
    root = Path(folder)
    (root / "native").mkdir(parents=True)
    on = enabled == "on"
    if on:
        proc = subprocess.Popen(
            [sys.executable, "-B", "bridge.py", "observe", str(root)]
        )
        for _ in range(500):
            if (root / "ready").exists():
                break
            time.sleep(0.01)
        else:
            raise RuntimeError("no observer")
    try:
        side = Bridge(root, on)
        start = time.process_time_ns()
        ticks, n = (books if release == "books" else tape)(root, side, mode)
        side.finish(n)
        cpu = (time.process_time_ns() - start) / 1e6
        if on:
            assert proc.wait(timeout=10) == 0
            result = verify(root)
            (root / "result.json").write_bytes(pack(result))
    finally:
        if on and proc.poll() is None:
            proc.kill()
            proc.wait()
    payloads = {
        str(p.relative_to(root)): sha(p.read_bytes())
        for p in sorted((root / "native").rglob("*"))
        if p.is_file()
    }
    for p in sorted((root / "hours").rglob("*.json")):
        payloads[str(p.relative_to(root))] = sha(p.read_bytes())
    print(
        json.dumps(
            dict(
                release=release,
                mode=mode,
                enabled=on,
                n=n,
                hash=sha(pack(payloads)),
                cpu_ms=round(cpu, 2),
                median_ms=round(statistics.median(ticks), 3),
                max_ms=round(max(ticks), 3),
                peak_KiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                proof_bytes=(root / "proof.ndjson").stat().st_size if on else 0,
            )
        )
    )
