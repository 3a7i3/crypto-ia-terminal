import gzip
import json
import random
import tempfile
import unittest
from decimal import Decimal, localcontext
from pathlib import Path
from f03 import replay, fmt, Q

M = dict(
    symbol="BTC_USDT",
    venue="X",
    market="test",
    contract="X1",
    identity_ref="fixture",
    valid_from=0,
    valid_until=10000,
    initial_proof="fixture/open",
    limit_ms=500,
    policy_ref="fixture/500",
    start=60,
    end=120,
)


def b(t, bid=99, ask=101, d=10, v="X", qty=1):
    ms = 1000 * t + 100
    return [
        "b",
        ms,
        v,
        ms - d if d is not None else None,
        bid,
        qty,
        ask,
        1,
        0,
        2,
        0,
        [],
        [],
    ]


def archive(root, events, h=0):
    folder = root / "BTC_USDT"
    folder.mkdir(exist_ok=True)
    path = folder / f"{h * 1000}.jsonl.gz"
    header = dict(schema="market-books/1", symbol="BTC_USDT", hour_ms=h * 1000)
    with gzip.GzipFile(path, "wb", mtime=0) as f:
        for r in [header] + events:
            f.write((r if isinstance(r, str) else json.dumps(r)).encode() + b"\n")
    return path


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def calc(self, events, **kw):
        archive(self.root, events)
        return replay(self.root, M | kw)

    def rows(self, *events, **kw):
        return self.calc(list(events), **kw)["seconds"]

    def test_T01(self):
        self.assertEqual(
            self.rows(b(60))[0]["eligible"],
            dict(bid=99, ask=101, mid=100, spread=2, spread_bps="200.0000"),
        )

    def test_T02(self):
        r = self.rows(b(60), b(61, 100, 102))[1]
        self.assertEqual((r["delta"], r["delta_bps"], r["change"]), (1, "100.0000", 1))

    def test_T03(self):
        r = self.rows(b(60), b(61, 98, 102))[1]
        self.assertEqual(
            (r["delta"], r["change"], r["eligible"]["spread_bps"]), (0, 1, "400.0000")
        )

    def test_T04(self):
        a = self.calc([b(t, qty=t) for t in range(60, 63)])
        r = a["seconds"][2]
        self.assertEqual(
            (
                a["minutes"][0]["pairs"],
                a["minutes"][0]["changes"],
                r["samples"],
                r["span_s"],
            ),
            (2, 0, 3, 2),
        )
        self.assertTrue(
            a["runs"][0]["left_censored"] and a["runs"][0]["right_censored"]
        )

    def test_T05(self):
        r = self.rows(b(60), b(62))
        self.assertEqual(
            (r[1]["reasons"], r[1]["descriptive"], r[2]["change"]),
            (["MISSING"], None, None),
        )

    def test_T06(self):
        r = self.rows(b(60), b(60))[0]
        self.assertEqual(
            (r["reasons"], r["descriptive"], r["lines"]), (["DUPLICATE"], None, [2, 3])
        )

    def test_T07(self):
        for x, why in [
            (0, "BAD_PRICE"),
            (-1, "BAD_PRICE"),
            (float("inf"), "BAD_PRICE"),
            (float("nan"), "BAD_PRICE"),
            (101, "LOCKED"),
            (102, "CROSSED"),
        ]:
            r = self.rows(b(60, x))[0]
            self.assertEqual((r["reasons"], r["descriptive"]), ([why], None))

    def test_T08(self):
        r = self.rows(
            b(60),
            ["x", 61000, "X", "carnet", "gap"],
            ["o", 61001, "X", "carnet"],
            b(61),
            b(62),
        )
        self.assertNotEqual(r[0]["epoch"], r[2]["epoch"])
        self.assertEqual((r[1]["reasons"], r[2]["change"]), (["GAP"], None))

    def test_T09(self):
        r = self.rows(b(60), ["o", 61000, "X", "carnet"], b(62), initial_proof=None)
        self.assertIn("UNKNOWN_SESSION", r[0]["reasons"])
        self.assertTrue(r[2]["eligible"])

    def test_T10(self):
        r = self.rows(*(b(60 + i, d=d) for i, d in enumerate([-1, 0, 500, 501])))
        self.assertEqual(
            [x["reasons"] for x in r[:4]], [["SOURCE_AHEAD"], [], [], ["STALE"]]
        )

    def test_T11(self):
        r = self.rows(b(60, d=None), b(61), b(62, d=1100))
        self.assertEqual(r[0]["reasons"], ["NO_SOURCE_TIME"])
        self.assertEqual(r[2]["reasons"], ["SOURCE_REGRESSION", "STALE"])
        self.assertEqual(
            self.rows(b(60), limit_ms=None)[0]["reasons"], ["POLICY_UNSET"]
        )

    def test_T12(self):
        m = self.calc([b(t) for t in range(60, 120)])["minutes"][0]
        self.assertEqual((m["eligible"], m["pairs"], m["change_rate"]), (60, 59, 0))

    def test_T13(self):
        self.assertIsNone(self.calc([b(60)])["minutes"][0]["change_rate"])

    def test_T14(self):
        archive(self.root, [b(3600)], 3600)
        for proof, expected in [("prior", 0), (None, None)]:
            r = self.rows(
                b(3599), start=3600, end=3601, context_start=3599, initial_proof=proof
            )
            self.assertEqual(r[0]["change"], expected)

    def test_T15(self):
        self.assertEqual(
            replay(self.root, M)["seconds"][0]["reasons"][0], "ARCHIVE_MISSING"
        )
        a = self.calc([b(60), "["])
        self.assertEqual(a["meta"]["files"][0]["errors"], [3])
        self.assertEqual(a["seconds"][0]["reasons"][0], "ARCHIVE_CORRUPT")
        self.assertIsNone(a["seconds"][0]["eligible"])

    def test_T16(self):
        a = self.calc([b(60), b(61)])
        self.assertEqual(a, replay(self.root, M))

    def test_T17(self):
        a = self.calc([b(60)])
        later = self.calc([b(60), b(120, 100, 103)])
        for k in ("seconds", "minutes", "runs"):
            self.assertEqual(a[k], later[k])
        rev = self.calc([b(60, 100, 103)], parent_id=a["meta"]["id"])
        self.assertNotEqual(a["meta"]["id"], rev["meta"]["id"])
        self.assertEqual(rev["meta"]["manifest"]["parent_id"], a["meta"]["id"])

    def test_T18(self):
        m = self.calc([b(60, 19999, 20001), b(61, 19997, 20003)], end=180)["minutes"]
        self.assertEqual([x["eligible_bps"] for x in m], ["2.0000", None])

    def test_T19(self):
        a = self.rows(b(60), b(60, 200, 204, v="Y"), b(61, v="Y"))
        y = replay(self.root, M | dict(venue="Y", contract="Y1"))["seconds"]
        self.assertEqual(
            (a[0]["eligible"]["mid"], y[0]["eligible"]["mid"], a[1]["change"]),
            (100, 202, None),
        )

    def test_T20(self):
        m = self.calc([b(t) for t in range(60, 119)] + [b(60)])["minutes"][0]
        self.assertEqual((m["present"], m["unique"], m["eligible"]), (59, 58, 58))

    def test_decimal_reference(self):
        rng = random.Random(72)
        quotes = [
            (rng.randrange(1000, 999999), rng.randrange(1, 500)) for _ in range(1000)
        ]
        rows = self.rows(
            *(b(i + 60, p, p + s) for i, (p, s) in enumerate(quotes)), end=1060
        )
        with localcontext() as ctx:
            ctx.prec = 75
            old = None
            for (p, s), r in zip(quotes, rows):
                twice = Decimal(2 * p + s)
                self.assertEqual(
                    r["eligible"]["spread_bps"], format(20000 * s / twice, ".4f")
                )
                if old:
                    self.assertEqual(
                        r["delta_bps"], format((twice / old - 1) * 10000, ".4f")
                    )
                old = twice

    def test_rounding(self):
        self.assertEqual(
            [fmt(Q(n, 20000)) for n in (1, 3, -3)], ["0.0000", "0.0002", "-0.0002"]
        )

    def test_integrity(self):
        self.assertIsNone(self.rows(b(60), sha256={"0": "wrong"})[0]["eligible"])
        p = archive(self.root, [b(60)])
        p.write_bytes(p.read_bytes()[:-6])
        self.assertEqual(
            replay(self.root, M)["seconds"][0]["reasons"][0], "ARCHIVE_CORRUPT"
        )

    def test_unverified(self):
        r = self.rows(b(60), contract=None, limit_ms=None)[0]
        self.assertTrue(r["descriptive"])
        self.assertIsNone(r["eligible"])
        self.assertEqual(r["reasons"][0], "UNKNOWN_CONTRACT")

    def test_precision(self):
        r = self.rows(b(60, 0.1, 0.2), b(61, 0.100000000001, 0.2))
        self.assertEqual(r[0]["eligible"]["mid"], Q(3, 20))
        self.assertEqual(r[1]["change"], 1)

    def test_restart_header(self):
        h = dict(schema="market-books/1", symbol="BTC_USDT", hour_ms=0)
        a = self.calc([b(60), h, b(61)])
        self.assertEqual(a["meta"]["files"][0]["restart_headers"], [3])
        self.assertEqual(a["minutes"][0]["eligible"], 0)
        self.assertIsNone(a["seconds"][1]["delta"])

    def test_policy_and_revision(self):
        for opts in [dict(policy_ref=None), dict(revision=2), dict(initial_proof=True)]:
            with self.assertRaises(ValueError):
                self.calc([b(60)], **opts)

    def test_closed_and_reopen(self):
        a = self.rows(
            ["x", 60000, "X", "carnet", "gap"],
            b(61),
            ["o", 62000, "X", "carnet"],
            b(62),
            b(63),
            b(64),
        )
        self.assertIn("CLOSED", a[1]["reasons"])
        self.assertIsNone(a[3]["change"])
        self.assertEqual(a[4]["change"], 0)

    def test_eighteen_series(self):
        keys = present = excluded = 0
        for asset in ("BTC", "ETH", "SOL"):
            symbol = asset + "_USDT"
            path = self.root / symbol
            path.mkdir()
            with gzip.open(path / "0.jsonl.gz", "wt") as f:
                print(
                    json.dumps(dict(schema="market-books/1", symbol=symbol, hour_ms=0)),
                    file=f,
                )
                for t in range(3600):
                    for venue in ("A", "B", "C", "D", "E", "F"):
                        print(json.dumps(b(t, v=venue)), file=f)
            for venue in ("A", "B", "C", "D", "E", "F"):
                a = replay(
                    self.root,
                    M
                    | dict(
                        symbol=symbol, venue=venue, start=0, end=3600, limit_ms=None
                    ),
                )
                keys += len(a["seconds"])
                present += sum(x["present"] for x in a["minutes"])
                excluded += sum(x["excluded"]["POLICY_UNSET"] for x in a["minutes"])
        self.assertEqual((keys, present, excluded), (64800, 64800, 64800))
