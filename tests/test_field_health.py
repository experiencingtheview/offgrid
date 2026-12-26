"""Tests for the honest 0-100 health score."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import field_health


def _write_devices(root: Path, values: dict, **extra) -> None:
    directory = root / ".offgrid"
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "policy": extra.get("policy", "auto"),
        "devices": [
            {
                "name": "cabin",
                "adapter": "simulator",
                "values": values,
                "points": {
                    "battery": {"kind": "gauge", "unit": "%"},
                    "door": {"kind": "binary_sensor"},
                },
            }
        ],
    }
    (directory / "devices.json").write_text(json.dumps(payload), encoding="utf-8")


class HealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_empty_workspace_is_honest_about_unknowns(self) -> None:
        report = field_health.health_report(self.root, now=1_800_000_000.0)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["backups"]["status"], "unknown")
        self.assertEqual(checks["sensors"]["status"], "unknown")
        self.assertEqual(checks["battery"]["status"], "unknown")
        self.assertEqual(checks["system"]["status"], "unknown")
        self.assertTrue(report["provisional"])
        self.assertEqual(report["unknown_count"], 4)
        self.assertLess(report["score"], 100)
        # Unknown inputs earn no points; the disk check earns its full or
        # partial points based on the machine's free space.
        self.assertEqual(
            report["score"],
            int(round(checks["disk"]["weight"] * checks["disk"]["points"])),
        )
        self.assertLessEqual(len(report["top_fixes"]), 3)
        self.assertIn("provisional", report["summary"])
        self.assertIn("Unknown never counts as a pass", field_health.format_health(report))

    def test_sensor_and_unknown_battery(self) -> None:
        _write_devices(self.root, {"battery": 80, "door": False})
        report = field_health.health_report(self.root, now=1_800_000_000.0)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["sensors"]["status"], "ok")
        self.assertEqual(checks["battery"]["status"], "unknown")
        self.assertIn("not enough history", checks["battery"]["detail"].lower())
        self.assertTrue(report["provisional"])

    def test_battery_trend_warns_and_fails_using_saved_samples(self) -> None:
        _write_devices(self.root, {"battery": 80, "door": False})
        day = 86400.0
        field_health.health_report(self.root, now=1_800_000_000.0)
        _write_devices(self.root, {"battery": 60, "door": False})
        report = field_health.health_report(self.root, now=1_800_000_000.0 + day)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["battery"]["status"], "warn")
        self.assertIn("down 20.0 points a day", checks["battery"]["detail"])

        _write_devices(self.root, {"battery": 5, "door": False})
        report = field_health.health_report(self.root, now=1_800_000_000.0 + 2 * day)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["battery"]["status"], "fail")
        fixes = " ".join(item["fix"] for item in report["top_fixes"])
        self.assertIn("Charge the battery", fixes)

    def test_failed_sensor_is_not_green(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir(parents=True)
        payload = {
            "policy": "auto",
            "devices": [
                {
                    "name": "cabin",
                    "adapter": "simulator",
                    "values": {},
                    "points": {"door": {"kind": "binary_sensor"}},
                }
            ],
        }
        (directory / "devices.json").write_text(json.dumps(payload), encoding="utf-8")
        report = field_health.health_report(self.root, now=1_800_000_000.0)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["sensors"]["status"], "fail")

    def test_system_check_uses_only_saved_test_results(self) -> None:
        _write_devices(self.root, {"battery": 80, "door": False})
        field_health.record_test_status(self.root, passed=20, failed=0)
        report = field_health.health_report(self.root, now=1_800_000_000.0)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["system"]["status"], "ok")
        field_health.record_test_status(self.root, passed=19, failed=1)
        report = field_health.health_report(self.root, now=1_800_000_000.0)
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(checks["system"]["status"], "fail")
        with self.assertRaises(field_health.HealthError):
            field_health.record_test_status(self.root, passed=0, failed=0)

    def test_backups_fresh_stale_and_old(self) -> None:
        now = 1_800_000_000.0
        folder = self.root / "backups"
        folder.mkdir()
        backup = folder / "offgrid-backup-20271215-120000.ocb"
        backup.write_bytes(b"x" * 10)
        schedule = self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        schedule.parent.mkdir(parents=True)
        schedule.write_text(
            json.dumps(
                {
                    "version": 1,
                    "enabled": True,
                    "folder": str(folder),
                    "interval_days": 7,
                    "keep_last": 3,
                    "last_backup_at": "2027-01-15T12:00:00Z",
                    "verifications": {backup.name: "2027-01-15T12:05:00Z"},
                }
            ),
            encoding="utf-8",
        )
        fresh = field_health.check_backups(self.root, now)
        self.assertIn(fresh["status"], ("ok", "warn"))
        stale = field_health.check_backups(self.root, now + 12 * 86400)
        self.assertEqual(stale["status"], "warn")
        old = field_health.check_backups(self.root, now + 20 * 86400)
        self.assertEqual(old["status"], "fail")

    def test_disk_thresholds(self) -> None:
        usage = shutil._ntuple_diskusage(1000 * 1024**3, 499 * 1024**3, 501 * 1024**3)
        with mock.patch("offgrid.field_health.shutil.disk_usage", return_value=usage):
            self.assertEqual(field_health.check_disk(self.root)["status"], "ok")
        usage = shutil._ntuple_diskusage(1000 * 1024**3, 950 * 1024**3, 4 * 1024**3)
        with mock.patch("offgrid.field_health.shutil.disk_usage", return_value=usage):
            self.assertEqual(field_health.check_disk(self.root)["status"], "warn")
        usage = shutil._ntuple_diskusage(1000 * 1024**3, 999 * 1024**3, 0.5 * 1024**3)
        with mock.patch("offgrid.field_health.shutil.disk_usage", return_value=usage):
            self.assertEqual(field_health.check_disk(self.root)["status"], "fail")

    def test_top_fixes_are_three_and_plain(self) -> None:
        _write_devices(self.root, {"battery": 80, "door": False})
        report = field_health.health_report(self.root, now=1_800_000_000.0)
        self.assertEqual(len(report["top_fixes"]), 3)
        for fix in report["top_fixes"]:
            self.assertTrue(fix["fix"])
            self.assertNotIn("None", fix["fix"])


if __name__ == "__main__":
    unittest.main()
