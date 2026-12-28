from stats import H, M, calculate, compute, describe, json
import test_history
import unittest


class Stats(unittest.TestCase):
    def test_no_future(self):
        rows = {-M: (10, 0, 1, 10), 0: (999, 0, 1, 999)}
        self.assertEqual(compute(rows, 0, 1, -H)["measures"]["volume"], 10)

    def test_hole(self):
        self.assertIsNone(compute({}, 0, 60, -H)["measures"])

    def test_no_overlap(self):
        rows = {k * M: (1, 1, 1, 1) for k in range(-61, 0)}
        rows[-M] = (0, 10, 1, 10)
        x = compute(rows, 0, 1, -61 * M)
        self.assertEqual(x["volume_reference"]["percentile"], 1)
        self.assertEqual(x["previous_change"], 4)

    def test_zero(self):
        x = compute({-M: (0, 0, 0, None)}, 0, 1, -H)
        self.assertIsNone(x["measures"]["dominance"])
        self.assertEqual(x["measures"]["frequency"], 0)

    def test_sparse(self):
        self.assertIsNone(describe(1, [1] * 29, 29)["percentile"])
        self.assertIsNone(describe(1, [1] * 89, 100)["median"])

    def test_ties(self):
        x = describe(1, [1] * 90, 100)
        self.assertEqual(x["percentile"], 0.5)
        self.assertIsNone(x["robust_z"])

    def test_revision(self):
        f = test_history.Hist()
        f.setUp()
        f.add()
        calculate(f.db, f.t - 1)
        self.assertEqual(
            f.db.execute("select count(*) from measurements").fetchone()[0], 0
        )
        calculate(f.db, f.t)
        f.d["venues"]["OKX"]["cover"] = []
        f.t += 1
        f.add()
        calculate(f.db, f.t)
        self.assertEqual(
            f.db.execute("select count(*) from measurements").fetchone()[0], 4
        )
        self.assertEqual(
            json.loads(
                f.db.execute("select payload from measurements limit 1").fetchone()[0]
            )["measures"]["volume"],
            0,
        )


if __name__ == "__main__":
    unittest.main()
