"""End-to-end CLI checks for the round fourteen commands."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import cli
from offgrid import evac_drills as ed


class Round14CliTests(unittest.TestCase):
    def test_help_lists_all_workshop_planner_actions(self):
        self.assertIn(
            "offgrid workshop-planner list|create|add-material|add-step|have|need|done|reopen|plan",
            cli.HELP,
        )

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_priority_three_and_six_and_all_other_round14_commands(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            ws = str(root / "ws")
            Path(ws).mkdir()

            # Priority 3: Vehicle Dwelling Stealth & Safety.
            code, out = self.run_cli(
                "vehicle-dwelling", "assess", "--cook-fuel", "propane", "--windows-sealed",
                "--location-type", "street", "--json", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["level"], "red")
            self.assertIn("STOP AND GET HELP", report["safety"][0]["stop_line"])
            code, out = self.run_cli("vehicle-dwelling", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Vehicle Dwelling", out)
            code, out = self.run_cli("vehicle-dwelling", "checklist", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Never sleep with a fuel-burning heater", out)

            # Priority 6: Flood & Fire Evacuation Drills.
            code, out = self.run_cli("evac-drills", "plan", "fire", "Mailbox at lane", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("evac-drills", "start", "fire", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("[alarm]", out)
            for step in ed.TEMPLATES["fire"]["steps"]:
                code, out = self.run_cli("evac-drills", "step", "drill-1", step["id"], "--workspace", ws)
                self.assertEqual(code, 0, out)
            code, out = self.run_cli("evac-drills", "complete", "drill-1", "--minutes", "3", "--notes", "All out", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("3.0", out)
            code, out = self.run_cli("evac-drills", "status", "--as-of", "2027-07-01", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            status = json.loads(out)
            self.assertTrue(all(row["due"] for row in status["drills"]))
            code, out = self.run_cli("evac-drills", "script", "flood", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)

            # 1: Solar Cooking Planner.
            code, out = self.run_cli(
                "solar-cooking", "--food", "poultry", "--cooker", "box", "--sun-hours", "6",
                "--measured-temp", "170", "--json", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            solar = json.loads(out)
            self.assertEqual(solar["verdict"], "SAFE_MINIMUM_REACHED")
            self.assertEqual(solar["target_f"], 165)
            code, out = self.run_cli("solar-cooking", "--food", "poultry", "--cooker", "box", "--sun-hours", "1", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("NOT_ENOUGH_SUN_TODAY", out)
            self.assertIn("STOP AND GET HELP", out)

            # 2: Community Mesh Health Map.
            code, out = self.run_cli("mesh-health-map", "enable", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("consent", out.lower())
            code, out = self.run_cli("mesh-health-map", "enable", "--consent", "--grid-degrees", "1.0", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "mesh-health-map", "record", "--lat", "46.123456", "--lon", "-122.987654",
                "--signal", "good", "--battery", "87", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("mesh-health-map", "bulletin", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            bulletin = json.loads(out)
            self.assertTrue(bulletin["blurred"])
            self.assertFalse(bulletin["contains_exact_locations"])
            bulletin_file = root / "bulletin.json"
            bulletin_file.write_text(json.dumps(bulletin), encoding="utf-8")
            code, out = self.run_cli("mesh-health-map", "receive", str(bulletin_file), "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("mesh-health-map", "map", str(root / "mesh.html"), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertNotIn("46.123456", (root / "mesh.html").read_text(encoding="utf-8"))
            code, out = self.run_cli("mesh-health-map", "map", str(root / "mesh.html"), "--workspace", ws)
            self.assertEqual(code, 1, out)

            # 4: Heritage Seed Story Keeper.
            code, out = self.run_cli(
                "seed-stories", "add", "Cherokee Purple", "Tomato", "--source", "Friend", "--year", "1998",
                "--story", "She carried these seeds in a jar.", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("seed-stories", "story", "cherokee-purple", "Drought year", "One plant lived and she saved its seed.", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("seed-stories", "note", "cherokee-purple", "2026", "Heavy fruit set.", "--outcome", "Saved seed", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("seed-stories", "card", "cherokee-purple", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("HERITAGE SEED CARD", out)
            self.assertIn("Sharing note", out)
            seed_file = root / "seed-cards.md"
            code, out = self.run_cli("seed-stories", "export", str(seed_file), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue(seed_file.is_file())

            # 5: Workshop Project Planner.
            code, out = self.run_cli("workshop-planner", "create", "Shelf", "--goal", "Keep pots off floor", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            project_id = json.loads(out)["project"]["id"]
            code, out = self.run_cli("workshop-planner", "add-material", project_id, "Shelf board", "--quantity", "2", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("workshop-planner", "add-material", project_id, "Bracket", "--source", "new", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("salvage first", out.lower())
            code, out = self.run_cli(
                "workshop-planner", "add-material", project_id, "Bracket", "--source", "new",
                "--why-new", "No safe salvaged bracket fits.", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("workshop-planner", "add-step", project_id, "Check board for rot", "--safety-card", "salvage", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("workshop-planner", "plan", project_id, "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Salvage-first material plan", out)
            self.assertIn("Why new: No safe salvaged bracket fits.", out)
            self.assertNotIn("$", out)

            # 7: Community Radio Station Kit.
            code, out = self.run_cli("radio-station-kit", "plan", "Ridge Radio", "--country", "US", "--regulator", "FCC", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "radio-station-kit", "law-check", "--source", "FCC LPFM", "--url", "https://www.fcc.gov/media/radio/lpfm",
                "--checked-on", "2026-12-01", "--notes", "Read current LPFM page", "--as-of", "2026-12-21", "--workspace", ws,
            )
            self.assertEqual(code, 1, out)
            code, out = self.run_cli(
                "radio-station-kit", "law-check", "--source", "FCC LPFM", "--url", "https://www.fcc.gov/media/radio/lpfm",
                "--checked-on", "2026-12-01", "--notes", "Read current LPFM page", "--confirmed-current",
                "--as-of", "2026-12-21", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("radio-station-kit", "licence", "licensed", "--reference", "LPFM-123", "--call-sign", "KRID", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("radio-station-kit", "status", "--as-of", "2026-12-21", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            radio = json.loads(out)
            self.assertTrue(radio["recorded_ready"])
            self.assertTrue(radio["not_legal_advice"])
            code, out = self.run_cli("radio-station-kit", "status", "--as-of", "2026-12-21", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP AND GET HELP", out)
            self.assertIn("not legal advice", out.lower())

            # 8: Water Rights & Rules Explainer.
            code, out = self.run_cli("water-rules", "topics", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("rainwater_harvesting", out)
            code, out = self.run_cli("water-rules", "explain", "greywater", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("not legal advice", out.lower())
            self.assertIn("How to check current law:", out)
            code, out = self.run_cli("water-rules", "plan", "--jurisdiction", "Example County", "--source-type", "rainwater_harvesting", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli(
                "water-rules", "record-check", "--source", "County water desk", "--url", "https://example.gov/water",
                "--checked-on", "2026-12-01", "--notes", "Checked current rules", "--confirmed-current",
                "--as-of", "2026-12-21", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("water-rules", "status", "--as-of", "2026-12-21", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            water = json.loads(out)
            self.assertTrue(water["ready_for_next_step"])
            self.assertIn("not legal advice", water["disclaimer"].lower())

            # 9: Scavenger's First Aid for Machines.
            code, out = self.run_cli("machine-first-aid", "triage", "fuel_smell", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("DO_NOT_USE", out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli(
                "machine-first-aid", "label", "Generator", "Taped fuel hose", "--hazards", "fuel",
                "--date", "2026-12-01", "--review-on", "2026-12-20", "--as-of", "2026-12-05",
                "--json", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            label = json.loads(out)["label"]
            self.assertEqual(label["risk"], "high")
            self.assertIn("TEMPORARY REPAIR - HIGH RISK", label["label_text"])
            code, out = self.run_cli("machine-first-aid", "check", "--as-of", "2026-12-21", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["counts"]["expired"], 1)
            code, out = self.run_cli("machine-first-aid", "retire", "repair-1", "--note", "Permanent hose fitted", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("machine-first-aid", "check", "--as-of", "2026-12-21", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("No active temporary-repair labels", out)

            # 10: Decade Archive.
            src = root / "archive-src"
            src.mkdir()
            (src / "letter.txt").write_text("A letter to keep.\n", encoding="utf-8")
            manifest = root / "archive-manifest.json"
            code, out = self.run_cli("decade-archive", "baseline", str(src), "--name", "Letters", "--output", str(manifest), "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue(manifest.is_file())
            code, out = self.run_cli("decade-archive", "verify", "archive-1", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Result: OK", out)
            (src / "letter.txt").write_text("Changed.\n", encoding="utf-8")
            code, out = self.run_cli("decade-archive", "verify", "archive-1", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("MISMATCH", out)
            code, out = self.run_cli(
                "decade-archive", "add-copy", "archive-1", "--location", "Off-site safe at sister's house",
                "--media", "usb", "--verified-on", "2026-12-03", "--as-of", "2026-12-21", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("decade-archive", "status", "--as-of", "2026-12-21", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Decade Archive preservation status", out)
            self.assertIn("Backup copies recorded: 1", out)

            # Updated shared safety-card command includes the new cards.
            code, out = self.run_cli("safety-card", "show", "solar_cooking", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("USDA FSIS", out)


if __name__ == "__main__":
    unittest.main()
