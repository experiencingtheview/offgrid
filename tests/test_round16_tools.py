"""Unit tests for the five round sixteen household safety tools."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from offgrid import family_plan, pantry_rotation, round16_common, shutoff_map, tow_plan, wood_heat

NOW = datetime(2026, 12, 23, 12, 0, 0)


class CommonParsingTests(unittest.TestCase):
    def test_parse_date_requires_exact_iso_date(self):
        self.assertEqual(round16_common.parse_date("2026-12-20").isoformat(), "2026-12-20")
        for bad in ("2026-12-20junk", "2026-12-20T00:00:00", "20261220", "not-a-date"):
            with self.subTest(bad=bad):
                with self.assertRaises(round16_common.Round16Error):
                    round16_common.parse_date(bad)
        self.assertEqual(round16_common.parse_datetime("2026-12-20T12:30:00Z").isoformat(), "2026-12-20T12:30:00+00:00")


class ShutoffMapTests(unittest.TestCase):
    def test_record_status_labels_and_card_never_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            first = shutoff_map.status(ws, now=NOW)
            self.assertEqual(first["readiness"], "not_ready")
            self.assertEqual(len(first["missing_steps"]), 3)
            self.assertEqual(first["safety"]["id"], "shutoffs")

            shutoff_map.record(ws, "water", "Under kitchen sink", now=NOW)
            shutoff_map.record(ws, "electric", "Garage panel", notes="left side", now=NOW)
            self.assertEqual(shutoff_map.status(ws, now=NOW)["readiness"], "not_ready")
            shutoff_map.record(ws, "gas", "Outside east wall", now=NOW)
            report = shutoff_map.status(ws, now=NOW)
            self.assertEqual(report["readiness"], "ready")
            self.assertEqual(report["missing_steps"], [])
            self.assertTrue((ws / ".offgrid" / "round16" / "shutoff_map.json").is_file())

            label = shutoff_map.add_label(ws, "Kitchen outlets", "Breaker 4", system="electric", now=NOW)
            self.assertEqual(label["label"]["id"], "label-1")
            self.assertEqual(shutoff_map.status(ws, now=NOW)["labels"][0]["name"], "Kitchen outlets")

            text = "\n".join(shutoff_map.format_status(report))
            self.assertIn("Water main valve", text)
            self.assertIn("STOP AND GET HELP", text)

            out = ws / "card.md"
            card = shutoff_map.write_card(ws, out, now=NOW)
            self.assertEqual(card["readiness"], "ready")
            body = out.read_text(encoding="utf-8")
            self.assertIn("Do not touch electrical switches", body)
            self.assertIn("Garage panel", body)
            self.assertIn("STOP AND GET HELP", body)
            with self.assertRaises(shutoff_map.ShutoffError):
                shutoff_map.write_card(ws, out, now=NOW)

    def test_not_applicable_and_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            with self.assertRaises(shutoff_map.ShutoffError):
                shutoff_map.record(ws, "gas", "Somewhere", not_applicable=True)
            with self.assertRaises(shutoff_map.ShutoffError):
                shutoff_map.record(ws, "internet", "")
            with self.assertRaises(shutoff_map.ShutoffError):
                shutoff_map.record(ws, "water", "   ")
            result = shutoff_map.record(ws, "gas", "", not_applicable=True, now=NOW)
            self.assertEqual(result["entry"]["status"], "not_applicable")
            self.assertIn("Confirm", result["message"])
            shutoff_map.record(ws, "water", "Basement", now=NOW)
            shutoff_map.record(ws, "power", "Porch panel", now=NOW)
            self.assertEqual(shutoff_map.status(ws, now=NOW)["readiness"], "ready")


class FamilyPlanTests(unittest.TestCase):
    def _ready(self, ws):
        family_plan.start(ws, "Hillside household", consent=True, now=NOW)
        family_plan.add_member(ws, "Sam", "555-0101", role="parent", now=NOW)
        family_plan.add_member(ws, "Alex", "555-0102", role="teen", now=NOW)
        family_plan.set_out_of_area(ws, "Pat", "555-0199", now=NOW)
        family_plan.set_meeting_places(ws, near_home="Oak Street library", outside_neighborhood="County fairgrounds", now=NOW)
        family_plan.set_checkin(ws, "Text Pat after school or work.", now=NOW)

    def test_consent_members_and_card(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.start(ws, "Hillside household", consent=False, now=NOW)
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.add_member(ws, "Sam", "555-0101")
            self.assertEqual(family_plan.status(ws, now=NOW)["readiness"], "not_ready")
            self._ready(ws)
            report = family_plan.status(ws, now=NOW)
            self.assertEqual(report["readiness"], "ready")
            self.assertEqual(report["member_count"], 2)
            self.assertNotIn("555-0101", str(report))
            plan = family_plan.current(ws)
            self.assertEqual(plan["members"][1]["name"], "Alex")
            shown = "\n".join(family_plan.format_plan(plan))
            self.assertIn("out-of-area contact", shown.lower())
            out = ws / "family-card.md"
            result = family_plan.write_card(ws, out, now=NOW)
            self.assertEqual(result["readiness"], "ready")
            body = out.read_text(encoding="utf-8")
            self.assertIn("Text first", body)
            self.assertIn("County fairgrounds", body)
            self.assertIn("STOP AND GET HELP", body)
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.write_card(ws, out, now=NOW)

    def test_revoke_blocks_show_and_card_but_keeps_records(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            family_plan.start(ws, "Hillside household", consent=True, now=NOW)
            family_plan.add_member(ws, "Sam", "555-0101", now=NOW)
            family_plan.add_member(ws, "Alex", "555-0102", now=NOW)
            family_plan.set_out_of_area(ws, "Pat", "555-0199", now=NOW)
            family_plan.set_meeting_places(ws, near_home="Library", outside_neighborhood="Fairgrounds", now=NOW)
            family_plan.set_checkin(ws, "Text Pat.", now=NOW)
            family_plan.revoke(ws, now=NOW)
            report = family_plan.status(ws, now=NOW)
            self.assertFalse(report["enabled"])
            self.assertTrue(report["redacted"])
            self.assertEqual(report["readiness"], "not_ready")
            self.assertIsNone(report["member_count"])
            self.assertEqual(report["household_name"], "")
            self.assertEqual(report["out_of_area_name"], "")
            self.assertEqual(report["meeting_places"], {"near_home": "", "outside_neighborhood": ""})
            self.assertEqual(report["checkin_plan"], "")
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.current(ws)
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.write_card(ws, ws / "blocked.md", now=NOW)
            again = family_plan.start(ws, "Hillside household", consent=True, now=NOW)
            self.assertTrue(again["enabled"])
            restored = family_plan.status(ws, now=NOW)
            self.assertFalse(restored["redacted"])
            self.assertEqual(restored["member_count"], 2)
            self.assertEqual(restored["out_of_area_name"], "Pat")

    def test_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            family_plan.start(ws, "Home", consent=True, now=NOW)
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.set_meeting_places(ws, near_home="", outside_neighborhood="", now=NOW)
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.add_member(ws, "Sam", "")
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.set_checkin(ws, "")
            family_plan.add_member(ws, "Sam", "555-0101", now=NOW)
            family_plan.add_member(ws, "Sam", "555-0198", now=NOW)
            self.assertEqual(family_plan.status(ws, now=NOW)["member_count"], 1)
            state_file = ws / ".offgrid" / "round16" / "family_plan.json"
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["members"].append("not-a-member-record")
            state_file.write_text(json.dumps(state), encoding="utf-8")
            with self.assertRaises(family_plan.FamilyPlanError):
                family_plan.add_member(ws, "Pat", "555-0199", now=NOW)


class TowPlanTests(unittest.TestCase):
    BASE = dict(
        vehicle_gvwr=7000,
        vehicle_curb_weight=5000,
        max_tow_rating=7000,
        max_tongue_rating=700,
        trailer_weight=5500,
        tongue_weight=600,
        cargo_weight=700,
        vehicle_gcwr=13000,
        trailer_gvwr=6000,
        unit="lb",
    )

    def test_pass_and_numbers(self):
        report = tow_plan.check(**self.BASE)
        self.assertEqual(report["verdict"], "PASS", report)
        self.assertEqual(report["payload_capacity"], 2000)
        self.assertEqual(report["payload_used"], 1300)
        self.assertEqual(report["payload_left"], 700)
        self.assertAlmostEqual(report["tongue_ratio_pct"], 10.909, places=2)
        self.assertEqual(report["gcwr_left"], 1800)
        self.assertEqual(report["trailer_gvwr_left"], 500)
        lines = "\n".join(tow_plan.format_report(report))
        self.assertIn("Tow plan: PASS", lines)
        self.assertIn("STOP AND GET HELP", lines)
        self.assertIn("certified scale", lines)

    def test_stop_caution_and_units(self):
        stop = tow_plan.check(**{**self.BASE, "trailer_weight": 7500, "vehicle_gcwr": 20000})
        self.assertEqual(stop["verdict"], "STOP")
        self.assertTrue(any("tow rating" in item for item in stop["stop_reasons"]))
        over_payload = tow_plan.check(**{**self.BASE, "cargo_weight": 1600})
        self.assertEqual(over_payload["verdict"], "STOP")
        self.assertTrue(any("Payload is over" in item for item in over_payload["stop_reasons"]))
        bad_ratio = tow_plan.check(**{**self.BASE, "tongue_weight": 200, "cargo_weight": 0})
        self.assertEqual(bad_ratio["verdict"], "STOP")
        self.assertTrue(any("Tongue weight" in item for item in bad_ratio["stop_reasons"]))
        caution = tow_plan.check(**{**self.BASE, "cargo_weight": 1400})
        self.assertEqual(caution["verdict"], "CAUTION")
        self.assertTrue(caution["cautions"])
        no_gcwr = tow_plan.check(**{k: v for k, v in self.BASE.items() if k != "vehicle_gcwr"})
        self.assertEqual(no_gcwr["verdict"], "CAUTION")
        self.assertTrue(any("GCWR" in item for item in no_gcwr["cautions"]))
        over_trailer_gvwr = tow_plan.check(**{**self.BASE, "trailer_gvwr": 5000, "vehicle_gcwr": 20000})
        self.assertEqual(over_trailer_gvwr["verdict"], "STOP")
        kg = tow_plan.check(**{**self.BASE, "unit": "kg"})
        self.assertEqual(kg["verdict"], "PASS")
        self.assertEqual(kg["unit"], "kg")

    def test_bad_inputs(self):
        with self.assertRaises(tow_plan.TowError):
            tow_plan.check(**{**self.BASE, "unit": "stone"})
        with self.assertRaises(tow_plan.TowError):
            tow_plan.check(**{**self.BASE, "trailer_weight": 0})
        with self.assertRaises(tow_plan.TowError):
            tow_plan.check(**{**self.BASE, "tongue_weight": "abc"})
        negative = tow_plan.check(**{**self.BASE, "vehicle_curb_weight": 8000})
        self.assertEqual(negative["verdict"], "STOP")


class WoodHeatTests(unittest.TestCase):
    def _ready(self, ws):
        wood_heat.setup(ws, appliance="wood_stove", chimney="masonry", clearances_confirmed=True, co_alarm=True, smoke_alarm=True, now=NOW)
        wood_heat.sweep(ws, "2026-12-20", "Ridge Chimney Co", now=NOW)
        wood_heat.wood(ws, moisture=16, seasoned_months=9, measured_on="2026-12-20", now=NOW)

    def test_ready_caution_and_overdue(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            fresh = wood_heat.status(ws, now=NOW)
            self.assertEqual(fresh["verdict"], "NOT_READY")
            self.assertTrue(fresh["stop_reasons"])
            self._ready(ws)
            ready = wood_heat.status(ws, now=NOW)
            self.assertEqual(ready["verdict"], "READY", ready)
            self.assertEqual(ready["days_since_sweep"], 3)
            self.assertEqual(ready["sweep_due_on"], "2027-12-20")
            self.assertTrue((ws / ".offgrid" / "round16" / "wood_heat.json").is_file())
            lines = "\n".join(wood_heat.format_status(ready))
            self.assertIn("Wood heat: READY", lines)
            self.assertIn("STOP AND GET HELP", lines)

            overdue = wood_heat.status(ws, now=datetime(2027, 12, 21, 12, 0, 0))
            self.assertEqual(overdue["verdict"], "NOT_READY")
            self.assertTrue(any("overdue" in item for item in overdue["stop_reasons"]))
            soon = wood_heat.status(ws, now=datetime(2027, 12, 1, 12, 0, 0))
            self.assertEqual(soon["verdict"], "CAUTION")
            self.assertTrue(any("due soon" in item for item in soon["cautions"]))

    def test_wet_wood_missing_alarms_and_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            wood_heat.setup(ws, appliance="fireplace_insert", chimney="factory_built", clearances_confirmed=True, co_alarm=True, smoke_alarm=True, now=NOW)
            wood_heat.sweep(ws, "2026-12-20", "Sweep", now=NOW)
            wood_heat.wood(ws, moisture=25, seasoned_months=9, now=NOW)
            wet = wood_heat.status(ws, now=NOW)
            self.assertEqual(wet["verdict"], "NOT_READY")
            self.assertTrue(any("20%" in item for item in wet["stop_reasons"]))
            wood_heat.wood(ws, moisture=19, seasoned_months=9, now=NOW)
            self.assertEqual(wood_heat.status(ws, now=NOW)["verdict"], "CAUTION")
            wood_heat.wood(ws, moisture=16, seasoned_months=3, now=NOW)
            self.assertEqual(wood_heat.status(ws, now=NOW)["verdict"], "CAUTION")
            wood_heat.setup(ws, appliance="wood_stove", chimney="masonry", clearances_confirmed=False, co_alarm=True, smoke_alarm=True, now=NOW)
            self.assertEqual(wood_heat.status(ws, now=NOW)["verdict"], "NOT_READY")
            state_file = ws / ".offgrid" / "round16" / "wood_heat.json"
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["wood"]["moisture_pct"] = "bad"
            state_file.write_text(json.dumps(state), encoding="utf-8")
            corrupted = wood_heat.status(ws, now=NOW)
            self.assertEqual(corrupted["verdict"], "NOT_READY")
            self.assertTrue(any("moisture is not valid" in item for item in corrupted["stop_reasons"]))
            rendered = "\n".join(wood_heat.format_status(corrupted))
            self.assertIn("invalid recorded value", rendered)
            with self.assertRaises(wood_heat.WoodHeatError):
                wood_heat.setup(ws, appliance="campfire", chimney="masonry", now=NOW)
            with self.assertRaises(wood_heat.WoodHeatError):
                wood_heat.sweep(ws, "2027-01-01", "Sweep", now=NOW)
            with self.assertRaises(wood_heat.WoodHeatError):
                wood_heat.wood(ws, moisture=10, measured_on="2027-01-01", now=NOW)
            with self.assertRaises(wood_heat.WoodHeatError):
                wood_heat.wood(ws, moisture=120, now=NOW)
            listing = wood_heat.checklist()
            self.assertGreaterEqual(len(listing["items"]), 6)
            self.assertIn("20%", " ".join(listing["items"]))


class PantryRotationTests(unittest.TestCase):
    def test_household_water_rotation_and_use(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            fresh = pantry_rotation.status(ws, now=NOW)
            self.assertEqual(fresh["verdict"], "NOT_READY")
            self.assertTrue(any("household size" in item.lower() for item in fresh["stop_reasons"]))
            pantry_rotation.set_household(ws, 1, pets=0, now=NOW)
            no_food = pantry_rotation.status(ws, now=NOW)
            self.assertEqual(no_food["verdict"], "NOT_READY")
            self.assertTrue(any("food item" in item for item in no_food["stop_reasons"]))
            pantry_rotation.add_item(ws, "Stored water", category="water", quantity=14, unit="gallons", best_by="2028-06-01", now=NOW)
            food = pantry_rotation.add_item(ws, "Canned beans", category="canned", quantity=12, unit="cans", best_by="2028-06-01", target=12, location="Shelf A", now=NOW)
            ready = pantry_rotation.status(ws, now=NOW)
            self.assertEqual(ready["verdict"], "READY", ready)
            self.assertEqual(ready["water_days"], 14.0)
            self.assertEqual(ready["rotation"][0]["rotation_status"], "use_first")
            used = pantry_rotation.use_item(ws, food["item"]["id"], 2, now=NOW)
            self.assertEqual(used["item"]["quantity"], 10)
            self.assertEqual(used["item"]["used_total"], 2)
            self.assertEqual(pantry_rotation.status(ws, now=NOW)["low_stock"][0]["id"], food["item"]["id"])
            with self.assertRaises(pantry_rotation.PantryError):
                pantry_rotation.use_item(ws, food["item"]["id"], 99, now=NOW)
            self.assertEqual(pantry_rotation.use_item(ws, food["item"]["id"], 10, now=NOW)["item"]["quantity"], 0)
            self.assertEqual(len(pantry_rotation.status(ws, now=NOW)["rotation"]), 1)  # zero item is kept but not in use-first list
            with self.assertRaises(pantry_rotation.PantryError):
                pantry_rotation.use_item(ws, food["item"]["id"], 1, now=NOW)
            self.assertTrue((ws / ".offgrid" / "round16" / "pantry_rotation.json").is_file())

    def test_dates_water_math_and_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            pantry_rotation.set_household(ws, 2, pets=1, now=NOW)
            pantry_rotation.add_item(ws, "Water", category="water", quantity=20, unit="liters", best_by="2028-06-01", now=NOW)
            low_water = pantry_rotation.status(ws, now=NOW)
            self.assertEqual(low_water["verdict"], "NOT_READY")
            self.assertTrue(any("3-day minimum" in item for item in low_water["stop_reasons"]))
            pantry_rotation.add_item(ws, "Old rice", category="dry", quantity=2, unit="lb", best_by="2026-12-01", now=NOW)
            pantry_rotation.add_item(ws, "Soon rice", category="dry", quantity=2, unit="lb", best_by="2027-01-10", now=NOW)
            pantry_rotation.add_item(ws, "Beans", category="canned", quantity=4, unit="cans", now=NOW)
            report = pantry_rotation.status(ws, now=NOW)
            self.assertEqual(report["verdict"], "NOT_READY")  # still low water
            self.assertEqual(len(report["expired"]), 1)
            self.assertEqual(len(report["expiring_soon"]), 1)
            self.assertEqual(len(report["missing_dates"]), 1)
            self.assertEqual(report["rotation"][0]["name"], "Old rice")
            self.assertEqual(report["rotation"][-1]["name"], "Beans")
            self.assertIn("1 gallon", " ".join(report["assumptions"]))
            lines = "\n".join(pantry_rotation.format_status(report))
            self.assertIn("CHECK DATE", lines)
            self.assertIn("STOP AND GET HELP", lines)
            self.assertNotIn("$", lines)
            with self.assertRaises(pantry_rotation.PantryError):
                pantry_rotation.add_item(ws, "Water", category="water", quantity=1, unit="cups", now=NOW)
            with self.assertRaises(pantry_rotation.PantryError):
                pantry_rotation.add_item(ws, "Bad", category="unknown", quantity=1, unit="x", now=NOW)
            with self.assertRaises(pantry_rotation.PantryError):
                pantry_rotation.add_item(ws, "", category="canned", quantity=1, unit="cans", now=NOW)
            with self.assertRaises(pantry_rotation.PantryError):
                pantry_rotation.use_item(ws, "missing", 1, now=NOW)
            with self.assertRaises(pantry_rotation.PantryError):
                pantry_rotation.set_household(ws, 0, now=NOW)


if __name__ == "__main__":
    unittest.main()
