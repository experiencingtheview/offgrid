"""Rig Health Twin: source-aware estimates, service history, and failure windows."""

import tempfile
import unittest
from datetime import date

from offgrid import rig_twin


class RigTwinTests(unittest.TestCase):
    def test_scavenged_part_gets_shorter_planning_life_and_status(self):
        with tempfile.TemporaryDirectory() as temp:
            part = rig_twin.add_part(
                temp, "Fridge", "Cooling unit", source="scavenged", installed_on="2025-01-01",
                expected_life_months=60, service_interval_months=12, now=date(2026,1,1),
            )
            self.assertEqual(part["source"], "scavenged")
            report = rig_twin.status(temp, now=date(2026,1,1))
            row = report["parts"][0]
            self.assertEqual(row["life_multiplier"], 0.7)
            self.assertAlmostEqual(row["effective_life_months"], 42.0, places=1)
            self.assertAlmostEqual(row["age_months"], 12.0, delta=0.2)
            self.assertAlmostEqual(row["remaining_months"], 30.0, delta=0.2)
            self.assertEqual(row["status"], "amber")  # service due at 12 months
            self.assertTrue(row["scavenged"])
            self.assertIn("Planning estimate only", row["estimate_note"])
            self.assertIn("start", row["predicted_failure_window"])
            self.assertIn("end", row["predicted_failure_window"])

    def test_status_red_when_past_life_and_service_extends_clock_not_life(self):
        with tempfile.TemporaryDirectory() as temp:
            part = rig_twin.add_part(
                temp, "Frame", "Rear tire", source="new", installed_on="2020-01-01",
                expected_life_months=60, service_interval_months=12, now=date(2020,1,2),
            )
            report = rig_twin.status(temp, now=date(2026,1,1))
            row = report["parts"][0]
            self.assertEqual(row["status"], "red")
            self.assertLess(row["remaining_months"], 0)
            before = row["remaining_months"]
            rig_twin.record_service(temp, part["id"], date="2025-12-01", note="rotated", now=date(2026,1,1))
            after = rig_twin.status(temp, now=date(2026,1,1))["parts"][0]
            self.assertEqual(before, after["remaining_months"])
            self.assertEqual(after["service_count"], 1)
            self.assertEqual(after["service_due"], "2026-12-01")
            self.assertEqual(after["status"], "red")

    def test_green_healthy_part_and_name(self):
        with tempfile.TemporaryDirectory() as temp:
            rig_twin.set_rig_name(temp, "Test Rig")
            rig_twin.add_part(
                temp, "Power", "Solar controller", source="new", installed_on="2026-01-01",
                expected_life_months=120, service_interval_months=24, now=date(2026,1,1),
            )
            report = rig_twin.status(temp, now=date(2026,1,2))
            self.assertEqual(report["parts"][0]["status"], "green")
            self.assertEqual(report["rig_name"], "Test Rig")
            self.assertEqual(report["counts"]["green"], 1)
            text = "\n".join(rig_twin.format_status(report))
            self.assertIn("[GREEN]", text)
            self.assertIn("STOP AND GET HELP", text)

    def test_invalid_inputs_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(rig_twin.Round6Error):
                rig_twin.add_part(temp, "Power", "Battery", source="magic", installed_on="2025-01-01", expected_life_months=12)
            with self.assertRaises(rig_twin.Round6Error):
                rig_twin.add_part(temp, "Power", "Battery", source="new", installed_on="2999-01-01", expected_life_months=12)
            with self.assertRaises(rig_twin.Round6Error):
                rig_twin.add_part(temp, "Power", "Battery", source="new", installed_on="2025-01-01", expected_life_months=0)
            with self.assertRaises(rig_twin.Round6Error):
                rig_twin.record_service(temp, "missing-part")
            empty = rig_twin.status(temp)
            self.assertIn("No rig parts", empty["headline"])


if __name__ == "__main__":
    unittest.main()
