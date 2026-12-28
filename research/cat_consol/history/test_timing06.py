import unittest
import sqlite3
from timing06 import H, M, move, prices, study


def feed(a, h):
    return "OK", {h + i * M: [100, 101, 100, 101] for i in range(60)}, [h, "digest"]


doc = dict(
    end=H,
    inputs={"A": {"asof": H}},
    assets={
        a: {"1": {f: dict(status=s) for f in ["mean", "volume"]}}
        for a, s in zip("ABC", ["CANDIDATE", "NORMAL", "GAPS"])
    },
)


class Timing(unittest.TestCase):
    def test_cross(self):
        x = move(feed, "A", H - M, 2)
        self.assertEqual(len(x["versions"]), 2)
        self.assertAlmostEqual(x["bp"], 100)

    def test_gap(self):
        self.assertEqual(move(lambda *_: ("OK", {}, 1), "A", 0, 1)["status"], "GAP")

    def test_empty(self):
        self.assertEqual(
            move(lambda *_: ("OK", {0: None}, 1), "A", 0, 1)["status"], "NO_PRICE"
        )

    def test_future(self):
        self.assertEqual(move(prices(None, H), "A", 0, 1)["status"], "PENDING")

    def test_clock(self):
        with self.assertRaises(ValueError):
            study(doc, H + 1, H, feed)

    def test_controls(self):
        x = study(doc, H + 25 * M, H + 27 * M, feed)
        self.assertEqual(list(x), ["A"])
        self.assertEqual(len(x["A"]["keys"]), 2)
        w = x["A"]["windows"]
        self.assertEqual(list(w["close5"]), ["A", "B"])
        self.assertEqual(w["calc1"]["A"]["start"], H + 26 * M)
        self.assertEqual(w["read1"]["A"]["start"], H + 28 * M)

    def test_cutoff(self):
        db = sqlite3.connect(":memory:")
        db.execute("create table archive(id,digest,raw,asset,h,source,seen)")
        db.execute("insert into archive values(1,'x',0,'A',0,'disk',?)", (H + 11 * M,))
        self.assertEqual(prices(db, 2 * H)("A", 0)[0], "NO_ARCHIVE")
