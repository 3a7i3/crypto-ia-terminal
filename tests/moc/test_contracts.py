from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from observability.moc.contracts import Refusal, canonical, decimal, index, object_bytes
from observability.moc.registry import PILOT, Scope
from observability.moc.report_contract import read_report
from tests.moc.support import Fixtures, golden, stamp

GOLDEN = {
    "A02": ("13bbbbc8d4c3666bad68e484ac121adc6e128abaae547492c40d104013de18ff",
            "470a85134fb0b29869a8928d679178181f380d4cd6c2e7115dbc1ef106bd09c7"),
    "A06": ("e4a91c0d41406c05b549ac94e393c8975f80e3b166ebf556a9a4974c2510793f",
            "f263b92dc4feeacac0a6953600f8b1a6eef18006179a50b70497602e67d17246"),
}


class ContractTests(unittest.TestCase):
    def test_C03_p06_golden_ids_and_arrays(self):
        for agent, ids in GOLDEN.items():
            report = read_report(canonical(golden(agent)), Scope("syn-alpha", PILOT, agent))
            self.assertEqual((report["logical_id"], report["revision_id"]), ids)
        report = golden("A02")
        report["payload"]["measures"].reverse()
        self.assertNotEqual(stamp(report)["revision_id"], GOLDEN["A02"][1])
        with self.assertRaisesRegex(Refusal, "METHOD_MEASURE_ORDER"):
            read_report(canonical(report))

    def test_C03_strict_unicode_duplicates_and_numbers(self):
        sample = {"😀": "z", "\ue000": "x", "control": '\t\n\r\b\f\x00é\\"'}
        expected = '{"control":"\\u0009\\u000a\\u000d\\u0008\\u000c\\u0000é\\\\\\"","\ue000":"x","😀":"z"}'
        self.assertEqual(canonical(sample).decode(), expected)
        self.assertEqual(object_bytes(canonical(sample), 4096), sample)
        for raw in (b'{"a":{"k":1,"k":2}}', b'{"a":1e1}', b'{"a":0.5}', b'{"a":NaN}',
                    b'{"a":Infinity}', b'{"a":"\\ud800"}', b'\xef\xbb\xbf{}'):
            with self.subTest(raw=raw), self.assertRaises(Refusal):
                object_bytes(raw, 4096)
        for number in ("-0", "00", "1.0", "2e4", "+4", "0.10", "０"):
            with self.subTest(number=number), self.assertRaises(Refusal):
                decimal(number)
        for seq in ("00", "+1", "-1", "9223372036854775808"):
            with self.subTest(seq=seq), self.assertRaises(Refusal):
                index(seq)
        self.assertNotEqual(canonical({"s": "e\u0301"}), canonical({"s": "é"}))

    def test_C07_refuses_admission_promotion_and_live(self):
        for field, value in (("evidence_kind", "LIVE"), ("source_evidence_kind", "HISTORICAL")):
            report = golden("A06")
            report[field] = value
            with self.assertRaises(Refusal):
                read_report(canonical(stamp(report)))
        report = golden("A06")
        report["admission"]["state"] = "ADMITTED"
        with self.assertRaises(Refusal):
            read_report(canonical(stamp(report)))
        actual = read_report(canonical(golden("A06")))
        self.assertEqual(actual["quality"]["state"], "UNKNOWN")
        self.assertEqual(actual["completeness"]["state"], "COMPLETE")
        flow = golden("A02")
        flow["coverage"] = {"state": "UNKNOWN", "ratio": None, "gaps": None}
        for measure in flow["payload"]["measures"]:
            measure.update(status="UNKNOWN", value=None, reason_code="COVERAGE_UNKNOWN")
            measure.pop("bounds", None)
        flow["completeness"].update(state="PARTIAL", missing=flow["completeness"]["required"])
        accepted = read_report(canonical(stamp(flow)))
        self.assertEqual(accepted["quality"]["state"], "DEGRADED")
        self.assertEqual(accepted["completeness"]["state"], "PARTIAL")

    def test_C08_attested_zero_unknown_bound_and_incomplete_window(self):
        report = golden("A02")
        report["payload"]["measures"][0]["value"] = "0"
        actual = read_report(canonical(stamp(report)))
        volume, delta = actual["payload"]["measures"]
        self.assertEqual(volume["value"], "0")
        self.assertIsNone(delta["value"])
        self.assertEqual(delta["bounds"], {"lo": "0", "hi": "4"})
        report["coverage"] = {"state": "UNKNOWN", "ratio": None, "gaps": None}
        with self.assertRaisesRegex(Refusal, "FALSE_COMPLETENESS"):
            read_report(canonical(stamp(report)))
        report["completeness"]["state"] = "PARTIAL"
        with self.assertRaisesRegex(Refusal, "WINDOW_MEASURE_WITHOUT_COVERAGE"):
            read_report(canonical(stamp(report)))

    def test_C02_mandated_fixture_identity(self):
        with TemporaryDirectory() as temp:
            fixtures = Fixtures(Path(temp))
            work = fixtures.add()
            catalog = fixtures.catalog()
            work_other_profile = type(work)(Scope(work.scope.partition, PILOT, "A03"), work.manifest_sha256)
            with self.assertRaisesRegex(Refusal, "WORK_OUTSIDE_GRANT"):
                catalog.authorize(work_other_profile)
            with self.assertRaises(Refusal):
                Scope("historical", PILOT, "A02")
