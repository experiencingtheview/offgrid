"""Tests for the daily 'what did you do while I was gone' digest."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from offgrid import field_digest, field_log


def _epoch(stamp: str) -> float:
    return (
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


def _write_drone_log(root: Path, entries) -> Path:
    path = root / ".offgrid" / "command-center" / "drone-log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for item in entries:
        lines.append(item if isinstance(item, str) else json.dumps(item))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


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

    def test_drone_rounds_show_up_in_digest(self) -> None:
        _write_drone_log(
            self.root,
            [
                {
                    "id": "log-aaa",
                    "at": _epoch("2026-12-21T11:00:00Z"),
                    "kind": "autofly",
                    "detail": "simulator: 2/2 waypoint(s), battery left 74.0%",
                    "mission_id": "mission-1",
                    "ok": True,
                },
                {
                    "id": "log-bbb",
                    "at": _epoch("2026-12-21T13:00:00Z"),
                    "kind": "autofly_blocked",
                    "detail": "autopilot blocked: preflight failed",
                    "ok": False,
                },
                {
                    "id": "log-ccc",
                    "at": _epoch("2026-12-21T14:00:00Z"),
                    "kind": "drone_added",
                    "detail": "Raven scout",
                    "ok": True,
                },
                {
                    "id": "log-ddd",
                    "at": _epoch("2026-12-22T01:00:00Z"),
                    "kind": "autofly",
                    "detail": "Other day flight",
                    "ok": True,
                },
                "not json at all",
            ],
        )
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(report["counts"], {"action": 1, "alert": 1, "decision": 1})
        self.assertEqual(len(report["entries"]), 3)
        self.assertEqual(report["drone_count"], 2)
        self.assertEqual(len(report["drone_rounds"]), 2)
        newest, older = report["drone_rounds"]
        self.assertEqual(newest["kind"], "autofly_blocked")
        self.assertEqual(newest["title"], "AI auto-fly blocked")
        self.assertFalse(newest["ok"])
        self.assertEqual(newest["id"], "log-bbb")
        self.assertEqual(older["title"], "AI auto-fly")
        self.assertTrue(older["ok"])
        self.assertEqual(older["mission_id"], "mission-1")
        self.assertIn("2026-12-21T11:00:00Z", older["at_utc"])
        self.assertIn("1 action, 1 alert, 1 decision", report["summary"])
        self.assertIn("2 drone rounds recorded too", report["summary"])
        text = field_digest.format_digest(report)
        self.assertIn("Drone rounds", text)
        self.assertIn("AI auto-fly: simulator: 2/2 waypoint(s), battery left 74.0%", text)
        self.assertIn("AI auto-fly blocked: autopilot blocked: preflight failed", text)
        self.assertIn("| failed |", text)
        self.assertIn("| ok |", text)
        self.assertNotIn("Other day flight", text)
        self.assertNotIn("Raven scout", text)
        self.assertIn("Review an entry with:", text)
        json.dumps(report)

    def test_drone_rounds_only_day(self) -> None:
        _write_drone_log(
            self.root,
            [
                {
                    "id": "log-eee",
                    "at": _epoch("2026-12-22T09:30:00Z"),
                    "kind": "autofly_dry_run",
                    "detail": "dry-run: 1/1 waypoint(s), battery left 90.0%",
                    "ok": True,
                }
            ],
        )
        report = field_digest.digest(self.root, day="2026-12-22", tz_offset_minutes=0)
        self.assertEqual(report["entries"], [])
        self.assertEqual(report["drone_count"], 1)
        self.assertEqual(
            report["summary"],
            "While you were gone on 2026-12-22, OffGrid recorded 1 drone round.",
        )
        text = field_digest.format_digest(report)
        self.assertIn("Drone rounds", text)
        self.assertIn("AI auto-fly dry run", text)
        self.assertNotIn("did not record any", text)
        quiet = field_digest.digest(self.root, day="2026-12-19", tz_offset_minutes=0)
        self.assertEqual(quiet["drone_count"], 0)
        self.assertEqual(quiet["drone_rounds"], [])
        self.assertNotIn("Drone rounds", field_digest.format_digest(quiet))
        self.assertIn("did not record any", field_digest.format_digest(quiet))

    def test_missing_or_corrupt_drone_log_is_ignored(self) -> None:
        baseline = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(baseline["drone_rounds"], [])
        self.assertEqual(baseline["drone_count"], 0)
        self.assertNotIn("Drone rounds", field_digest.format_digest(baseline))
        self.assertNotIn("drone rounds", baseline["summary"])
        path = _write_drone_log(
            self.root,
            [
                "{oops",
                "[]",
                json.dumps({"kind": "autofly", "at": "not-a-number", "detail": "x"}),
                json.dumps({"kind": "autofly", "at": True, "detail": "x"}),
                json.dumps({"kind": "autofly", "at": None, "detail": "x"}),
                json.dumps({"kind": "autofly", "at": _epoch("2026-12-20T10:00:00Z")}),
            ],
        )
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(report["drone_count"], 0)
        self.assertEqual(report["drone_rounds"], [])
        self.assertEqual(len(report["entries"]), 3)
        path.unlink()
        path.mkdir()
        as_dir = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(as_dir["drone_count"], 0)

    def test_drone_log_secrets_are_redacted(self) -> None:
        _write_drone_log(
            self.root,
            [
                {
                    "id": "log-fff",
                    "at": _epoch("2026-12-21T16:00:00Z"),
                    "kind": "autofly_failed",
                    "detail": (
                        "autopilot adapter failed: api_key=supersecretvalue123456 "
                        "password=anothersecretvalue987654"
                    ),
                    "ok": False,
                }
            ],
        )
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(report["drone_count"], 1)
        joined = "\n".join(report["drone_lines"])
        text = field_digest.format_digest(report)
        for blob in (joined, text, json.dumps(report["drone_rounds"])):
            self.assertNotIn("supersecretvalue123456", blob)
            self.assertNotIn("anothersecretvalue987654", blob)
        self.assertIn("[redacted]", joined)

    def test_drone_rounds_are_capped(self) -> None:
        entries = [
            {
                "id": f"log-{index:03d}",
                "at": _epoch("2026-12-21T08:00:00Z") + index * 60,
                "kind": "execute_simulated",
                "detail": f"round {index}",
                "ok": True,
            }
            for index in range(25)
        ]
        _write_drone_log(self.root, entries)
        report = field_digest.digest(self.root, day="2026-12-21", tz_offset_minutes=0)
        self.assertEqual(report["drone_count"], field_digest.MAX_DRONE_ROUNDS)
        self.assertEqual(report["drone_rounds"][0]["id"], "log-024")
        self.assertEqual(report["drone_rounds"][-1]["id"], "log-005")
        self.assertEqual(report["drone_rounds"][0]["title"], "Simulated flight")


if __name__ == "__main__":
    unittest.main()
