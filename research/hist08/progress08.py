"""Read-only status for the 48-hour study. Times in UTC milliseconds."""

import json
import sqlite3
from collections import defaultdict

from watch08 import ASSETS, DAY, ROOT, VENUES, H, M, now, signals


def status(db, t):
    db.execute("begin")
    start, pulse = db.execute("select start,heartbeat from run").fetchone()
    stop = start + 2 * DAY
    end = max(start, min(stop, (t // M - 1) * M))
    due = (end - start) // M
    pairs = {
        (a, v): dict(
            asset=a,
            venue=v,
            read=0,
            rated=0,
            late=0,
            candidates=0,
            matched=0,
            revised=0,
            changed=0,
            unverified=0,
        )
        for a in ASSETS
        for v in VENUES
    }
    simultaneous = defaultdict(list)
    for a, v, e, s, j, state in db.execute(
        """select a,v,e,status,case when status='CANDIDATE' then doc end,state
        from obs left join audit using(a,v,e) where e>? and e<=? and w is not null""",
        (start, end),
    ):
        p = pairs[a, v]
        p["read"] += 1
        p["rated"] += int(s in ("NORMAL", "CANDIDATE"))
        p["late"] += int(s == "LATE")
        if s == "CANDIDATE":
            p["candidates"] += 1
            for k, side in signals(json.loads(j)["metrics"]).items():
                simultaneous[a, e, k, side].append(v)
        if state:
            p[
                {
                    "MATCH": "matched",
                    "CHANGED_SIGNAL": "changed",
                    "REVISED": "revised",
                    "NO_ARCHIVE": "unverified",
                }[state]
            ] += 1
    db.commit()
    total = due * len(pairs)
    counts = {
        k: sum(p[k] for p in pairs.values())
        for k in (
            "read",
            "rated",
            "late",
            "candidates",
            "matched",
            "revised",
            "changed",
            "unverified",
        )
    }
    counts["missing"] = total - counts["read"]
    counts["pending"] = counts["read"] - sum(
        counts[k] for k in ("matched", "changed", "revised", "unverified")
    )
    state = (
        "WAITING"
        if t < start
        else "RUNNING"
        if t < stop + M
        else "CONSOLIDATING"
        if counts["pending"] and t < stop + 3 * H
        else "REVIEW"
    )
    if (t - pulse > 120000 or t < pulse) and (state != "REVIEW" or pulse < stop + M):
        state = "STALE"
    shared = [
        dict(asset=a, end=e, metric=k, side=s, venues=vs)
        for (a, e, k, s), vs in simultaneous.items()
        if len(vs) >= 2
    ]
    return dict(
        start=start,
        stop=stop,
        heartbeat=pulse,
        asof=t,
        state=state,
        due=total,
        planned=120960,
        counts=counts,
        pairs=list(pairs.values()),
        shared=len(shared),
        recent=sorted(shared, key=lambda x: x["end"])[-10:],
        verdict=None,
        trade_authorized=False,
    )


if __name__ == "__main__":
    print(
        json.dumps(
            status(
                sqlite3.connect((ROOT / "hist08.db").as_uri() + "?mode=ro", uri=True),
                now(),
            )
        )
    )
