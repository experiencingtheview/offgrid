"""End-to-end CLI smoke tests for round sixteen."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import cli


class Round16CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_shutoff_map_and_family_plan_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("shutoff-map", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["readiness"], "not_ready")
            code, out = self.run_cli("shutoff-map", "record", "water", "Basement", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("shutoff-map", "record", "electric", "Porch panel", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("shutoff-map", "record", "gas", "--not-applicable", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("shutoff-map", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Shutoff map is ready", out)
            code, out = self.run_cli("shutoff-map", "card", str(Path(temp) / "shutoff.md"), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue((Path(temp) / "shutoff.md").is_file())
            code, out = self.run_cli("shutoff-map", "card", str(Path(temp) / "shutoff.md"), "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("refusing to overwrite", out)

            code, out = self.run_cli("family-plan", "start", "Home", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("--consent", out)
            code, out = self.run_cli("family-plan", "start", "Home", "--consent", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "member", "Sam", "555-0101", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "member", "Alex", "555-0102", "--role", "teen", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "contact", "Pat", "555-0199", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "meeting", "--near-home", "Library", "--outside-neighborhood", "Fairgrounds", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "checkin", "--plan", "Text Pat.", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["readiness"], "ready")
            code, out = self.run_cli("family-plan", "show", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Household emergency plan for Home", out)
            card_path = str(Path(temp) / "family.md")
            code, out = self.run_cli("family-plan", "card", card_path, "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "card", card_path, "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("family-plan", "revoke", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("family-plan", "show", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("disabled or revoked", out)
            code, out = self.run_cli("family-plan", "status", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            revoked = json.loads(out)
            self.assertFalse(revoked["enabled"])
            self.assertTrue(revoked["redacted"])
            self.assertIsNone(revoked["member_count"])
            self.assertEqual(revoked["household_name"], "")
            self.assertEqual(revoked["out_of_area_name"], "")
            self.assertEqual(revoked["checkin_plan"], "")
            self.assertNotIn("Pat", out)
            self.assertNotIn("555-0199", out)
            self.assertNotIn("Fairgrounds", out)
            self.assertNotIn("Text Pat", out)
            code, out = self.run_cli("family-plan", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Plan details are hidden", out)
            self.assertNotIn("Pat", out)

    def test_tow_wood_and_pantry_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            base = [
                "tow-plan", "check", "--vehicle-gvwr", "7000", "--vehicle-curb-weight", "5000",
                "--max-tow-rating", "7000", "--max-tongue-rating", "700", "--trailer-weight", "5500",
                "--tongue-weight", "600", "--cargo-weight", "700", "--vehicle-gcwr", "13000",
                "--trailer-gvwr", "6000", "--unit", "lb",
            ]
            code, out = self.run_cli(*base, "--json")
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "PASS")
            stop = list(base)
            stop[stop.index("--trailer-weight") + 1] = "7500"
            code, out = self.run_cli(*stop, "--json")
            self.assertEqual(code, 1, out)
            self.assertEqual(json.loads(out)["verdict"], "STOP")
            code, out = self.run_cli(*base, "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Tow plan: PASS", out)

            code, out = self.run_cli("wood-heat", "setup", "--appliance", "wood_stove", "--chimney", "masonry", "--clearances-confirmed", "--co-alarm", "--smoke-alarm", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("wood-heat", "sweep", "2026-12-20", "Ridge Chimney Co", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("wood-heat", "wood", "--moisture", "16", "--seasoned-months", "9", "--measured-on", "2026-12-20", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("wood-heat", "status", "--as-of", "2026-12-23", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "READY")
            code, out = self.run_cli("wood-heat", "checklist", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("seasonal checklist", out.lower())

            code, out = self.run_cli("pantry-rotation", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("NOT ready", out)
            code, out = self.run_cli("pantry-rotation", "household", "1", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("pantry-rotation", "add", "Stored water", "--category", "water", "--quantity", "14", "--unit", "gallons", "--best-by", "2028-06-01", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("pantry-rotation", "add", "Canned beans", "--category", "canned", "--quantity", "12", "--unit", "cans", "--best-by", "2028-06-01", "--target", "12", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("pantry-rotation", "status", "--as-of", "2026-12-23", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "READY")
            code, out = self.run_cli("pantry-rotation", "use", "item-2", "--quantity", "2", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Remaining: 10", out)
            code, out = self.run_cli("pantry-rotation", "status", "--as-of", "2026-12-23", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("CAUTION", out)
            code, out = self.run_cli("shutoff-map", "status", "--workspace", str(Path(temp) / "missing"))
            self.assertEqual(code, 1, out)


if __name__ == "__main__":
    unittest.main()
