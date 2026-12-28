"""J+8. Read-only. Check December 26 hourly archives after normal source expiration."""

from history import (
    ASSETS,
    DAY,
    DISK,
    H,
    ROOT,
    check,
    json,
    now,
    parse,
    sha,
    sqlite3,
    zlib,
)
import datetime


def verify(db, disk, t):
    start = int(
        datetime.datetime(2026, 12, 26, 3, tzinfo=datetime.timezone.utc).timestamp()
        * 1000
    )
    result = {}
    for a in ASSETS:
        folder = disk / (a + "_USDT")
        files = {p.name for p in folder.iterdir() if p.is_file()}
        current = any(
            p.endswith(".json") and p[:-5].isdigit() and t - 4 * H <= int(p[:-5]) < t
            for p in files
        )
        report = dict(replayed=0, absent=0, failed=0, present=0, source_active=current)
        for h in range(start, start + 21 * H, H):
            v = db.execute(
                "select id,seen,digest,raw,missing from archive where asset=? and h=? and source='disk' order by id limit 1",
                (a, h),
            ).fetchone()
            if not v:
                report["failed"] += 1
                continue
            key, seen, digest, packed, miss = v
            try:
                buf = zlib.decompress(packed)
                check(sha(buf) == digest and seen < h + 8 * DAY, "DIGEST_OR_TIME")
                rows = parse(buf, a, h)
                check(
                    len(rows) + miss == 60
                    and rows
                    == db.execute(
                        "select m,buy,sell,n,peak from minutes where version=? order by m",
                        (key,),
                    ).fetchall(),
                    "REPLAY",
                )
                report["replayed"] += 1
                report["present" if f"{h}.json" in files else "absent"] += 1
            except Exception:
                report["failed"] += 1
        report["passed"] = (
            current and report["absent"] == 21 and t >= start + 21 * H + 8 * DAY
        )
        result[a] = report
    return result


if __name__ == "__main__":
    db = sqlite3.connect((ROOT / "hist.db").as_uri() + "?mode=ro", uri=True)
    db.execute("begin")
    print(json.dumps(verify(db, DISK, now())))
