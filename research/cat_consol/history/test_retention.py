import unittest
from history import DAY, dbopen, json, prune, sample


class Extra(unittest.TestCase):
    def setUp(self):
        self.db = dbopen(":memory:")
        self.t = 500 * DAY
        self.live = dict(
            schema="market-tape-live/1",
            symbol="BTC_USDT",
            written_ms=self.t,
            recent=[[self.t - 5, "OKX", 1, 20, 1]],
        )

    def sample(self):
        sample(self.db, "BTC", json.dumps(self.live).encode(), self.t)

    def test_recent(self):
        self.sample()
        self.sample()
        self.assertEqual(
            self.db.execute("select count(*) from samples").fetchone()[0], 1
        )
        prune(self.db, self.t + 7 * DAY + 1)
        self.assertEqual(
            self.db.execute("select count(*) from samples").fetchone()[0], 0
        )

    def test_stale(self):
        self.live["written_ms"] -= 30001
        self.assertRaises(ValueError, self.sample)

    def test_future(self):
        self.live["recent"][0][0] += 6
        self.assertRaises(ValueError, self.sample)

    def test_distinct(self):
        self.sample()
        self.live["recent"][0][3] += 1
        self.sample()
        self.assertEqual(
            self.db.execute("select count(*) from samples").fetchone()[0], 2
        )

    def test_measures(self):
        self.db.execute(
            "insert into measurements values('BTC',?,15,?,'{}')", (self.t, self.t)
        )
        prune(self.db, self.t + 365 * DAY)
        self.assertEqual(
            self.db.execute("select count(*) from measurements").fetchone()[0], 1
        )
        prune(self.db, self.t + 365 * DAY + 1)
        self.assertEqual(
            self.db.execute("select count(*) from measurements").fetchone()[0], 0
        )
