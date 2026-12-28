import unittest
import tempfile
from history import DAY, H, Path, archive, dbopen, gaps, heartbeat, json, prune, put


class Hist(unittest.TestCase):
    def setUp(self):
        self.db = dbopen(":memory:")
        self.h = 200 * DAY
        self.t = self.h + 2 * H
        self.d = dict(
            schema="market-tape-hour/1",
            symbol="BTC_USDT",
            hour_ms=self.h,
            tick=1,
            venues={
                "OKX": dict(
                    cover=[[self.h, self.h + H]],
                    minutes={
                        "0": [10, 10, 10, 10, 1, [[1, 10, 0]], [[self.h, 10, 10, 1]]]
                    },
                )
            },
        )

    def add(self):
        return archive(
            self.db, "BTC", self.h, json.dumps(self.d).encode(), self.t, "disk"
        )

    def test_replay(self):
        self.assertTrue(self.add())
        self.assertFalse(self.add())
        self.d["venues"]["OKX"]["cover"][0][0] += 1
        self.assertTrue(self.add())
        self.assertEqual(
            self.db.execute("select missing from archive order by id").fetchall(),
            [(0,), (1,)],
        )

    def test_absent(self):
        put(self.db, "begin", self.h)
        self.add()
        self.assertEqual(gaps(self.db, self.t + H)["BTC"]["absent"], [self.h + H])

    def test_zero(self):
        self.add()
        self.assertEqual(
            self.db.execute("select count(*) from minutes where n=0").fetchone()[0], 59
        )

    def test_invalid(self):
        self.d["symbol"] = "ETH_USDT"
        self.assertRaises(ValueError, self.add)

    def test_side(self):
        self.d["venues"]["OKX"]["minutes"]["0"][6][0][3] = 9
        self.assertRaises(ValueError, self.add)

    def test_open(self):
        self.t = self.h
        self.assertRaises(ValueError, self.add)

    def test_prune(self):
        self.add()
        prune(self.db, self.h + 180 * DAY)
        self.assertEqual(
            self.db.execute("select count(*) from minutes").fetchone()[0], 60
        )
        prune(self.db, self.h + 181 * DAY)
        self.assertEqual(
            self.db.execute("select count(*) from minutes").fetchone()[0], 0
        )

    def test_restart(self):
        heartbeat(self.db, self.t, 10)
        heartbeat(self.db, self.t + 91000, 11)
        self.assertEqual(
            self.db.execute("select kind from events").fetchall(),
            [("OBSERVER_GAP",), ("COLLECTOR_RESTART",)],
        )

    def test_future(self):
        heartbeat(self.db, self.t, 10)
        self.assertRaises(ValueError, heartbeat, self.db, self.t - 1, 10)

    def test_atomic(self):
        with tempfile.TemporaryDirectory() as p:
            f = Path(p) / "test.db"
            self.db = dbopen(f)
            self.add()
            self.db.execute("delete from archive")
            self.db.close()
            self.db = dbopen(f)
            self.assertFalse(self.add())


if __name__ == "__main__":
    unittest.main()
