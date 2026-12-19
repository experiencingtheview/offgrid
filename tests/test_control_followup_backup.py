"""Focused tests for shared backup snapshot caps and mixed restore previews."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from offgrid.command_backup import (
    MAX_SNAPSHOT_ENTRIES,
    create_backup,
    diff_snapshots,
    preview_restore,
    snapshot_entry_page,
    snapshot_metadata,
    snapshot_state,
)

PASSPHRASE = "correct horse battery"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class SnapshotCapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-followup-backup-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_snapshot_caps_stored_entries_but_counts_all_files(self) -> None:
        root = self.base / "many-files"
        project = root / "projects" / "many"
        project.mkdir(parents=True)
        total = MAX_SNAPSHOT_ENTRIES + 3
        for index in range(total):
            (project / f"file-{index:04d}.txt").write_text("ab", encoding="utf-8")

        snapshot = snapshot_state(root)
        self.assertTrue(snapshot["ok"])
        self.assertEqual(snapshot["files"], total)
        self.assertEqual(snapshot["bytes"], total * 2)
        self.assertEqual(snapshot["sections"]["projects"], total)
        self.assertEqual(snapshot["entry_limit"], MAX_SNAPSHOT_ENTRIES)
        self.assertTrue(snapshot["truncated"])
        self.assertEqual(len(snapshot["entries"]), MAX_SNAPSHOT_ENTRIES)
        self.assertEqual(
            snapshot["entries"][0]["path"], "many/file-0000.txt"
        )
        self.assertEqual(
            snapshot["entries"][-1]["path"],
            f"many/file-{MAX_SNAPSHOT_ENTRIES - 1:04d}.txt",
        )
        self.assertEqual(snapshot["digest"], snapshot_state(root)["digest"])

        metadata = snapshot_metadata(snapshot)
        self.assertEqual(metadata["digest"], snapshot["digest"])
        self.assertEqual(metadata["files"], total)
        self.assertEqual(metadata["bytes"], total * 2)
        self.assertEqual(len(metadata["entries"]), MAX_SNAPSHOT_ENTRIES)
        self.assertTrue(metadata["truncated"])

        same = diff_snapshots(snapshot, snapshot_state(root))
        self.assertTrue(same["known"])
        self.assertFalse(same["changed"])
        self.assertFalse(same["truncated"])

        # Change a file past the stored entry page.  The digest must still
        # reveal the change even though the visible entry lists match.
        (project / f"file-{total - 1:04d}.txt").write_text("zz", encoding="utf-8")
        later = snapshot_state(root)
        self.assertNotEqual(snapshot["digest"], later["digest"])
        diff = diff_snapshots(snapshot, later)
        self.assertTrue(diff["changed"])
        self.assertFalse(diff["known"])
        self.assertTrue(diff["truncated"])
        self.assertEqual(diff["total_changes"], 0)

    def test_snapshot_metadata_handles_pages_and_bad_counts(self) -> None:
        entries = [
            {"section": "library", "path": f"notes/{index}.md", "size": 1}
            for index in range(4)
        ]
        page, truncated = snapshot_entry_page(entries, limit=2)
        self.assertEqual([item["path"] for item in page], ["notes/0.md", "notes/1.md"])
        self.assertTrue(truncated)
        self.assertEqual(len(entries), 4)
        page[0]["path"] = "changed"
        self.assertEqual(entries[0]["path"], "notes/0.md")
        self.assertEqual(snapshot_entry_page("bad"), ([], False))
        self.assertEqual(len(snapshot_entry_page(entries, limit=0)[0]), len(entries))

        stored = snapshot_metadata(
            {
                "digest": "a" * 64,
                "entries": [entries[0], "bad", entries[1]],
                "files": "bad",
                "bytes": {},
                "truncated": True,
            }
        )
        self.assertEqual(stored["files"], 2)
        self.assertEqual(stored["bytes"], 0)
        self.assertEqual(len(stored["entries"]), 2)
        self.assertTrue(stored["truncated"])
        self.assertEqual(snapshot_metadata(None), {})

    def test_small_snapshot_is_not_marked_truncated(self) -> None:
        root = self.base / "small"
        write(root / ".offgrid" / "command-center" / "profile.json", "{}\n")
        snapshot = snapshot_state(root)
        self.assertFalse(snapshot["truncated"])
        self.assertEqual(snapshot["files"], 1)
        self.assertEqual(len(snapshot["entries"]), 1)
        metadata = snapshot_metadata(snapshot)
        self.assertFalse(metadata["truncated"])
        self.assertEqual(metadata["files"], 1)


class MixedRestorePreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-followup-preview-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / "source"
        write(
            self.source / ".offgrid" / "command-center" / "profile.json",
            '{"completed": true}\n',
        )
        write(self.source / "projects" / "app" / "main.py", "print('new')\n")
        write(self.source / ".offgrid" / "guides" / "solar.md", "# Solar\n")
        write(
            self.source / "offgrid-library" / "notes" / "water.md",
            "# Water\nBoil it.\n",
        )
        self.archive = self.base / "backup.ogcb"
        create_backup(self.source, self.archive, PASSPHRASE)
        self.all_targets = {
            ".offgrid/command-center/profile.json",
            "projects/app/main.py",
            ".offgrid/guides/solar.md",
            "offgrid-library/notes/water.md",
        }

    def test_preview_new_destination_lists_new_files(self) -> None:
        destination = self.base / "fresh"
        preview = preview_restore(self.archive, destination, PASSPHRASE)
        self.assertFalse(destination.exists())
        self.assertEqual(preview["files"], len(self.all_targets))
        self.assertEqual(preview["conflicts"], [])
        self.assertEqual(preview["existing_files"], [])
        self.assertEqual(set(preview["new_files"]), self.all_targets)
        self.assertEqual(preview["existing_file_count"], 0)
        self.assertEqual(preview["new_file_count"], len(self.all_targets))
        self.assertFalse(preview["mixed"])
        self.assertFalse(preview["needs_replace"])
        self.assertTrue(preview["can_restore"])
        self.assertTrue(all(item["action"] == "create" for item in preview["entries"]))
        for key in (
            "schema",
            "created_at",
            "files",
            "total_bytes",
            "sections",
            "destination",
            "library",
            "entries",
            "conflicts",
            "needs_replace",
            "can_restore",
        ):
            self.assertIn(key, preview)
        self.assertEqual(set(preview["new_files"]), {
            item["target"] for item in preview["entries"]
        })

    def test_preview_mixed_destination_lists_replaced_and_new_files(self) -> None:
        destination = self.base / "mixed"
        existing_target = destination / "projects" / "app" / "main.py"
        write(existing_target, "print('old')\n")
        write(destination / "unrelated.txt", "keep me\n")

        for replace in (False, True):
            with self.subTest(replace=replace):
                preview = preview_restore(
                    self.archive, destination, PASSPHRASE, replace=replace
                )
                self.assertEqual(preview["existing_files"], ["projects/app/main.py"])
                self.assertEqual(preview["conflicts"], preview["existing_files"])
                self.assertEqual(
                    set(preview["new_files"]), self.all_targets - {"projects/app/main.py"}
                )
                self.assertEqual(preview["existing_file_count"], 1)
                self.assertEqual(
                    preview["new_file_count"], len(self.all_targets) - 1
                )
                self.assertTrue(preview["mixed"])
                self.assertTrue(preview["needs_replace"])
                self.assertEqual(preview["can_restore"], replace)
                actions = {
                    item["target"]: item["action"] for item in preview["entries"]
                }
                self.assertEqual(actions["projects/app/main.py"], "replace")
                self.assertTrue(
                    all(
                        action == "create"
                        for target, action in actions.items()
                        if target != "projects/app/main.py"
                    )
                )
                self.assertEqual(
                    existing_target.read_text(encoding="utf-8"), "print('old')\n"
                )
                self.assertFalse(
                    (destination / ".offgrid" / "command-center" / "profile.json").exists()
                )
                self.assertEqual(
                    (destination / "unrelated.txt").read_text(encoding="utf-8"),
                    "keep me\n",
                )

    def test_preview_all_existing_destination_is_not_mixed(self) -> None:
        destination = self.base / "already-restored"
        from offgrid.command_backup import restore_backup

        restore_backup(self.archive, destination, PASSPHRASE)
        preview = preview_restore(
            self.archive, destination, PASSPHRASE, replace=True
        )
        self.assertEqual(set(preview["existing_files"]), self.all_targets)
        self.assertEqual(preview["new_files"], [])
        self.assertEqual(preview["new_file_count"], 0)
        self.assertFalse(preview["mixed"])
        self.assertTrue(preview["can_restore"])


if __name__ == "__main__":
    unittest.main()
