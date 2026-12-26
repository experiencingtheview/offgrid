"""Round 14: Vehicle Dwelling Stealth & Safety."""

import tempfile
import unittest
from pathlib import Path

from offgrid import round14_common
from offgrid import vehicle_dwelling as vd


class VehicleDwellingTests(unittest.TestCase):
    def test_fuel_cooking_in_sealed_vehicle_without_alarm_is_red(self):
        with tempfile.TemporaryDirectory() as temp:
            report = vd.assess(
                vehicle="Van",
                cook_fuel="propane",
                heat_fuel="none",
                windows_sealed=True,
                vent_open=False,
                co_alarm=False,
                engine_running=False,
                location_type="street",
                local_rules_checked=False,
                workspace=Path(temp),
            )
        self.assertEqual(report["level"], "red")
        topics = {row["topic"]: row for row in report["findings"]}
        self.assertEqual(topics["cooking_ventilation"]["level"], "red")
        self.assertEqual(topics["co_alarm"]["level"], "red")
        self.assertEqual(topics["legal_rules"]["level"], "amber")
        self.assertIn("not legal advice", report["disclaimer"].lower())
        self.assertIn("Do not hide from police", " ".join(report["low_profile_steps"]))
        card_ids = {card["id"] for card in report["safety"]}
        self.assertIn("carbon_monoxide", card_ids)
        self.assertIn("vehicle_dwelling", card_ids)
        self.assertTrue(all(card["stop_line"].startswith("STOP AND GET HELP") for card in report["safety"]))

    def test_fuel_heater_and_running_engine_are_stop_items(self):
        report = vd.assess(heat_fuel="propane", co_alarm=True, engine_running=True, local_rules_checked=True, location_type="private_property")
        red = {row["topic"] for row in report["findings"] if row["level"] == "red"}
        self.assertIn("heater", red)
        self.assertIn("engine", red)
        self.assertEqual(report["level"], "red")

    def test_clean_non_fuel_setup_with_rules_checked_is_green(self):
        report = vd.assess(co_alarm=True, windows_sealed=False, vent_open=False, location_type="private_property", local_rules_checked=True)
        self.assertEqual(report["level"], "green")
        self.assertIn("OK", report["verdict"])

    def test_electric_load_and_unclear_location_warn(self):
        report = vd.assess(cook_fuel="electric", co_alarm=True, location_type="street", local_rules_checked=True)
        levels = {row["topic"]: row["level"] for row in report["findings"]}
        self.assertEqual(report["level"], "amber")
        self.assertEqual(levels["electrical_load"], "amber")
        self.assertEqual(levels["legal_location"], "amber")

    def test_status_saves_latest_and_checklist_has_stop_advice(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            self.assertFalse(vd.status(ws)["configured"])
            vd.assess(cook_fuel="none", co_alarm=True, location_type="campground", local_rules_checked=True, workspace=ws)
            status = vd.status(ws)
            self.assertTrue(status["configured"])
            self.assertEqual(status["latest"]["level"], "green")
            text = "\n".join(vd.format_status(status))
            self.assertIn("Vehicle Dwelling", text)
            self.assertIn("CO", text)
            checklist = "\n".join(vd.checklist())
            self.assertIn("Never sleep with a fuel-burning heater", checklist)
            self.assertIn("local emergency number", checklist)

    def test_invalid_inputs_and_format(self):
        with self.assertRaises(round14_common.Round14Error):
            vd.assess(cook_fuel="rocket fuel")
        with self.assertRaises(round14_common.Round14Error):
            vd.assess(heat_fuel="gasoline")
        with self.assertRaises(round14_common.Round14Error):
            vd.assess(location_type="secret spot")
        report = vd.assess(cook_fuel="propane", windows_sealed=True)
        text = "\n".join(vd.format_assessment(report))
        self.assertIn("[RED]", text)
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("Sources (checked", text)


if __name__ == "__main__":
    unittest.main()
