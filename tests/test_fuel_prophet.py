"""Fuel & Propane Prophet learns burn rate only from readings and shows its math."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from offgrid import fuel_prophet as fp
from offgrid import round6_common

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)


class FuelProphetTests(unittest.TestCase):
    def _tank(self, workspace, **kwargs):
        defaults = dict(fuel_type="propane", capacity=20, unit="lb", reserve_level=4, plan_ahead_days=5, refill_lead_days=3)
        defaults.update(kwargs)
        return fp.add_tank(workspace, "Main tank", **defaults)

    def test_insufficient_data_until_use_is_measured(self):
        with tempfile.TemporaryDirectory() as temp:
            tank = self._tank(temp)
            self.assertEqual(tank["id"], "main-tank")
            fp.record_reading(temp, "main-tank", 18, at="2026-01-01T00:00:00Z")
            report = fp.estimate(temp, "main-tank", now=NOW)
            row = report["tanks"][0]
            self.assertEqual(row["status"], "insufficient_data")
            self.assertIsNone(row["daily_burn"])
            self.assertIn("at least two", row["reason"])
            # A refill does not count as negative burn.
            refill = fp.record_reading(temp, "main-tank", 20, at="2026-01-02T00:00:00Z")
            self.assertTrue(refill["refill_detected"])
            report = fp.estimate(temp, "main-tank", now=NOW)
            self.assertEqual(report["tanks"][0]["status"], "insufficient_data")
            self.assertIn("refill", report["tanks"][0]["reason"].lower())

    def test_learns_burn_rate_and_predicts_runout_and_town_run(self):
        with tempfile.TemporaryDirectory() as temp:
            self._tank(temp)
            readings = [("2026-01-01T00:00:00Z", 20), ("2026-01-03T00:00:00Z", 18), ("2026-01-05T00:00:00Z", 16),
                        ("2026-01-07T00:00:00Z", 14), ("2026-01-09T00:00:00Z", 12), ("2026-01-11T00:00:00Z", 10)]
            for at, level in readings:
                fp.record_reading(temp, "main-tank", level, at=at)
            evening = datetime(2026, 1, 11, 12, 0, tzinfo=timezone.utc)
            report = fp.estimate(temp, "main-tank", now=evening)
            row = report["tanks"][0]
            self.assertEqual(row["daily_burn"], 1.0)
            self.assertEqual(row["current_level"], 10.0)
            self.assertEqual(row["days_remaining"], 6.0)  # (10 - 4) / 1 per day
            self.assertEqual(row["run_out_date"], "2026-01-17")
            self.assertEqual(row["confidence"], "high")
            self.assertEqual(row["intervals_used"], 5)
            self.assertEqual(row["best_town_run"]["status"], "now")  # 6 days is inside 5 + 3 lead days
            self.assertEqual(report["safety_cards"][0]["id"], "fuel_storage")
            fmt = "\n".join(fp.format_estimate(report))
            self.assertIn("Learned burn: 1.0 lb/day", fmt)
            self.assertIn("Best town run:", fmt)
            self.assertIn("STOP AND GET HELP", fmt)
            self.assertIn("No fuel prices are used", fmt)

    def test_plan_town_run_when_days_remain_and_at_reserve(self):
        with tempfile.TemporaryDirectory() as temp:
            self._tank(temp)
            fp.record_reading(temp, "main-tank", 20, at="2026-01-01T00:00:00Z")
            fp.record_reading(temp, "main-tank", 19.5, at="2026-01-02T00:00:00Z")
            early = fp.estimate(temp, "main-tank", now=datetime(2026, 1, 2, 0, 0, tzinfo=timezone.utc))["tanks"][0]
            # ~31 days to reserve; go date = latest + 31 - 8 = around 2026-01-25
            self.assertEqual(early["best_town_run"]["status"], "plan")
            self.assertEqual(early["best_town_run"]["go_by"], "2026-01-25")
            self.assertEqual(early["confidence"], "low")
            fp.record_reading(temp, "main-tank", 3, at="2026-01-05T00:00:00Z")
            late = fp.estimate(temp, "main-tank", now=datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc))["tanks"][0]
            self.assertEqual(late["status"], "at_or_below_reserve")
            self.assertEqual(late["best_town_run"]["status"], "now")
            self.assertIn("below reserve", late["best_town_run"]["message"].lower())

    def test_validation_and_plain_listing(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(round6_common.Round6Error):
                self._tank(temp, fuel_type="rocket fuel")
            with self.assertRaises(round6_common.Round6Error):
                self._tank(temp, unit="cups")
            with self.assertRaises(round6_common.Round6Error):
                self._tank(temp, capacity=10, reserve_level=20)
            self._tank(temp)
            with self.assertRaises(round6_common.Round6Error):
                fp.record_reading(temp, "main-tank", 25)
            with self.assertRaises(round6_common.Round6Error):
                fp.record_reading(temp, "other", 5)
            rows = fp.list_tanks(temp)
            self.assertEqual(rows[0]["reading_count"], 0)
            self.assertIn("Main tank", rows[0]["name"])
            with self.assertRaises(fp.FuelError) as caught:
                fp.estimate(temp, "other")
            self.assertIn("no tank matches", str(caught.exception).lower())
            empty = temp + "-empty"
            Path(empty).mkdir()
            try:
                with self.assertRaises(fp.FuelError) as caught:
                    fp.estimate(empty)
                self.assertIn("No tanks saved yet", str(caught.exception))
            finally:
                Path(empty).rmdir()


if __name__ == "__main__":
    unittest.main()
