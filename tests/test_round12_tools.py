"""Tests for Dust Storm Guardian, Seed Vault, Rainwater Quality, Workshop Air, Fishing Foraging, Vehicle Escape, Story Lesson."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import (
    dust_storm_guardian,
    fishing_foraging_log,
    rainwater_quality,
    safety_cards,
    seed_vault,
    story_lesson,
    vehicle_escape_coach,
    workshop_air_guard,
)


class DustStormTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_configure_limits_and_levels(self):
        with self.assertRaises(ValueError):
            dust_storm_guardian.configure(self.root, "Home", watch_visibility_miles=1, warning_visibility_miles=2)
        with self.assertRaises(ValueError):
            dust_storm_guardian.record(self.root, visibility_miles=1, now=self.now)
        dust_storm_guardian.configure(self.root, "Home", watch_visibility_miles=3, warning_visibility_miles=1, danger_visibility_miles=0.25, wind_warning_mph=55, sealed_room_ready=True)
        normal = dust_storm_guardian.record(self.root, visibility_miles=5, observed_at=self.now.isoformat(), now=self.now)
        self.assertEqual(normal["evaluation"]["level"], "normal")
        watch = dust_storm_guardian.record(self.root, visibility_miles=2, observed_at=(self.now + timedelta(minutes=1)).isoformat(), now=self.now + timedelta(minutes=1))
        self.assertEqual(watch["evaluation"]["level"], "watch")
        warning = dust_storm_guardian.record(self.root, visibility_miles=0.8, observed_at=(self.now + timedelta(minutes=2)).isoformat(), now=self.now + timedelta(minutes=2))
        self.assertEqual(warning["evaluation"]["level"], "warning")
        first = dust_storm_guardian.watch(self.root, now=self.now + timedelta(minutes=3))
        self.assertEqual(first["level"], "warning")
        self.assertTrue(first["alert_recorded"])
        self.assertTrue(first["alert_id"])
        second = dust_storm_guardian.watch(self.root, now=self.now + timedelta(minutes=4))
        self.assertFalse(second["alert_recorded"])
        self.assertEqual(second["alert_id"], first["alert_id"])
        danger = dust_storm_guardian.record(self.root, visibility_miles=0.1, wind_mph=60, observed_at=(self.now + timedelta(minutes=5)).isoformat(), now=self.now + timedelta(minutes=5))
        self.assertEqual(danger["evaluation"]["level"], "danger")
        self.assertIn("pull off", " ".join(danger["evaluation"]["vehicle_steps"]).lower())
        self.assertIn("turn off all lights", " ".join(danger["evaluation"]["vehicle_steps"]).lower())
        self.assertIn("sealed-room check is marked ready", danger["evaluation"]["home_steps"][0].lower())
        later = dust_storm_guardian.watch(self.root, now=self.now + timedelta(minutes=200))
        self.assertTrue(later["stale"])
        self.assertEqual(later["level"], "unknown")
        self.assertIn("not assume it is safe", later["plain"].lower())
        self.assertIn("not an official", later["official_warning_note"].lower())
        self.assertEqual(len(dust_storm_guardian.history(self.root)), 4)
        text = " ".join(dust_storm_guardian.format_report(first))
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("Weather Service", safety_cards.get_card("dust_storm")["sources"][0]["authority"])

    def test_status_and_bad_inputs(self):
        self.assertFalse(dust_storm_guardian.status(self.root, now=self.now)["configured"])
        dust_storm_guardian.configure(self.root, "Home")
        with self.assertRaises(ValueError):
            dust_storm_guardian.record(self.root, visibility_miles=-1, now=self.now)
        future = (self.now + timedelta(hours=1)).isoformat()
        with self.assertRaises(ValueError):
            dust_storm_guardian.record(self.root, visibility_miles=1, observed_at=future, now=self.now)
        dust_storm_guardian.record(self.root, visibility_miles=5, observed_at=self.now.isoformat(), now=self.now)
        with self.assertRaises(ValueError):
            dust_storm_guardian.record(self.root, visibility_miles=1, observed_at=self.now.isoformat(), now=self.now)
        status = dust_storm_guardian.status(self.root, now=self.now)
        self.assertTrue(status["configured"])
        self.assertEqual(status["level"], "normal")


class SeedVaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_lots_tests_sharing_rules_and_treated_seed(self):
        with self.assertRaises(ValueError):
            seed_vault.add_lot(self.root, "Treated corn", "corn", quantity=5, treated=True, shareable=True, now=self.now)
        lot = seed_vault.add_lot(self.root, "Beans", "beans", quantity=20, owner="Sam", shareable=True, moisture_pct=8, now=self.now)["lot"]
        self.assertEqual(lot["id"], "lot-1")
        with self.assertRaises(ValueError):
            seed_vault.add_lot(self.root, "Bad unit", "beans", quantity=1, unit="buckets", now=self.now)
        test = seed_vault.record_test(self.root, "lot-1", germinated=80, tested=100, tested_on="2026-12-20", now=self.now)
        self.assertEqual(test["test"]["germination_pct"], 80.0)
        self.assertEqual(test["verdict"], "OK_TEST")
        low = seed_vault.record_test(self.root, "lot-1", germinated=10, tested=100, tested_on="2026-12-20", now=self.now)
        self.assertEqual(low["verdict"], "LOW_VIABILITY")
        with self.assertRaises(ValueError):
            seed_vault.record_test(self.root, "lot-1", germinated=120, tested=100, now=self.now)
        with self.assertRaises(ValueError):
            seed_vault.withdraw(self.root, "lot-1", quantity=25, now=self.now)
        with self.assertRaises(ValueError):
            seed_vault.withdraw(self.root, "lot-1", quantity=2, for_sharing=True, now=self.now)
        with self.assertRaises(ValueError):
            seed_vault.withdraw(self.root, "lot-1", quantity=2, for_sharing=True, rule_check_on="2025-11-01", rule_source="https://example.edu/rules", now=self.now)
        with self.assertRaises(ValueError):
            seed_vault.withdraw(self.root, "lot-1", quantity=2, for_sharing=True, rule_check_on="2026-12-01", rule_source="http://example.edu/rules", now=self.now)
        shared = seed_vault.withdraw(
            self.root, "lot-1", quantity=5, for_sharing=True, rule_check_on="2026-12-01",
            rule_source="https://example.edu/rules", recipient="Neighbor", now=self.now,
        )
        self.assertEqual(shared["lot"]["quantity"], 15.0)
        self.assertEqual(shared["withdrawal"]["id"], "withdrawal-1")
        self.assertEqual(shared["withdrawal"]["rule_checked_on"], "2026-12-01")
        treated = seed_vault.add_lot(self.root, "Treated corn", "corn", quantity=5, treated=True, now=self.now)["lot"]
        self.assertFalse(treated["shareable"])
        with self.assertRaises(ValueError):
            seed_vault.withdraw(self.root, treated["id"], quantity=1, for_sharing=True, rule_check_on="2026-12-01", rule_source="https://example.edu/rules", now=self.now)
        private = seed_vault.add_lot(self.root, "Private beans", "beans", quantity=5, now=self.now)["lot"]
        with self.assertRaises(ValueError):
            seed_vault.withdraw(self.root, private["id"], quantity=1, for_sharing=True, rule_check_on="2026-12-01", rule_source="https://example.edu/rules", now=self.now)
        listing = seed_vault.status(self.root, now=self.now)
        self.assertEqual(listing["counts"]["lots"], 3)
        self.assertEqual(listing["counts"]["shareable"], 1)
        self.assertEqual(listing["counts"]["withdrawals"], 1)
        rows = {row["name"]: row for row in listing["lots"]}
        self.assertEqual(rows["Beans"]["status"], "low_viability")
        self.assertEqual(rows["Treated corn"]["status"], "treated_do_not_share")
        text = " ".join(seed_vault.format_status(listing))
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("TREATED", text)

    def test_status_retest_due_after_a_year(self):
        earlier = datetime(2025, 5, 5, 12, 0, tzinfo=timezone.utc)
        lot = seed_vault.add_lot(self.root, "Old lettuce", "lettuce", quantity=10, now=earlier)["lot"]
        self.assertEqual(lot["stored_on"], "2025-05-05")
        self.assertEqual(lot["created_at"], "2025-05-05T12:00:00Z")
        seed_vault.record_test(self.root, "lot-1", germinated=90, tested=100, tested_on="2025-01-01", now=self.now)
        status = seed_vault.status(self.root, now=self.now)
        self.assertEqual(status["lots"][0]["status"], "retest_due")
        self.assertTrue(status["lots"][0]["retest_due"])
        self.assertIn("germination test", " ".join(seed_vault.format_status(status)).lower())


class RainwaterQualityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def assess(self, **kwargs):
        base = dict(roof_material="metal", first_flush_diverted=True, lab_verified=True, sampled_on="2026-12-20", now=self.now)
        base.update(kwargs)
        return rainwater_quality.assess(self.root, **base)

    def test_verdicts_and_never_certified_potable(self):
        no_results = self.assess(lab_verified=False)
        self.assertEqual(no_results["assessment"]["verdict"], "UNTREATED_UNKNOWN")
        ecoli = self.assess(e_coli_detected=True)
        self.assertEqual(ecoli["assessment"]["verdict"], "CONTAMINATION_DETECTED")
        self.assertIn("do not drink", ecoli["plain"].lower())
        lead = self.assess(lead_ppb=20)
        self.assertEqual(lead["assessment"]["verdict"], "ACTION_REQUIRED")
        nitrate = self.assess(nitrate_mg_l=12)
        self.assertEqual(nitrate["assessment"]["verdict"], "ACTION_REQUIRED")
        turbid = self.assess(turbidity_ntu=5)
        self.assertEqual(turbid["assessment"]["verdict"], "TREAT_AND_RETEST")
        ph = self.assess(ph=5.0)
        self.assertEqual(ph["assessment"]["verdict"], "TREAT_AND_RETEST")
        clean = self.assess(turbidity_ntu=0.5, ph=7.2, lead_ppb=2, nitrate_mg_l=2, e_coli_detected=False, coliform_detected=False)
        self.assertEqual(clean["assessment"]["verdict"], "ADVISORY_ONLY_GET_HEALTH_DEPARTMENT_ADVICE")
        self.assertFalse(clean["assessment"]["potable_certified"])
        self.assertIn("not a certificate", clean["plain"].lower())
        risky_roof = self.assess(roof_material="asphalt_shingle", turbidity_ntu=0.5, ph=7.2)
        self.assertEqual(risky_roof["assessment"]["verdict"], "TREAT_AND_RETEST")
        no_flush = self.assess(first_flush_diverted=False, turbidity_ntu=0.5, ph=7.2)
        self.assertEqual(no_flush["assessment"]["verdict"], "TREAT_AND_RETEST")
        unverified = self.assess(lab_verified=False, turbidity_ntu=0.5, ph=7.2)
        self.assertEqual(unverified["assessment"]["verdict"], "UNTREATED_UNKNOWN")
        self.assertFalse(unverified["assessment"]["potable_certified"])
        self.assertEqual(len(rainwater_quality.history(self.root)), 10)
        status = rainwater_quality.status(self.root)
        self.assertTrue(status["configured"])
        self.assertEqual(status["latest"]["verdict"], "UNTREATED_UNKNOWN")
        text = " ".join(rainwater_quality.format_assessment(clean))
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("not a lab", text.lower())

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            self.assess(roof_material="paper")
        with self.assertRaises(ValueError):
            self.assess(ph=15)
        future = "2027-01-01"
        with self.assertRaises(ValueError):
            self.assess(sampled_on=future)


class WorkshopAirTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_verdicts_cover_exhaust_ppe_and_refusal(self):
        self.assertEqual(workshop_air_guard.assess(self.root, "sanding_wood", ventilation="none", ppe="none")["assessment"]["verdict"], "NEEDS_LOCAL_EXHAUST")
        self.assertEqual(workshop_air_guard.assess(self.root, "welding", ventilation="local_exhaust", ppe="respirator", enclosed=True)["assessment"]["verdict"], "STOP_DO_NOT_START")
        self.assertEqual(workshop_air_guard.assess(self.root, "welding", ventilation="local_exhaust", ppe="n95")["assessment"]["verdict"], "USE_CORRECT_RESPIRATOR")
        self.assertEqual(workshop_air_guard.assess(self.root, "sanding_wood", ventilation="local_exhaust", ppe="respirator")["assessment"]["verdict"], "CONTROL_IN_PLACE_CHECK_AGAIN")
        self.assertEqual(workshop_air_guard.assess(self.root, "sanding_wood", ventilation="outdoor", ppe="n95")["assessment"]["verdict"], "CONTROL_IN_PLACE_CHECK_AGAIN")
        refused = workshop_air_guard.assess(self.root, "mixing_cleaners")
        self.assertEqual(refused["assessment"]["verdict"], "REFUSED_DO_NOT_MIX")
        self.assertIn("do not mix cleaners", " ".join(refused["steps"]).lower())
        fume = workshop_air_guard.assess(self.root, "painting_solvent", ventilation="open_door", ppe="dust_mask")
        self.assertEqual(fume["assessment"]["verdict"], "NEEDS_LOCAL_EXHAUST")
        self.assertIn("does not protect against fumes", " ".join(fume["warnings"]).lower())
        self.assertIn("cannot certify a safe exposure level", refused["message"].lower())
        self.assertEqual(len(workshop_air_guard.history(self.root)), 7)
        self.assertTrue(workshop_air_guard.status(self.root)["configured"])
        text = " ".join(workshop_air_guard.format_assessment(refused))
        self.assertIn("STOP AND GET HELP", text)

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            workshop_air_guard.assess(self.root, "teleporting")
        with self.assertRaises(ValueError):
            workshop_air_guard.assess(self.root, "welding", ventilation="magic")
        with self.assertRaises(ValueError):
            workshop_air_guard.assess(self.root, "welding", ppe="cape")
        self.assertFalse(workshop_air_guard.status(self.root)["configured"])


class FishingForagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_rule_check_is_required_and_expires(self):
        with self.assertRaises(ValueError):
            fishing_foraging_log.check_rules(self.root, "Creek", rule_source="http://example.gov/rules", now=self.now)
        with self.assertRaises(ValueError):
            fishing_foraging_log.check_rules(self.root, "Creek", rule_source="https://example.gov/rules", checked_on="2027-01-01", now=self.now)
        with self.assertRaises(ValueError):
            fishing_foraging_log.log_entry(self.root, "fish", "trout", "Creek", harvested_on="2026-12-20", now=self.now)
        check = fishing_foraging_log.check_rules(self.root, "Creek", rule_source="https://wildlife.example.gov/rules", checked_on="2026-12-01", kind="both", now=self.now)["check"]
        self.assertEqual(check["id"], "rulecheck-1")
        fish = fishing_foraging_log.log_entry(self.root, "fish", "trout", "Creek", count=2, harvested_on="2026-12-20", now=self.now)
        self.assertEqual(fish["entry"]["id"], "entry-1")
        self.assertEqual(fish["entry"]["rule_check_id"], "rulecheck-1")
        self.assertTrue(any("advisories" in warning.lower() for warning in fish["warnings"]))
        with self.assertRaises(ValueError):
            fishing_foraging_log.log_entry(self.root, "foraging", "berries", "Creek", kept=True, confident_id=False, harvested_on="2026-12-20", now=self.now)
        kept = fishing_foraging_log.log_entry(self.root, "foraging", "berries", "Creek", kept=True, confident_id=True, harvested_on="2026-12-20", now=self.now)
        self.assertEqual(kept["entry"]["kind"], "foraging")
        released = fishing_foraging_log.log_entry(self.root, "foraging", "unknown mushroom", "Creek", kept=False, harvested_on="2026-12-20", now=self.now)
        self.assertFalse(released["entry"]["kept"])
        fishing_foraging_log.check_rules(self.root, "Old Pond", rule_source="https://wildlife.example.gov/rules", checked_on="2025-12-01", now=self.now)
        with self.assertRaises(ValueError):
            fishing_foraging_log.log_entry(self.root, "fish", "bass", "Old Pond", harvested_on="2026-12-20", now=self.now)
        with self.assertRaises(ValueError):
            fishing_foraging_log.log_entry(self.root, "fish", "bass", "Nowhere", harvested_on="2026-12-20", now=self.now)
        listing = fishing_foraging_log.list_entries(self.root)
        self.assertEqual(listing["count"], 3)
        status = fishing_foraging_log.status(self.root)
        self.assertEqual(status["counts"]["rule_checks"], 2)
        self.assertEqual(status["counts"]["kept"], 2)
        text = " ".join(fishing_foraging_log.format_entries(listing))
        self.assertIn("rule check", text.lower())
        self.assertIn("STOP AND GET HELP", text)
        card = safety_cards.get_card("foraging")
        self.assertIn("epa.gov", " ".join(source["url"] for source in card["sources"]))


class VehicleEscapeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_safety_gate_and_situations(self):
        with self.assertRaises(ValueError):
            vehicle_escape_coach.plan(self.root, "stuck")
        water = vehicle_escape_coach.plan(self.root, "water", surface="water", safety_ack=True)
        self.assertEqual(water["plan"]["verdict"], "EMERGENCY_GET_OUT")
        self.assertEqual(water["plan"]["surface"], "water")
        water_default = vehicle_escape_coach.plan(self.root, "water", safety_ack=True)
        self.assertEqual(water_default["plan"]["surface"], "water")
        self.assertIn("higher ground", " ".join(water["steps"]).lower())
        self.assertIn("moving water", " ".join(water["do_not"]).lower())
        flat = vehicle_escape_coach.plan(self.root, "flat_tire", safety_ack=True)
        self.assertEqual(flat["plan"]["verdict"], "JACK_AND_STANDS_ONLY")
        self.assertEqual(flat["plan"]["surface"], "road")
        self.assertFalse(flat["plan"]["winch"])
        flat_winch = vehicle_escape_coach.plan(self.root, "flat_tire", winch=True, safety_ack=True)
        self.assertFalse(flat_winch["plan"]["winch"])
        joined = " ".join(flat["steps"]).lower()
        self.assertIn("jack stands", joined)
        self.assertIn("never work under a vehicle held only by a jack", joined)
        self.assertIn("chock", joined)
        winch = vehicle_escape_coach.plan(self.root, "stuck", surface="mud", alone=True, winch=True, safety_ack=True)
        self.assertEqual(winch["plan"]["verdict"], "WINCH_PLAN_SAFETY_GATE")
        steps = " ".join(winch["steps"]).lower()
        self.assertIn("dampener", steps)
        self.assertIn("never use a stretch recovery strap as a winch line", steps)
        self.assertIn("tow ball", " ".join(winch["do_not"]).lower())
        self.assertTrue(any("alone" in warning.lower() for warning in winch["warnings"]))
        self.assertTrue(any("two to three times" in step.lower() for step in winch["steps"]))
        with self.assertRaises(ValueError):
            vehicle_escape_coach.plan(self.root, "teleport", safety_ack=True)
        with self.assertRaises(ValueError):
            vehicle_escape_coach.plan(self.root, "stuck", surface="lava", safety_ack=True)
        self.assertEqual(len(vehicle_escape_coach.history(self.root)), 5)
        self.assertTrue(vehicle_escape_coach.status(self.root)["configured"])
        text = " ".join(vehicle_escape_coach.format_plan(flat))
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("Hardware controlled: no", text)

    def test_status_empty_and_card(self):
        report = vehicle_escape_coach.status(self.root)
        self.assertFalse(report["configured"])
        self.assertIn("No recovery plan yet", report["message"])
        card = safety_cards.get_card("vehicle_recovery")
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
        self.assertGreaterEqual(len(card["sources"]), 2)


class StoryLessonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_draft_hazards_and_review_gate(self):
        with self.assertRaises(ValueError):
            story_lesson.draft(self.root, "Short", "too short")
        drafted = story_lesson.draft(
            self.root, "The shop fire",
            "We had a fire in the shop. The fire started from welding sparks near a rag. We grabbed the extinguisher and called for help. Now we clear rags before welding.",
            told_by="Grandpa", now=None,
        )
        lesson = drafted["lesson"]
        self.assertEqual(lesson["id"], "lesson-1")
        self.assertEqual(lesson["status"], "NEEDS_SAFETY_REVIEW")
        self.assertIn("fire", [row["hazard"] for row in lesson["hazards"]])
        self.assertIn("fire_evacuation", lesson["safety_card_ids"])
        self.assertLessEqual(len(lesson["key_points"]), 5)
        self.assertTrue(all(point in lesson["story_text"] for point in lesson["key_points"]))
        with self.assertRaises(ValueError):
            story_lesson.review(self.root, "lesson-1", reviewer="Sam", approved=True, safety_card_ack=False, notes="Checked")
        changes = story_lesson.review(self.root, "lesson-1", reviewer="Sam", approved=False, safety_card_ack=True, notes="Add the stop line first")
        self.assertEqual(changes["lesson"]["status"], "CHANGES_REQUESTED")
        with self.assertRaises(ValueError):
            story_lesson.export_lesson(self.root, "lesson-1", self.root / "blocked.md")
        with self.assertRaises(ValueError):
            story_lesson.revise(self.root, "lesson-1", "too short")
        revised = story_lesson.revise(self.root, "lesson-1", "We had a fire in the shop. We called for help and stayed outside. Now we clear rags before welding.", now=None)
        self.assertEqual(revised["lesson"]["status"], "NEEDS_SAFETY_REVIEW")
        self.assertIsNone(revised["lesson"]["safety_review"])
        self.assertIn("fire", [row["hazard"] for row in revised["lesson"]["hazards"]])
        self.assertEqual(revised["lesson"]["lesson_title"], lesson["lesson_title"])
        self.assertEqual(len(revised["lesson"]["reviews"]), 1)
        with self.assertRaises(ValueError):
            story_lesson.export_lesson(self.root, "lesson-1", self.root / "blocked.md")
        approved = story_lesson.review(self.root, "lesson-1", reviewer="Sam", approved=True, safety_card_ack=True, notes="Safety steps checked with card")
        self.assertEqual(approved["lesson"]["status"], "APPROVED_FOR_USE")
        self.assertEqual(len(approved["lesson"]["reviews"]), 2)
        out = self.root / "lesson.md"
        exported = story_lesson.export_lesson(self.root, "lesson-1", out)
        text = out.read_text(encoding="utf-8")
        self.assertIn("# Lesson from: The shop fire", text)
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("fire_evacuation", text)
        self.assertEqual(exported["lesson_id"], "lesson-1")
        with self.assertRaises(ValueError):
            story_lesson.export_lesson(self.root, "lesson-1", out)
        with self.assertRaises(ValueError):
            story_lesson.review(self.root, "lesson-9", reviewer="Sam", approved=True, notes="x")
        formatted = " ".join(story_lesson.format_lesson(story_lesson.show(self.root, "lesson-1")))
        self.assertIn("APPROVED", formatted)
        blocked = " ".join(story_lesson.format_lesson({"lesson": dict(lesson, safety_review=None), "safety": safety_cards.get_card("mentoring"), "note": lesson["note"]}))
        self.assertIn("not done yet", blocked.lower())

    def test_no_false_hazards_and_review_without_hazards(self):
        drafted = story_lesson.draft(self.root, "Garden day", "We walked to the garden and picked beans with Grandma. She told us to share the seeds with neighbors.")
        lesson = drafted["lesson"]
        self.assertEqual(lesson["hazards"], [])
        self.assertEqual(lesson["status"], "NEEDS_SAFETY_REVIEW")
        approved = story_lesson.review(self.root, "lesson-1", reviewer="Sam", approved=True, safety_card_ack=False, notes="Read and approved")
        self.assertEqual(approved["lesson"]["status"], "APPROVED_FOR_USE")
        with self.assertRaises(ValueError):
            story_lesson.review(self.root, "lesson-1", reviewer="", approved=True, notes="x")
        status = story_lesson.status(self.root)
        self.assertEqual(status["approved"], 1)
        self.assertEqual(status["needs_review"], 0)
        self.assertEqual(story_lesson.list_lessons(self.root)["count"], 1)
        text = " ".join(story_lesson.format_lesson(story_lesson.show(self.root, "lesson-1")))
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("do not sign off", text.lower())


if __name__ == "__main__":
    unittest.main()
