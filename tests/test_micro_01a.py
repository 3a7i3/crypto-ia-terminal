"""Offline, hand-computable 15-minute and 25-hour fixtures."""

import copy
import math
import unittest
from datetime import datetime, timezone

from research.micro_01a.panel import DELAY, outcome, panel
from research.micro_01a.sources import ASSETS, HOUR, MINUTE, decode, encode

T = 1798300800000


def version(feed="okx", asset="BTC", t=T):
    spot = feed == "kraken"
    if spot:
        pair = {"BTC": "XBT", "DOGE": "XDG"}.get(asset, asset) + "USDT"
        stamp = datetime.fromtimestamp(t // 1000, timezone.utc).strftime(
            "%Y%m%dT%H%M%SZ"
        )
        doc = {
            "schema": "decision-lab-candles/1",
            "source": "KRAKEN_PUBLIC_OHLC",
            "symbol": asset + "/USDT",
            "fetched_at_s": t // 1000,
            "provenance": f"GET /0/public/OHLC pair={pair} at {stamp}, closed candles only",
            "timeframes": {
                "1h": [
                    {
                        "ts_ms": t - i * HOUR,
                        "open": 100,
                        "high": 130,
                        "low": 99,
                        "close": 125 - i,
                        "volume": 3,
                    }
                    for i in range(25, 0, -1)
                ]
            },
        }
    else:
        doc = {
            "schema": "market-tape-hour/1",
            "symbol": asset + "_USDT",
            "hour_ms": t - HOUR,
            "tick": 1,
            "venues": {
                "OKX": {
                    "cover": [[t - 15 * MINUTE, t]],
                    "minutes": {
                        str(i): [
                            100,
                            110,
                            98,
                            105,
                            2,
                            [[100, 70, 30]],
                            [[t - (60 - i) * MINUTE, 100, 70, 1]],
                        ]
                        for i in range(45, 60)
                    },
                }
            },
        }
    return {
        "asset": asset,
        "t_ms": t,
        "feed": feed,
        "observed_ms": t + DELAY,
        "unit": asset if spot else "USDT",
        "evidence": "observed",
        "doc": doc,
        "instrument": asset + ("/USDT:spot" if spot else "-USDT-SWAP"),
    }


def run(*versions):
    return panel(
        {"first_ms": T, "last_ms": T, "calculated_ms": T + DELAY, "versions": versions}
    )


def btc(*versions):
    return next(r for r in run(*versions)["rows"] if r["asset"] == "BTC")


class TestMicro01A(unittest.TestCase):
    def setUp(self):
        self.a, self.b = version(), version("kraken")
        self.venue = self.a["doc"]["venues"]["OKX"]
        self.last = self.venue["minutes"]["59"]
        self.bars = self.b["doc"]["timeframes"]["1h"]

    def row(self):
        return btc(self.a, self.b)

    def test_known_values_and_boundaries(self):
        r = self.row()
        self.assertTrue(r["eligible"])
        self.assertEqual(r["okx"]["volume_usdt"], 1500)
        self.assertAlmostEqual(r["okx"]["range_15m"], 0.12)
        self.assertAlmostEqual(r["okx"]["return_15m"], 0.05)
        self.assertAlmostEqual(r["okx"]["delta_norm"], 0.4)
        self.assertAlmostEqual(r["okx"]["log_trades"], math.log1p(30))
        self.assertAlmostEqual(r["okx"]["peak_share"], 70 / 1500)
        for k in [1, 4, 24]:
            self.assertAlmostEqual(r["kraken"][f"return_{k}h"], 124 / (124 - k) - 1)

    def test_seven_assets_and_aliases(self):
        out = run(*(version(f, a) for a in ASSETS for f in ("okx", "kraken")))
        self.assertEqual(out["summary"]["usable"], 7)
        self.assertEqual(out["summary"]["excluded"], 0)

    def test_grid_counts_absent_sources(self):
        stats = run(self.a, self.b)["summary"]
        self.assertEqual(
            (stats["expected"], stats["both_seen"], stats["usable"], stats["excluded"]),
            (7, 1, 1, 6),
        )
        self.assertEqual(stats["causes"]["okx.NOT_OBSERVED_AT_CUTOFF"], 6)

    def test_observed_one_ms_late(self):
        self.b["observed_ms"] += 1
        self.assertIsNone(self.row()["kraken"])
        self.assertEqual(
            run(self.a, self.b)["summary"]["discarded_versions"], {"late": 1}
        )

    def test_clock_not_fetch_time(self):
        self.b["observed_ms"] = T - 1
        self.assertIn("kraken.SEEN_BEFORE_CLOSE", self.row()["issues"])
        self.b["observed_ms"] = T + 1
        self.b["doc"]["fetched_at_s"] += 10
        self.assertIn("kraken.CLOCK", self.row()["issues"])

    def test_late_correction_and_future_do_not_change_past(self):
        original = encode(self.row())
        later = copy.deepcopy(self.a)
        later["observed_ms"] += 1
        later["doc"]["venues"]["OKX"]["minutes"]["45"][4] = 40000
        future = version("kraken", t=T + HOUR)
        self.assertEqual(encode(btc(future, later, self.b, self.a)), original)
        self.assertEqual(encode(self.row()), original)

    def test_last_known_version_replaces_without_adding(self):
        early = copy.deepcopy(self.a)
        early["observed_ms"] -= 1
        early["doc"]["venues"]["OKX"]["minutes"]["45"][4] = 800
        self.assertEqual(btc(self.a, early, self.b), self.row())
        self.assertEqual(btc(early, self.a, self.b), self.row())

    def test_latest_invalid_version_is_not_masked(self):
        early = copy.deepcopy(self.a)
        early["observed_ms"] -= 1
        self.a["doc"]["tick"] = 0
        self.assertIn("okx.TICK", btc(self.a, early, self.b)["issues"])

    def test_duplicate_snapshot(self):
        r = btc(self.a, copy.deepcopy(self.a), self.b)
        self.assertIn("okx.DUPLICATE_VERSION", r["issues"])
        self.assertIsNone(r["okx"])

    def test_duplicate_levels(self):
        self.last[5].append([100, 10, 2])
        self.assertIn("okx.DUPLICATE_OR_BAD_LEVEL", self.row()["issues"])

    def test_invalid_json(self):
        for s in ('{"OKX":1,"OKX":2}', '{"x":NaN}', '{"x":Infinity}'):
            with self.assertRaises(ValueError):
                decode(s)

    def test_archive_is_not_evidence(self):
        self.a["evidence"] = "archive"
        self.assertFalse(self.row()["eligible"])
        self.assertEqual(
            run(self.a)["summary"]["discarded_versions"], {"unwitnessed": 1}
        )

    def test_single_ms_gap(self):
        self.venue["cover"] = [[T - HOUR, T - 100], [T - 99, T]]
        self.assertIn("okx.GAP", self.row()["issues"])
        self.assertIsNone(self.row()["okx"])

    def test_silence_and_zero(self):
        self.venue["minutes"].clear()
        r = self.row()
        self.assertFalse(r["eligible"])
        self.assertEqual(r["okx"]["trades"], 0)
        self.assertEqual(r["okx"]["volume_usdt"], 0)
        self.assertIsNone(r["okx"]["delta_norm"])
        self.assertIsNone(r["okx"]["peak_share"])
        self.assertIsNone(r["okx"]["return_15m"])

    def test_group_missing(self):
        self.last[6] = []
        r = self.row()
        self.assertIsNone(r["okx"]["peak_share"])
        self.assertFalse(r["eligible"])

    def test_group_outside_bucket(self):
        self.last[6][0][0] = T
        self.assertIn("okx.GROUP_TIME", self.row()["issues"])

    def test_wrong_unit_or_instrument(self):
        for feed, key, val in [
            ("okx", "unit", "contracts"),
            ("okx", "instrument", "ETH-USDT-SWAP"),
            ("kraken", "unit", "USDT"),
            ("kraken", "instrument", "BTC/USDT:swap"),
        ]:
            v = version(feed)
            v[key] = val
            self.assertFalse(btc(v, self.b if feed == "okx" else self.a)["eligible"])

    def test_stale_or_wrong_place(self):
        self.a["doc"]["hour_ms"] -= HOUR
        self.b["doc"]["source"] = "MEXC"
        self.assertEqual(self.row()["issues"], ["okx.TAPE_HOUR", "kraken.REFERENCE_ID"])

    def test_bad_provenance(self):
        self.b["doc"]["provenance"] = "GET /0/public/OHLC pair=ETHUSDT"
        self.assertIn("kraken.PROVENANCE", self.row()["issues"])

    def test_duplicate_reference(self):
        self.bars.append(self.bars[-1])
        self.assertIn("kraken.DUPLICATE_CANDLE", self.row()["issues"])

    def test_incomplete_reference(self):
        self.bars.pop(4)
        self.assertIn("kraken.REFERENCE_GAP", self.row()["issues"])

    def test_future_bar_in_source(self):
        self.bars.append(dict(self.bars[-1], ts_ms=T))
        self.assertIn("kraken.OPEN_OR_FUTURE_CANDLE", self.row()["issues"])

    def test_separate_outcome_equal_down_up(self):
        r = self.row()
        before = encode(r)
        for price, flag in [(124, 0), (122, 0), (126, 1)]:
            v = version("kraken", t=T + HOUR)
            v["doc"]["timeframes"]["1h"][-1]["close"] = price
            self.assertEqual(outcome(r, v, T + HOUR + DELAY)["up"], flag)
        self.assertEqual(encode(r), before)
        self.assertNotIn("up", r)

    def test_target_availability(self):
        v = version("kraken", t=T + HOUR)
        with self.assertRaises(ValueError):
            outcome(self.row(), v, T + HOUR)
        with self.assertRaises(ValueError):
            outcome(self.row(), self.b, T + 2 * HOUR)
        with self.assertRaises(ValueError):
            outcome(btc(), v, T + 2 * HOUR)

    def test_early_freeze_or_misalignment(self):
        for start, calc in [(T + 1, T + HOUR), (T, T + DELAY - 1)]:
            with self.assertRaises(ValueError):
                panel(
                    {
                        "first_ms": start,
                        "last_ms": start,
                        "calculated_ms": calc,
                        "versions": [],
                    }
                )


class TestDiagnostic(unittest.TestCase):
    def test_final_data_never_promoted(self):
        from research.micro_01a.archive import review

        doc = version()["doc"]
        result = review([doc], T, T + HOUR)
        self.assertEqual(result["summary"]["quality"], {"COMPLETE": 1, "MISSING": 13})
        self.assertEqual(result["summary"]["usable"], 0)
        self.assertTrue(all(not row["eligible"] for row in result["rows"]))
        with self.assertRaises(ValueError):
            review([doc, doc], T, T)

    def test_cli_roundtrip(self):
        import io
        from unittest.mock import patch
        from research.micro_01a.__main__ import main

        request = {
            "first_ms": T,
            "last_ms": T,
            "calculated_ms": T + DELAY,
            "versions": [version(), version("kraken")],
        }
        with (
            patch("sys.stdin", io.StringIO(encode(request))),
            patch("sys.stdout", io.StringIO()) as output,
        ):
            main()
            self.assertEqual(decode(output.getvalue()), panel(request))

    def test_overflow_not_a_zero(self):
        with self.assertRaises(ValueError):
            decode('{"price":1e999}')
