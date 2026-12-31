"""Kit Graduation Day only passes when real checks pass."""

import tempfile
import unittest
from pathlib import Path

from offgrid import command_backup, kit_graduation, scavenger_route


class KitGraduationTests(unittest.TestCase):
    def _backup(self, workspace: Path) -> Path:
        guides = workspace / ".offgrid" / "guides"
        guides.mkdir(parents=True, exist_ok=True)
        (guides / "welcome.md").write_text("Welcome to the kit.\n", encoding="utf-8")
        backup = workspace / "kit.ogcb"
        command_backup.create_backup(workspace, backup, "correct horse battery staple", overwrite=False)
        return backup

    def test_flow_requires_all_three_real_checks(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            started = kit_graduation.start(workspace, owner="Tester")
            self.assertEqual(started["done_count"], 0)
            self.assertFalse(started["graduated"])
            with self.assertRaises(kit_graduation.GraduationError):
                kit_graduation.graduate(workspace)
            with self.assertRaises(kit_graduation.GraduationError):
                kit_graduation.complete(workspace, "salvage-passport")
            # Day 1 runs the real security report.
            day1 = kit_graduation.complete(workspace, "security-check")
            self.assertTrue(day1["ok"])
            self.assertGreaterEqual(day1["evidence"]["self_checks_passed"], 3)
            self.assertEqual(day1["evidence"]["mismatches"], 0)
            # Day 2 needs the real salvage passport.
            source = scavenger_route.add_source(
                workspace, "County reuse area", kind="transfer_station", town="Town",
                legal_basis="public_reuse_area", rules="Ask staff first.", rules_checked=True,
            )
            scavenger_route.add_passport_entry(workspace, source=source["id"], item="Oak pallet", safety_note="Gloves worn.")
            day2 = kit_graduation.complete(workspace, "salvage-passport")
            self.assertEqual(day2["evidence"]["passport_entries"], 1)
            # Day 3 needs a real restore drill.
            backup = self._backup(workspace)
            with self.assertRaises(kit_graduation.GraduationError):
                kit_graduation.complete(workspace, "backup-drill", backup=str(backup), passphrase="wrong")
            day3 = kit_graduation.complete(workspace, "backup-drill", backup=str(backup), passphrase="correct horse battery staple")
            self.assertTrue(day3["ok"])
            self.assertEqual(day3["evidence"]["headline"], "Your data is safe.")
            state_text = (workspace / ".offgrid/round6/kit_graduation.json").read_text()
            self.assertNotIn("correct horse battery staple", state_text)
            result = kit_graduation.graduate(workspace)
            self.assertTrue(result["graduated"])
            self.assertEqual(result["certificate"]["owner"], "Tester")
            self.assertEqual(len(result["certificate"]["first_week_days"]), 3)
            self.assertEqual(len(result["certificate"]["fingerprint"]), 16)
            # Completing again does not overwrite the record.
            again = kit_graduation.complete(workspace, "security-check")
            self.assertTrue(again["already_complete"])

    def test_lesson_references_stay_owned_by_learning_center(self):
        with tempfile.TemporaryDirectory() as temp:
            report = kit_graduation.start(temp)
            day2 = next(row for row in report["days"] if row["id"] == "salvage-passport")
            self.assertTrue(day2["lesson_refs"])
            self.assertTrue(all(item["available"] for item in day2["lesson_reference_status"]))
            self.assertIn("Learning Center", report["note"])
            text = "\n".join(kit_graduation.format_status(report))
            self.assertIn("Day 1 [TODO]", text)
            self.assertIn("security check", text.lower())

    def test_unknown_day_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(kit_graduation.GraduationError):
                kit_graduation.complete(temp, "nap-time")


if __name__ == "__main__":
    unittest.main()
