"""End-to-end CLI tests for the ten round four local-first tools."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import cli


class Round4CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_salvage_passport_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli(
                "salvage-passport", "add", "Bench grinder", "--source", "Barn", "--use", "Shop",
                "--hazards", "electrical,rotating", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("DO_NOT_USE", out)
            self.assertIn("STOP AND GET HELP", out)
            for check in ("visual", "function"):
                code, out = self.run_cli(
                    "salvage-passport", "check", "item-1", check, "pass", "--by", "Sam", "--date", "2026-12-20", "--workspace", ws
                )
                self.assertEqual(code, 0, out)
            code, out = self.run_cli("salvage-passport", "check", "item-1", "safety", "pass", "--by", "Sam", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("DO_NOT_USE", out)
            code, out = self.run_cli(
                "salvage-passport", "check", "item-1", "safety", "pass", "--by", "A. Electric", "--qualified",
                "--date", "2026-12-21", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("READY", out)
            code, out = self.run_cli("salvage-passport", "list", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["counts"]["READY"], 1)
            card = str(Path(temp) / "passport.md")
            code, out = self.run_cli("salvage-passport", "card", "item-1", card, "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue(Path(card).is_file())
            code, out = self.run_cli("salvage-passport", "card", "item-1", card, "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("refusing to overwrite", out)

    def test_battery_and_rig_clearance_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli(
                "second-life-battery", "grade", "House battery", "--chemistry", "agm", "--nominal-v", "12",
                "--rated-ah", "100", "--measured-ah", "82", "--rested-v", "12.7", "--measured-on", "2026-12-20",
                "--json", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "GRADE_A")
            code, out = self.run_cli(
                "second-life-battery", "grade", "Bad pack", "--chemistry", "lifepo4", "--nominal-v", "12.8",
                "--rated-ah", "100", "--measured-ah", "90", "--condition", "swollen", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("DO_NOT_USE", out)
            code, out = self.run_cli("second-life-battery", "history", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("2 record(s)", out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli("second-life-battery", "show", "battery-1", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["record"]["label"], "House battery")

            code, out = self.run_cli(
                "rig-clearance", "rig", "--height-ft", "11.5", "--width-ft", "8.5", "--weight-lb", "14000",
                "--margin-in", "6", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "rig-clearance", "add", "Route 9 bridge", "Mile 12", "--height-ft", "12.5", "--width-ft", "9",
                "--weight-lb", "20000", "--source", "sign", "--checked-on", "2026-12-20", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("rig-clearance", "check", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "CLEAR")
            code, out = self.run_cli(
                "rig-clearance", "add", "Low bridge", "Mile 20", "--height-ft", "11.7", "--source", "sign",
                "--checked-on", "2026-12-20", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("rig-clearance", "check", "--route", "low", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP", out)
            code, out = self.run_cli("rig-clearance", "list", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["obstacle_count"], 2)
            code, out = self.run_cli("rig-clearance", "list", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)

    def test_caregiver_cli_consent_revoke_and_redaction(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("caregiver-checkin", "start", "Ruth", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("--consent", out)
            code, out = self.run_cli(
                "caregiver-checkin", "start", "Ruth", "--consent", "--interval-hours", "24", "--window-hours", "2",
                "--as-of", "2026-12-28T12:00:00", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli("caregiver-checkin", "contact", "Pat", "555-0100", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli(
                "caregiver-checkin", "log", "ok", "--note", "Private health detail", "--at", "2026-12-28T10:00:00",
                "--as-of", "2026-12-28T12:00:00", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "caregiver-checkin", "status", "--as-of", "2026-12-28T12:00:00", "--json", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["state"], "OK")
            self.assertEqual(report["next_due_at"], "2026-12-29T10:00:00Z")
            card = str(Path(temp) / "care.md")
            code, out = self.run_cli(
                "caregiver-checkin", "card", card, "--as-of", "2026-12-28T12:00:00", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", Path(card).read_text(encoding="utf-8"))
            code, out = self.run_cli("caregiver-checkin", "show", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Ruth", out)
            code, out = self.run_cli("caregiver-checkin", "revoke", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "caregiver-checkin", "status", "--as-of", "2026-12-28T12:00:00", "--json", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            revoked = json.loads(out)
            self.assertTrue(revoked["redacted"])
            self.assertNotIn("Ruth", out)
            self.assertNotIn("Pat", out)
            self.assertNotIn("555-0100", out)
            self.assertNotIn("Private health detail", out)
            code, out = self.run_cli("caregiver-checkin", "show", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("disabled or revoked", out)

    def test_solar_water_and_pantry_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli(
                "solar-shed", "add", "Fridge", "--watts", "60", "--hours", "8", "--priority", "critical", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli(
                "solar-shed", "add", "Water heater", "--watts", "1200", "--hours", "1", "--priority", "optional", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "solar-shed", "plan", "--battery-wh", "1000", "--soc", "80", "--reserve-soc", "30",
                "--solar-w", "0", "--sun-hours", "0", "--json", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["verdict"], "SHED")
            self.assertEqual(report["shed_order"][0]["name"], "Water heater")
            code, out = self.run_cli("solar-shed", "plan", "--json", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("--battery-wh", out)

            code, out = self.run_cli(
                "water-quality-log", "record", "Rain barrel", "--ph", "7.2", "--turbidity", "0.8", "--bacteria", "absent",
                "--on", "2026-12-20", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("IN_RANGE", out)
            code, out = self.run_cli(
                "water-quality-log", "record", "Well", "--bacteria", "present", "--on", "2026-12-20", "--json", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "STOP")
            code, out = self.run_cli("water-quality-log", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["stop_sources"], ["Well"])
            code, out = self.run_cli("water-quality-log", "history", "rain", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("1 reading(s)", out)

            code, out = self.run_cli("pantry-brain", "household", "2", "--pets", "1", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli(
                "pantry-brain", "add", "Stored water", "12", "gallons", "--category", "water", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "pantry-brain", "add", "Rice", "5", "lb", "--best-by", "2026-12-01", "--target", "4", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("pantry-brain", "use", "pantry-2", "1", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("4 remains", out)
            code, out = self.run_cli(
                "pantry-brain", "status", "--as-of", "2026-12-28T12:00:00", "--json", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["water"]["days"], 4.0)
            self.assertEqual(report["use_first"], "pantry-2")
            code, out = self.run_cli(
                "pantry-brain", "status", "--as-of", "2026-12-28T12:00:00", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            self.assertIn("Pantry Rotation Brain: CAUTION", out)

    def test_fire_quiet_and_barter_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("fire-ready", "status", "--as-of", "2026-12-28T12:00:00", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "NOT_READY")
            code, out = self.run_cli(
                "fire-ready", "setup", "--smoke-alarms", "--smoke-tested-on", "2026-12-20", "--co-alarm",
                "--co-tested-on", "2026-12-20", "--extinguisher", "--extinguisher-checked-on", "2026-12-01",
                "--two-ways-out", "--meeting-place", "Mailbox by the road", "--drill-on", "2026-11-15",
                "--as-of", "2026-12-28T12:00:00", "--json", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["status"]["verdict"], "READY")
            code, out = self.run_cli("fire-ready", "checklist", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)

            code, out = self.run_cli("quiet-guardian", "start", "--consent", "--label", "Site 12", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli(
                "quiet-guardian", "start", "--quiet-start", "22:00", "--quiet-end", "07:00", "--label", "Site 12",
                "--consent", "--as-of", "2026-12-28T12:00:00", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "quiet-guardian", "log", "--level", "medium", "--what", "Loud music", "--at", "2026-12-28T23:00:00",
                "--as-of", "2026-12-28T23:30:00", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "quiet-guardian", "status", "--as-of", "2026-12-28T23:30:00", "--json", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertTrue(report["in_quiet_hours"])
            self.assertEqual(report["recommendation"], "CALM_SCRIPT")
            code, out = self.run_cli("quiet-guardian", "script", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Calm reminder", out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli("quiet-guardian", "revoke", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("quiet-guardian", "script", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("Explicit consent", out)

            code, out = self.run_cli("barter-board", "start", "Ridge board", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("--consent", out)
            code, out = self.run_cli("barter-board", "start", "Ridge board", "--consent", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli(
                "barter-board", "add", "offer", "Hand tools", "--details", "Spanners", "--contact", "Site 12 porch",
                "--expires-on", "2027-01-31", "--as-of", "2026-12-28T12:00:00", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli(
                "barter-board", "add", "want", "Tools for repairs", "--contact", "Site 9",
                "--as-of", "2026-12-28T12:00:00", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("barter-board", "list", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["count"], 2)
            code, out = self.run_cli(
                "barter-board", "match", "--as-of", "2026-12-28T12:00:00", "--json", "--workspace", ws
            )
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["match_count"], 1)
            code, out = self.run_cli(
                "barter-board", "close", "listing-2", "--note", "Traded locally", "--as-of", "2026-12-28T12:00:00",
                "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("kept", out)
            code, out = self.run_cli("barter-board", "revoke", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("barter-board", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            revoked = json.loads(out)
            self.assertTrue(revoked["redacted"])
            self.assertNotIn("Ridge board", out)
            self.assertNotIn("Site 12 porch", out)
            code, out = self.run_cli("barter-board", "list", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("Explicit consent", out)


if __name__ == "__main__":
    unittest.main()
