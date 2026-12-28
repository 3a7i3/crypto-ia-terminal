"""Descriptive research only. Historical imports are never backdated."""

from statistics import median
from history import ASSETS, ROOT, M, H, DAY, now, dbopen, sha, check, shutil, json
import math
import os

WIDTHS = (1, 5, 15, 60)


def aggregate(rows, end, n):
    xs = [rows.get(end - M * i) for i in range(1, n + 1)]
    if any(x is None for x in xs):
        return None
    b, s = [round(math.fsum(x[i] for x in xs), 2) for i in (0, 1)]
    count = sum(x[2] for x in xs)
    vol = round(b + s, 2)
    peak = (
        max((x[3] for x in xs if x[2]), default=None)
        if all(x[3] is not None or not x[2] for x in xs)
        else None
    )
    return dict(
        volume=vol,
        buy=b,
        sell=s,
        delta=round(b - s, 2),
        count=count,
        frequency=count / (60 * n),
        mean=vol / count if count else None,
        dominance=b / vol if vol else None,
        peak_share=peak / vol if peak is not None and peak <= vol and vol else None,
    )


def describe(x, ref, expected):
    out = dict(
        valid=len(ref),
        expected=expected,
        percentile=None,
        median=None,
        mad=None,
        robust_z=None,
    )
    if x is None or len(ref) < 30 or len(ref) * 10 < 9 * expected:
        return out
    med = median(ref)
    mad = median(abs(r - med) for r in ref)
    out.update(
        percentile=(sum(r < x for r in ref) + 0.5 * ref.count(x)) / len(ref),
        median=med,
        mad=mad,
        robust_z=0.67448975 * (x - med) / mad if mad else None,
    )
    return out


def compute(rows, end, n, first):
    check(n in WIDTHS and end % H == 0, "GRID")
    target = aggregate(rows, end, n)
    # Seven days maximum; never include the target or a partial observation.
    expected = max(0, min(7 * DAY // (n * M), (end - first) // (n * M) - 1))
    ref = []
    previous = None
    for i in range(1, expected + 1):
        y = aggregate(rows, end - i * n * M, n)
        if y is not None:
            ref.append(y["volume"])
            if i == 1:
                previous = y["volume"]
    volume = target["volume"] if target else None
    return dict(
        schema="hist.f02/1",
        venue="OKX",
        unit="USDT",
        trade_authorized=False,
        mode="retrospective",
        start=end - n * M,
        end=end,
        minutes=n,
        measures=target,
        previous_change=volume / previous - 1
        if previous and volume is not None
        else None,
        volume_reference=describe(volume, ref, expected),
    )


def calculate(db, clock):
    latest = (clock - 10 * M) // H * H
    for a in ASSETS:
        record = db.execute(
            "select min(h),max(h) from archive where asset=? and source='disk' and seen<=? and h<?",
            (a, clock, latest),
        ).fetchone()
        if record[0] is None:
            continue
        first, last = record
        if last + H != latest:
            continue
        if db.execute(
            "select count(*) from measurements where asset=? and end=?", (a, latest)
        ).fetchone()[0] == len(WIDTHS):
            continue
        versions = db.execute(
            """select id,digest,seen from archive where id in
        (select max(id) from archive where asset=? and source='disk' and h>=? and h<? and seen<=? group by h) order by h""",
            (a, latest - 7 * DAY - H, latest, clock),
        ).fetchall()
        rows = {}
        for key, digest, seen in versions:
            for m, b, s, count, peak in db.execute(
                "select m,buy,sell,n,peak from minutes where version=?", (key,)
            ):
                rows[m] = (b, s, count, peak)
        manifest = sha(json.dumps(versions).encode())
        values = []
        for width in WIDTHS:
            result = compute(rows, latest, width, first)
            result.update(
                asset=a,
                asof=clock,
                manifest_sha256=manifest,
                latest_input_ms=max(v[2] for v in versions),
            )
            values.append(
                (a, latest, width, now(), json.dumps(result, allow_nan=False))
            )
        with db:
            db.executemany(
                "insert or ignore into measurements values(?,?,?,?,?)", values
            )


if __name__ == "__main__":
    os.umask(0o077)
    check(
        shutil.disk_usage(ROOT).free > 20 * 1024**3
        and sum(p.stat().st_size for p in ROOT.glob("hist.db*")) < 12 * 1024**3,
        "DISK_GUARD",
    )
    calculate(dbopen(ROOT / "hist.db"), now())
