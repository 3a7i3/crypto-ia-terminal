"""HIST 01–03. Source files are read only. Times UTC in ms, intervals [start,end)."""

import sys
import sqlite3
import time
import json
import hashlib
import zlib
import shutil
import os
from pathlib import Path
from sources import (
    decode,
    check,
    integer,
    number,
    minute,
    ASSETS,
    HOUR as H,
    MINUTE as M,
)

DAY = 24 * H
ROOT = Path(__file__).resolve().parent
DISK = ROOT / "fixtures" / "heures"
LIVE = ROOT / "fixtures" / "live"


def now():
    return time.time_ns() // 1000000


def sha(b):
    return hashlib.sha256(b).hexdigest()


def dbopen(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("pragma journal_mode=WAL")
    db.execute("pragma synchronous=FULL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS archive(id INTEGER PRIMARY KEY,asset TEXT,h INTEGER,seen INTEGER,source TEXT,digest TEXT,raw BLOB,missing INTEGER);
    CREATE INDEX IF NOT EXISTS by_hour ON archive(asset,h,id);
    CREATE TABLE IF NOT EXISTS minutes(version INTEGER,m INTEGER,buy REAL,sell REAL,n INTEGER,peak REAL,PRIMARY KEY(version,m));
    CREATE TABLE IF NOT EXISTS samples(asset TEXT,w INTEGER,seen INTEGER,digest TEXT,groups BLOB,PRIMARY KEY(asset,w,digest));
    CREATE TABLE IF NOT EXISTS events(t INTEGER,kind TEXT,detail TEXT);
    CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY,v TEXT);
    CREATE TABLE IF NOT EXISTS measurements(asset TEXT,end INTEGER,width INTEGER,seen INTEGER,payload TEXT,PRIMARY KEY(asset,end,width));
    """)
    return db


def event(db, kind, detail):
    db.execute("insert into events values(?,?,?)", (now(), kind, str(detail)[:220]))


def get(db, k):
    x = db.execute("select v from state where k=?", (k,)).fetchone()
    return x[0] if x else None


def put(db, k, v):
    db.execute("insert or replace into state values(?,?)", (k, str(v)))


def heartbeat(db, t, started):
    last = int(get(db, "last") or 0)
    check(t >= last, "CLOCK_REGRESSION")
    if last and t - last > 90000:
        event(db, "OBSERVER_GAP", [last, t])
    old = get(db, "started")
    if started is not None:
        if old and old != str(started):
            event(db, "COLLECTOR_RESTART", [old, started])
        put(db, "started", started)
    put(db, "last", t)


def parse(raw, a, h):
    d = decode(raw)
    check(
        d["schema"] == "market-tape-hour/1"
        and d["symbol"] == a + "_USDT"
        and d["hour_ms"] == h
        and h % H == 0,
        "IDENTITY",
    )
    check(number(d["tick"]) and d["tick"] > 0, "TICK")
    v = d["venues"]["OKX"]
    spans = []
    rows = v["minutes"]
    for low, r in v["cover"]:
        check(
            integer(low)
            and integer(r)
            and h <= low < r <= h + H
            and (not spans or spans[-1][1] <= low),
            "COVER",
        )
        if spans and low == spans[-1][1]:
            spans[-1][1] = r
        else:
            spans.append([low, r])
    check(isinstance(rows, dict) and set(rows) <= set(map(str, range(60))), "KEY")
    result = []
    for i in range(60):
        m = h + i * M
        vals = minute(rows[str(i)], m) if str(i) in rows else (0, 0, 0, None)
        if any(low <= m and m + M <= r for low, r in spans):
            result.append((m, *vals))
    return result


def archive(db, a, h, raw, seen, source):
    check(seen >= h + H, "OPEN_HOUR")
    digest = sha(raw)
    prev = db.execute(
        "select digest,source,seen from archive where asset=? and h=? order by id desc limit 1",
        (a, h),
    ).fetchone()
    if prev:
        check(seen >= prev[2], "CLOCK_REGRESSION")
        if (digest, source) == prev[:2]:
            return False
    rows = parse(raw, a, h)
    with db:
        key = db.execute(
            "insert into archive(asset,h,seen,source,digest,raw,missing) values(?,?,?,?,?,?,?)",
            (a, h, seen, source, digest, zlib.compress(raw, 3), 60 - len(rows)),
        ).lastrowid
        db.executemany(
            "insert into minutes values(?,?,?,?,?,?)", [(key, *r) for r in rows]
        )
        if prev and digest != prev[0]:
            event(db, "REVISION", [a, h, key])
        if len(rows) < 60:
            event(db, "INCOMPLETE", [a, h, 60 - len(rows), source])
    return True


def sample(db, a, raw, t):
    d = decode(raw)
    w = d["written_ms"]
    check(
        d["schema"] == "market-tape-live/1"
        and d["symbol"] == a + "_USDT"
        and integer(w)
        and 0 <= t - w <= 30000,
        "STALE",
    )
    groups = []
    for ts, v, p, q, b in d["recent"]:
        if v != "OKX":
            continue
        check(
            integer(ts)
            and 0 < ts <= w
            and number(p)
            and p > 0
            and number(q)
            and integer(b)
            and b <= 1,
            "GROUP",
        )
        groups.append([ts, p, q, b])
    buf = json.dumps(groups, separators=(",", ":")).encode()
    db.execute(
        "insert or ignore into samples values(?,?,?,?,?)",
        (a, w, t, sha(buf), zlib.compress(buf)),
    )


def scan(db, t):
    current = t // H * H
    earliest = int(get(db, "begin") or current)
    for a in ASSETS:
        folder = DISK / (a + "_USDT")
        for p in sorted(folder.glob("*.json")):
            if not p.stem.isdigit():
                continue
            h = int(p.stem)
            if h >= current or h < current - 180 * DAY:
                continue
            earliest = min(earliest, h)
            try:
                st = p.stat()
                stamp = f"{st.st_ino}:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}"
                k = f"file:{a}:{h}"
                if get(db, k) == stamp:
                    continue
                raw = p.read_bytes()
                archive(db, a, h, raw, now(), "disk")
                with db:
                    put(db, k, stamp)
            except Exception as e:
                with db:
                    event(db, "REJECTED", [a, h, str(e)])
        h = current - H
        p = LIVE / f"{a}_USDT.{h}.json"
        if p.exists() and not (folder / f"{h}.json").exists():
            try:
                archive(db, a, h, p.read_bytes(), now(), "provisional")
            except Exception as e:
                with db:
                    event(db, "PROVISIONAL_REJECTED", [a, h, str(e)])
    with db:
        put(db, "begin", max(earliest, current - 180 * DAY))
        put(db, "scan", t)


def gaps(db, t):
    first = max(int(get(db, "begin") or t), t // H * H - 180 * DAY)
    end = ((t - 10 * M) // H) * H
    result = {}
    for a in ASSETS:
        have = dict(
            db.execute(
                """select h,missing from archive where id in
        (select max(id) from archive where asset=? and source='disk' and h>=? and h<? group by h)""",
                (a, first, end),
            )
        )
        missing = [h for h in range(first, end, H) if h not in have]
        result[a] = dict(
            hours=len(have),
            absent=missing,
            uncovered=sum(have.values()),
            whole=sum(x == 0 for x in have.values()),
        )
    return result


def prune(db, t):
    # Only local copies. Do not remove any source or trade audit records.
    with db:
        db.execute("delete from samples where w<?", (t - 7 * DAY,))
        limit = t - 180 * DAY - H
        db.execute(
            "delete from minutes where version in (select id from archive where h<?)",
            (limit,),
        )
        db.execute("delete from archive where h<?", (limit,))
        for (k,) in db.execute("select k from state where k like 'file:%'").fetchall():
            if int(k.split(":")[-1]) < limit:
                db.execute("delete from state where k=?", (k,))
        db.execute("delete from measurements where end<?", (t - 365 * DAY,))


def run(db):
    t = now()
    if (
        shutil.disk_usage(ROOT).free < 20 * 1024**3
        or sum(p.stat().st_size for p in ROOT.glob("hist.db*")) > 12 * 1024**3
    ):
        raise RuntimeError("DISK_GUARD")
    with db:
        started = None
        try:
            state = decode((LIVE / "etat.json").read_bytes())
            check(
                state["schema"] == "market-tape-state/1"
                and integer(state["started_ms"])
                and 0 <= now() - state["written_ms"] <= 30000,
                "STATE",
            )
            started = state["started_ms"]
        except Exception as e:
            event(db, "COLLECTOR_UNKNOWN", e)
        heartbeat(db, t, started)
        for a in ASSETS:
            try:
                raw = (LIVE / f"{a}_USDT.json").read_bytes()
                sample(db, a, raw, now())
            except Exception as e:
                event(db, "SAMPLE_UNKNOWN", [a, str(e)])
    if t - int(get(db, "scan") or 0) >= M:
        scan(db, t)
    if t - int(get(db, "purge") or 0) >= H:
        prune(db, t)
        with db:
            put(db, "purge", t)
    status = dict(
        schema="cat.hist/1",
        observed=t,
        started=started,
        coverage=gaps(db, t),
        events=db.execute("select count(*) from events").fetchone()[0],
        trade_authorized=False,
    )
    tmp = ROOT / "status.tmp"
    tmp.write_text(json.dumps(status))
    tmp.replace(ROOT / "status.json")


if __name__ == "__main__":
    os.umask(0o077)
    db = dbopen(ROOT / "hist.db")
    while True:
        run(db)
        if "--once" in sys.argv:
            break
        time.sleep(30)
