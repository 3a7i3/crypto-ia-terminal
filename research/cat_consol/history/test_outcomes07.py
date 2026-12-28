import unittest
from unittest.mock import patch
from live07 import H, M, init, record, settle, sqlite3, witness


class Outcomes(unittest.TestCase):
    def setUp(self):
        self.d = sqlite3.connect(":memory:")
        init(self.d)
        with patch("live07.now", return_value=H + 17000):
            record(self.d, "ADA", H, H + 14000, "CANDIDATE", {})
            witness(self.d)
        for i in range(1, 62):
            e = H + i * M
            with patch("live07.now", return_value=e + 1000):
                record(self.d, "ADA", e, e, "NORMAL", {}, 1 if i == 1 else 100, 99 + i)

    def test_four(self):
        settle(self.d, 3 * H)
        for n, s, b in self.d.execute("select n,status,bp from moves"):
            self.assertEqual(s, "OK")
            self.assertAlmostEqual(b, n * 100)

    def test_wait(self):
        settle(self.d, H + 3 * M - 1)
        self.assertEqual(
            self.d.execute(
                "select count(*) from moves where status='PENDING'"
            ).fetchone()[0],
            4,
        )

    def test_loss(self):
        self.d.execute("delete from obs where end=?", (H + 3 * M,))
        settle(self.d, 3 * H)
        self.assertEqual(
            dict(self.d.execute("select n,status from moves")),
            {1: "OK", 5: "GAP", 15: "GAP", 60: "GAP"},
        )
