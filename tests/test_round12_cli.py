"""End-to-end CLI checks for the ten round twelve commands."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import cli


class Round12CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_priority_commands_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("elder-fall-watch", "configure", "Elder Pat", "--consent", "--interval-hours", "12", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("elder-fall-watch", "configure", "Elder Pat", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("elder-fall-watch", "check-in", "--at", "2026-12-21T10:00:00Z", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("elder-fall-watch", "watch", "--as-of", "2026-12-22T20:00:00Z", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["level"], "missed_check_in")
            self.assertTrue(report["alert_recorded"])
            code, out = self.run_cli("elder-fall-watch", "event", "fall", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["event"]["kind"], "fall")
            code, out = self.run_cli("elder-fall-watch", "resolve", "event-1", "--resolution", "Checked by neighbor, safe", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("elder-fall-watch", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Elder Fall Watch", out)
            code, out = self.run_cli("elder-fall-watch", "revoke", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("elder-fall-watch", "event", "fall", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("consent was revoked", out)

            code, out = self.run_cli("microgrid-fairness", "new", "Camp", "--rule", "shares", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("microgrid-fairness", "add-member", "Sam", "--share", "2", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("microgrid-fairness", "add-member", "Joe", "--share", "1", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("microgrid-fairness", "record", "2026-12", "--produced-kwh", "90", "--usage", "Sam=80,Joe=80", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            month = json.loads(out)["month"]
            self.assertEqual(month["allocated_kwh"], 90.0)
            self.assertEqual(month["members"][0]["allocated_kwh"], 60.0)
            code, out = self.run_cli("microgrid-fairness", "statement", "2026-12", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Sam", out)
            code, out = self.run_cli("microgrid-fairness", "new", "Second", "--rule", "equal", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("microgrid-fairness", "statement", "2026-12", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("microgrid-fairness", "use", "grid-1", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("microgrid-fairness", "statement", "2026-12", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("microgrid-fairness", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("annual-audit", "start", "--year", "2026", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("annual-audit", "done", "backup_test", "--note", "Restored to test folder", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("annual-audit", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["progress"]["done"], 1)

    def test_tools_commands_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("dust-storm", "configure", "Home", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("dust-storm", "record", "--visibility-mi", "0.8", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["evaluation"]["level"], "warning")
            code, out = self.run_cli("dust-storm", "watch", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue(json.loads(out)["alert_recorded"])
            code, out = self.run_cli("dust-storm", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("seed-vault", "add-lot", "Beans", "beans", "--quantity", "10", "--shareable", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("seed-vault", "test", "lot-1", "--germinated", "8", "--tested", "10", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("80%", out)
            code, out = self.run_cli("seed-vault", "withdraw", "lot-1", "--quantity", "2", "--for-sharing", "--rule-checked-on", "2026-12-21", "--rule-source", "https://example.gov/rules", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("seed-vault", "withdraw", "lot-1", "--quantity", "2", "--for-sharing", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("seed-vault", "list", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("rainwater-quality", "assess", "--roof", "metal", "--lab-verified", "--first-flush", "--turbidity", "0.5", "--ph", "7.2", "--lead", "2", "--nitrate", "2", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("ADVISORY_ONLY_GET_HEALTH_DEPARTMENT_ADVICE", out)
            self.assertIn("Potable certified: no", out)
            code, out = self.run_cli("rainwater-quality", "history", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("workshop-air", "assess", "welding", "--enclosed", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP_DO_NOT_START", out)
            code, out = self.run_cli("workshop-air", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("fishing-foraging", "check-rules", "Creek", "--source-url", "https://example.gov/rules", "--checked-on", "2026-12-21", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("fishing-foraging", "log", "fish", "trout", "Creek", "--harvested-on", "2026-12-21", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("fishing-foraging", "log", "foraging", "berries", "Creek", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("fishing-foraging", "log", "foraging", "berries", "Creek", "--confident-id", "--harvested-on", "2026-12-21", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("fishing-foraging", "list", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("vehicle-escape", "plan", "flat_tire", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("vehicle-escape", "plan", "flat_tire", "--safety-ack", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("JACK_AND_STANDS_ONLY", out)
            code, out = self.run_cli("vehicle-escape", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("story-lesson", "draft", "Shop fire", "We had a fire in the shop. We called for help and stayed out.", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("story-lesson", "review", "lesson-1", "--reviewer", "Sam", "--notes", "Checked", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("story-lesson", "revise", "lesson-1", "We had a fire in the shop. We called for help and stayed outside.", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("NEEDS_SAFETY_REVIEW", out)
            code, out = self.run_cli("story-lesson", "review", "lesson-1", "--reviewer", "Sam", "--approve", "--safety-card-ack", "--notes", "Safety card reviewed with the story", "--workspace", ws)
            self.assertEqual(code, 0, out)
            outfile = Path(ws) / "lesson.md"
            code, out = self.run_cli("story-lesson", "export", "lesson-1", str(outfile), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue(outfile.is_file())
            code, out = self.run_cli("story-lesson", "export", "lesson-1", str(outfile), "--workspace", ws)
            self.assertEqual(code, 1, out)

    def test_missing_workspace_returns_clean_error(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = str(Path(temp) / "does-not-exist")
            for argv in (
                ("elder-fall-watch", "status"),
                ("microgrid-fairness", "status"),
                ("annual-audit", "status"),
                ("dust-storm", "status"),
                ("seed-vault", "list"),
                ("rainwater-quality", "status"),
                ("workshop-air", "status"),
                ("fishing-foraging", "status"),
                ("vehicle-escape", "status"),
                ("story-lesson", "status"),
            ):
                with self.subTest(command=argv[0]):
                    code, out = self.run_cli(*argv, "--workspace", missing, "--json")
                    self.assertEqual(code, 1, out)
                    self.assertFalse(json.loads(out)["ok"])
                    self.assertIn("workspace does not exist", json.loads(out)["error"])


if __name__ == "__main__":
    unittest.main()
