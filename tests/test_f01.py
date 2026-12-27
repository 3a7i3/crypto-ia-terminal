import tempfile
import unittest
from collections import defaultdict
from unittest.mock import patch

from research.micro_01a import quality as f
from tests.test_micro_01a import version

t = f.FIRST


def fixture():
    g = defaultdict(lambda: defaultdict(list))
    for feed in ("okx", "kraken"):
        v = version(feed, "BTC", t)
        if feed == "kraken":
            v["observed_ms"] += 1
        g["BTC"][feed].append(v)
    return f.compare(t, g, t + 241000, {}, {}, t + 90000)


class Quality(unittest.TestCase):
    def setUp(self):
        self.x = dict(
            schema="market-tape-live/1",
            symbol="BTC_USDT",
            written_ms=t,
            recent=[[t - 60000, "OKX", 1, 2, 0]],
        )

    def test_threshold(self):
        self.assertEqual(f.live(self.x, "BTC", t)["state"], "recent")
        self.assertEqual(f.live(self.x, "BTC", t + 1)["state"], "old")

    def test_no_event(self):
        self.x["recent"] = []
        self.assertEqual(f.live(self.x, "BTC", t)["state"], "unknown")

    def test_clock(self):
        with self.assertRaises(ValueError):
            f.live(self.x, "BTC", t - 1)

    def test_wrong_asset(self):
        with self.assertRaises(ValueError):
            f.live(self.x, "ETH", t)

    def test_repeat(self):
        self.x["recent"] *= 2
        self.assertEqual(f.live(self.x, "BTC", t)["repeats"], 1)

    def test_replay(self):
        d = fixture()
        r = f.verify(d, t, t + 250000)["BTC"]
        self.assertFalse(r["2"]["ok"])
        self.assertTrue(r["4"]["ok"])
        d["arms"]["4"][0]["eligible"] = True
        with self.assertRaises(ValueError):
            f.verify(d, t, t + 250000)

    def test_time(self):
        with self.assertRaises(ValueError):
            f.verify(fixture(), t, t + 239999)

    def test_missing(self):
        with tempfile.TemporaryDirectory() as p, patch.object(f, "ROOT", f.Path(p)):
            self.assertIsNone(f.history(t))
            self.assertEqual(f.hour(t, t + 240000)["status"], "pending")
            self.assertEqual(f.hour(t, t + 320000)["status"], "missing")
            path = f.ROOT / f"{t}.json"
            path.write_text(f.encode(fixture()))
            self.assertEqual(f.hour(t, t + 320000)["status"], "verified")
            path.write_text("{}")
            self.assertEqual(f.hour(t, t + 320000)["status"], "invalid")
