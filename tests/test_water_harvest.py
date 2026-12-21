"""Water Harvesting Optimizer math, assumptions, and potable-water warning."""

import unittest

from offgrid import round6_common
from offgrid import water_harvest as wh


class WaterHarvestTests(unittest.TestCase):
    def test_metric_exact_math_and_tank_barrel_sizing(self):
        report = wh.plan_harvest(
            roof_length=10, roof_width=10, roof_unit="m",
            rainfall=100, rainfall_unit="mm", rain_events=1,
            runoff_coefficient=1.0, filter_efficiency=1.0, first_flush_mm=0,
            daily_use=100, volume_unit="L", tank_size=2000, barrel_size=200, storage_days=14,
        )
        self.assertEqual(report["inputs"]["area_m2"], 100.0)
        self.assertEqual(report["monthly"][0]["gross"], 10000.0)
        self.assertEqual(report["monthly"][0]["harvest_estimate"], 10000.0)
        self.assertEqual(report["annual"]["harvest_estimate"], 120000.0)
        self.assertEqual(report["tank"]["suggested_storage"], 1400.0)
        self.assertEqual(report["tank"]["barrels_needed"], 7)
        self.assertTrue(report["tank"]["meets_suggested"])
        self.assertEqual(report["monthly"][0]["largest_overflow_risk"], 8000.0)
        self.assertIn("do not drink untreated rainwater", report["potable_warning"].lower())
        text = "\n".join(wh.format_plan(report))
        self.assertIn("Annual harvest estimate: 120000.0 L", text)
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("filter does not make water safe to drink", " ".join(report["assumptions"].values()).lower())

    def test_first_flush_and_filter_reduce_harvest_and_are_labelled(self):
        report = wh.plan_harvest(
            roof_length=40, roof_width=20, roof_unit="ft",
            rainfall=4, rainfall_unit="in", rain_events=8,
            runoff_coefficient=0.85, filter_efficiency=0.90, first_flush_mm=2,
            daily_use=30, volume_unit="gal", tank_size=400,
        )
        self.assertLess(report["annual"]["harvest_estimate"], report["annual"]["gross"])
        self.assertGreater(report["annual"]["first_flush_discarded"], 0)
        self.assertFalse(report["tank"]["meets_suggested"])
        self.assertTrue(report["inputs"]["barrel_size_is_default"])
        self.assertTrue(report["assumptions"]["barrel"].startswith("Barrel size is a labelled default"))
        self.assertEqual(report["gutter"]["perimeter_unit"], "ft")
        self.assertGreater(report["gutter"]["first_flush_needed_per_event"], 0)

    def test_invalid_inputs_are_rejected(self):
        base = dict(roof_length=10, roof_width=10, rainfall=4, daily_use=20)
        for bad in (
            {"rainfall": "1,2,3"}, {"roof_unit": "yards"}, {"volume_unit": "cups"},
            {"runoff_coefficient": 1.5}, {"rain_events": "1,2"}, {"daily_use": 0},
        ):
            with self.assertRaises(round6_common.Round6Error):
                wh.plan_harvest(**{**base, **bad})

    def test_tank_absent_message_and_default_barrel_gal(self):
        report = wh.plan_harvest(roof_length=20, roof_width=10, rainfall=3, daily_use=20, volume_unit="gal")
        self.assertEqual(report["inputs"]["barrel_size"], 55.0)
        self.assertIn("Add --tank-size", report["tank"]["message"])
        self.assertIsNone(report["tank"]["meets_suggested"])
        self.assertEqual(report["assumptions"]["rain_events"].startswith("Monthly counts"), True)


if __name__ == "__main__":
    unittest.main()
