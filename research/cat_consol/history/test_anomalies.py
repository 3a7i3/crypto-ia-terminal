from anomalies import H, M, classify, read_rows, scan, simultaneous, sqlite3, streak
import unittest


class Cases(unittest.TestCase):
    def test_high(self):
        self.assertEqual(classify(999, list(range(100)))["side"], 1)

    def test_low(self):
        self.assertEqual(classify(0, list(range(100, 200)))["side"], -1)

    def test_rank_only(self):
        self.assertEqual(classify(101, list(range(100)))["side"], 0)

    def test_score_only(self):
        self.assertEqual(classify(900, list(range(90)) + [999] * 10)["side"], 0)

    def test_missing(self):
        self.assertIsNone(classify(None, list(range(100)))["side"])

    def test_short(self):
        self.assertEqual(classify(1000, list(range(59)))["status"], "SHORT")

    def test_flat(self):
        self.assertEqual(classify(99, [0] * 90)["status"], "FLAT")

    def test_gaps(self):
        for n, status in ((90, "NORMAL"), (89, "GAPS")):
            self.assertEqual(
                classify(4, list(range(n)) + [None] * (100 - n))["status"], status
            )

    def test_future(self):
        r = {-i * M: (float(i % 20), 1, 1, 1) for i in range(1, 1445)}
        x = scan(r, 0, 1)
        r[0] = (99999, 2, 3, 1)
        self.assertEqual(x, scan(r, 0, 1))

    def test_exclusion(self):
        r = {-i * M: (float(i % 20), 1, 1, 1) for i in range(1, 1445)}
        x = scan(r, 0, 1)
        r[-M] = (99999, 2, 3, 1)
        self.assertEqual(x["volume"]["median"], scan(r, 0, 1)["volume"]["median"])

    def test_persistence(self):
        self.assertEqual(streak([-1, -1, -1]), 3)
        self.assertEqual(streak([1, -1, 1]), 1)
        self.assertIsNone(streak([1, None, 1]))

    def test_joint(self):
        self.assertEqual(simultaneous([1, 1, 1, 0, 0, 0, 0]), [1])
        self.assertIsNone(simultaneous([1, 1, 1, None, 0, 0, 0]))

    def test_empty(self):
        x = scan({-M: (0, 0, 0, None)}, 0, 1)
        self.assertEqual(x["volume"]["value"], 0)
        self.assertIsNone(x["dominance"]["value"])

    def test_clock(self):
        self.assertRaises(ValueError, read_rows, None, "BTC", H, H)

    def test_disk_only(self):
        db = sqlite3.connect(":memory:")
        db.execute(
            "create table archive(id integer,h integer,asset text,seen integer,digest text,source text)"
        )
        db.executemany(
            'insert into archive values(?,0,"BTC",?,"test",?)',
            [(1, H + 11 * M, "disk"), (2, H, "provisional")],
        )
        self.assertEqual(read_rows(db, "BTC", H, H + 10 * M), ({}, []))
