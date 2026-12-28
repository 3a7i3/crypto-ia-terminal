"""HIST-04 / fixed retrospective volume baselines. No forward or trading use."""

from history import (
    ASSETS,
    DAY,
    H,
    M,
    ROOT,
    check,
    get,
    json,
    now,
    number,
    os,
    sha,
    shutil,
    sqlite3,
)
from stats import WIDTHS, describe
from array import array

PERIODS = {
    "1h": H,
    "24h": DAY,
    "7d": 7 * DAY,
    "30d": 30 * DAY,
    "90d": 90 * DAY,
    "180d": 180 * DAY,
}


def summarize(values, width, depth):
    # values are newest first; target occupies index zero; missing windows count against coverage.
    target = values[0] if values else None
    out = {}
    for label, span in PERIODS.items():
        # The longest horizon must fit in retained data including the target.
        # Keep the full denominator; count any missing leading block against coverage.
        expected = span // (M * width)
        ref = [x for x in values[1 : expected + 1] if x is not None]
        state = (
            "TARGET_MISSING"
            if target is None
            else "TOO_FEW_POSSIBLE"
            if expected < 30
            else "HISTORY_SHORT"
            if depth < min(span + width * M, 180 * DAY)
            else "GAPS"
            if len(ref) * 10 < 9 * expected
            else "OK"
        )
        r = describe(target if state == "OK" else None, ref, expected)
        r.update(status=state, coverage=len(ref) / expected)
        if ref and state == "OK":
            # Preserve Python 3.10 accumulation order for identical replays on newer runtimes.
            total = 0.0
            for value in ref:
                total += value
            r["mean"] = total / len(ref)
        out[label] = r
    return dict(volume=target, references=out)


def windows(cents, width):
    for i in range(0, len(cents) - width + 1, width):
        block = cents[i : i + width]
        yield None if -1 in block else sum(block) / 100


def connect(path):
    d = sqlite3.connect(path, timeout=15)
    d.execute(
        """create table if not exists refs(asset text,end integer,width integer,asof integer,computed integer,doc text,primary key(asset,end,width))"""
    )
    return d


def build(src, dst, end, clock):
    check(end % H == 0 and clock >= end + 10 * M, "END")
    for a in ASSETS:
        if (
            dst.execute(
                "select count(*) from refs where asset=? and end=?", (a, end)
            ).fetchone()[0]
            == 4
        ):
            continue
        versions = src.execute(
            """select id,h,seen,digest from archive where id in
          (select max(id) from archive where asset=? and source='disk' and h>=? and h<? and seen<=? group by h) order by h""",
            (a, end - 180 * DAY - H, end, clock),
        ).fetchall()
        if not versions or versions[-1][1] != end - H:
            continue
        depth = end - versions[0][1]
        cents = array("q", [-1]) * (depth // M)
        for key, h, seen, digest in versions:
            for m, b, s in src.execute(
                "select m,buy,sell from minutes where version=?", (key,)
            ):
                check(
                    h <= m < h + H and m % M == 0 and number(b) and number(s), "MINUTE"
                )
                i = (end - m) // M - 1
                check(cents[i] == -1, "DUPLICATE")
                cents[i] = round(b * 100) + round(s * 100)
        manifest = sha(json.dumps(versions).encode())
        batch = []
        for width in WIDTHS:
            doc = summarize(list(windows(cents, width)), width, depth)
            doc.update(
                schema="hist.refs/1",
                mode="retrospective",
                trade_authorized=False,
                asset=a,
                venue="OKX",
                unit="USDT",
                end=end,
                minutes=width,
                asof=clock,
                manifest=manifest,
                last_seen=max(x[2] for x in versions),
            )
            batch.append(
                (a, end, width, clock, now(), json.dumps(doc, allow_nan=False))
            )
        with dst:
            dst.executemany("insert or ignore into refs values(?,?,?,?,?,?)", batch)
    with dst:
        dst.execute("delete from refs where end<?", (clock - 365 * DAY,))


def run():
    os.umask(0o077)
    check(shutil.disk_usage(ROOT).free > 20 * 1024**3, "DISK")
    src = sqlite3.connect(
        (ROOT / "hist.db").as_uri() + "?mode=ro", uri=True, timeout=10
    )
    src.execute("begin")
    clock = now()
    check(0 <= clock - int(get(src, "last")) <= 120000, "STALE_ARCHIVE")
    dst = connect(ROOT / "refs.db")
    end = ((clock - 10 * M) // H) * H
    for e in (end - H, end):
        build(src, dst, e, clock)
    src.close()
    summary = {k: 0 for k in PERIODS}
    count = 0
    for (doc,) in dst.execute("select doc from refs where end=?", (end,)):
        count += 1
        for k, r in json.loads(doc)["references"].items():
            summary[k] += r["status"] == "OK"
    print(json.dumps(dict(end=end, rows=count, usable=summary)))
    check(count == 28, "INCOMPLETE")


if __name__ == "__main__":
    run()
