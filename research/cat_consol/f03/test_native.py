import json
import tempfile
from pathlib import Path
import shutil
import unittest
from bridge import verify
from campaign import check


class Native(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.p = Path(t.name) / "copy"
        shutil.copytree("results/snapshots", self.p)

    def test_all_books(self):
        check(self.p, "books", "snapshots")

    def test_restart_visible(self):
        check(Path("results/restart"), "nine", "restart")

    def test_capture_live(self):
        check(Path("results/capture"), "nine", "capture")

    def test_orphan_book(self):
        path = next((self.p / "native").rglob("*.jsonl"))
        with path.open("ab") as f:
            f.write(
                next(
                    r
                    for r in path.read_bytes().splitlines(True)
                    if r.startswith(b'["b"')
                )
            )
        with self.assertRaisesRegex(ValueError, "MISSING"):
            verify(self.p)

    def test_tampered_quote(self):
        path = next((self.p / "native").rglob("*.jsonl"))
        data = path.read_bytes()
        path.write_bytes(data.replace(b",99.0,", b",98.0,", 1))
        self.assertNotEqual(path.read_bytes(), data)
        with self.assertRaisesRegex(ValueError, "BINDING"):
            verify(self.p)

    def test_receipt_tail(self):
        path = self.p / "receipts"
        path.write_bytes(b"".join(path.read_bytes().splitlines(True)[:-1]))
        with self.assertRaises(ValueError):
            verify(self.p)

    def test_wrong_catalog(self):
        path = self.p / "manifest.json"
        m = json.loads(path.read_bytes())
        next(iter(m["catalogue"].values()))["native"] = "wrong"
        path.write_text(json.dumps(m))
        with self.assertRaisesRegex(ValueError, "IDENTITY"):
            verify(self.p)

    def test_stall(self):
        for release in ("six", "nine"):
            rows = json.loads(Path("results/stall-" + release + ".json").read_bytes())
            self.assertEqual(sum(r["reason"] == "OLD_EVENT" for r in rows[-7:]), 6)
            self.assertEqual(
                [r["event_ms"] for r in rows[-7:] if not r["polled"]], [125150] * 6
            )
