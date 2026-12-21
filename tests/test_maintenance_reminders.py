"""Seasonal maintenance reminders are local, gentle, snoozable, and recorded."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from offgrid import maintenance_reminders as mr

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


class MaintenanceTests(unittest.TestCase):
    def test_initial_checklist_has_all_tasks_due_and_gentle(self):
        with tempfile.TemporaryDirectory() as temp:
            report = mr.status(temp, now=NOW)
            self.assertEqual({task["id"] for task in report["tasks"]}, set(mr.TASKS))
            self.assertEqual(report["counts"]["due"], 4)
            self.assertIn("Gentle reminder", report["headline"])
            text = "\n".join(mr.format_status(report))
            self.assertIn("STOP AND GET HELP", text)
            self.assertIn("does not nag", text)
            self.assertIn("Battery check", text)

    def test_done_resets_due_and_records_history(self):
        with tempfile.TemporaryDirectory() as temp:
            result = mr.mark_done(temp, "backup-drill", note="drill passed", now=NOW)
            self.assertEqual(result["next_due_at"], "2026-01-31T12:00:00Z")
            report = mr.status(temp, now=NOW)
            task = next(item for item in report["tasks"] if item["id"] == "backup-drill")
            self.assertEqual(task["status"], "ok")
            self.assertEqual(task["completion_count"], 1)
            rows = mr.history(temp)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["note"], "drill passed")
            later = datetime(2026, 2, 2, 12, 0, tzinfo=timezone.utc)
            report_later = mr.status(temp, now=later)
            task_later = next(item for item in report_later["tasks"] if item["id"] == "backup-drill")
            self.assertEqual(task_later["status"], "due")
            self.assertIn("day(s) ago", task_later["message"])

    def test_snooze_hides_reminder_until_date(self):
        with tempfile.TemporaryDirectory() as temp:
            result = mr.snooze(temp, "battery-check", days=7, now=NOW)
            self.assertEqual(result["snoozed_until"], "2026-01-08T12:00:00Z")
            report = mr.status(temp, now=NOW)
            task = next(item for item in report["tasks"] if item["id"] == "battery-check")
            self.assertEqual(task["status"], "snoozed")
            self.assertEqual(report["counts"]["snoozed"], 1)
            after = mr.status(temp, now=datetime(2026, 1, 9, 12, 0, tzinfo=timezone.utc))
            task_after = next(item for item in after["tasks"] if item["id"] == "battery-check")
            self.assertEqual(task_after["status"], "due")

    def test_upcoming_task_is_soon_not_due(self):
        with tempfile.TemporaryDirectory() as temp:
            mr.mark_done(temp, "sensor-calibration", now=NOW)
            report = mr.status(temp, now=datetime(2026, 3, 30, 12, 0, tzinfo=timezone.utc))
            task = next(item for item in report["tasks"] if item["id"] == "sensor-calibration")
            self.assertEqual(task["status"], "soon")
            self.assertIn("No action needed yet", task["message"])

    def test_bad_task_or_snooze_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(mr.MaintenanceError):
                mr.mark_done(temp, "oil-change")
            with self.assertRaises(mr.MaintenanceError):
                mr.snooze(temp, "battery-check", days=0)
            with self.assertRaises(mr.MaintenanceError):
                mr.snooze(temp, "battery-check", days=999)


if __name__ == "__main__":
    unittest.main()
