import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from research.micro_01a.observe import archive, capture, read_version
from research.micro_01a.sources import encode, decode, HOUR
from research.micro_01a.panel import fingerprint
from tests.test_micro_01a import version, T


class Observer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.clock = T + 90000

    def sleep(self, s):
        self.clock += int(s * 1000)

    def run_hour(self, reader):
        return capture(T, None, None, lambda: self.clock, self.sleep, reader)

    def test_actual_files(self):
        folder = self.path / "20261226T160200Z"
        folder.mkdir()
        p = folder / "candles-kraken-xbtusdt-20261226T160200Z.json"
        p.write_text(encode(version("kraken")["doc"]))
        side = Path(str(p) + ".sha256")
        side.write_text("bad")
        with self.assertRaises(ValueError):
            read_version(self.path, "BTC", T, "kraken")
        side.write_text(hashlib.sha256(p.read_bytes()).hexdigest())
        self.assertEqual(read_version(self.path, "BTC", T, "kraken")["unit"], "BTC")
        (self.path / f"BTC_USDT.{T - HOUR}.json").write_text(encode(version()["doc"]))
        self.assertEqual(read_version(self.path, "BTC", T, "okx")["unit"], "USDT")

    def test_parallel(self):
        def reader(root, a, t, f):
            if f == "kraken" and self.clock < T + 150000:
                raise FileNotFoundError
            return dict(version(f, a), source_sha256="one")

        result = self.run_hour(reader)
        self.assertEqual(result["paired"], {"only4": 7})
        self.assertEqual(result["first_valid_ms"]["BTC.kraken"], T + 150000)
        for key, v in result["versions"].items():
            self.assertEqual(key, fingerprint(v))
        for row in result["arms"]["2"]:
            self.assertIsNone(row["kraken"])

    def test_revision(self):
        def reader(root, a, t, f):
            v = version(f, a)
            if self.clock > T + 120000 and f == "okx":
                v["doc"]["venues"]["OKX"]["minutes"]["59"][4] = 20
            return dict(v, source_sha256=fingerprint(v))

        result = self.run_hour(reader)
        self.assertEqual(result["paired"], {"both": 7})
        self.assertEqual(result["arms"]["2"][0]["okx"]["trades"], 30)
        self.assertEqual(result["arms"]["4"][0]["okx"]["trades"], 48)

    def test_fault_then_recovery(self):
        def reader(root, a, t, f):
            if f == "okx" and T + 110000 < self.clock < T + 140000:
                raise ValueError
            return dict(version(f, a), source_sha256="unchanged")

        self.assertEqual(self.run_hour(reader)["paired"], {"only4": 7})

    def test_loss(self):
        def reader(root, a, t, f):
            if self.clock > T + 200000:
                raise OSError
            return dict(version(f, a), source_sha256="one")

        self.assertEqual(self.run_hour(reader)["paired"], {"only2": 7})

    def test_missing(self):
        def reader(*args):
            raise FileNotFoundError

        self.assertEqual(self.run_hour(reader)["paired"], {"neither": 7})

    def test_clock(self):
        self.clock = T + 121000
        with self.assertRaises(ValueError):
            self.run_hour(None)
        self.clock = T + 90000

        def backwards(*args):
            self.clock -= 10
            raise OSError

        with self.assertRaises(ValueError):
            self.run_hour(backwards)

    @patch(
        "research.micro_01a.observe.shutil.disk_usage",
        return_value=SimpleNamespace(free=10**10),
    )
    def test_write_once_and_limit(self, _):
        doc = {"t_ms": T}
        with self.assertRaises(ValueError):
            archive(self.path, doc, 1)
        archive(self.path, doc)
        with self.assertRaises(ValueError):
            archive(self.path, dict(doc, x=1))
        self.assertEqual(decode((self.path / f"{T}.json").read_bytes()), doc)

    @patch(
        "research.micro_01a.observe.shutil.disk_usage",
        return_value=SimpleNamespace(free=10**10),
    )
    def test_gap_and_replay(self, _):
        from research.micro_01a.observe import coverage

        def reader(root, a, t, f):
            return dict(version(f, a), source_sha256="one")

        doc = self.run_hour(reader)
        archive(self.path, doc)
        stats = coverage(self.path, T, T + HOUR)
        self.assertEqual(
            stats, dict(expected=14, missing_hours=[T + HOUR], paired={"both": 7})
        )
        doc["paired"]["both"] = 42
        (self.path / f"{T}.json").write_text(encode(doc))
        with self.assertRaises(ValueError):
            coverage(self.path, T, T)
