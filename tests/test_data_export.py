"""Data export gives the user their data in open formats and leaves secrets out."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import data_export
from offgrid.config import Config


class ExportTests(unittest.TestCase):
    def _workspace(self, root: Path) -> Path:
        data = root / "rv-hub" / "data"
        data.mkdir(parents=True)
        sample = {
            "at": "2026-01-01T12:00:00.000Z",
            "simulated": False,
            "batteryPct": 82,
            "solarW": 140,
            "loadW": 300,
            "freshPct": 65,
            "greyPct": 20,
            "blackPct": 15,
            "cabinF": 70,
            "bedroomF": 68,
            "garageF": 60,
            "outsideF": 45,
            "batteryTempF": 72,
        }
        (data / "history.json").write_text(json.dumps({"version": 1, "simulated": False, "samples": [sample]}))
        (data / "state.json").write_text(json.dumps({"simulated": False, "power": {"batteryPct": 82}}))
        (root / "notes").mkdir()
        (root / "notes" / "trip.md").write_text("# Trip plan\nWater first.\n")
        (root / ".offgrid" / "teach" / "classes").mkdir(parents=True)
        (root / ".offgrid" / "teach" / "classes" / "sunday-class.json").write_text('{"class_name":"Sunday class","students":{}}')
        (root / ".offgrid" / "explainer").mkdir(parents=True)
        (root / ".offgrid" / "explainer" / "records.jsonl").write_text('{"key":"fresh-low","title":"Fresh water low"}\n')
        (root / ".offgrid" / "learning.json").write_text('{"xp": 10}')
        (root / ".offgrid" / "maintenance").mkdir(parents=True)
        (root / ".offgrid" / "maintenance" / "state.json").write_text('{"schema":1,"tasks":{}}')
        return root

    def test_export_includes_open_formats_and_explains_itself(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = self._workspace(Path(temp) / "ws")
            config = Config(api_key="TOP-SECRET-KEY", model="qwen2.5-coder-0.5b", workspace=str(workspace))
            result = data_export.export_user_data(workspace, config)
            out = Path(result["export_dir"])
            self.assertTrue(result["ok"])
            self.assertTrue((out / "README.md").is_file())
            self.assertTrue((out / "sensor-history.csv").is_file())
            self.assertTrue((out / "sensor-history.json").is_file())
            self.assertTrue((out / "sensor-state.json").is_file())
            self.assertTrue((out / "notes" / "notes" / "trip.md").is_file())
            self.assertTrue((out / "progress" / "learning.json").is_file())
            self.assertTrue((out / "progress" / "teach" / "sunday-class.json").is_file())
            self.assertTrue((out / "progress" / "explainer-records.jsonl").is_file())
            self.assertTrue((out / "settings" / "settings.json").is_file())
            self.assertTrue((out / "settings" / "settings.md").is_file())
            with (out / "sensor-history.csv").open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["batteryPct"], "82")
            self.assertEqual(rows[0]["freshPct"], "65")
            readme = (out / "README.md").read_text()
            self.assertIn("What is included", readme)
            self.assertIn("What is NOT included", readme)
            self.assertIn("No account is needed", readme)
            self.assertIn("did not change or delete", readme)
            settings = json.loads((out / "settings" / "settings.json").read_text())
            self.assertNotIn("api_key", settings)
            self.assertIn("api_key", result["sections"]["settings"]["excluded_secret_fields"])
            # No secret value is in any exported file.
            for path in out.rglob("*"):
                if path.is_file():
                    self.assertNotIn(b"TOP-SECRET-KEY", path.read_bytes())
            self.assertTrue(data_export.verify_export(out)["ok"])

    def test_export_never_overwrites_and_verify_detects_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = self._workspace(Path(temp) / "ws")
            config = Config(workspace=str(workspace))
            target = Path(temp) / "my-export"
            data_export.export_user_data(workspace, config, output_dir=target)
            with self.assertRaises(data_export.ExportError):
                data_export.export_user_data(workspace, config, output_dir=target)
            (target / "notes" / "notes" / "trip.md").write_text("changed\n")
            report = data_export.verify_export(target)
            self.assertFalse(report["ok"])
            self.assertEqual(len(report["mismatched"]), 1)

    def test_empty_workspace_still_exports_plain_data(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            result = data_export.export_user_data(workspace, Config(workspace=temp))
            out = Path(result["export_dir"])
            self.assertTrue((out / "README.md").is_file())
            self.assertTrue((out / "sensor-history.csv").is_file())
            self.assertTrue(data_export.verify_export(out)["ok"])
            text = "\n".join(data_export.format_export(result))
            self.assertIn("Formats: open CSV, JSON, and Markdown", text)


if __name__ == "__main__":
    unittest.main()
