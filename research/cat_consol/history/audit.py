"""Read-only audit. Never feed retroactive data to a historical decision."""

from history import DAY, check, get, json, now, parse, sha, sqlite3, zlib

db = sqlite3.connect("file:hist.db?mode=ro", uri=True)
db.execute("begin")
check(db.execute("pragma quick_check").fetchone() == ("ok",), "SQLITE")
versions = 0
cut = now() - 2 * DAY
for key, a, h, digest, packed, missing in db.execute(
    "select id,asset,h,digest,raw,missing from archive where h>=?", (cut,)
):
    raw = zlib.decompress(packed)
    check(sha(raw) == digest, "HASH")
    rows = parse(raw, a, h)
    check(
        len(rows) == 60 - missing
        and rows
        == db.execute(
            "select m,buy,sell,n,peak from minutes where version=? order by m", (key,)
        ).fetchall(),
        "REPLAY",
    )
    versions += 1
print("Verified versions", versions)
for sql in [
    "select source,count(*),sum(missing) from archive group by source",
    "select kind,count(*) from events group by kind",
    "select count(*),count(distinct asset),max(seen) from samples",
    "select end,width,count(*) from measurements group by end,width",
]:
    print(db.execute(sql).fetchall()[-10:])
for a, s in db.execute(
    "select asset,payload from measurements where end=(select max(end) from measurements) and width=60"
):
    x = json.loads(s)
    print(
        a,
        x["volume_reference"]["valid"],
        x["volume_reference"]["expected"],
        x["volume_reference"]["percentile"],
    )
print("Last cycle age seconds", (now() - int(get(db, "last"))) / 1000)
