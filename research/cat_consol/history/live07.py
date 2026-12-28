"""Prospective OKX minute observations. Isolated and non-executable."""

import os
import sqlite3
import json
import shutil
import time
from history import ROOT, LIVE, ASSETS, H, M, DAY, get, now, check, sha, decode, parse
from anomalies import classify, FIELDS, read_rows
from stats import aggregate
from timing06 import next_min


def init(db):
    db.executescript("""
    create table if not exists obs(a,end,read,calc,witness,status,o,c,doc,primary key(a,end));
    create table if not exists moves(a,end,n,start,status,bp,primary key(a,end,n));
    create table if not exists refs(a,cut,manifest,data,primary key(a,cut));
    create index if not exists pending on obs(witness);
    create index if not exists horizon on moves(status,start);
    """)


def reference(src, a, cut):
    rows, versions = read_rows(src, a, cut, cut + 10 * M)
    samples = [aggregate(rows, cut - i * M, 1) or {} for i in range(1440)]
    return json.dumps(versions), {f: [s.get(f) for s in samples] for f in FIELDS}


def target(raw, a, end):
    h = (end - M) // H * H
    rows = {m: tuple(v) for m, *v in parse(raw, a, h) if m == end - M}
    if not rows:
        return None
    row = decode(raw)["venues"]["OKX"]["minutes"].get(str((end - M - h) // M))
    return aggregate(rows, end, 1), row and row[0], row and row[3]


def record(db, a, end, read, status, doc, o=None, c=None):
    calc = now()
    check(end <= read <= calc, "CLOCK")
    if calc >= end + M:
        status = "LATE"
    with db:
        db.execute(
            "insert or ignore into obs values(?,?,?,?,NULL,?,?,?,?)",
            (a, end, read, calc, status, o, c, json.dumps(doc, allow_nan=False)),
        )


def witness(db):
    # A separate read after commit establishes visibility, even after restart.
    rows = db.execute(
        "select a,end,calc,status,doc from obs where witness is null"
    ).fetchall()
    t = now()
    with db:
        for a, e, c, s, d in rows:
            check(t >= c, "CLOCK")
            db.execute("update obs set witness=? where a=? and end=?", (t, a, e))
            if t >= e + M:
                db.execute("update obs set status='LATE' where a=? and end=?", (a, e))
            elif s == "CANDIDATE":
                for n in (1, 5, 15, 60):
                    db.execute(
                        "insert into moves values(?,?,?,?,'PENDING',null)",
                        (a, e, n, next_min(t)),
                    )


def outcome(rows, n):
    if len(rows) != n or any(
        s not in ("NORMAL", "CANDIDATE", "UNRATED") for s, o, c in rows
    ):
        return "GAP", None
    if any(o is None or c is None for s, o, c in rows):
        return "NO_PRICE", None
    return "OK", 10000 * (rows[-1][2] / rows[0][1] - 1)


def settle(db, t):
    with db:
        for a, e, n, start in db.execute(
            "select a,end,n,start from moves where status='PENDING' and start+60000*n+60000<=?",
            (t,),
        ).fetchall():
            xs = db.execute(
                "select status,o,c from obs where a=? and end>? and end<=? order by end",
                (a, start, start + n * M),
            ).fetchall()
            db.execute(
                "update moves set status=?,bp=? where a=? and end=? and n=?",
                (*outcome(xs, n), a, e, n),
            )


def cycle(db, src):
    t = now()
    end = t // M * M
    check(0 <= t - int(get(src, "last")) < 120000, "STALE_ARCHIVE")
    check(
        (db.execute("select max(end) from obs").fetchone()[0] or 0) <= end, "REGRESSION"
    )
    witness(db)
    for a in ASSETS:
        last = db.execute("select max(end) from obs where a=?", (a,)).fetchone()[0]
        if last == end:
            continue
        if last and last < end - M:
            with db:
                db.executemany(
                    "insert or ignore into obs values(?,?,null,null,?,'MISSED',null,null,'{}')",
                    [(a, e, t) for e in range(max(last + M, end - DAY), end, M)],
                )
        h = (end - M) // H * H
        cut = h - H
        try:
            p = LIVE / f"{a}_USDT.{h}.json"
            with p.open("rb") as f:
                raw = f.read()
                stamp = os.fstat(f.fileno()).st_mtime_ns // 1000000
            r = now()
            check(end <= stamp <= r and r - stamp <= 30000, "STALE_FILE")
            value = target(raw, a, end)
            check(value is not None, "UNCOVERED")
        except (OSError, KeyError, ValueError, TypeError, IndexError) as err:
            if now() - end >= 50000:
                record(db, a, end, now(), "UNKNOWN", dict(error=str(err)[:80]))
            continue
        x, o, c = value
        ref = db.execute(
            "select data from refs where a=? and cut=?", (a, cut)
        ).fetchone()
        if not ref:
            manifest, data = reference(src, a, cut)
            with db:
                db.execute(
                    "insert into refs values(?,?,?,?)",
                    (a, cut, manifest, json.dumps(data)),
                )
        else:
            data = json.loads(ref[0])
        measures = {k: classify(x[k], data[k]) for k in FIELDS}
        states = {v["status"] for v in measures.values()}
        state = (
            "CANDIDATE"
            if "CANDIDATE" in states
            else "NORMAL"
            if states == {"NORMAL"}
            else "UNRATED"
        )
        record(
            db,
            a,
            end,
            r,
            state,
            dict(
                cut=cut,
                file_ms=stamp,
                sha=sha(raw),
                target=x,
                metrics=measures,
                trade_authorized=False,
            ),
            o,
            c,
        )
    witness(db)
    settle(db, now())
    if end % H == 0:
        with db:
            for table, col in [("obs", "end"), ("moves", "end"), ("refs", "cut")]:
                db.execute(
                    f"delete from {table} where {col}<?", (end - 30 * DAY - 3 * H,)
                )


if __name__ == "__main__":
    os.umask(0o077)
    db = sqlite3.connect(ROOT / "hist07.db")
    init(db)
    src = sqlite3.connect((ROOT / "hist.db").as_uri() + "?mode=ro", uri=True)
    while True:
        check(shutil.disk_usage(ROOT).free > 20 * 1024**3, "SPACE")
        cycle(db, src)
        time.sleep(5)
