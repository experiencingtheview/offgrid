"""End-to-end CLI checks for the ten round ten commands."""

import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import cli


class Round10CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_priority_commands_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("river-watch", "configure", "Oak Creek", "Bridge mark", "--bankfull-cm", "80", "--danger-cm", "120", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("river-watch", "record", "90", "--observed-at", "2026-12-21T10:00:00Z", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("river-watch", "watch", "--as-of", "2026-12-21T10:30:00Z", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["level"], "warning")
            self.assertTrue(report["alert_recorded"])
            code, out = self.run_cli("river-watch", "history", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("reading-1", out)
            code, out = self.run_cli("river-watch", "record", "--workspace", ws)
            self.assertEqual(code, 1, out)

            code, out = self.run_cli("fermentation-coach", "plan", "low_acid_vegetable", "water_bath", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("UNSAFE_METHOD_REFUSED", out)
            code, out = self.run_cli("fermentation-coach", "log", "fruit", "water_bath", "--source-url", "https://nchfp.uga.edu/recipe", "--checked-on", "2026-12-21", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("batch-1", out)
            code, out = self.run_cli("fermentation-coach", "batches", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("batch-1", out)
            code, out = self.run_cli("fermentation-coach", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("nchfp.uga.edu", out)

            code, out = self.run_cli("elder-translator", "topics", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Wi-Fi", out)
            code, out = self.run_cli("elder-translator", "translate", "How do I use Wi-Fi?", "--speak", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Plain answer:", out)
            page = Path(ws) / "elder.html"
            code, out = self.run_cli("elder-translator", "page", "--output", str(page), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue(page.is_file())
            code, out = self.run_cli("elder-translator", "page", "--output", str(page), "--workspace", ws)
            self.assertEqual(code, 1, out)

    def test_tool_commands_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("solar-panel-doctor", "check", "--watts", "200", "--volts", "18", "--amps", "9", "--sun", "full", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("safety-ack", out)
            code, out = self.run_cli("solar-panel-doctor", "check", "--watts", "200", "--volts", "18", "--amps", "9", "--sun", "full", "--safety-ack", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["diagnosis"]["verdict"], "OK")
            code, out = self.run_cli("solar-panel-doctor", "history", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("pest-response", "list", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("mosquito", out)
            code, out = self.run_cli("pest-response", "identify", "--traits", "wings,bites,standing_water", "--where", "yard", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Mosquito", out)
            code, out = self.run_cli("pest-response", "respond", "wasp_hornet", "--breathing-trouble", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("EMERGENCY", out)

            code, out = self.run_cli("tool-library", "add-tool", "Table saw", "--category", "power", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("tool-library", "checkout", "tool-1", "Sam", "--workspace", ws)
            self.assertEqual(code, 1, out)
            today = datetime.now(timezone.utc).date()
            expires_on = (today + timedelta(days=365)).isoformat()
            due_on = (today + timedelta(days=3)).isoformat()
            code, out = self.run_cli("tool-library", "sign-off", "Sam", "tool-1", "--skill", "Uses guard", "--signed-by", "Zach", "--safety-card-ack", "--expires-on", expires_on, "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("tool-library", "checkout", "tool-1", "Sam", "--signoff-id", "signoff-1", "--due-on", due_on, "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("tool-library", "return", "tool-1", "--condition", "damaged", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("maintenance", out)
            code, out = self.run_cli("tool-library", "repair", "tool-1", "--note", "Blade replaced", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("tool-library", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("vehicle-seasons", "start", "--mode", "winter", "--vehicle", "van", "--pets", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("winter_pets", out)
            code, out = self.run_cli("vehicle-seasons", "done", "winter_kit", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("vehicle-seasons", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("1/", out)
            code, out = self.run_cli("vehicle-seasons", "plan", "--mode", "desert", "--vehicle", "truck", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("desert_flash_flood", out)

    def test_local_commands_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("memory-lane", "add-place", "Old porch", "--description", "Peas", "--lat", "40.1", "--lon", "-105.2", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("memory-lane", "add-story", "--place", "place-1", "--title", "Blue bowl", "--body", "We shelled peas here every summer.", "--told-by", "Grandma", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("memory-lane", "show", "Old porch", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Blue bowl", out)
            outfile = Path(ws) / "stories.md"
            code, out = self.run_cli("memory-lane", "export", str(outfile), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertNotIn("40.1", outfile.read_text(encoding="utf-8"))

            code, out = self.run_cli("solar-array-builder", "new", "Camp", "--max-voc", "100", "--max-amps", "20", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("solar-array-builder", "add-panel", "Old 100", "--watts", "100", "--vmp", "18", "--imp", "5.5", "--voc", "22", "--isc", "6", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("solar-array-builder", "build", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            design = json.loads(out)["design"]
            self.assertEqual(design["group_count"], 1)
            self.assertEqual(design["groups"][0]["cold_voc_estimate"], 27.5)
            code, out = self.run_cli("solar-array-builder", "show", "--workspace", ws)
            self.assertEqual(code, 0, out)

            code, out = self.run_cli("offgrid-census", "submit", "--household", "2", "--setting", "home", "--power", "solar", "--water", "well", "--connection", "offline", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("offgrid-census", "enable", "--consent", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("offgrid-census", "submit", "--household", "2", "--setting", "home", "--power", "solar", "--water", "well", "--connection", "offline", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("offgrid-census", "report", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["responses"], 1)
            code, out = self.run_cli("offgrid-census", "revoke", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("offgrid-census", "export", str(Path(ws) / "census.md"), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("OffGrid did not upload", (Path(ws) / "census.md").read_text(encoding="utf-8"))

    def test_missing_workspace_returns_clean_error(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = str(Path(temp) / "does-not-exist")
            for argv in (("river-watch", "status"), ("memory-lane", "status"), ("solar-array-builder", "list"), ("offgrid-census", "status")):
                code, out = self.run_cli(*argv, "--workspace", missing, "--json")
                self.assertEqual(code, 1, out)
                self.assertFalse(json.loads(out)["ok"])
                self.assertIn("workspace does not exist", json.loads(out)["error"])


if __name__ == "__main__":
    unittest.main()
