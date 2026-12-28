"""HIST-06/1. Event study. No orders or signal publication."""

import json
import sqlite3
import os
import shutil
import zlib
from functools import lru_cache
from history import ROOT, H, M, DAY, now, sha, get, check, parse, decode
from anomalies import RULE, report


def next_min(t):
    return (t // M + 1) * M


def groups(doc):
    events = {}
    for a, widths in doc["assets"].items():
        for w, fields in widths.items():
            for f, x in fields.items():
                if x["status"] == "CANDIDATE":
                    events.setdefault(a, []).append((w, f))
    return events


def controls(doc, events, keys):
    return [
        a
        for a, v in doc["assets"].items()
        if a not in events and all(v[w][f]["status"] == "NORMAL" for w, f in keys)
    ]


def prices(src, clock):
    @lru_cache(64)
    def load(a, h):
        cutoff = h + H + 10 * M
        if clock < cutoff:
            return "PENDING", {}, None
        row = src.execute(
            """select id,digest,raw from archive where asset=? and h=?
        and source='disk' and seen<=? order by id desc limit 1""",
            (a, h, cutoff),
        ).fetchone()
        if not row:
            return "NO_ARCHIVE", {}, None
        key, digest, blob = row
        raw = zlib.decompress(blob)
        check(sha(raw) == digest, "CORRUPT")
        data = decode(raw)["venues"]["OKX"]["minutes"]
        return (
            "OK",
            {m: data.get(str((m - h) // M)) for m, *_ in parse(raw, a, h)},
            [key, digest],
        )

    return load


def move(load, a, start, n):
    check(n > 0 and start % M == 0, "WINDOW")
    out = {"start": start, "min": n, "versions": {}}
    rows = []
    for m in range(start, start + n * M, M):
        h = m // H * H
        status, minutes, version = load(a, h)
        if status != "OK":
            return dict(out, status=status)
        out["versions"][str(h)] = version
        if m not in minutes:
            return dict(out, status="GAP")
        if not minutes[m]:
            return dict(out, status="NO_PRICE")
        rows.append(minutes[m])
    return dict(out, status="OK", bp=10000 * (rows[-1][3] / rows[0][0] - 1))


def study(doc, computed, seen, load):
    end = doc["end"]
    check(
        end <= computed <= seen
        and all(v["asof"] <= computed for v in doc["inputs"].values()),
        "CLOCK",
    )
    events = groups(doc)
    out = {}
    for a, keys in events.items():
        peers = controls(doc, events, keys)
        windows = {}
        for w in sorted(set(int(w) for w, f in keys)):
            windows["before" + str(w)] = (end - (15 + w) * M, 15)
            windows["during" + str(w)] = (end - w * M, w)
        for tag, t in [
            ("close", end),
            ("calc", next_min(computed)),
            ("read", next_min(seen)),
        ]:
            for n in (1, 5, 15, 60):
                windows[tag + str(n)] = (t, n)
        out[a] = dict(
            keys=keys,
            windows={
                k: {b: move(load, b, t, n) for b in [a] + peers}
                for k, (t, n) in windows.items()
            },
        )
    return out


def run(root=ROOT):
    os.umask(0o077)
    check(shutil.disk_usage(root).free > 20 * 1024**3, "SPACE")

    def ro(name):
        db = sqlite3.connect((root / name).as_uri() + "?mode=ro", uri=True, timeout=10)
        db.execute("begin")
        return db

    db = sqlite3.connect(root / "hist06.db")
    db.execute(
        "create table if not exists results(end integer primary key,computed integer,seen integer,digest text,mode text,updated integer,done integer,payload text)"
    )
    db.execute("create table if not exists poll(t integer)")
    prev = db.execute("select t from poll").fetchone()
    obs = ro("hist05.db")
    rows = obs.execute(
        "select end,computed,payload from observations where rule=? and end>=? order by end",
        (
            RULE,
            now() - 2 * DAY,
        ),
    ).fetchall()
    seen = now()
    check(rows and 0 <= seen - rows[-1][0] < 2 * H, "STALE05")
    src = ro("hist.db")
    refs = ro("refs.db")
    check(0 <= now() - int(get(src, "last")) < 120000, "STALE01")
    load = prices(src, seen)
    for end, c, s in rows:
        digest = sha(s.encode())
        old = db.execute(
            "select computed,seen,digest,mode,done from results where end=?", (end,)
        ).fetchone()
        if old:
            check((old[0], old[2]) == (c, digest), "REVISED05")
            if old[4]:
                continue
            first, mode = old[1], old[3]
        else:
            first = seen
            mode = (
                "WATCH"
                if prev and prev[0] < c <= seen and seen - prev[0] <= 3 * M
                else "IMPORT"
            )
            check(report(src, refs, end) == json.loads(s), "REPLAY")
        data = study(json.loads(s), c, first, load)
        done = all(
            x["status"] != "PENDING"
            for v in data.values()
            for window in v["windows"].values()
            for x in window.values()
        )
        with db:
            db.execute(
                "insert or replace into results values(?,?,?,?,?,?,?,?)",
                (
                    end,
                    c,
                    first,
                    digest,
                    mode,
                    seen,
                    int(done),
                    json.dumps(data, allow_nan=False),
                ),
            )
        print(end, mode, len(data), done)
    with db:
        db.execute("delete from poll")
        db.execute("insert into poll values(?)", (seen,))
        db.execute("delete from results where end<?", (seen - 365 * DAY,))
    for x in (db, obs, src, refs):
        x.close()


if __name__ == "__main__":
    run()
