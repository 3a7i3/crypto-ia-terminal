import sqlite3
import unittest
from unittest.mock import patch

import watch08 as w


class Check(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        w.init(self.db)
        self.db.execute("insert into run values(0,0)")
        self.d = dict(
            schema="market-tape-hour/1",
            symbol="BTC_USDT",
            hour_ms=0,
            tick=1,
            venues={
                v: dict(
                    cover=[[0, w.M]],
                    minutes={"0": [10, 10, 10, 10, 1, [[1, i, 0]], []]},
                )
                for i, v in enumerate(w.VENUES, 1)
            },
        )

    def test_pairs(self):
        for a in w.ASSETS:
            self.d["symbol"] = a + "_USDT"
            for i, v in enumerate(w.VENUES, 1):
                self.assertEqual(w.minutes(self.d, a, 0, v)[0][0]["volume"], i)

    def test_gap(self):
        self.d["venues"]["OKX"]["cover"] = [[1, w.M]]
        self.assertFalse(w.minutes(self.d, "BTC", 0, "OKX"))

    def test_zero(self):
        self.d["venues"]["OKX"]["minutes"] = {}
        self.assertEqual(w.minutes(self.d, "BTC", 0, "OKX")[0][0]["volume"], 0)

    def test_missing(self):
        self.assertFalse(w.minutes(self.d, "BTC", 0, "OTHER"))

    def test_symbol(self):
        with self.assertRaises(ValueError):
            w.minutes(self.d, "ETH", 0, "OKX")

    def test_late(self):
        for _ in range(2):
            self.db.execute(
                "insert or ignore into obs values('BTC','OKX',60000,60100,null,'NORMAL','{}',1,1)"
            )
            w.witness(self.db)
        self.assertEqual(list(self.db.execute("select status from obs")), [("LATE",)])

    def test_future(self):
        src = sqlite3.connect(":memory:")
        src.execute("create table archive(asset,h,source,seen,raw,digest,id)")
        src.execute("insert into archive values('BTC',0,'disk',999999999,1,2,3)")
        self.assertFalse(w.archive(self.db, src, "BTC", 0))

    def test_revised(self):
        x = w.minutes(self.d, "BTC", 0, "OKX")[0][0]
        ref = {k: list(range(1, 1441)) for k in w.FIELDS}
        obj = w.pack(dict(target=x, metrics=w.score(x, ref)[1]))
        self.db.execute(
            "insert into obs values('BTC','OKX',60000,60100,60200,'NORMAL',?,10,10)",
            (obj,),
        )
        with (
            patch.object(
                w,
                "archive",
                return_value={"OKX": {"0": [dict(x, volume=99999), 10, 10]}},
            ),
            patch.object(w, "baseline", return_value={"OKX": ref}),
        ):
            w.settle(self.db, None, 2 * w.H)
        self.assertEqual(
            self.db.execute("select state from audit").fetchone()[0], "CHANGED_SIGNAL"
        )

    def test_status(self):
        from progress08 import status

        self.db.commit()
        x = status(self.db, 2 * w.M)
        self.assertEqual(x["counts"]["missing"], 42)
        self.assertEqual(x["planned"], 120960)
        self.assertIsNone(x["verdict"])
        self.assertEqual(status(self.db, 3 * w.M)["state"], "STALE")

    def test_shared(self):
        from progress08 import status

        doc = w.pack(dict(metrics={"volume": dict(status="CANDIDATE", side=1)}))
        for v in ("OKX", "MEXC"):
            self.db.execute(
                "insert into obs values('BTC',?,60000,60100,60300,'CANDIDATE',?,1,1)",
                (v, doc),
            )
        self.db.commit()
        self.assertEqual(status(self.db, 2 * w.M)["shared"], 1)

    def test_cache_equivalence_and_repair(self):
        x = w.minutes(self.d, "BTC", 0, "OKX")[0][0]
        ref = {k: list(range(1, 1441)) for k in w.FIELDS}
        doc = w.pack(dict(target=x, metrics=w.score(x, ref)[1]))
        for v in ("OKX", "MEXC", "HTX"):
            self.db.execute(
                "insert into obs values('BTC',?,60000,60100,60200,'NORMAL',?,10,10)",
                (v, doc),
            )
        rows = {
            "OKX": {"0": (x, 10, 10)},
            "MEXC": {"0": [x, 10, 10]},
            "HTX": {"0": (x, 10, 11)},
        }
        with (
            patch.object(w, "archive", return_value=rows),
            patch.object(w, "baseline", return_value={v: ref for v in rows}),
        ):
            w.settle(self.db, None, 2 * w.H)
        expected = {"OKX": "MATCH", "MEXC": "MATCH", "HTX": "REVISED"}
        self.assertEqual(dict(self.db.execute("select v,state from audit")), expected)
        self.db.execute("update audit set state='REVISED' where v='OKX'")
        w.reconcile(self.db)
        w.reconcile(self.db)
        self.assertEqual(dict(self.db.execute("select v,state from audit")), expected)
        self.assertEqual(
            list(self.db.execute("select v,previous,corrected from corrections")),
            [("OKX", "REVISED", "MATCH")],
        )
