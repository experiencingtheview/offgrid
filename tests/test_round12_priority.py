"""Tests for the round twelve priority tools: Elder Fall Watch, Microgrid Fairness, Annual Audit."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import annual_audit, elder_fall_watch, microgrid_fairness, safety_cards


class ElderFallWatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def configured(self, **kwargs):
        return elder_fall_watch.configure(self.root, "Elder Pat", consent=True, now=self.now, **kwargs)

    def test_consent_and_no_cameras_including_private_spaces(self):
        with self.assertRaises(ValueError):
            elder_fall_watch.configure(self.root, "Elder Pat", consent=False, now=self.now)
        with self.assertRaises(ValueError):
            self.configured(sensors=["camera"])
        with self.assertRaises(ValueError):
            self.configured(placements=["camera=bedroom"])
        with self.assertRaises(ValueError):
            self.configured(placements=["bed_pressure=camera_room"])
        with self.assertRaises(ValueError):
            self.configured(sensors=["laser_tripwire"])
        result = self.configured(sensors=["bed_pressure", "wearable_button"], placements=["bed_pressure=bedroom", "wearable_button=other"])
        config = result["config"]
        self.assertFalse(config["camera_allowed"])
        self.assertFalse(config["recording_allowed"])
        self.assertFalse(config["private_space_cameras"])
        self.assertTrue(config["consent"])
        self.assertIn("non-camera", result["message"].lower())
        self.assertIn("no cameras", result["note"].lower())
        status = elder_fall_watch.status(self.root, now=self.now)
        self.assertEqual(status["level"], "unknown")
        self.assertIn("not fine", status["plain"].lower())

    def test_checkin_levels_missed_alert_and_revoke(self):
        self.configured()
        with self.assertRaises(ValueError):
            elder_fall_watch.check_in(self.root, at=(self.now + timedelta(hours=1)).isoformat(), now=self.now)
        first = elder_fall_watch.check_in(self.root, at=self.now.isoformat(), now=self.now)
        self.assertEqual(first["evaluation"]["level"], "checked_in")
        with self.assertRaises(ValueError):
            elder_fall_watch.check_in(self.root, at=self.now.isoformat(), now=self.now)
        ok = elder_fall_watch.status(self.root, now=self.now + timedelta(hours=6))
        self.assertEqual(ok["level"], "checked_in")
        due = elder_fall_watch.status(self.root, now=self.now + timedelta(hours=15))
        self.assertEqual(due["level"], "check_in_due")
        self.assertIn("unknown", due["plain"].lower())
        late = elder_fall_watch.watch(self.root, now=self.now + timedelta(hours=30))
        self.assertEqual(late["level"], "missed_check_in")
        self.assertTrue(late["alert_recorded"])
        self.assertTrue(late["alert_id"])
        again = elder_fall_watch.watch(self.root, now=self.now + timedelta(hours=31))
        self.assertFalse(again["alert_recorded"])
        self.assertEqual(again["alert_id"], late["alert_id"])

        event = elder_fall_watch.record_event(self.root, "fall", note="Found on floor", now=self.now + timedelta(hours=32))
        self.assertEqual(event["event"]["id"], "event-1")
        self.assertTrue(event["alert_id"])
        self.assertIn("Do not move the person", event["steps"][0])
        self.assertIn("local emergency number", " ".join(event["steps"]).lower())
        self.assertIn("no video", event["theft_protection_note"].lower())
        with_event = elder_fall_watch.status(self.root, now=self.now + timedelta(hours=32))
        self.assertEqual(with_event["level"], "fall_event")
        self.assertEqual(len(with_event["open_events"]), 1)
        with self.assertRaises(ValueError):
            elder_fall_watch.resolve_event(self.root, "event-1", note="")
        resolved = elder_fall_watch.resolve_event(self.root, "event-1", note="Checked, called clinician, no injury", now=self.now + timedelta(hours=33))
        self.assertTrue(resolved["event"]["resolved"])
        with self.assertRaises(ValueError):
            elder_fall_watch.resolve_event(self.root, "event-1", note="again")
        after_event = elder_fall_watch.watch(self.root, now=self.now + timedelta(hours=34))
        self.assertEqual(after_event["level"], "missed_check_in")
        self.assertFalse(after_event["alert_recorded"])
        history = elder_fall_watch.history(self.root)
        self.assertEqual(len(history["checkins"]), 1)
        self.assertEqual(len(history["events"]), 1)

        revoked = elder_fall_watch.revoke(self.root, now=self.now)
        self.assertFalse(revoked["config"]["consent"])
        inactive = elder_fall_watch.watch(self.root, now=self.now + timedelta(hours=40))
        self.assertEqual(inactive["level"], "inactive")
        self.assertFalse(inactive["alert_recorded"])
        with self.assertRaises(ValueError):
            elder_fall_watch.check_in(self.root, now=self.now + timedelta(hours=41))
        with self.assertRaises(ValueError):
            elder_fall_watch.record_event(self.root, "fall", now=self.now + timedelta(hours=41))
        self.assertEqual(len(elder_fall_watch.history(self.root)["events"]), 1)
        with self.assertRaises(ValueError):
            elder_fall_watch.record_event(self.root, "dragon")
        text = " ".join(elder_fall_watch.format_status(with_event))
        self.assertIn("STOP AND GET HELP", text)
        self.assertIn("No cameras", text)

    def test_card_exists(self):
        card = safety_cards.get_card("elder_fall")
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
        self.assertGreaterEqual(len(card["sources"]), 2)


class MicrogridFairnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_equal_rule_caps_and_redistributes_unused_share(self):
        microgrid_fairness.new_microgrid(self.root, "Camp", rule="equal")
        microgrid_fairness.add_member(self.root, "Sam")
        microgrid_fairness.add_member(self.root, "Joe")
        result = microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=100, usage_kwh={"Sam": 80, "Joe": 10})
        month = result["month"]
        rows = {row["name"]: row for row in month["members"]}
        self.assertEqual(month["pool_kwh"], 100.0)
        self.assertEqual(month["distributable_kwh"], 100.0)
        self.assertEqual(rows["Sam"]["allocated_kwh"], 80.0)
        self.assertEqual(rows["Joe"]["allocated_kwh"], 10.0)
        self.assertEqual(rows["Sam"]["shortfall_kwh"], 0.0)
        self.assertEqual(month["allocated_kwh"], 90.0)
        self.assertEqual(month["leftover_pool_kwh"], 10.0)
        self.assertEqual(month["rule"], "equal")
        statement = microgrid_fairness.statement(self.root, "2026-12")
        text = " ".join(microgrid_fairness.format_statement(statement))
        self.assertIn("Leftover shared pool: 10", text)
        self.assertIn("not a bill", text)
        self.assertIn("STOP AND GET HELP", text)

    def test_shares_rule_shortfall_and_reserve(self):
        microgrid_fairness.new_microgrid(self.root, "Shares", rule="shares")
        microgrid_fairness.add_member(self.root, "Sam", share=2)
        microgrid_fairness.add_member(self.root, "Joe", share=1)
        month = microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=90, usage_kwh={"Sam": 80, "Joe": 80})["month"]
        rows = {row["name"]: row for row in month["members"]}
        self.assertEqual(rows["Sam"]["allocated_kwh"], 60.0)
        self.assertEqual(rows["Joe"]["allocated_kwh"], 30.0)
        self.assertEqual(rows["Sam"]["shortfall_kwh"], 20.0)
        self.assertEqual(rows["Joe"]["shortfall_kwh"], 50.0)
        self.assertEqual(month["leftover_pool_kwh"], 0.0)
        self.assertEqual(month["allocated_kwh"], 90.0)

        microgrid_fairness.new_microgrid(self.root, "Reserve", rule="equal", reserve_pct=10)
        microgrid_fairness.add_member(self.root, "A")
        microgrid_fairness.add_member(self.root, "B")
        reserved = microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=80, grid_import_kwh=20, grid_export_kwh=0, usage_kwh={"A": 50, "B": 50})["month"]
        self.assertEqual(reserved["pool_kwh"], 100.0)
        self.assertEqual(reserved["reserve_kwh"], 10.0)
        self.assertEqual(reserved["distributable_kwh"], 90.0)
        rows = {row["name"]: row for row in reserved["members"]}
        self.assertEqual(rows["A"]["allocated_kwh"], 45.0)
        self.assertEqual(rows["B"]["allocated_kwh"], 45.0)
        status = microgrid_fairness.status(self.root)
        self.assertTrue(status["configured"])
        self.assertEqual(status["counts"]["members"], 2)
        self.assertEqual(microgrid_fairness.list_microgrids(self.root)["count"], 2)

        microgrid_fairness.new_microgrid(self.root, "Second", rule="equal")
        with self.assertRaises(ValueError):
            microgrid_fairness.statement(self.root, "2026-12")
        selected = microgrid_fairness.select_microgrid(self.root, "shares")
        self.assertEqual(selected["grid"]["id"], "grid-1")
        self.assertEqual(microgrid_fairness.statement(self.root, "2026-12")["month"]["month"], "2026-12")
        with self.assertRaises(ValueError):
            microgrid_fairness.select_microgrid(self.root, "missing")
        with self.assertRaises(ValueError):
            microgrid_fairness.add_member(self.root, "Sam")

    def test_validation_and_contribution_rule(self):
        with self.assertRaises(ValueError):
            microgrid_fairness.new_microgrid(self.root, "Bad", rule="magic")
        with self.assertRaises(ValueError):
            microgrid_fairness.new_microgrid(self.root, "Bad", reserve_pct=80)
        microgrid_fairness.new_microgrid(self.root, "Contrib", rule="contribution")
        microgrid_fairness.add_member(self.root, "Sam", contributed_kwh=30)
        microgrid_fairness.add_member(self.root, "Joe", contributed_kwh=10)
        with self.assertRaises(ValueError):
            microgrid_fairness.add_member(self.root, "sam")
        with self.assertRaises(ValueError):
            microgrid_fairness.record_month(self.root, "2026-13", produced_kwh=10, usage_kwh={"Sam": 5, "Joe": 5})
        with self.assertRaises(ValueError):
            microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=10, usage_kwh={"Sam": 5})
        with self.assertRaises(ValueError):
            microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=10, grid_export_kwh=11, usage_kwh={"Sam": 5, "Joe": 5})
        with self.assertRaises(ValueError):
            microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=10, usage_kwh={"Sam": 5, "Joe": 5, "Other": 1})
        month = microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=40, usage_kwh={"Sam": 50, "Joe": 50})["month"]
        rows = {row["name"]: row for row in month["members"]}
        self.assertEqual(rows["Sam"]["allocated_kwh"], 30.0)
        self.assertEqual(rows["Joe"]["allocated_kwh"], 10.0)
        with self.assertRaises(ValueError):
            microgrid_fairness.record_month(self.root, "2026-12", produced_kwh=40, usage_kwh={"Sam": 1, "Joe": 1})
        with self.assertRaises(ValueError):
            microgrid_fairness.statement(self.root, "2026-11")
        self.assertIn("not legal", microgrid_fairness.status(self.root)["note"].lower())


class AnnualAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def test_start_done_complete_due_and_categories(self):
        empty = annual_audit.status(self.root, now=self.now)
        self.assertFalse(empty["configured"])
        started = annual_audit.start(self.root, 2026, now=self.now)
        audit = started["audit"]
        self.assertEqual(audit["id"], "audit-1")
        self.assertEqual(len(audit["items"]), 10)
        self.assertEqual(set(audit["categories"]), set(annual_audit.CATEGORIES))
        for category in ("backups", "batteries", "sensors", "skills", "legacy"):
            ids = [item["id"] for item in audit["items"] if item["category"] == category]
            self.assertGreaterEqual(len(ids), 1)
        with self.assertRaises(ValueError):
            annual_audit.start(self.root, 2026, now=self.now)
        with self.assertRaises(ValueError):
            annual_audit.done(self.root, "not_real")
        last = None
        for item in audit["items"]:
            last = annual_audit.done(self.root, item["id"], note="checked", now=self.now)
        self.assertTrue(last["audit"]["completed"])
        self.assertEqual(last["remaining"], [])
        self.assertEqual(last["audit"]["next_due_on"], "2027-12-21")
        with self.assertRaises(ValueError):
            annual_audit.done(self.root, "backup_test", now=self.now)
        report = annual_audit.status(self.root, now=self.now)
        self.assertTrue(report["configured"])
        self.assertFalse(report["overdue"])
        self.assertEqual(report["progress"], {"done": 10, "total": 10})
        self.assertIn("2027-12-21", report["due_on"])
        next_year = annual_audit.start(self.root, 2027, now=self.now)
        self.assertEqual(next_year["audit"]["id"], "audit-2")
        self.assertEqual(annual_audit.history(self.root)["count"], 2)

    def test_overdue_open_audit_and_format(self):
        annual_audit.start(self.root, 2026, now=self.now)
        annual_audit.done(self.root, "backup_test", note="Restored to test folder", now=self.now)
        later = self.now + timedelta(days=400)
        report = annual_audit.status(self.root, now=later)
        self.assertTrue(report["overdue"])
        self.assertIn("OVERDUE", " ".join(annual_audit.format_status(report)))
        self.assertIn("STOP AND GET HELP", " ".join(annual_audit.format_status(report)))
        with self.assertRaises(ValueError):
            annual_audit.start(self.root, "not-a-year", now=self.now)
        with self.assertRaises(ValueError):
            annual_audit.start(self.root, "2026.7", now=self.now)
        with self.assertRaises(ValueError):
            annual_audit.start(self.root, 2026.0, now=self.now)
        with self.assertRaises(ValueError):
            annual_audit.start(self.root, True, now=self.now)
        with self.assertRaises(ValueError):
            annual_audit.start(self.root, 1800, now=self.now)
        card = safety_cards.get_card("annual_audit")
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
        self.assertGreaterEqual(len(card["recognize"]), 2)
        self.assertGreaterEqual(len(card["safe_procedure"]), 3)

    def test_history_orders_ids_numerically(self):
        for year in range(2000, 2011):
            annual_audit.start(self.root, year, now=self.now)
            for item in annual_audit.TEMPLATE:
                annual_audit.done(self.root, item["id"], now=self.now)
        history = annual_audit.history(self.root)
        self.assertEqual(history["count"], 11)
        self.assertEqual([row["id"] for row in history["audits"]], [f"audit-{n}" for n in range(1, 12)])
        self.assertEqual([row["id"] for row in annual_audit.status(self.root, now=self.now)["audits"]], [f"audit-{n}" for n in range(1, 12)])


if __name__ == "__main__":
    unittest.main()
