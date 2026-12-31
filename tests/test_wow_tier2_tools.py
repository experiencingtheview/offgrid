"""Tests for Wow Tier 2 part 1: Clone of the User, Predict the Breakdown, Drone Delivery, Camp Packs Itself, Rig Spotter."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import (
    breakdown_predictor,
    camp_pack,
    drone_delivery,
    rig_spotter,
    safety_cards,
    user_clone,
)


class UserCloneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_consent_label_citations_and_isolation(self):
        with self.assertRaises(ValueError):
            user_clone.configure(self.root, "Grandpa", consent=False, now=self.now)
        with self.assertRaises(ValueError):
            user_clone.add_recording(self.root, "Grandpa", "Notes", "Some words", now=self.now)
        made = user_clone.configure(self.root, "Grandpa", consent=True, owner="Zach", now=self.now)
        self.assertTrue(made["profile"]["consent"])
        self.assertIn("AI CLONE", made["profile"]["label"])
        with self.assertRaises(ValueError):
            user_clone.add_recording(self.root, "Grandpa", "Future", "Words here", recorded_on="2027-01-01", now=self.now)
        rec = user_clone.add_recording(
            self.root,
            "Grandpa",
            "Garden day",
            "We planted beans in the spring. We always soaked the seeds overnight before planting. Water the rows in the morning.",
            recorded_on="2026-12-01",
            now=self.now,
        )
        self.assertEqual(rec["recording"]["id"], "rec-1")
        answer = user_clone.ask(self.root, "Grandpa", "How do we plant beans?", now=self.now)
        self.assertTrue(answer["ai_clone"])
        self.assertTrue(answer["answered_from_recordings"])
        self.assertIn("AI CLONE", answer["label"])
        self.assertIn("[rec-1]", answer["answer"])
        self.assertIn("planted beans in the spring", answer["answer"])
        self.assertEqual(answer["citations"][0]["recording_id"], "rec-1")
        self.assertEqual(answer["citations"][0]["recorded_on"], "2026-12-01")
        missing = user_clone.ask(self.root, "Grandpa", "What about the tractor engine oil?", now=self.now)
        self.assertFalse(missing["answered_from_recordings"])
        self.assertEqual(missing["citations"], [])
        self.assertEqual(missing["answer"], "I do not have a recording from Grandpa that answers that.")
        self.assertIn("Nothing was invented", missing["message"])
        # A second person never sees Grandpa's recordings.
        user_clone.configure(self.root, "Grandma", consent=True, now=self.now)
        other = user_clone.ask(self.root, "Grandma", "How do we plant beans?", now=self.now)
        self.assertFalse(other["answered_from_recordings"])
        self.assertNotIn("rec-1", other["answer"])
        user_clone.add_recording(self.root, "Grandma", "Pies", "Bake the pie at night.", now=self.now)
        self.assertTrue(user_clone.ask(self.root, "Grandma", "When do we bake pie?", now=self.now)["answered_from_recordings"])
        self.assertIn("rec-1", user_clone.ask(self.root, "Grandma", "When do we bake pie?", now=self.now)["answer"])
        self.assertEqual(len(user_clone.recordings(self.root, "Grandpa")["recordings"]), 1)
        status = user_clone.status(self.root)
        self.assertEqual(status["count"], 2)
        formatted = " ".join(user_clone.format_ask(answer))
        self.assertIn("STOP AND GET HELP", formatted)
        self.assertIn("Sources", formatted)
        with self.assertRaises(ValueError):
            user_clone.ask(self.root, "Grandpa", "...")

    def test_revocation_blocks_and_keeps_records(self):
        user_clone.configure(self.root, "Grandpa", consent=True, now=self.now)
        user_clone.add_recording(self.root, "Grandpa", "Garden", "We soaked the seeds overnight.", now=self.now)
        revoked = user_clone.revoke(self.root, "Grandpa", now=self.now)
        self.assertFalse(revoked["profile"]["consent"])
        self.assertEqual(revoked["recording_count_kept"], 1)
        self.assertIn("not deleted", revoked["message"])
        with self.assertRaises(ValueError):
            user_clone.ask(self.root, "Grandpa", "When do we soak seeds?", now=self.now)
        with self.assertRaises(ValueError):
            user_clone.add_recording(self.root, "Grandpa", "More", "New words here.", now=self.now)
        self.assertEqual(user_clone.recordings(self.root, "Grandpa")["count"], 1)
        again = user_clone.revoke(self.root, "Grandpa", now=self.now)
        self.assertIn("already revoked", again["message"])
        user_clone.configure(self.root, "Grandpa", consent=True, now=self.now)
        self.assertTrue(user_clone.ask(self.root, "Grandpa", "When do we soak seeds?", now=self.now)["answered_from_recordings"])
        self.assertEqual(user_clone.status(self.root)["count"], 1)

    def test_card_exists(self):
        card = safety_cards.get_card("clone")
        self.assertEqual(card["id"], "user_clone")
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
        self.assertGreaterEqual(len(card["sources"]), 2)
        self.assertIn("nist.gov", " ".join(source["url"] for source in card["sources"]))


class BreakdownPredictorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_levels_from_local_records(self):
        with self.assertRaises(ValueError):
            breakdown_predictor.add_equipment(self.root, "Bad", kind="rocket", now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.add_equipment(self.root, "Future", installed_on="2027-01-01", now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.predict(self.root, "Generator", now=self.now)
        low = breakdown_predictor.add_equipment(
            self.root, "Pump", kind="pump", installed_on="2025-12-21", expected_life_years=4, service_interval_days=180, now=self.now
        )
        self.assertEqual(low["equipment"]["kind"], "pump")
        with self.assertRaises(ValueError):
            breakdown_predictor.add_equipment(self.root, "Pump", kind="pump", now=self.now)
        breakdown_predictor.record_event(self.root, "Pump", "service", at="2026-12-01", note="Replaced seal", now=self.now)
        breakdown_predictor.record_event(self.root, "Pump", "repair", at="2026-11-01", now=self.now)
        low_result = breakdown_predictor.predict(self.root, "Pump", now=self.now)
        self.assertEqual(low_result["prediction"]["level"], "LOW")
        self.assertTrue(low_result["prediction"]["rule_based_estimate"])
        self.assertFalse(low_result["prediction"]["certified_prediction"])
        self.assertIn("no early failure signal", low_result["prediction"]["estimated_window"])

        breakdown_predictor.add_equipment(
            self.root, "Gen", kind="generator", installed_on="2024-12-21", expected_life_years=4, service_interval_days=180, now=self.now
        )
        breakdown_predictor.record_event(self.root, "Gen", "repair", at="2026-01-01", now=self.now)
        breakdown_predictor.record_event(self.root, "Gen", "symptom", at="2026-12-01", severity="medium", note="Hard start", now=self.now)
        medium = breakdown_predictor.predict(self.root, "Gen", now=self.now)
        self.assertEqual(medium["prediction"]["level"], "MEDIUM")
        self.assertEqual(medium["prediction"]["estimated_window"], "within 90 days")

        breakdown_predictor.add_equipment(
            self.root, "Old gen", kind="generator", installed_on="2024-01-01", expected_life_years=4, service_interval_days=180, now=self.now
        )
        for _ in range(3):
            breakdown_predictor.record_event(self.root, "Old gen", "repair", at="2026-06-01", now=self.now)
        breakdown_predictor.record_event(self.root, "Old gen", "symptom", at="2026-12-01", severity="high", note="Smoke", now=self.now)
        breakdown_predictor.record_event(self.root, "Old gen", "symptom", at="2026-12-02", severity="high", note="Smoke again", now=self.now)
        breakdown_predictor.record_event(self.root, "Old gen", "runtime", at="2026-12-02", runtime_hours=1200, now=self.now)
        high = breakdown_predictor.predict(self.root, "Old gen", now=self.now)
        self.assertEqual(high["prediction"]["level"], "HIGH")
        self.assertGreaterEqual(high["prediction"]["score"], 60)
        self.assertEqual(high["prediction"]["estimated_window"], "within 30 days")
        self.assertIn("qualified", " ".join(high["prediction"]["actions"]).lower())
        formatted = " ".join(breakdown_predictor.format_prediction(high))
        self.assertIn("STOP AND GET HELP", formatted)
        self.assertIn("Factors:", formatted)
        self.assertEqual(breakdown_predictor.status(self.root)["count"], 3)

    def test_event_validation(self):
        breakdown_predictor.add_equipment(self.root, "Battery", kind="battery", installed_on="2026-01-01", now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.record_event(self.root, "Battery", "dance", now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.record_event(self.root, "Battery", "runtime", runtime_hours=None, now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.record_event(self.root, "Battery", "service", runtime_hours=10, now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.record_event(self.root, "Battery", "symptom", severity="huge", now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.record_event(self.root, "Battery", "service", at="2025-12-31", now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.record_event(self.root, "Battery", "service", at="2027-01-01", now=self.now)
        with self.assertRaises(ValueError):
            breakdown_predictor.status_data if False else breakdown_predictor._equipment({"equipment": {}}, "Missing")


class DroneDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def configure(self, **kwargs):
        base = dict(distance_m=800, aircraft="Test Drone", max_payload_kg=2, max_wind_mph=20)
        base.update(kwargs)
        return drone_delivery.configure(self.root, "Cabin", "Dock", **base)

    def law(self, checked_on="2026-12-01"):
        return drone_delivery.law_check(
            self.root, "https://www.faa.gov/uas/commercial_operators", checked_on, confirmed=True, now=self.now
        )

    def test_staged_pad_to_pad_and_legal_gate(self):
        with self.assertRaises(ValueError):
            self.configure(distance_m=999999)
        with self.assertRaises(ValueError):
            drone_delivery.configure(self.root, "Cabin", "Cabin", distance_m=100, aircraft="Drone", now=self.now)
        with self.assertRaises(ValueError):
            drone_delivery.plan(self.root, now=self.now)
        self.configure()
        blocked = drone_delivery.plan(self.root, now=self.now)
        self.assertEqual(blocked["plan"]["verdict"], "BLOCKED")
        self.assertTrue(any("legal" in item for item in blocked["plan"]["blockers"]))
        with self.assertRaises(ValueError):
            drone_delivery.law_check(self.root, "http://www.faa.gov", "2026-12-01", confirmed=True, now=self.now)
        with self.assertRaises(ValueError):
            drone_delivery.law_check(self.root, "https://www.faa.gov/rules", "2027-01-01", confirmed=True, now=self.now)
        with self.assertRaises(ValueError):
            drone_delivery.law_check(self.root, "https://www.faa.gov/rules", "2026-12-01", confirmed=False, now=self.now)
        checked = self.law()
        self.assertTrue(checked["current"])
        stage_one = drone_delivery.plan(self.root, now=self.now)
        self.assertEqual(stage_one["plan"]["verdict"], "READY_STAGE_ONE_EMPTY_PAD_TO_PAD")
        self.assertEqual(len(stage_one["plan"]["stages"]), 1)
        self.assertEqual(stage_one["plan"]["stages"][0]["stage"], 1)
        self.assertIn("line of sight", " ".join(stage_one["plan"]["stages"][0]["checks"]).lower())
        early = drone_delivery.plan(self.root, payload_kg=1.0, now=self.now)
        self.assertEqual(early["plan"]["verdict"], "BLOCKED")
        self.assertTrue(any("stage one" in item.lower() for item in early["plan"]["blockers"]))
        with self.assertRaises(ValueError):
            drone_delivery.record_flight(self.root, 2, passed=True, now=self.now)
        failed = drone_delivery.record_flight(self.root, 1, passed=False, note="Drifted", at="2026-12-20", now=self.now)
        self.assertFalse(failed["stage_one_passed"])
        self.assertEqual(drone_delivery.plan(self.root, payload_kg=1.0, now=self.now)["plan"]["verdict"], "BLOCKED")
        passed = drone_delivery.record_flight(self.root, 1, passed=True, note="Clean empty flight", at="2026-12-21", now=self.now)
        self.assertTrue(passed["stage_one_passed"])
        stage_two = drone_delivery.plan(self.root, payload_kg=1.5, wind_mph=5, now=self.now)
        self.assertEqual(stage_two["plan"]["verdict"], "READY_STAGE_TWO_PACKAGE_PAD_TO_PAD")
        self.assertEqual([stage["stage"] for stage in stage_two["plan"]["stages"]], [1, 2])
        self.assertEqual(stage_two["plan"]["stages"][1]["payload_kg"], 1.5)
        formatted = " ".join(drone_delivery.format_plan(stage_two))
        self.assertIn("STOP AND GET HELP", formatted)
        self.assertIn("does not fly", formatted.lower())
        self.assertIn("Part 107", formatted)
        stale = drone_delivery.status(self.root, now=self.now + timedelta(days=181))
        self.assertFalse(stale["law"]["current"])
        self.assertEqual(stale["plan_count"], 5)

    def test_refusals_for_people_bvlos_airspace_night_payload_wind(self):
        self.law()
        self.configure(over_people=True)
        plan = drone_delivery.plan(self.root, now=self.now)
        self.assertTrue(any("over people" in item for item in plan["plan"]["blockers"]))
        self.configure(vlos=False)
        plan = drone_delivery.plan(self.root, now=self.now)
        self.assertTrue(any("visual line of sight" in item for item in plan["plan"]["blockers"]))
        self.configure(controlled_airspace=True)
        plan = drone_delivery.plan(self.root, now=self.now)
        self.assertTrue(any("controlled airspace" in item for item in plan["plan"]["blockers"]))
        self.configure(controlled_airspace=True, airspace_authorized=True)
        self.assertEqual(drone_delivery.plan(self.root, now=self.now)["plan"]["verdict"], "READY_STAGE_ONE_EMPTY_PAD_TO_PAD")
        self.configure(night=True)
        plan = drone_delivery.plan(self.root, now=self.now)
        self.assertTrue(any("night" in item for item in plan["plan"]["blockers"]))
        self.configure(night=True, anti_collision_lights=True)
        self.assertEqual(drone_delivery.plan(self.root, now=self.now)["plan"]["verdict"], "READY_STAGE_ONE_EMPTY_PAD_TO_PAD")
        self.configure(max_payload_kg=1.0, max_wind_mph=10)
        plan = drone_delivery.plan(self.root, payload_kg=1.5, wind_mph=15, now=self.now)
        self.assertTrue(any("payload" in item for item in plan["plan"]["blockers"]))
        self.assertTrue(any("wind" in item for item in plan["plan"]["blockers"]))
        with self.assertRaises(ValueError):
            drone_delivery.record_flight(self.root, 3, passed=True, now=self.now)
        with self.assertRaises(ValueError):
            drone_delivery.record_flight(self.root, 1, passed=True, at="2027-01-01", now=self.now)
        card = safety_cards.get_card("drone")
        self.assertEqual(card["id"], "drone_delivery")
        self.assertIn("faa.gov", " ".join(source["url"] for source in card["sources"]))


class CampPackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_sequencer_interlocks_and_verification(self):
        with self.assertRaises(ValueError):
            camp_pack.next_item(self.root)
        with self.assertRaises(ValueError):
            camp_pack.plan(self.root, "Bad", people=0)
        with self.assertRaises(ValueError):
            camp_pack.plan(self.root, "Bad", mode="spaceship")
        planned = camp_pack.plan(self.root, "Desert trip", people=2, days=3, mode="tent")
        pack = planned["pack"]
        self.assertEqual(pack["id"], "pack-1")
        self.assertEqual(pack["water_required_liters"], 12.0)
        self.assertEqual(pack["food_required_person_days"], 6)
        ids = [row["id"] for row in planned["items"]]
        self.assertEqual(ids[0], "water")
        self.assertIn("shelter", ids)
        self.assertIn("sleeping_bag", ids)
        first = camp_pack.next_item(self.root)
        self.assertEqual(first["next_item"]["id"], "water")
        with self.assertRaises(ValueError):
            camp_pack.pack_item(self.root, "stove")
        with self.assertRaises(ValueError):
            camp_pack.pack_item(self.root, "not-an-item")
        not_ready = camp_pack.verify(self.root)
        self.assertFalse(not_ready["verification"]["ready"])
        self.assertEqual(not_ready["pack"]["status"], "NOT_READY")
        self.assertTrue(any(check["name"] == "all_items_packed" and not check["passed"] for check in not_ready["verification"]["checks"]))
        for item in planned["items"]:
            camp_pack.pack_item(self.root, item["id"])
            if item["id"] == "fuel_propane":
                self.assertEqual(camp_pack.next_item(self.root)["next_item"]["id"], "lighter")
        with self.assertRaises(ValueError):
            camp_pack.pack_item(self.root, "water")
        ready = camp_pack.verify(self.root)
        self.assertTrue(ready["verification"]["ready"])
        self.assertEqual(ready["pack"]["status"], "READY_TO_LEAVE")
        self.assertTrue(all(check["passed"] for check in ready["verification"]["checks"]))
        text = " ".join(ready["lines"])
        self.assertIn("READY TO LEAVE", text)
        self.assertIn("STOP AND GET HELP", text)
        self.assertEqual(camp_pack.next_item(self.root)["next_item"], None)
        rv = camp_pack.plan(self.root, "RV run", people=1, days=2, mode="rv")
        self.assertNotIn("shelter", [row["id"] for row in rv["items"]])
        self.assertNotIn("sleeping_bag", [row["id"] for row in rv["items"]])
        status = camp_pack.status(self.root)
        self.assertEqual(status["count"], 2)
        self.assertEqual(status["active"], "pack-2")
        with self.assertRaises(ValueError):
            camp_pack.plan(self.root, "Big", people=21)

    def test_quantity_and_document_checks_block_leave(self):
        planned = camp_pack.plan(self.root, "Quick", people=1, days=1, mode="cabin")
        for item in planned["items"]:
            if item["id"] == "documents":
                continue
            camp_pack.pack_item(self.root, item["id"])
        result = camp_pack.verify(self.root)
        self.assertFalse(result["verification"]["ready"])
        failed = {check["name"] for check in result["failed"]}
        self.assertEqual(failed, {"all_items_packed", "documents"})


class RigSpotterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_guidance_only_and_clearance(self):
        with self.assertRaises(ValueError):
            rig_spotter.plan(self.root, "straight_back")
        with self.assertRaises(ValueError):
            rig_spotter.configure(self.root, vehicle="boat")
        with self.assertRaises(ValueError):
            rig_spotter.configure(self.root, height_ft=99)
        rig = rig_spotter.configure(self.root, vehicle="rv", height_ft=11, width_ft=8.5, length_ft=30, trailer_ft=0)
        self.assertEqual(rig["rig"]["height_ft"], 11.0)
        backed = rig_spotter.plan(self.root, "straight_back")
        plan = backed["plan"]
        self.assertEqual(plan["verdict"], "SPOTTER_GUIDED")
        self.assertTrue(plan["guidance_only"])
        self.assertFalse(plan["autonomous_driving"])
        self.assertFalse(plan["controls_vehicle"])
        self.assertFalse(plan["cameras_or_sensors_used"])
        joined = " ".join(plan["steps"]).lower()
        self.assertIn("stop", joined)
        self.assertIn("never stand directly behind", joined)
        self.assertIn("sight of the spotter", joined)
        turn = rig_spotter.plan(self.root, "left_turn")["plan"]
        self.assertIn("tail swing", " ".join(turn["steps"]).lower())
        park = rig_spotter.plan(self.root, "parking")["plan"]
        self.assertIn("chocks", " ".join(park["steps"]).lower())
        depart = rig_spotter.plan(self.root, "departure")["plan"]
        self.assertIn("lower than its height plus one foot", " ".join(depart["steps"]).lower())
        alone = rig_spotter.plan(self.root, "straight_back", spotter=False)["plan"]
        self.assertEqual(alone["verdict"], "GET_OUT_AND_LOOK_OR_WAIT_FOR_SPOTTER")
        self.assertIn("get out and look", " ".join(alone["steps"]).lower())
        self.assertFalse(alone["autonomous_driving"])
        formatted = " ".join(rig_spotter.format_plan(backed))
        self.assertIn("STOP AND GET HELP", formatted)
        self.assertIn("Autonomous driving: no", formatted)
        self.assertIn("Controls vehicle: no", formatted)
        with self.assertRaises(ValueError):
            rig_spotter.plan(self.root, "teleport")
        go = rig_spotter.clearance(self.root, 12)
        self.assertEqual(go["verdict"], "GO")
        self.assertEqual(go["margin_ft"], 1.0)
        low = rig_spotter.clearance(self.root, 11.5)
        self.assertEqual(low["verdict"], "STOP_LOW_MARGIN")
        hit = rig_spotter.clearance(self.root, 10)
        self.assertEqual(hit["verdict"], "STOP_WILL_HIT")
        self.assertIn("do not enter", hit["message"].lower())
        self.assertFalse(hit["controls_vehicle"])
        self.assertEqual(rig_spotter.status(self.root)["plan_count"], 5)
        self.assertEqual(rig_spotter.history(self.root)["count"], 5)
        card = safety_cards.get_card("spotter")
        self.assertEqual(card["id"], "rig_spotter")
        self.assertIn("nhtsa.gov", " ".join(source["url"] for source in card["sources"]))


if __name__ == "__main__":
    unittest.main()
