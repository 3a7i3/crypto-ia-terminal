from history import dbopen
from references import DAY, H, M, build, connect, summarize, windows
import unittest


class Ref(unittest.TestCase):
    def test_no_future(self):
        x = summarize([999] + list(range(1, 62)), 1, 2 * H)["references"]["1h"]
        self.assertEqual(x["median"], 30.5)
        self.assertEqual(x["percentile"], 1)

    def test_gap(self):
        self.assertEqual(list(windows([50, 100, -1, 200], 2)), [1.5, None])

    def test_zero(self):
        self.assertEqual(list(windows([0, 0], 2)), [0])

    def test_short(self):
        self.assertEqual(
            summarize([1] * 60, 1, H)["references"]["1h"]["status"], "HISTORY_SHORT"
        )

    def test_ties(self):
        r = summarize([0] * 61, 1, 2 * H)["references"]["1h"]
        self.assertEqual(r["percentile"], 0.5)
        self.assertIsNone(r["robust_z"])

    def test_missing(self):
        self.assertEqual(
            summarize([None] * 61, 1, 2 * H)["references"]["1h"]["status"],
            "TARGET_MISSING",
        )

    def test_limit(self):
        for n, code in ((54, "OK"), (53, "GAPS")):
            self.assertEqual(
                summarize([0] + [1] * n, 1, 2 * H)["references"]["1h"]["status"], code
            )

    def test_small(self):
        self.assertEqual(
            summarize([1] * 60, 60, 7 * DAY)["references"]["24h"]["status"],
            "TOO_FEW_POSSIBLE",
        )

    def test_period(self):
        self.assertEqual(
            summarize([1] * 4330, 60, 181 * DAY)["references"]["180d"]["expected"], 4320
        )

    def test_retention_boundary(self):
        x = summarize([1] * 4320, 60, 180 * DAY)["references"]["180d"]
        self.assertEqual((x["status"], x["valid"], x["expected"]), ("OK", 4319, 4320))
        self.assertEqual(
            summarize([1] * 4319, 60, 180 * DAY - H)["references"]["180d"]["status"],
            "HISTORY_SHORT",
        )

    def test_invalid_end(self):
        self.assertRaises(ValueError, build, None, None, 2 * H, 2 * H + 9 * M)

    def test_late(self):
        d = dbopen(":memory:")
        dest = connect(":memory:")
        d.execute(
            "insert into archive(asset,h,seen,source,digest) values('BTC',0,?,'disk','x')",
            (H + 11 * M,),
        )
        build(d, dest, H, H + 10 * M)
        self.assertEqual(dest.execute("select count(*) from refs").fetchone()[0], 0)
        for i in range(2):
            build(d, dest, H, H + 12 * M)
        self.assertEqual(dest.execute("select count(*) from refs").fetchone()[0], 4)
