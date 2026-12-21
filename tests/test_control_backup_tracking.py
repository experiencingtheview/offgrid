"""Tests for Command Center backup snapshots, diffs and verification."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid.command_backup import (
    BackupError,
    create_backup,
    diff_snapshots,
    snapshot_state,
    verify_backup,
)
from offgrid.control_backup_schedule import BackupSchedule, ScheduleError

PASSPHRASE = "correct horse battery"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class BackupTrackingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-backup-track-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir()
        write(self.root / ".offgrid" / "command-center" / "profile.json", '{"completed":true}\n')
        write(self.root / "offgrid-library" / "notes" / "water.md", "# Water\nBoil it.\n")
        write(self.root / "offgrid-library" / "manuals" / "solar.txt", "Solar panel notes\n")
        write(self.root / "projects" / "garden" / "plan.txt", "Plant beans.\n")
        # Things that must never be in a snapshot.
        write(self.root / ".offgrid" / "command-center" / "hub-access.json", "secret\n")
        write(self.root / "projects" / "garden" / "secrets.json", "secret\n")
        write(self.root / "models" / "big.gguf", "model bytes\n")
        write(self.root / "offgrid-library" / "notes" / "draft.part", "partial\n")
        write(self.root / ".offgrid" / "command-center" / "profile.json.part", "partial\n")

    def names(self, snapshot: dict) -> list[str]:
        return [f"{item['section']}:{item['path']}" for item in snapshot["entries"]]

    def test_snapshot_is_stable_and_excludes_secrets_and_models(self) -> None:
        first = snapshot_state(self.root)
        second = snapshot_state(self.root)
        self.assertTrue(first["ok"])
        self.assertEqual(first["digest"], second["digest"])
        self.assertEqual(first["files"], 4)
        self.assertEqual(first["sections"]["state"], 1)
        self.assertEqual(first["sections"]["library"], 2)
        self.assertEqual(first["sections"]["projects"], 1)
        names = self.names(first)
        self.assertIn("state:profile.json", names)
        self.assertIn("library:notes/water.md", names)
        self.assertIn("library:manuals/solar.txt", names)
        self.assertIn("projects:garden/plan.txt", names)
        joined = " ".join(names)
        self.assertNotIn("secret", joined)
        self.assertNotIn("hub-access", joined)
        self.assertNotIn("models", joined)
        self.assertNotIn(".part", joined)
        self.assertEqual(first["bytes"], sum(item["size"] for item in first["entries"]))

    def test_empty_workspace_snapshot_is_ok(self) -> None:
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        snap = snapshot_state(empty)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["files"], 0)
        self.assertEqual(snap["bytes"], 0)
        self.assertEqual(snap["entries"], [])
        self.assertEqual(len(snap["digest"]), 64)

    def test_diff_reports_added_modified_and_removed(self) -> None:
        before = snapshot_state(self.root)
        write(self.root / "offgrid-library" / "notes" / "water.md", "# Water\nFilter it.\n")
        write(self.root / "projects" / "garden" / "new.txt", "New file.\n")
        (self.root / "projects" / "garden" / "plan.txt").unlink()
        after = snapshot_state(self.root)
        diff = diff_snapshots(before, after)
        self.assertTrue(diff["known"])
        self.assertTrue(diff["changed"])
        self.assertEqual(diff["modified"], ["library:notes/water.md"])
        self.assertEqual(diff["added"], ["projects:garden/new.txt"])
        self.assertEqual(diff["removed"], ["projects:garden/plan.txt"])
        self.assertEqual(diff["total_changes"], 3)
        clean = diff_snapshots(after, after)
        self.assertFalse(clean["changed"])
        self.assertEqual(clean["total_changes"], 0)

    def test_missing_or_malformed_snapshots_are_safe(self) -> None:
        current = snapshot_state(self.root)
        first = diff_snapshots(None, current)
        self.assertTrue(first["changed"])
        self.assertEqual(len(first["added"]), current["files"])
        self.assertFalse(first["known"])
        malformed = diff_snapshots({"entries": "bad"}, current)
        self.assertTrue(malformed["ok"])
        self.assertFalse(malformed["known"])
        self.assertFalse(malformed["changed"])
        self.assertEqual(malformed["total_changes"], 0)
        current_bad = diff_snapshots(current, {})
        self.assertFalse(current_bad["known"])
        self.assertFalse(current_bad["changed"])

    def test_library_dir_override_selects_another_library(self) -> None:
        write(self.root / "other-lib" / "notes" / "other.md", "# Other\n")
        snap = snapshot_state(self.root, library_dir="other-lib")
        names = self.names(snap)
        self.assertIn("library:notes/other.md", names)
        self.assertNotIn("library:notes/water.md", names)
        escaped = snapshot_state(self.root, library_dir="../outside")
        self.assertNotIn("library:notes/other.md", self.names(escaped))

    def test_create_and_verify_backup(self) -> None:
        archive = Path(self.tmp.name) / "backup.ogcb"
        created = create_backup(self.root, archive, PASSPHRASE)
        self.assertEqual(created, archive)
        result = verify_backup(archive, PASSPHRASE)
        self.assertTrue(result["ok"])
        self.assertTrue(result["verified"])
        self.assertEqual(result["files"], 4)
        self.assertEqual(result["bytes"], snapshot_state(self.root)["bytes"])
        self.assertEqual(result["sections"]["state"], 1)
        self.assertEqual(result["sections"]["library"], 2)
        self.assertEqual(len(result["manifest_digest"]), 64)
        self.assertIn("verified", result["message"].lower())

    def test_verify_backup_rejects_wrong_passphrase_and_damage(self) -> None:
        archive = Path(self.tmp.name) / "backup.ogcb"
        create_backup(self.root, archive, PASSPHRASE)
        with self.assertRaises(BackupError) as raised:
            verify_backup(archive, "wrong passphrase here")
        self.assertIn("passphrase", str(raised.exception).lower())
        self.assertNotIn(PASSPHRASE, str(raised.exception))
        raw = bytearray(archive.read_bytes())
        raw[len(raw) // 2] ^= 0x01
        damaged = Path(self.tmp.name) / "damaged.ogcb"
        damaged.write_bytes(bytes(raw))
        with self.assertRaises(BackupError):
            verify_backup(damaged, PASSPHRASE)


class ScheduleDrillTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-schedule-drill-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.folder = self.base / "scheduled"
        write(self.root / "projects" / "garden" / "plan.txt", "Plant beans.\n")
        write(
            self.root / ".offgrid" / "command-center" / "profile.json",
            '{"completed":true}\n',
        )
        self.schedule = BackupSchedule(self.root, clock=lambda: 1_700_000_000.0)

    def configure(self, **extra):
        body = {
            "enabled": True,
            "folder": str(self.folder),
            "interval_days": 7,
            "keep_last": 3,
        }
        body.update(extra)
        return self.schedule.configure(body)

    @staticmethod
    def creator(root: Path):
        def create(path, passphrase, overwrite=False):
            return create_backup(root, path, passphrase, overwrite=overwrite)

        return create

    def test_drill_defaults_off_and_configure_validates_boolean(self) -> None:
        status = self.configure()
        self.assertFalse(status["drill"])
        self.assertEqual(status["last_drill"], {})
        self.assertEqual(status["last_drill_at"], "")
        self.assertIsNone(status["last_drill_ok"])
        with self.assertRaises(ScheduleError):
            self.configure(drill="yes")
        state = json.loads(
            (
                self.root / ".offgrid" / "command-center" / "backup-schedule.json"
            ).read_text(encoding="utf-8")
        )
        self.assertFalse(state["drill"])

    def test_legacy_schedule_without_drill_field_still_loads(self) -> None:
        self.configure()
        path = self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw.pop("drill", None)
        raw.pop("last_drill", None)
        path.write_text(json.dumps(raw), encoding="utf-8")
        status = self.schedule.status()
        self.assertFalse(status["drill"])
        self.assertEqual(status["last_drill"], {})
        self.assertIsNone(status["last_drill_ok"])

    def test_enabled_drill_runs_and_persists_bounded_summary(self) -> None:
        self.configure(drill=True)
        calls = []

        def driller(archive, passphrase, **kwargs):
            calls.append((Path(archive), passphrase, kwargs))
            return {
                "ok": True,
                "files": 2,
                "bytes": 42,
                "checks": {
                    "decrypt": {"ok": True, "detail": "fine"},
                    "cleanup": {"ok": True, "detail": "removed\nnow"},
                },
                "errors": [],
                "temp_dir": "/tmp/should-not-persist",
            }

        result = self.schedule.run(
            PASSPHRASE, self.creator(self.root), driller=driller
        )

        self.assertTrue(result["ok"], result)
        archive = Path(result["path"])
        self.assertTrue(archive.is_file())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], archive)
        self.assertEqual(calls[0][1], PASSPHRASE)
        self.assertEqual(calls[0][2], {"workspace_root": self.root, "keep": False})
        drill = result["drill"]
        self.assertTrue(drill["ok"])
        self.assertEqual(drill["files"], 2)
        self.assertEqual(drill["bytes"], 42)
        self.assertEqual(drill["backup_name"], archive.name)
        self.assertEqual(drill["errors"], [])
        self.assertTrue(drill["checks"]["decrypt"]["ok"])
        self.assertEqual(drill["checks"]["cleanup"]["detail"], "removed now")
        self.assertNotIn("temp_dir", drill)
        self.assertTrue(drill["at"])
        schedule_status = result["schedule"]
        self.assertTrue(schedule_status["drill"])
        self.assertEqual(schedule_status["last_drill_ok"], True)
        self.assertEqual(schedule_status["last_drill_name"], archive.name)
        self.assertEqual(schedule_status["last_drill_at"], drill["at"])
        self.assertEqual(schedule_status["last_drill"]["files"], 2)
        stored = (
            self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        ).read_text(encoding="utf-8")
        self.assertNotIn(PASSPHRASE, stored)
        self.assertNotIn(PASSPHRASE, json.dumps(result))

        # Reconfiguring another setting on the same folder keeps the setting
        # and the latest drill result.
        kept = self.configure(keep_last=2)
        self.assertTrue(kept["drill"])
        self.assertEqual(kept["last_drill_ok"], True)
        self.assertEqual(kept["last_drill_name"], archive.name)

    def test_disabled_drill_is_skipped_and_reports_none(self) -> None:
        self.configure(drill=False)

        def driller(*_args, **_kwargs):
            raise AssertionError("driller must not run when drill is off")

        result = self.schedule.run(
            PASSPHRASE, self.creator(self.root), driller=driller
        )
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["drill"])
        self.assertIsNone(result["schedule"]["last_drill_ok"])
        self.assertTrue(Path(result["path"]).is_file())

    def test_failed_drill_discards_new_backup_and_records_failure(self) -> None:
        self.configure(drill=True)

        def driller(archive, passphrase, **kwargs):
            return {
                "ok": False,
                "files": 2,
                "bytes": 42,
                "checks": {
                    "hashes": {"ok": False, "detail": "SHA-256 mismatch"},
                },
                "errors": ["restored hash mismatch", "second failure"],
            }

        with self.assertRaises(ScheduleError) as raised:
            self.schedule.run(
                PASSPHRASE, self.creator(self.root), driller=driller
            )
        self.assertIn("restore drill", str(raised.exception))
        self.assertIn("restored hash mismatch", str(raised.exception))
        self.assertEqual(list(self.folder.glob("offgrid-backup-*.ocb")), [])
        status = self.schedule.status()
        self.assertTrue(status["drill"])
        self.assertEqual(status["last_drill_ok"], False)
        self.assertEqual(status["last_drill"]["errors"][0], "restored hash mismatch")
        self.assertFalse(status["last_drill"]["checks"]["hashes"]["ok"])
        self.assertEqual(status["backup_count"], 0)
        self.assertEqual(status["last_backup_at"], "")
        stored = (
            self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        ).read_text(encoding="utf-8")
        self.assertNotIn(PASSPHRASE, stored)

    def test_failed_drill_discards_backup_when_summary_write_fails(self) -> None:
        self.configure(drill=True)

        def driller(*_args, **_kwargs):
            return {"ok": False, "errors": ["restored hash mismatch"]}

        with mock.patch.object(
            self.schedule,
            "_note_drill",
            side_effect=ScheduleError("the backup schedule could not be saved"),
        ):
            with self.assertRaises(ScheduleError):
                self.schedule.run(
                    PASSPHRASE, self.creator(self.root), driller=driller
                )
        self.assertEqual(list(self.folder.glob("offgrid-backup-*.ocb")), [])

    def test_drill_exception_is_reported_without_passphrase(self) -> None:
        self.configure(drill=True)

        def driller(*_args, **_kwargs):
            raise RuntimeError("drill broke with " + PASSPHRASE)

        with self.assertRaises(ScheduleError) as raised:
            self.schedule.run(
                PASSPHRASE, self.creator(self.root), driller=driller
            )
        self.assertNotIn(PASSPHRASE, str(raised.exception))
        self.assertIn("drill broke", str(raised.exception))
        self.assertEqual(list(self.folder.glob("offgrid-backup-*.ocb")), [])
        stored = (
            self.root / ".offgrid" / "command-center" / "backup-schedule.json"
        ).read_text(encoding="utf-8")
        self.assertNotIn(PASSPHRASE, stored)

    def test_real_restore_drill_runs_when_enabled(self) -> None:
        self.configure(drill=True)
        result = self.schedule.run(PASSPHRASE, self.creator(self.root))
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["drill"]["ok"], result)
        self.assertEqual(result["drill"]["files"], 2)
        self.assertTrue(result["drill"]["checks"]["hashes"]["ok"])
        self.assertTrue(result["drill"]["checks"]["cleanup"]["ok"])
        self.assertTrue(Path(result["path"]).is_file())

    def test_changing_folder_clears_previous_drill_result(self) -> None:
        self.configure(drill=True)
        first = self.schedule.run(
            PASSPHRASE,
            self.creator(self.root),
            driller=lambda *_a, **_k: {"ok": True, "files": 2, "bytes": 10},
        )
        self.assertTrue(first["drill"]["ok"])
        other = self.base / "other-scheduled"
        status = self.schedule.configure(
            {
                "enabled": True,
                "folder": str(other),
                "interval_days": 7,
                "keep_last": 3,
            }
        )
        self.assertTrue(status["drill"])
        self.assertEqual(status["last_drill"], {})
        self.assertIsNone(status["last_drill_ok"])


if __name__ == "__main__":
    unittest.main()
