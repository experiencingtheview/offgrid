"""Sensor wiring guides are plain, safe, and the reading check is honest."""

import shutil
import unittest

from offgrid import sensor_wiring as sw


class GuideTests(unittest.TestCase):
    def test_all_five_sensors_have_steps_diagram_safety_and_stop_line(self):
        self.assertEqual(set(sw.GUIDES), {"temperature", "water_level", "battery_solar", "motion", "tank"})
        for sensor in sw.SENSOR_IDS:
            guide = sw.get_guide(sensor)
            self.assertTrue(guide["title"])
            self.assertGreaterEqual(len(guide["steps"]), 5)
            self.assertIn("+", guide["diagram"])
            self.assertTrue(guide["parts"])
            self.assertTrue(guide["safety"])
            self.assertIn("STOP AND GET HELP", guide["stop_and_get_help"])
            self.assertIn("battery terminals", guide["stop_and_get_help"])
            text = "\n".join(sw.format_guide(guide))
            self.assertIn("Steps:", text)
            self.assertIn("Diagram:", text)
            self.assertIn("STOP AND GET HELP", text)

    def test_mains_and_battery_guides_tell_the_user_to_get_qualified_help(self):
        for sensor in ("battery_solar", "water_level", "tank"):
            guide = sw.get_guide(sensor)
            self.assertTrue(guide["needs_qualified_help"])
            joined = " ".join(guide["safety"]).lower()
            self.assertTrue("mains" in joined or "qualified person" in joined or "battery" in joined)
        self.assertIn("battery terminals", " ".join(sw.get_guide("battery_solar")["safety"]).lower())

    def test_unknown_sensor_is_rejected(self):
        with self.assertRaises(sw.SensorWiringError):
            sw.get_guide("flux-capacitor")


class ReadingCheckTests(unittest.TestCase):
    REF = {"scenario": "typical-day", "state": {"power": {"batteryPct": 80, "solarW": 120, "batteryTempF": 75}, "water": {"freshPct": 68, "greyPct": 22, "blackPct": 18}, "climate": {"outsideF": 55}, "security": {"motion": False}}}

    def test_real_good_reading_passes_and_shows_fake_reference(self):
        result = sw.check_sensor_reading(
            "battery_solar",
            {"simulated": False, "power": {"batteryPct": 77, "solarW": 110, "batteryTempF": 70}},
            reference=self.REF,
        )
        self.assertEqual(result["status"], "reading_ok")
        self.assertTrue(result["ok"])
        self.assertEqual(result["reference"]["batteryPct"], 80)
        self.assertIn("does not need to match", result["reference_note"])
        text = "\n".join(sw.format_check(result))
        self.assertIn("Real reading", text)
        self.assertIn("fake", text)
        self.assertIn("STOP AND GET HELP", text)

    def test_simulated_hub_is_never_a_real_reading(self):
        result = sw.check_sensor_reading(
            "temperature",
            {"simulated": True, "climate": {"outsideF": 55}},
            reference=self.REF,
        )
        self.assertEqual(result["status"], "not_real")
        self.assertFalse(result["ok"])
        self.assertIn("SIMULATED", result["headline"])

    def test_missing_or_out_of_range_reading_is_not_ok(self):
        result = sw.check_sensor_reading(
            "tank", {"simulated": False, "water": {"greyPct": 150, "blackPct": 20}}, reference=self.REF
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["missing_or_out_of_range"], ["greyPct"])
        missing = sw.check_sensor_reading("motion", {"simulated": False, "security": {}}, reference=self.REF)
        self.assertEqual(missing["status"], "not_reading")
        self.assertFalse(missing["ok"])
        self.assertTrue(missing["next_step"])

    def test_simulator_reference_loads_from_batch_one_simulator(self):
        if not shutil.which("node"):
            self.skipTest("Node.js is not installed here")
        reference = sw.simulator_reference("typical-day")
        self.assertEqual(reference["scenario"], "typical-day")
        self.assertIn("power", reference["state"])
        self.assertEqual(reference["state"]["simulated"], True)


if __name__ == "__main__":
    unittest.main()
