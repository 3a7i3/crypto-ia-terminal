"""HIST-05 v1. Retrospective OKX descriptors only, no executable signals."""

import json
import math
import os
import sqlite3
import shutil
from statistics import median
from collections import Counter
from history import ROOT, ASSETS, H, DAY, M, check, now, sha, get
from stats import aggregate, WIDTHS

FIELDS = ("volume", "frequency", "mean", "dominance", "peak_share")
RULE = "hist05/1"


def classify(x, prior):
    ref = [v for v in prior if v is not None and math.isfinite(v)]
    n = len(ref)
    out = dict(value=x, valid=n, expected=len(prior), side=None)
    if x is None or not math.isfinite(x):
        return dict(out, status="NO_TARGET")
    if n < 60:
        return dict(out, status="SHORT")
    if n * 10 < 9 * len(prior):
        return dict(out, status="GAPS")
    med = median(ref)
    mad = median(abs(v - med) for v in ref)
    rank = (sum(v < x for v in ref) + ref.count(x) / 2) / n
    out.update(median=med, mad=mad, rank=rank)
    if not mad:
        return dict(out, status="FLAT")
    z = 0.67448975 * (x - med) / mad
    side = 1 if z >= 3.5 and rank >= 0.975 else -1 if z <= -3.5 and rank <= 0.025 else 0
    return dict(out, status="CANDIDATE" if side else "NORMAL", side=side, z=z)


def streak(sides):
    if sides[0] is None:
        return None
    if not sides[0]:
        return 0
    n = 1
    for v in sides[1:]:
        if v is None:
            return None
        if v != sides[0]:
            break
        n += 1
    return n


def scan(rows, end, width):
    count = (7 * DAY if width == 60 else DAY) // (width * M)
    xs = [aggregate(rows, end - i * width * M, width) or {} for i in range(count + 3)]
    result = {}
    for field in FIELDS:
        values = [x.get(field) for x in xs]
        tests = [classify(values[i], values[i + 1 : i + 1 + count]) for i in range(3)]
        signs = [t["side"] for t in tests]
        result[field] = dict(tests[0], recent_sides=signs, streak_capped=streak(signs))
    return result


def simultaneous(signs):
    if len(signs) != 7 or None in signs:
        return None
    return [s for s in (-1, 1) if signs.count(s) >= 3]


def read_rows(src, asset, end, clock):
    check(end % H == 0 and clock >= end + 10 * M, "CLOCK")
    versions = src.execute(
        """select id,h,seen,digest from archive where id in
    (select max(id) from archive where asset=? and source='disk' and h>=? and h<? and seen<=? group by h) order by h""",
        (asset, end - 7 * DAY - 3 * H, end, clock),
    ).fetchall()
    rows = {}
    for key, h, seen, digest in versions:
        for m, b, s, n, peak in src.execute(
            "select m,buy,sell,n,peak from minutes where version=?", (key,)
        ):
            check(h <= m < h + H and m % M == 0 and m not in rows, "GRID")
            check(
                all(math.isfinite(v) and v >= 0 for v in (b, s, n))
                and (peak is None or math.isfinite(peak) and peak >= 0),
                "VALUE",
            )
            rows[m] = (b, s, n, peak)
    return rows, versions


def report(src, refs, end):
    ref = {
        (a, n): (clock, json.loads(s))
        for a, n, clock, s in refs.execute(
            "select asset,width,asof,doc from refs where end=?", (end,)
        )
    }
    check(len(ref) == 28, "REF_COUNT")
    result = {}
    counts = Counter()
    group = {}
    manifest = {}
    for a in ASSETS:
        clock = ref[a, 1][0]
        check(clock <= now(), "FUTURE")
        rows, versions = read_rows(src, a, end, clock)
        manifest[a] = dict(asof=clock, hash=sha(json.dumps(versions).encode()))
        for n in WIDTHS:
            t, r = ref[a, n]
            check(
                t == clock
                and r["asof"] == clock
                and r["asset"] == a
                and r["venue"] == "OKX"
                and r["minutes"] == n
                and r["end"] == end,
                "IDENTITY",
            )
            check(
                sha(
                    json.dumps(
                        [v for v in versions if v[1] >= end - 7 * DAY - H]
                    ).encode()
                )
                == r["manifest"],
                "MANIFEST",
            )
            measures = scan(rows, end, n)
            check(measures["volume"]["value"] == r["volume"], "VOLUME")
            base = r["references"]["7d" if n == 60 else "24h"]
            v = measures["volume"]
            check(v["valid"] == base["valid"], "REFERENCE")
            if base["status"] == "OK" and v["status"] in (
                "NORMAL",
                "CANDIDATE",
                "FLAT",
            ):
                check(
                    v["rank"] == base["percentile"] and v["median"] == base["median"],
                    "RANK",
                )
            result.setdefault(a, {})[str(n)] = measures
            counts.update(x["status"] for x in measures.values())
    for n in WIDTHS:
        group[str(n)] = {
            k: simultaneous([result[a][str(n)][k]["side"] for a in ASSETS])
            for k in FIELDS
        }
    return dict(
        schema=RULE,
        end=end,
        inputs=manifest,
        counts=dict(counts),
        assets=result,
        simultaneous=group,
        mode="retrospective",
        trade_authorized=False,
    )


def run(root=ROOT):
    os.umask(0o077)
    check(shutil.disk_usage(root).free > 20 * 1024**3, "SPACE")

    def read(name):
        db = sqlite3.connect((root / name).as_uri() + "?mode=ro", uri=True, timeout=10)
        db.execute("begin")
        return db

    refs = read("refs.db")
    src = read("hist.db")
    stamp = now()
    check(0 <= stamp - int(get(src, "last")) < 120000, "ARCHIVE_STALE")
    db = sqlite3.connect(root / "hist05.db")
    db.execute(
        "create table if not exists observations(end integer,rule text,computed integer,payload text, primary key(end,rule))"
    )
    ends = [
        e
        for (e,) in refs.execute(
            "select end from refs group by end having count(*)=28 order by end desc limit 24"
        )
    ]
    check(ends and 0 <= stamp - ends[0] < 2 * H, "REF_STALE")
    for e in ends:
        if db.execute(
            "select 1 from observations where end=? and rule=?", (e, RULE)
        ).fetchone():
            continue
        doc = report(src, refs, e)
        with db:
            db.execute(
                "insert or ignore into observations values(?,?,?,?)",
                (e, RULE, now(), json.dumps(doc, allow_nan=False)),
            )
        print(e, doc["counts"])
    with db:
        db.execute("delete from observations where end<?", (stamp - 365 * DAY,))
    db.close()
    src.close()
    refs.close()


if __name__ == "__main__":
    run()
