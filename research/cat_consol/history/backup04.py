"""Self-contained SQLite backup and independent recovery verification."""

from history import ROOT, check, now, os, parse, sha, shutil, sqlite3, sys, zlib
import base64


def verify(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    check(db.execute("pragma integrity_check").fetchall() == [("ok",)], "SQLITE")
    n = 0
    total = 0
    for k, a, h, raw, digest, miss in db.execute(
        "select id,asset,h,raw,digest,missing from archive"
    ):
        buf = zlib.decompress(raw)
        check(sha(buf) == digest, "HASH")
        rows = parse(buf, a, h)
        check(
            len(rows) == 60 - miss
            and rows
            == db.execute(
                "select m,buy,sell,n,peak from minutes where version=? order by m", (k,)
            ).fetchall(),
            "REPLAY",
        )
        total += len(rows)
        n += 1
    check(
        n > 0 and total == db.execute("select count(*) from minutes").fetchone()[0],
        "COUNT",
    )
    for raw, digest in db.execute("select groups,digest from samples"):
        check(sha(zlib.decompress(raw)) == digest, "SAMPLE")
    print(
        "replayed",
        n,
        total,
        db.execute("select count(*) from samples").fetchone()[0],
        db.execute("select count(*) from measurements").fetchone()[0],
    )
    db.close()


def snapshot():
    os.umask(0o077)
    folder = ROOT / "backups"
    folder.mkdir(exist_ok=True)
    check(
        shutil.disk_usage(ROOT).free
        > 20 * 1024**3 + 2 * (ROOT / "hist.db").stat().st_size,
        "SPACE",
    )
    dest = folder / f"hist-{now()}.db"
    src = sqlite3.connect((ROOT / "hist.db").as_uri() + "?mode=ro", uri=True)
    copy = sqlite3.connect(dest)
    src.backup(copy, pages=256, sleep=0.1)
    copy.execute("pragma journal_mode=DELETE")
    copy.close()
    src.close()
    verify(dest)
    print(dest.name, sha(dest.read_bytes()), dest.stat().st_size)
    if "--text" in sys.argv:
        with dest.with_suffix(".b64").open("x") as out:
            with dest.open("rb") as f:
                while buf := f.read(3072):
                    out.write(base64.b64encode(buf).decode() + "\n")


if __name__ == "__main__":
    snapshot()
