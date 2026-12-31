"""Tests for Solar Panel Doctor, Pest ID + Response, Tool Library, Vehicle Seasons."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import pest_id_response, safety_cards, solar_panel_doctor, tool_library, vehicle_seasons


class SolarPanelDoctorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def run_check(self, **kwargs):
        base = dict(rated_watts=200, measured_volts=18, measured_amps=9, sun="full", safety_ack=True)
        base.update(kwargs)
        return solar_panel_doctor.check(self.root, **base)

    def test_safety_ack_required(self):
        with self.assertRaises(ValueError):
            self.run_check(safety_ack=False)
        with self.assertRaises(ValueError):
            self.run_check(rated_watts=-5)

    def test_verdicts(self):
        self.assertEqual(self.run_check()["diagnosis"]["verdict"], "OK")
        self.assertEqual(self.run_check(measured_amps=0)["diagnosis"]["verdict"], "NO_OUTPUT")
        low_sun = self.run_check(measured_amps=4, sun="partial")
        self.assertEqual(low_sun["diagnosis"]["verdict"], "NEEDS_FULL_SUN_CHECK")
        weak = self.run_check(measured_amps=6.5)
        self.assertEqual(weak["diagnosis"]["verdict"], "UNDERPERFORMING")
        low_voc = self.run_check(rated_voc=22, measured_voc=12)
        self.assertEqual(low_voc["diagnosis"]["verdict"], "LOW_VOC")
        high_voc = self.run_check(rated_voc=22, measured_voc=30)
        self.assertEqual(high_voc["diagnosis"]["verdict"], "CHECK_SYSTEM_VOLTAGE")
        high_power = self.run_check(measured_amps=15)
        self.assertEqual(high_power["diagnosis"]["verdict"], "CHECK_SPEC_OR_SUN")
        self.assertFalse(high_power["diagnosis"]["certified"])
        self.assertGreaterEqual(len(solar_panel_doctor.history(self.root)), 7)
        self.assertIn("STOP AND GET HELP", " ".join(solar_panel_doctor.format_diagnosis(weak)))
        self.assertTrue(solar_panel_doctor.status(self.root)["configured"])


class PestResponseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_identify_shortlist_is_capped_and_never_certain(self):
        result = pest_id_response.identify(self.root, "wings,bites,standing_water", where="yard")
        top = result["identification"]["candidates"][0]
        self.assertEqual(top["pest"], "mosquito")
        self.assertLessEqual(top["confidence"], 0.75)
        self.assertEqual(result["identification"]["confidence_cap"], 0.75)
        self.assertIn("not a certain", result["message"].lower())
        none = pest_id_response.identify(self.root, "jumping", where="unknown")
        self.assertEqual(none["identification"]["candidates"][0]["pest"], "unknown")
        with self.assertRaises(ValueError):
            pest_id_response.identify(self.root, "")
        with self.assertRaises(ValueError):
            pest_id_response.identify(self.root, "laser_eyes")
        with self.assertRaises(ValueError):
            pest_id_response.identify(self.root, "wings", where="moon")
        self.assertGreaterEqual(len(pest_id_response.list_pests()), 10)

    def test_emergency_flags_and_safe_steps(self):
        emergency = pest_id_response.respond(self.root, "wasp_hornet", breathing_trouble=True)
        self.assertEqual(emergency["response"]["verdict"], "EMERGENCY")
        self.assertTrue(emergency["response"]["emergency"])
        self.assertIn("local emergency number", emergency["response"]["steps"][0].lower())
        tick = pest_id_response.respond(self.root, "tick", exposed=True, embedded=True)
        self.assertEqual(tick["response"]["verdict"], "SEE_A_CLINICIAN")
        self.assertIn("tweezers", " ".join(tick["response"]["steps"]).lower())
        rodent = pest_id_response.respond(self.root, "rodent", droppings=True)
        self.assertIn("do not sweep or vacuum", rodent["response"]["steps"][0].lower())
        self.assertIn("STOP AND GET HELP", " ".join(pest_id_response.format_response(rodent)))
        mosquito = pest_id_response.respond(self.root, "mosquito", exposed=True)
        self.assertEqual(mosquito["response"]["verdict"], "SAFE_RESPONSE")
        self.assertIn("medical advice", " ".join(mosquito["response"]["steps"]).lower())
        with self.assertRaises(ValueError):
            pest_id_response.respond(self.root, "dragon")
        status = pest_id_response.history(self.root)
        self.assertEqual(len(status["responses"]), 4)
        self.assertIn("not medical", pest_id_response.status(self.root)["note"].lower())

    def test_card_exists(self):
        card = safety_cards.get_card("pest_response")
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
        self.assertGreaterEqual(len(card["recognize"]), 2)


class ToolLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_heavy_tool_needs_current_signoff(self):
        tool = tool_library.add_tool(self.root, "Table saw", category="power", heavy=True, required_card="machinery", max_loan_days=7)["tool"]
        self.assertEqual(tool["id"], "tool-1")
        with self.assertRaises(ValueError):
            tool_library.checkout(self.root, "tool-1", "Sam", now=self.now)
        with self.assertRaises(ValueError):
            tool_library.sign_off(self.root, "Sam", "tool-1", skill="uses guard", signed_by="Zach", safety_card_ack=False, now=self.now)
        signoff = tool_library.sign_off(self.root, "Sam", "tool-1", skill="Table saw with guard", signed_by="Zach", safety_card_ack=True, expires_on="2027-03-01", now=self.now)["signoff"]
        self.assertEqual(signoff["id"], "signoff-1")
        with self.assertRaises(ValueError):
            tool_library.checkout(self.root, "tool-1", "Alex", signoff_id="signoff-1", now=self.now)
        with self.assertRaises(ValueError):
            tool_library.checkout(self.root, "tool-1", "Sam", signoff_id="signoff-1", due_on="2027-03-02", now=self.now)
        loan = tool_library.checkout(self.root, "tool-1", "Sam", signoff_id="signoff-1", due_on="2026-12-28", now=self.now)["loan"]
        self.assertEqual(loan["id"], "loan-1")
        with self.assertRaises(ValueError):
            tool_library.checkout(self.root, "tool-1", "Sam", signoff_id="signoff-1", now=self.now)
        returned = tool_library.return_tool(self.root, "tool-1", condition="damaged", notes="chipped blade")
        self.assertEqual(returned["tool"]["status"], "maintenance")
        self.assertIn("machine-first-aid", returned["next_step"])
        with self.assertRaises(ValueError):
            tool_library.checkout(self.root, "tool-1", "Sam", signoff_id="signoff-1", now=self.now)
        repaired = tool_library.repair(self.root, "tool-1", note="Blade replaced")
        self.assertEqual(repaired["tool"]["status"], "available")

    def test_expiry_and_light_tools(self):
        tool_library.add_tool(self.root, "Wrench set", category="hand", heavy=False, required_card="machinery")
        loan = tool_library.checkout(self.root, "tool-1", "Alex", now=self.now)
        self.assertEqual(loan["loan"]["borrower"], "Alex")
        tool_library.add_tool(self.root, "Ladder", category="ladder", heavy=True, required_card="falls", max_loan_days=3)
        with self.assertRaises(ValueError):
            tool_library.sign_off(self.root, "Sam", "tool-2", skill="ladder", signed_by="Zach", safety_card_ack=True, expires_on="2026-12-20", now=self.now)
        with self.assertRaises(ValueError):
            tool_library.sign_off(self.root, "Sam", "tool-2", skill="ladder", signed_by="Zach", safety_card_ack=True, expires_on="2029-01-01", now=self.now)
        valid = tool_library.sign_off(self.root, "Sam", "tool-2", skill="ladder", signed_by="Zach", safety_card_ack=True, expires_on="2027-03-01", now=self.now)
        self.assertEqual(valid["signoff"]["safety_card_id"], "falls")
        with self.assertRaises(ValueError):
            tool_library.checkout(self.root, "tool-2", "Sam", now=self.now)
        with self.assertRaises(ValueError):
            tool_library.return_tool(self.root, "tool-2")
        with self.assertRaises(ValueError):
            tool_library.add_tool(self.root, "Saw", category="laser")
        status = tool_library.status(self.root)
        self.assertEqual(status["counts"]["tools"], 2)
        self.assertIn("Community Tool Library", " ".join(tool_library.format_status(status)))


class VehicleSeasonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_winter_plan_conditions_and_cards(self):
        base = vehicle_seasons.plan("winter", "van")
        ids = [item["id"] for item in base["items"]]
        self.assertIn("winter_kit", ids)
        self.assertNotIn("winter_water_system", ids)
        self.assertIn("vehicle_dwelling", [card["id"] for card in base["safety"]])
        self.assertIn("carbon_monoxide", [card["id"] for card in base["safety"]])
        full = vehicle_seasons.plan("winterize", "rv", has_water_system=True, pets=True, sleeps_inside=True)
        ids_full = [item["id"] for item in full["items"]]
        for needed in ("winter_water_system", "winter_pets", "winter_sleep_co", "winter_never_idle_inside"):
            self.assertIn(needed, ids_full)
        self.assertIn("food-safe RV antifreeze", " ".join(item["detail"] for item in full["items"] if item["id"] == "winter_water_system"))

    def test_desert_plan_and_bad_inputs(self):
        desert = vehicle_seasons.plan("desert", "truck", pets=True, sleeps_inside=True)
        ids = [item["id"] for item in desert["items"]]
        for needed in ("desert_cooling", "desert_water", "desert_heat_safety", "desert_flash_flood", "desert_pets", "desert_sleep_heat"):
            self.assertIn(needed, ids)
        self.assertIn("Never leave people or pets", " ".join(item["title"] + " " + item["detail"] for item in desert["items"]))
        with self.assertRaises(ValueError):
            vehicle_seasons.plan("monsoon", "van")
        with self.assertRaises(ValueError):
            vehicle_seasons.plan("winter", "spaceship")

    def test_start_done_and_complete(self):
        started = vehicle_seasons.start(self.root, "winter", "car")
        self.assertEqual(started["plan"]["id"], "season-1")
        with self.assertRaises(ValueError):
            vehicle_seasons.start(self.root, "winter", "car")
        with self.assertRaises(ValueError):
            vehicle_seasons.done(self.root, "not_real")
        row = started["plan"]
        last = None
        for item in row["items"]:
            last = vehicle_seasons.done(self.root, item["id"], note="checked")
        self.assertTrue(last["plan"]["completed"])
        self.assertEqual(last["remaining"], [])
        with self.assertRaises(ValueError):
            vehicle_seasons.done(self.root, row["items"][0]["id"])
        second = vehicle_seasons.start(self.root, "desert", "car")
        self.assertEqual(second["plan"]["id"], "season-2")
        status = vehicle_seasons.status(self.root)
        self.assertTrue(status["configured"])
        text = " ".join(vehicle_seasons.format_status(status))
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("desert_flash_flood", text)


if __name__ == "__main__":
    unittest.main()
