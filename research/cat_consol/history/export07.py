import sqlite3
import json
from live07 import ROOT, classify

db = sqlite3.connect((ROOT / "hist07.db").as_uri() + "?mode=ro", uri=True)
print(
    "end_ms,asset,read_ms,calc_ms,witness_ms,delay_ms,state,field,value,valid,rank,z,status"
)
for a, e, r, c, w, s, j in db.execute(
    "select a,end,read,calc,witness,status,doc from obs where witness is not null order by end desc,a limit 21"
):
    x = json.loads(j)
    if "metrics" not in x:
        print(e, a, r, c, w, w - e, s, "", "", "", "", "", "", sep=",")
        continue
    ref = json.loads(
        db.execute(
            "select data from refs where a=? and cut=?", (a, x["cut"])
        ).fetchone()[0]
    )
    assert x["cut"] <= e - 60000 and e <= x["file_ms"] <= r <= c <= w
    for k, v in x["metrics"].items():
        assert classify(x["target"][k], ref[k]) == v
        print(
            e,
            a,
            r,
            c,
            w,
            w - e,
            s,
            k,
            v["value"],
            v["valid"],
            v.get("rank", ""),
            v.get("z", ""),
            v["status"],
            sep=",",
        )
