"""48 h observational study. Reads HIST-01 archives and local tape only."""

import hashlib
import json
import os
import shutil
import sqlite3
import time
import zlib
from pathlib import Path

from metrics08 import (
    ASSETS,
    DAY,
    FIELDS,
    H,
    M,
    aggregate,
    check,
    classify,
    decode,
    outcome,
    parse,
)

ROOT = Path(__file__).resolve().parent
LIVE = Path("/run/cat-market-tape")
VENUES = ("OKX", "MEXC", "BITGET", "GATE", "KUCOIN", "HTX")


def now():
    return time.time_ns() // 1000000


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(x):
    return json.dumps(x, separators=(",", ":"), allow_nan=False)


def init(db):
    db.executescript("""
    create table if not exists run(start integer primary key,heartbeat integer);
    create table if not exists cache(a,h,hash,doc,primary key(a,h,hash));
    create table if not exists base(a,v,cut,doc,primary key(a,v,cut));
    create table if not exists obs(a,v,e,r,w,status,doc,o,c,primary key(a,v,e));
    create index if not exists obs_end on obs(e);
    create table if not exists audit(a,v,e,state,final,primary key(a,v,e));
    create table if not exists moves(a,v,e,n,status,bp,primary key(a,v,e,n));
    """)


def read(root):
    return sqlite3.connect(
        (root / "hist.db").as_uri() + "?mode=ro", uri=True, timeout=10
    )


def minutes(d, a, h, v):
    if v not in d["venues"]:
        return {}
    return {
        m: (aggregate({m: (b, s, n, p)}, m + M, 1), o, c)
        for m, b, s, n, p, o, c in parse(d, a, h, v)
    }


def archive(db, src, a, h, asof=None):
    row = src.execute(
        "select raw,digest from archive where asset=? and h=? and source='disk' and seen<=? order by id desc limit 1",
        (a, h, asof or h + H + 10 * M),
    ).fetchone()
    if not row:
        return {}
    cached = db.execute(
        "select doc from cache where a=? and h=? and hash=?", (a, h, row[1])
    ).fetchone()
    if cached:
        return json.loads(zlib.decompress(cached[0]))
    raw = zlib.decompress(row[0])
    check(digest(raw) == row[1], "DIGEST")
    d = decode(raw)
    result = {v: {str(m): x for m, x in minutes(d, a, h, v).items()} for v in VENUES}
    with db:
        db.execute(
            "insert into cache values(?,?,?,?)",
            (a, h, row[1], zlib.compress(pack(result).encode())),
        )
    return result


def baseline(db, src, a, cut):
    rows = db.execute("select v,doc from base where a=? and cut=?", (a, cut)).fetchall()
    if len(rows) == 6:
        return {v: json.loads(zlib.decompress(doc)) for v, doc in rows}
    data = {v: {k: [] for k in FIELDS} for v in VENUES}
    for h in range(cut - DAY, cut, H):
        block = archive(db, src, a, h, cut + 10 * M)
        for v in VENUES:
            for m in range(h, h + H, M):
                x = block.get(v, {}).get(str(m), [{}])[0]
                for k in FIELDS:
                    data[v][k].append(x.get(k))
    with db:
        for v in VENUES:
            db.execute(
                "insert or ignore into base values(?,?,?,?)",
                (a, v, cut, zlib.compress(pack(data[v]).encode())),
            )
    return data


def score(x, ref):
    metrics = {k: classify(x[k], ref[k]) for k in FIELDS}
    states = {t["status"] for t in metrics.values()}
    state = (
        "CANDIDATE"
        if "CANDIDATE" in states
        else "NORMAL"
        if states == {"NORMAL"}
        else "UNRATED"
    )
    return state, metrics


def signals(metrics):
    return {k: t["side"] for k, t in metrics.items() if t["status"] == "CANDIDATE"}


def capture(db, src, e):
    h = (e - M) // H * H
    done = set(db.execute("select a,v from obs where e=?", (e,)))
    for a in ASSETS:
        todo = [v for v in VENUES if (a, v) not in done]
        if not todo:
            continue
        refs = baseline(db, src, a, h - H)
        try:
            with (LIVE / f"{a}_USDT.{h}.json").open("rb") as f:
                raw = f.read()
                stamp = os.fstat(f.fileno()).st_mtime_ns // 1000000
            d = decode(raw)
            r = now()
            check(e <= stamp <= r and r - stamp <= 30000, "STALE")
        except (OSError, ValueError):
            continue
        with db:
            for v in todo:
                try:
                    row = minutes(d, a, h, v).get(e - M)
                except (ValueError, KeyError, TypeError, IndexError):
                    row = None
                if not row:
                    continue
                x, o, c = row
                state, metrics = score(x, refs[v])
                doc = pack(
                    dict(
                        cut=h - H,
                        hash=digest(raw),
                        stamp=stamp,
                        target=x,
                        metrics=metrics,
                    )
                )
                db.execute(
                    "insert or ignore into obs values(?,?,?,?,null,?,?,?,?)",
                    (a, v, e, r, state, doc, o, c),
                )
    witness(db)


def witness(db):
    rows = db.execute("select a,v,e,r from obs where w is null").fetchall()
    t = now()
    with db:
        for a, v, e, r in rows:
            check(e <= r <= t, "CLOCK")
            db.execute(
                "update obs set w=?,status=case when ?>=e+60000 then 'LATE' else status end where a=? and v=? and e=?",
                (t, t, a, v, e),
            )


def settle(db, src, t):
    pending = db.execute(
        """select a,v,e,w,status,doc,o,c from obs left join audit using(a,v,e)
    where state is null and e<=? order by e limit 120""",
        ((t - 10 * M) // H * H,),
    ).fetchall()
    blocks = {}
    refs = {}
    with db:
        for a, v, e, w, s, j, o, c in pending:
            h = (e - M) // H * H
            if (a, h) not in blocks:
                blocks[a, h] = archive(db, src, a, h)
            row = blocks[a, h].get(v, {}).get(str(e - M))
            final = None
            state = "NO_ARCHIVE"
            if row:
                if (a, h) not in refs:
                    refs[a, h] = baseline(db, src, a, h - H)
                x = json.loads(j)
                q, y = score(row[0], refs[a, h][v])
                final = pack([row, q, signals(y)])
                state = (
                    "CHANGED_SIGNAL"
                    if signals(y) != signals(x["metrics"])
                    else "REVISED"
                    if list(row) != [x["target"], o, c]
                    else "MATCH"
                )
            db.execute("insert into audit values(?,?,?,?,?)", (a, v, e, state, final))
        for (
            a,
            v,
            e,
            w,
        ) in db.execute("""select a,v,e,w from obs where status='CANDIDATE' and e<=(select start+172800000 from run)
        and not exists(select 1 from moves m where m.a=obs.a and m.v=obs.v and m.e=obs.e and n=60)""").fetchall():
            start = (w // M + 1) * M
            for n in (1, 5, 15, 60):
                if t < start + (n + 1) * M:
                    continue
                rows = db.execute(
                    "select status,o,c from obs where a=? and v=? and e>? and e<=? order by e",
                    (a, v, start, start + n * M),
                ).fetchall()
                db.execute(
                    "insert or ignore into moves values(?,?,?,?,?,?)",
                    (a, v, e, n, *outcome(rows, n)),
                )


def reconcile(db):
    """Log only demonstrable false revisions. Idempotent, preserves source evidence."""
    with db:
        db.execute("""create table if not exists corrections(
            a,v,e,previous,corrected,at,reason,primary key(a,v,e))""")
        for a, v, e, doc, o, c, final in db.execute("""select a,v,e,doc,o,c,final
            from obs join audit using(a,v,e) where state='REVISED'""").fetchall():
            original = json.loads(doc)
            archived, _, sides = json.loads(final)
            if archived == [original["target"], o, c] and sides == signals(
                original["metrics"]
            ):
                db.execute(
                    "insert into corrections values(?,?,?,'REVISED','MATCH',?,'container-type')",
                    (a, v, e, now()),
                )
                db.execute(
                    "update audit set state='MATCH' where a=? and v=? and e=? and state='REVISED'",
                    (a, v, e),
                )


def main():
    os.umask(0o077)
    db = sqlite3.connect(ROOT / "hist08.db")
    init(db)
    reconcile(db)
    src = read(ROOT)
    if not db.execute("select 1 from run").fetchone():
        cut = now() // H * H - H
        for a in ASSETS:
            baseline(db, src, a, cut)
        with db:
            db.execute("insert into run values(?,?)", ((now() // M + 1) * M, now()))
    start = db.execute("select start from run").fetchone()[0]
    db.execute("pragma journal_mode=WAL")
    while True:
        t = now()
        e = t // M * M
        check(shutil.disk_usage(ROOT).free > 20 * 1024**3, "DISK")
        check(
            0
            <= t - int(src.execute("select v from state where k='last'").fetchone()[0])
            < 120000,
            "ARCHIVE_STALE",
        )
        witness(db)
        if start < e <= start + 2 * DAY + 61 * M:
            capture(db, src, e)
        settle(db, src, t)
        with db:
            db.execute("update run set heartbeat=?", (now(),))
        if t >= start + 2 * DAY + 3 * H:
            break
        time.sleep(4)


if __name__ == "__main__":
    main()
