"""Tests for the daily 'what did you do while I was gone' digest."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from offgrid import field_digest, field_log


class DigestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        field_log.record(
            self.root,
            "action",
            "guardian",
            "Closed the water valve after a leak",
            "Two wet readings in a row.",
            at="2026-12-21T10:00:00Z",
        )
        field_log.record(
            self.root,
            "alert",
            "guardian",
            "Water leak detected",
            "cabin.leak reports water.",
            at="2026-12-21T09:59:00Z",
        )
        field_log.record(
            self.root,
            "decision",
            "power",
            "Autostart blocked",
            "Generator is not in a safe outdoor spot.",
            at="2026-12-21T12:30:00Z",
        )
        field_log.record(
            self.root,
            "action",
            "update",
            "Old update",
            "From yesterday.",
            at="2026-12-20T23:59:00Z",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_digest_groups_one_day_and_hides_other_days(self) -> None:
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(report["counts"], {"action": 1, "alert": 1, "decision": 1})
        self.assertEqual(len(report["entries"]), 3)
        self.assertEqual(report["unreviewed"], 3)
        self.assertIn("1 action, 1 alert, 1 decision", report["summary"])
        self.assertNotIn("Old update", "\n".join(report["lines"]))
        self.assertIn("only shows actions OffGrid actually recorded", report["note"])

    def test_empty_day_says_nothing_recorded(self) -> None:
        report = field_digest.digest(self.root, day="2026-12-19", tz_offset_minutes=0)
        self.assertEqual(report["entries"], [])
        self.assertEqual(report["summary"].count("did not record any"), 1)
        self.assertIn("did not record any", field_digest.format_digest(report))

    def test_local_offset_moves_midnight(self) -> None:
        field_log.record(
            self.root,
            "action",
            "voice",
            "Late night alert",
            "",
            at="2026-12-21T02:00:00Z",
        )
        utc_day = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        shifted = field_digest.digest(self.root, day="2026-12-20", tz_offset_minutes=-300)
        self.assertEqual(utc_day["counts"]["action"], 2)
        self.assertEqual(shifted["counts"]["action"], 2)
        self.assertIn("Late night alert", "\n".join(shifted["lines"]))

    def test_review_is_recorded_with_note_and_status(self) -> None:
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        entry = next(item for item in report["entries"] if item["category"] == "alert")
        updated = field_digest.review(
            self.root, entry["id"], "accepted", "Called the neighbor to check."
        )
        self.assertEqual(updated["review"]["status"], "accepted")
        self.assertEqual(updated["review"]["note"], "Called the neighbor to check.")
        self.assertTrue(updated["review"]["at"])
        again = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(again["unreviewed"], 2)
        self.assertEqual(again["reviewed"], 1)
        self.assertIn("accepted", "\n".join(again["lines"]))
        with self.assertRaises(field_log.FieldLogError):
            field_digest.review(self.root, entry["id"], "unreviewed")
        with self.assertRaises(field_log.FieldLogError):
            field_digest.review(self.root, "missing-id", "reviewed")

    def test_manual_record_shows_up_in_digest(self) -> None:
        field_digest.record_manual(
            self.root,
            "I turned off the pump",
            category="action",
            source="person",
            detail="While you were out.",
            at="2026-12-21T18:00:00Z",
        )
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(report["counts"]["action"], 2)
        self.assertIn("I turned off the pump", "\n".join(report["lines"]))

    def test_bad_date_is_refused(self) -> None:
        with self.assertRaises(field_log.FieldLogError):
            field_digest.digest(self.root, day="yesterday", tz_offset_minutes=0)

    def test_secrets_are_redacted_in_digest(self) -> None:
        field_log.record(
            self.root,
            "alert",
            "convoy",
            "api_key=supersecretvalue123456",
            "password=anothersecretvalue987654",
            at="2026-12-21T15:00:00Z",
        )
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        joined = "\n".join(report["lines"])
        self.assertNotIn("supersecretvalue123456", joined)
        self.assertNotIn("anothersecretvalue987654", joined)
        self.assertIn("[redacted]", joined)


if __name__ == "__main__":
    unittest.main()
