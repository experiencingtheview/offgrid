"""Doctor's Bag builds, verifies, and runs read-only checks offline."""

import json
import tempfile
import unittest
from pathlib import Path

from offgrid import doctor_bag


class DoctorBagTests(unittest.TestCase):
    def test_build_verify_and_run_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "offgrid-ws"
            (target / ".offgrid").mkdir(parents=True)
            (target / "README.md").write_text("demo", encoding="utf-8")
            bag = root / "bag"
            built = doctor_bag.build_bag(root, bag, label="Truck kit")
            self.assertTrue(built["ok"])
            self.assertFalse(built["ships_operating_system"])
            self.assertEqual(built["files"], ["README.md", "checksums.sha256", "doctor_bag.py", "manifest.json"])
            readme = (bag / "README.md").read_text(encoding="utf-8")
            self.assertIn("does not supply one", readme)
            self.assertIn("STOP AND GET HELP", readme)
            self.assertIn("read-only", readme.lower())
            report = doctor_bag.verify_bag(bag)
            self.assertTrue(report["ok"])
            self.assertEqual(report["listed_files"], 2)
            output = root / "report.txt"
            run = doctor_bag.run_diagnostics(bag, check_dir=target, output=output)
            self.assertTrue(run["ok"])
            self.assertTrue(run["read_only"])
            self.assertEqual(run["report"]["schema"], "offgrid.doctor-report/1")
            checks = {row["id"]: row for row in run["report"]["checks"]}
            self.assertEqual(checks["target_exists"]["status"], "ok")
            self.assertEqual(checks["offgrid_markers"]["status"], "ok")
            self.assertEqual(checks["backups"]["status"], "warn")
            self.assertEqual(checks["network"]["status"], "ok")
            self.assertTrue(output.is_file())
            self.assertIn("OffGrid Doctor's Bag report", output.read_text(encoding="utf-8"))
            # Running with a report output did not modify the bag itself.
            self.assertTrue(doctor_bag.verify_bag(bag)["ok"])

    def test_tampered_bag_fails_verification_and_run(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bag = root / "bag"
            doctor_bag.build_bag(root, bag)
            (bag / "doctor_bag.py").write_text("# changed\n", encoding="utf-8")
            report = doctor_bag.verify_bag(bag)
            self.assertFalse(report["ok"])
            self.assertEqual(report["mismatched"], ["doctor_bag.py"])
            with self.assertRaises(doctor_bag.DoctorBagError):
                doctor_bag.run_diagnostics(bag)

    def test_refuses_overwrite_and_missing_target(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bag = root / "bag"
            bag.mkdir()
            (bag / "keep.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(doctor_bag.DoctorBagError):
                doctor_bag.build_bag(root, bag)
            self.assertTrue((bag / "keep.txt").is_file())
            with self.assertRaises(doctor_bag.DoctorBagError):
                doctor_bag.verify_bag(root / "missing")

    def test_helper_reports_missing_folder_and_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bag = root / "bag"
            doctor_bag.build_bag(root, bag)
            run = doctor_bag.run_diagnostics(bag, check_dir=root / "nope")
            self.assertFalse(run["ok"])
            checks = {row["id"]: row for row in run["report"]["checks"]}
            self.assertEqual(checks["target_exists"]["status"], "fail")
            self.assertTrue(checks["target_exists"]["next_step"])
            self.assertEqual(run["returncode"], 1)


if __name__ == "__main__":
    unittest.main()
