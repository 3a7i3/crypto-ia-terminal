from live07 import H, M, init, json, now, outcome, record, sqlite3, target, witness
import unittest
from unittest.mock import patch


class Live(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        init(self.db)

    def test_gap(self):
        self.assertEqual(outcome([("NORMAL", 1, 2)], 2), ("GAP", None))

    def test_empty(self):
        self.assertEqual(outcome([("UNRATED", None, None)], 1), ("NO_PRICE", None))

    def test_unknown(self):
        self.assertEqual(outcome([("UNKNOWN", 1, 2)], 1), ("GAP", None))

    def test_price(self):
        self.assertAlmostEqual(outcome([("NORMAL", 100, 101)], 1)[1], 100)

    @patch("live07.now", return_value=H + 12000)
    def test_duplicate(self, _):
        for i in range(2):
            record(self.db, "BTC", H, H + 100, "CANDIDATE", {})
            witness(self.db)
        self.assertEqual(
            self.db.execute("select count(*),min(start) from moves").fetchone(),
            (4, H + M),
        )

    @patch("live07.now", return_value=H + M)
    def test_late(self, _):
        record(self.db, "BTC", H, H, "CANDIDATE", {})
        witness(self.db)
        self.assertEqual(
            self.db.execute("select status from obs").fetchone()[0], "LATE"
        )
        self.assertFalse(list(self.db.execute("select * from moves")))

    def test_no_future(self):
        with self.assertRaises(ValueError):
            record(self.db, "BTC", H, now() + M, "NORMAL", {})

    def test_coverage(self):
        d = dict(
            schema="market-tape-hour/1",
            symbol="BTC_USDT",
            hour_ms=0,
            tick=1,
            venues={"OKX": dict(cover=[[M, H]], minutes={})},
        )
        self.assertIsNone(target(json.dumps(d), "BTC", M))
        self.assertEqual(target(json.dumps(d), "BTC", H)[0]["count"], 0)
