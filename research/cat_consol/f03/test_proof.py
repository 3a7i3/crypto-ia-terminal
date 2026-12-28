import json
import subprocess
import sys
from replay import (
    BASE,
    CAT,
    NINE,
    Observer,
    Path,
    SIX,
    experiment,
    pack,
    point,
    sample,
    session,
    synthetic56,
    tempfile,
    verify,
    write_fixture,
)
from adapters import origin, Batches, poll_trace
from witness import live, observe
import threading
import unittest


class Proof(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.s = session()

    def read(self):
        return verify(self.p, self.p / "receipt")

    def make(self, items, cats=None):
        self.assertTrue(write_fixture(self.p, items, cats))
        return self.read()

    def bad(self, reason, **kwargs):
        x = sample(self.s)
        x[1].update(kwargs)
        with self.assertRaisesRegex(ValueError, reason):
            self.make([x])

    def test_age(self):
        d = dict(
            written_ms=BASE - 1800,
            recent=[[BASE - 125000, "OKX"], [BASE - 1900, "GATE"]],
        )
        z = live(d, "OKX", BASE)
        self.assertEqual(
            (z["file_ms"], z["event_ms"], z["at_cycle_ms"]), (1800, 125000, 123200)
        )
        self.assertIsNone(live(d, "HTX", BASE)["event_ms"])

    def test_other_venue(self):
        x = sample(self.s, kind="trade")
        d = json.loads(x[0])
        d["recent"][1][0] = BASE + 641
        r = self.make([(pack(d), *x[1:])])[0]
        self.assertEqual((r["reason"], r["event_ms"]), ("TIME_CONFLICT", 83))

    def test_56(self):
        self.assertEqual(sum(r[-1] for r in synthetic56()), 1)

    def test_rebuild(self):
        x = sample(self.s)
        self.s.replace(0)
        y = self.make([x, sample(self.s, BASE + 1000), sample(self.s, BASE + 2000)])
        self.assertEqual([r["change"] for r in y], [None, None, 0])
        self.assertEqual(y, self.read())

    def test_contract(self):
        cat = dict(CAT, native="replacement")
        rows = self.make(
            [sample(self.s), sample(session(cat), BASE + 1000)], [CAT, cat]
        )
        self.assertIsNone(rows[1]["change"])

    def test_restart(self):
        x = sample(self.s)
        self.s.session = "another"
        self.assertIsNone(self.make([x, sample(self.s, BASE + 1000)])[1]["change"])

    def test_dropped_second(self):
        self.assertIsNone(
            self.make([sample(self.s), sample(self.s, BASE + 2000)])[1]["change"]
        )

    def test_boundaries(self):
        r = self.make(
            [
                sample(self.s, BASE + 1000 * i, delay=d)
                for i, d in enumerate([350, 351, -1])
            ]
        )
        self.assertEqual([x["reason"] for x in r], ["OK", "STALE", "SOURCE_AHEAD"])

    def test_gap(self):
        self.assertFalse(self.s.applied(BASE, 7, 8))
        self.assertFalse(self.s.connected)
        self.s.replace(0)
        self.bad("GAP", connected=False)

    def test_masked_rollback(self):
        self.s.applied(BASE - 150, 0, 1)
        self.s.applied(BASE - 200, 1, 2)
        with self.assertRaisesRegex(ValueError, "REGRESSION"):
            self.make([sample(self.s)])

    def test_cycle(self):
        self.bad("CYCLE_RACE", apply=point(BASE + 1))

    def test_clock(self):
        self.bad("CLOCK", decode=point(BASE - 4))

    def test_boot(self):
        self.bad("CLOCK", boot="reboot")

    def test_unit(self):
        self.bad("UNIT", unit="ns")

    def test_timestamp_paths(self):
        cases = [
            ("OKX", {"ts": "1000"}),
            ("BITGET", {"ts": 1000}),
            ("GATE", {"t": 1000}),
            ("KUCOIN", {"timestamp": 1000}),
            ("HTX", {"tick": {"ts": 1000}}),
            ("MEXC", {"data": {"cts": 1000}, "ts": 900}),
            ("MEXC", {"data": {}, "ts": 1000}),
        ]
        for v, d in cases:
            self.assertEqual(origin(v, d)[1], 1000)
        self.assertEqual(origin("KUCOIN", {"ts": 1000000000}, True)[1], 1000)
        self.assertEqual(origin("MEXC", {"timestamp": 1000}, True)[1], 1000)

    def test_mexc(self):
        cat = dict(CAT, venue="MEXC", native="BTC_USDT")
        self.assertEqual(
            self.make([sample(session(cat))], [cat])[0]["reason"], "DIAGNOSTIC"
        )

    def test_poll(self):
        x = sample(self.s, kind="trade")
        x[1].update(
            poll_trace(
                *[point(BASE + i) for i in (-7, -6, -3, -2, -1)], 2, 1, False, BASE - 80
            )
        )
        self.assertEqual(self.make([x])[0]["reason"], "HOLE")

    def test_batch(self):
        b = Batches()
        self.assertEqual(list(b.received([], point(BASE))), [])
        docs = list(b.received(["ping", {}, "pong", {}], point(BASE + 1)))
        self.assertEqual([t["rank"] for _, t in docs], [1, 3])
        self.assertEqual(docs[0][1]["batch"], docs[1][1]["batch"])

    def test_disabled(self):
        x = sample(self.s)
        self.assertTrue(write_fixture(self.p, [x], enabled=False))
        self.assertFalse((self.p / "proof.ndjson").exists())
        self.assertEqual((self.p / "raw.ndjson").read_bytes(), x[0])

    def test_full(self):
        release = threading.Event()
        started = threading.Event()

        def block(_):
            started.set()
            release.wait(2)

        o = Observer(self.p, 1, True, block)
        self.assertTrue(o.offer(*sample(self.s)))
        self.assertTrue(started.wait(1))
        self.assertTrue(o.offer(*sample(self.s)))
        self.assertFalse(o.offer(*sample(self.s)))
        release.set()
        self.assertFalse(o.close())
        self.assertEqual(o.lost, 1)

    def test_disk_error(self):
        def broken(_):
            raise OSError("full")

        o = Observer(self.p, 1, True, broken)
        o.offer(*sample(self.s))
        self.assertFalse(o.close())
        self.assertEqual(o.failure, "OSError")

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError, "DUPLICATE"):
            self.make([sample(self.s), sample(self.s)])

    def test_orphan(self):
        self.make([sample(self.s)])
        with (self.p / "raw.ndjson").open("ab") as f:
            f.write(b"[]\n")
        with self.assertRaises(ValueError):
            self.read()

    def test_no_seal(self):
        self.make([sample(self.s)])
        (self.p / "seal.json").unlink()
        with self.assertRaises(FileNotFoundError):
            self.read()

    def test_tail(self):
        self.make([sample(self.s)])
        for name in ("raw.ndjson", "proof.ndjson", "receipt"):
            (self.p / name).write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "TAIL"):
            self.read()

    def test_tamper(self):
        self.make([sample(self.s)])
        (self.p / "raw.ndjson").write_bytes(b"{}\n")
        with self.assertRaisesRegex(ValueError, "BINDING"):
            self.read()

    def test_independent_process(self):
        from demo import produce

        produce(self.p)
        f = self.p / "separate"

        def call(mode):
            return subprocess.check_output(
                [sys.executable, "-IB", "witness.py", mode, self.p, f]
            )

        call("observe")
        self.assertEqual(call("verify"), call("verify"))

    def test_scenarios(self):
        rows = experiment()
        for a, b in zip(rows[::2], rows[1::2]):
            self.assertEqual(a[3:], b[3:])
            self.assertEqual(b[-1], 0)

    def test_legacy_projection(self):
        from legacy import live as old, latest_rows

        for venues in (SIX, NINE):
            for a, w, age, probe, expected, offset, conflict in synthetic56():
                rows = latest_rows(
                    sorted(
                        [
                            [w - age if v == "OKX" else w + offset, v, 100, 1, 1]
                            for v in venues
                        ]
                    )
                )
                d = dict(
                    schema="market-tape-live/1",
                    symbol=a + "_USDT",
                    written_ms=w,
                    recent=rows,
                )
                self.assertEqual(live(d, "OKX", w + probe)["event_ms"], expected)
                if conflict:
                    with self.assertRaises(ValueError):
                        old(d, a, w + probe)
                else:
                    self.assertEqual(old(d, a, w + probe)["e"], w - age)

    def test_native_serialization(self):
        from record import Journal

        h = BASE // 3600000 * 3600000
        x = sample(self.s)
        j = Journal(self.p, dict(symbol="BTC_USDT", unit=1, slices=40))
        j.write(BASE, [json.loads(x[0])])
        j.close()
        self.assertEqual(
            (self.p / f"{h}.jsonl").read_bytes().splitlines(keepends=True)[1], x[0]
        )

    def test_epoch_resurrection(self):
        x = sample(self.s)
        fresh = session()
        fresh.session = "other"
        with self.assertRaisesRegex(ValueError, "RESURRECTION"):
            self.make([x, sample(fresh, BASE + 1000), sample(self.s, BASE + 2000)])

    def test_gap_cannot_self_heal(self):
        self.assertFalse(self.s.applied(BASE, 20, 21))
        self.assertFalse(self.s.applied(BASE + 1, None, 22))

    def test_mismatched_clock_witness(self):
        self.make([sample(self.s)])
        with self.assertRaisesRegex(ValueError, "BOOT"):
            observe(self.p, self.p / "foreign")
