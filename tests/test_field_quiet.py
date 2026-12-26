"""Tests for quiet hours (offgrid.field_quiet)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

from offgrid import field_log, field_sources
from offgrid.field_quiet import (
    PHYSICAL_ALARMS_NOTE,
    QuietError,
    QuietHours,
    add_arguments,
    handle_cli,
    physical_alarm_safety,
)


def _local_ts(hour: int, minute: int) -> float:
    """Epoch seconds for a local wall-clock time."""
    return datetime(2026, 1, 15, hour, minute).timestamp()


def _run(argv):
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    args = parser.parse_args(argv)
    out = io.StringIO()
    with redirect_stdout(out):
        code = handle_cli(args)
    return code, out.getvalue()


class QuietHoursTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _quiet(self, clock=None) -> QuietHours:
        return QuietHours(self.root, clock=clock)

    def _enable_evening(self) -> QuietHours:
        quiet = self._quiet()
        quiet.enable(consent=True)
        quiet.set_schedule("22:00", "06:00")
        return quiet

    def test_off_by_default_and_safety_note(self) -> None:
        quiet = self._quiet()
        status = quiet.status(now=_local_ts(23, 30))
        self.assertFalse(status["enabled"])
        self.assertEqual(status["start"], "22:00")
        self.assertEqual(status["end"], "06:00")
        self.assertTrue(status["during_quiet_hours"])
        self.assertFalse(status["active"])
        self.assertIn("physical smoke", status["physical_alarms_note"].lower())
        result = quiet.check("notice", title="Ping", now=_local_ts(23, 30))
        self.assertTrue(result["allowed"])
        self.assertFalse(result["suppressed"])
        self.assertIn("off", result["reason"].lower())
        self.assertEqual(result["safety"]["id"], "physical-alarms")

    def test_enable_requires_consent_and_disable_revokes(self) -> None:
        quiet = self._quiet()
        with self.assertRaises(QuietError):
            quiet.enable()
        with self.assertRaises(QuietError):
            quiet.enable(consent=False)
        status = quiet.enable(consent=True)
        self.assertTrue(status["enabled"])
        quiet.set_schedule("22:00", "06:00")
        held = quiet.check("notice", now=_local_ts(23, 30))
        self.assertFalse(held["allowed"])
        status = quiet.disable()
        self.assertFalse(status["enabled"])
        allowed = quiet.check("notice", now=_local_ts(23, 30))
        self.assertTrue(allowed["allowed"])
        self.assertFalse(allowed["suppressed"])

    def test_schedule_validation_and_crossing_midnight(self) -> None:
        quiet = self._quiet()
        for bad_start, bad_end in (
            ("25:00", "06:00"),
            ("22:00", "24:00"),
            ("22:60", "06:00"),
            ("22:00", "22:00"),
            ("", "06:00"),
        ):
            with self.subTest(start=bad_start, end=bad_end):
                with self.assertRaises(QuietError):
                    quiet.set_schedule(bad_start, bad_end)
        quiet.enable(consent=True)
        quiet.set_schedule("22:00", "06:00")
        expected = {
            (21, 59): True,
            (22, 0): False,
            (23, 30): False,
            (0, 0): False,
            (5, 30): False,
            (6, 0): True,
            (12, 0): True,
        }
        for (hour, minute), should_allow in expected.items():
            with self.subTest(hour=hour, minute=minute):
                result = quiet.check("notice", now=_local_ts(hour, minute))
                self.assertEqual(result["allowed"], should_allow)
                self.assertEqual(result["suppressed"], not should_allow)

    def test_safety_levels_always_pass_inside_quiet_hours(self) -> None:
        quiet = self._enable_evening()
        now = _local_ts(23, 30)
        for level in ("notice", "info", "reminder"):
            with self.subTest(level=level):
                result = quiet.check(level, title="Routine", now=now)
                self.assertFalse(result["allowed"])
                self.assertTrue(result["suppressed"])
                self.assertTrue(result["during_quiet_hours"])
                self.assertTrue(result["safety"]["sources"])
        for level in ("warning", "critical", "emergency"):
            with self.subTest(level=level):
                result = quiet.check(level, title="Safety", now=now)
                self.assertTrue(result["allowed"])
                self.assertFalse(result["suppressed"])
                self.assertIn("always pass", result["reason"].lower())
                for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
                    self.assertTrue(result["safety"][key], key)

    def test_override_allows_then_expires(self) -> None:
        base = _local_ts(23, 0)
        quiet = self._quiet(clock=lambda: base)
        quiet.enable(consent=True)
        quiet.set_schedule("22:00", "06:00")
        self.assertFalse(quiet.check("notice", now=base)["allowed"])
        status = quiet.set_override(True, minutes=30, note="guest")
        self.assertTrue(status["override"])
        self.assertTrue(status["override_until"])
        during = quiet.check("notice", now=base + 60)
        self.assertTrue(during["allowed"])
        self.assertTrue(during["override"])
        for bad in (0, -5, 1441):
            with self.subTest(minutes=bad):
                with self.assertRaises(QuietError):
                    quiet.set_override(True, minutes=bad)
        after = quiet.check("notice", now=base + 31 * 60)
        self.assertFalse(after["allowed"])
        self.assertFalse(after["override"])
        # Clear override also works.
        quiet.set_override(True, minutes=30, now=base)
        self.assertTrue(quiet.status(now=base)["override"])
        cleared = quiet.clear_override(now=base)
        self.assertFalse(cleared["override"])
        self.assertFalse(quiet.check("notice", now=base + 60)["allowed"])

    def test_suppression_logged_but_critical_not_suppressed(self) -> None:
        quiet = self._enable_evening()
        now = _local_ts(23, 30)
        before = len(field_log.recent(self.root, 50))
        quiet.check("notice", title="Water the plants", now=now)
        entries = field_log.recent(self.root, 50)
        self.assertGreater(len(entries), before)
        held = [e for e in entries if e["title"] == "Notification held during quiet hours"]
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["source"], "quiet")
        self.assertEqual(held[0]["category"], "decision")
        count = len(entries)
        result = quiet.check("critical", title="Freeze danger", now=now)
        self.assertTrue(result["allowed"])
        self.assertEqual(len(field_log.recent(self.root, 50)), count)

    def test_invalid_level_is_rejected(self) -> None:
        quiet = self._quiet()
        with self.assertRaises(QuietError):
            quiet.check("loud", now=_local_ts(12, 0))
        with self.assertRaises(QuietError):
            quiet.status(now="not-a-time")

    def test_safety_block_and_sources(self) -> None:
        safety = physical_alarm_safety()
        self.assertEqual(safety["id"], "physical-alarms")
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety[key], key)
        note = PHYSICAL_ALARMS_NOTE.lower()
        self.assertIn("smoke", note)
        self.assertIn("carbon monoxide", note)
        self.assertIn("never remove batteries", note)
        self.assertIn("call local emergency services", note)
        ids = {row["id"] for row in safety["sources"]}
        self.assertEqual(ids, {"usfa-smoke-alarms", "cpsc-smoke-alarms", "cdc-co"})
        for row in safety["sources"]:
            host = row["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == h or host.endswith("." + h) for h in field_sources.OFFICIAL_HOSTS),
                host,
            )
            self.assertTrue(row["supports"])

    def test_cli_flow(self) -> None:
        code, out = _run(["enable", "--workspace", str(self.root)])
        self.assertEqual(code, 1, out)
        self.assertIn("consent", out.lower())
        code, out = _run(["enable", "--consent", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["enabled"])
        # Build a schedule that contains the current local minute.
        now = datetime.now().astimezone()
        now_min = now.hour * 60 + now.minute
        start_min = (now_min - 1) % 1440
        end_min = (now_min + 2) % 1440
        if start_min == end_min:
            end_min = (end_min + 1) % 1440
        start = f"{start_min // 60:02d}:{start_min % 60:02d}"
        end = f"{end_min // 60:02d}:{end_min % 60:02d}"
        code, out = _run(
            ["schedule", "--start", start, "--end", end, "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["start"], start)
        code, out = _run(
            [
                "check",
                "--level",
                "notice",
                "--title",
                "Routine ping",
                "--workspace",
                str(self.root),
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        notice = json.loads(out)
        self.assertTrue(notice["suppressed"])
        self.assertFalse(notice["allowed"])
        code, out = _run(
            ["check", "--level", "critical", "--workspace", str(self.root), "--json"]
        )
        self.assertEqual(code, 0, out)
        critical = json.loads(out)
        self.assertTrue(critical["allowed"])
        self.assertFalse(critical["suppressed"])
        code, out = _run(["status", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        status = json.loads(out)
        self.assertTrue(status["enabled"])
        self.assertIn("physical_alarms_note", status)
        code, out = _run(["sources", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sources"])
        code, out = _run(["disable", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["enabled"])

    def test_no_network_imports(self) -> None:
        source = Path(__file__).resolve().parents[1] / "offgrid" / "field_quiet.py"
        text = source.read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib"):
            self.assertNotIn(needle, text)


if __name__ == "__main__":
    unittest.main()
