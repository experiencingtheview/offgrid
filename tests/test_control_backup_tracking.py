"""Tests for Command Center backup snapshots, diffs and verification."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from offgrid.command_backup import (
    BackupError,
    create_backup,
    diff_snapshots,
    snapshot_state,
    verify_backup,
)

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


if __name__ == "__main__":
    unittest.main()
