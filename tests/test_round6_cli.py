"""End-to-end smoke for the round six CLI commands."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import cli


class Round6CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_priority_two_five_eight_and_rest_through_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("safety-card", "show", "propane", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)

            code, out = self.run_cli("kit-graduation", "start", "--owner", "Tester", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("kit-graduation", "complete", "security-check", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("kit-graduation", "graduate", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("Cannot graduate yet", out)

            code, out = self.run_cli(
                "scavenger-route", "add", "County reuse area", "--kind", "transfer_station", "--town", "Town",
                "--legal-basis", "public_reuse_area", "--rules", "Ask staff first.", "--rules-checked",
                "--lat", "46.0", "--lon", "-122.0", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("scavenger-route", "passport-add", "--source", "County reuse area", "--item", "Pallets", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("kit-graduation", "complete", "salvage-passport", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("scavenger-route", "plan", "46.0,-122.0", "--month", "5", "--mpg", "20", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Fuel estimate:", out)
            code, out = self.run_cli("scavenger-route", "map", str(Path(temp) / "route.html"), "--start", "46.0,-122.0", "--month", "5", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue((Path(temp) / "route.html").is_file())
            # The CLI map must not overwrite.
            code, out = self.run_cli("scavenger-route", "map", str(Path(temp) / "route.html"), "--workspace", ws)
            self.assertEqual(code, 1, out)

            code, out = self.run_cli(
                "rig-twin", "add", "Fridge", "Cooling unit", "--source", "scavenged", "--installed", "2025-01-01",
                "--life-months", "60", "--service-months", "12", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("rig-twin", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["parts"][0]["source"], "scavenged")

            bag_dir = str(Path(temp) / "bag")
            code, out = self.run_cli("doctor-bag", "build", bag_dir, "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("doctor-bag", "verify", bag_dir, "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("doctor-bag", "run", bag_dir, "--check-dir", ws, "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Read-only check", out)

            code, out = self.run_cli("neighborhood-watch", "enable", "North ridge", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("Explicit consent", out)
            code, out = self.run_cli("neighborhood-watch", "enable", "North ridge", "--consent", "--workspace", ws)
            self.assertEqual(code, 0, out)
            alerts_file = Path(temp) / "alerts.json"
            alerts_file.write_text(json.dumps([{"key": "motion", "severity": "warning", "at": "2026-01-01T10:00:00Z"}]), encoding="utf-8")
            code, out = self.run_cli("neighborhood-watch", "record", "--alerts-file", str(alerts_file), "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("neighborhood-watch", "bulletin", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            bulletin = json.loads(out)
            self.assertFalse(bulletin["contains_camera_data"])
            code, out = self.run_cli("neighborhood-watch", "disable", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("fuel-prophet", "add-tank", "Propane", "--capacity", "20", "--unit", "lb", "--reserve", "4", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("fuel-prophet", "reading", "propane", "18", "--at", "2026-01-01T00:00:00Z", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("fuel-prophet", "reading", "propane", "16", "--at", "2026-01-03T00:00:00Z", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("fuel-prophet", "estimate", "propane", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Best town run:", out)

            code, out = self.run_cli("apprentice-exchange", "add-member", "Ana", "--role", "learner", "--skills", "first aid", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("apprentice-exchange", "add-member", "Ben", "--role", "mentor", "--skills", "first aid", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("apprentice-exchange", "offer", "ana", "ben", "--skills", "first aid", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("OFFGRID APPRENTICE", out)
            code, out = self.run_cli("apprentice-exchange", "accept", "pair-1", "--mentor", "ben", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("apprentice-exchange", "plan", "pair-1", "--topics", "scavenging-safe-salvage", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "apprentice-exchange", "sign-off", "pair-1", "--skill", "first aid", "--safety-card", "rainwater",
                "--mentor-confirmed", "--learner-confirmed", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "apprentice-exchange", "swap", "pair-1", "--teacher", "ana", "--learner", "ben", "--skill", "water",
                "--hours", "1", "--mentor-confirmed", "--learner-confirmed", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("apprentice-exchange", "credits", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("taught 1.0 h", out)

            code, out = self.run_cli("blackout-radio", "enable", "--consent", "--station", "Ridge Radio", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("blackout-radio", "outage", "on", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("blackout-radio", "add-item", "roads", "Main street", "open", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("blackout-radio", "bulletin", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("BLACKOUT BULLETIN", out)
            self.assertIn("ROADS: Main street open", out)

            code, out = self.run_cli(
                "water-harvest", "--roof-length", "10", "--roof-width", "10", "--roof-unit", "m",
                "--rainfall", "100", "--rainfall-unit", "mm", "--events", "1", "--runoff", "1",
                "--filter-eff", "1", "--first-flush", "0", "--daily-use", "100", "--volume-unit", "L",
                "--tank-size", "2000", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("Annual harvest estimate: 120000.0 L", out)

            code, out = self.run_cli(
                "legacy", "configure", "--owner-name", "Sam", "--trusted-contact", "Pat", "--data-recipient", "Pat",
                "--backup-location", "safe", "--passphrase-location", "sealed envelope", "--workspace", ws,
            )
            self.assertEqual(code, 1, out)
            self.assertIn("--i-am-the-owner", out)
            code, out = self.run_cli(
                "legacy", "configure", "--owner-name", "Sam", "--trusted-contact", "Pat", "--data-recipient", "Pat",
                "--backup-location", "safe", "--passphrase-location", "sealed envelope", "--i-am-the-owner", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("legacy", "add-story", "--title", "The lake", "--body", "We camped by the lake.", "--i-am-the-owner", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("legacy", "show", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("legacy", "show", "--for-trusted-person", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Legacy handover for Sam", out)
            code, out = self.run_cli("legacy", "export", str(Path(temp) / "handover"), "--i-am-the-owner", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue((Path(temp) / "handover" / "HANDOVER.md").is_file())


if __name__ == "__main__":
    unittest.main()
