"""Read-only restore test in a scratch directory, without production sources."""

import sys
from pathlib import Path

from references import (
    ASSETS,
    DAY,
    H,
    PERIODS,
    build,
    check,
    connect,
    get,
    json,
    sha,
    shutil,
    sqlite3,
)
from backup04 import verify
from tempfile import TemporaryDirectory
from check8 import verify as verify8


def test(path, expected):
    check(sha(path.read_bytes()) == expected, "HASH")
    with TemporaryDirectory() as t:
        dest = Path(t) / "restored.db"
        shutil.copyfile(path, dest)
        verify(dest)
        src = sqlite3.connect(dest.as_uri() + "?mode=ro&immutable=1", uri=True)
        check(src.execute("pragma integrity_check").fetchone()[0] == "ok", "SQLITE")
        dst = connect(":memory:")
        end = src.execute("select max(end) from measurements").fetchone()[0]
        clock = int(get(src, "last"))
        build(src, dst, end, clock)
        assert dst.execute("select count(*) from refs").fetchone()[0] == 28
        counts = {k: 0 for k in PERIODS}
        for a, n, s in dst.execute("select asset,width,doc from refs"):
            x = json.loads(s)
            previous = json.loads(
                src.execute(
                    "select payload from measurements where asset=? and end=? and width=?",
                    (a, end, n),
                ).fetchone()[0]
            )
            check(x["volume"] == previous["measures"]["volume"], "AMOUNT")
            for k, v in x["references"].items():
                counts[k] += v["status"] == "OK"
        print(end, counts)
        # Simulate a fresh directory containing newer hours only, never touch the real source.
        for a in ASSETS:
            folder = Path(t) / (a + "_USDT")
            folder.mkdir()
            (folder / f"{end + 9 * DAY - H}.json").touch()
        result = verify8(src, Path(t), end + 9 * DAY)
        check(all(r["passed"] for r in result.values()), "SIMULATION")
        print("Simulated purge only", sum(r["absent"] for r in result.values()))
        src.close()


if __name__ == "__main__":
    test(Path(sys.argv[1]).resolve(), sys.argv[2])
if __name__ == "__main__":
    refs = Path(sys.argv[1]).resolve().with_name("refs.db")
    check(sha(refs.read_bytes()) == sys.argv[3], "REF_HASH")
    ref = sqlite3.connect(refs.as_uri() + "?mode=ro&immutable=1", uri=True)
    src = sqlite3.connect(
        Path(sys.argv[1]).resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    check(ref.execute("pragma integrity_check").fetchone() == ("ok",), "REFS")
    dest = connect(":memory:")
    for end, clock in ref.execute("select distinct end,asof from refs"):
        build(src, dest, end, clock)
    before = ref.execute(
        "select asset,end,width,doc from refs order by 1,2,3"
    ).fetchall()
    after = dest.execute(
        "select asset,end,width,doc from refs order by 1,2,3"
    ).fetchall()
    check(len(before) == 56 and before == after, "RECOMPUTE")
    print("Reference documents matched", len(before))
