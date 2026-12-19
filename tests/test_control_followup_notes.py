"""Tests for private note-edit undo and on-disk note drafts."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid.config import Config
from offgrid.control_drafts import (
    MAX_DRAFT_BYTES,
    MAX_DRAFT_ITEMS,
    MAX_UNDO_ITEMS,
    NEW_NOTE_DRAFT_KEY,
    NoteDraftError,
    NoteDraftStore,
    NoteUndoStore,
)
from offgrid.control_sections import ControlLibrary, LibraryError

STATE_DIR = Path(".offgrid") / "command-center"


class TempRoot(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-note-followup-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def make_section(self) -> ControlLibrary:
        return ControlLibrary(self.root, Config(workspace=str(self.root)))


class NoteUndoTests(TempRoot):
    def test_update_keeps_previous_note_and_undo_restores_it(self) -> None:
        section = self.make_section()
        saved = section.save_text(
            "Water Safety", "Boil water.\nFilter first.", tags=["field"]
        )
        path = saved["path"]
        updated = section.update_note(
            path,
            title="Water Safety",
            text="Filter, then boil.",
            tags=["field", "clean"],
            expected_version=section.read_note(path)["version"],
        )
        self.assertTrue(updated["ok"])
        self.assertTrue(updated["undo_available"])
        self.assertEqual(updated["text"], "Filter, then boil.")

        info = section.get_note_undo(path)
        self.assertTrue(info["available"])
        self.assertEqual(info["path"], path)
        self.assertEqual(info["previous_path"], path)
        self.assertEqual(info["previous_title"], "Water Safety")
        self.assertEqual(info["current_version"], updated["version"])
        self.assertEqual(info["previous_preview"], "Boil water. Filter first.")
        self.assertFalse(info["conflict"])
        self.assertTrue(info["saved_at"])

        restored = section.undo_note_update(
            path, expected_version=updated["version"]
        )
        self.assertTrue(restored["ok"])
        self.assertTrue(restored["undone"])
        self.assertEqual(restored["restored_from"], path)
        self.assertEqual(restored["path"], path)
        self.assertEqual(restored["title"], "Water Safety")
        self.assertEqual(restored["text"], "Boil water.\nFilter first.")
        self.assertEqual(restored["tags"], ["field"])
        self.assertEqual(section.read_note(path)["text"], "Boil water.\nFilter first.")

        self.assertFalse(section.get_note_undo(path)["available"])
        with self.assertRaises(LibraryError) as caught:
            section.undo_note_update(path)
        self.assertIn("no saved edit", str(caught.exception))

    def test_undo_restores_renamed_note_to_previous_path(self) -> None:
        section = self.make_section()
        saved = section.save_text("Water Safety", "Boil water.", tags=["field"])
        old_path = saved["path"]
        renamed = section.update_note(old_path, title="Clean Water", text="Boil and filter.")
        new_path = renamed["path"]
        self.assertEqual(new_path, "notes/clean-water.md")
        self.assertFalse((self.root / "offgrid-library" / old_path).exists())

        info = section.get_note_undo(new_path)
        self.assertTrue(info["available"])
        self.assertEqual(info["previous_path"], old_path)
        self.assertEqual(info["previous_title"], "Water Safety")
        self.assertFalse(info["conflict"])

        restored = section.undo_note_update(
            new_path, expected_version=renamed["version"]
        )
        self.assertEqual(restored["path"], old_path)
        self.assertEqual(restored["restored_from"], new_path)
        self.assertEqual(restored["title"], "Water Safety")
        self.assertEqual(restored["text"], "Boil water.")
        self.assertFalse((self.root / "offgrid-library" / new_path).exists())
        self.assertEqual(section.read_note(old_path)["title"], "Water Safety")
        indexed = [item["path"] for item in section.library.downloaded()]
        self.assertIn(old_path, indexed)
        self.assertNotIn(new_path, indexed)

    def test_undo_after_rename_reports_conflict_and_retries_safely(self) -> None:
        section = self.make_section()
        saved = section.save_text("Water Safety", "Boil water.")
        old_path = saved["path"]
        renamed = section.update_note(old_path, title="Clean Water")
        new_path = renamed["path"]
        # Another note now takes the old filename.
        section.save_text("Water Safety", "A different note.")
        info = section.get_note_undo(new_path)
        self.assertTrue(info["available"])
        self.assertTrue(info["conflict"])
        with self.assertRaises(LibraryError) as caught:
            section.undo_note_update(new_path, expected_version=renamed["version"])
        self.assertIn("already exists", str(caught.exception))
        # The failed undo keeps the current note and the undo record.
        self.assertEqual(section.read_note(new_path)["title"], "Clean Water")
        self.assertTrue(section.get_note_undo(new_path)["available"])

        section.delete_note(old_path, confirm=True)
        restored = section.undo_note_update(
            new_path, expected_version=renamed["version"]
        )
        self.assertEqual(restored["path"], old_path)
        self.assertEqual(restored["text"], "Boil water.")

    def test_undo_checks_current_and_expected_versions(self) -> None:
        section = self.make_section()
        saved = section.save_text("Versioned", "First")
        path = saved["path"]
        updated = section.update_note(path, text="Second")
        version = updated["version"]

        with self.assertRaises(LibraryError) as caught:
            section.undo_note_update(path, expected_version="stale-version")
        self.assertIn("changed since it was opened", str(caught.exception))
        self.assertEqual(section.read_note(path)["text"], "Second")
        self.assertTrue(section.get_note_undo(path)["available"])

        for bad_version in (42, "x" * 129, ["v"]):
            with self.subTest(bad_version=bad_version), self.assertRaises(LibraryError) as caught:
                section.undo_note_update(path, expected_version=bad_version)
            self.assertIn("not valid", str(caught.exception))

        # An outside edit makes the saved undo unsafe to apply.
        target = self.root / "offgrid-library" / path
        target.write_text(
            target.read_text(encoding="utf-8") + "\nOutside edit.\n",
            encoding="utf-8",
        )
        with self.assertRaises(LibraryError) as caught:
            section.undo_note_update(path)
        self.assertIn("changed again", str(caught.exception))
        self.assertIn("Outside edit.", section.read_note(path)["text"])
        self.assertTrue(section.get_note_undo(path)["available"])

    def test_undo_errors_for_missing_note_and_missing_record(self) -> None:
        section = self.make_section()
        section.save_text("Fresh", "No edit yet")
        self.assertFalse(section.get_note_undo("notes/fresh.md")["available"])
        with self.assertRaises(LibraryError):
            section.undo_note_update("notes/fresh.md")
        with self.assertRaises(LibraryError):
            section.undo_note_update("notes/missing.md")
        for bad in ("../outside.md", 42, ""):
            with self.subTest(bad=bad), self.assertRaises(LibraryError):
                section.get_note_undo(bad)

    def test_second_edit_replaces_undo_with_immediate_previous_state(self) -> None:
        section = self.make_section()
        saved = section.save_text("Steps", "zero")
        path = saved["path"]
        section.update_note(path, text="one")
        second = section.update_note(path, text="two")
        info = section.get_note_undo(path)
        self.assertTrue(info["available"])
        self.assertEqual(info["previous_preview"], "one")
        restored = section.undo_note_update(path, expected_version=second["version"])
        self.assertEqual(restored["text"], "one")
        self.assertFalse(section.get_note_undo(path)["available"])
        with self.assertRaises(LibraryError):
            section.undo_note_update(path)

    def test_undo_store_is_bounded_and_drops_oldest_paths(self) -> None:
        section = self.make_section()
        paths = []
        for index in range(MAX_UNDO_ITEMS + 3):
            saved = section.save_text(f"Note {index}", "first")
            section.update_note(saved["path"], text="second")
            paths.append(saved["path"])
        store = NoteUndoStore(self.root)
        listed = store.list()
        self.assertEqual(len(listed), MAX_UNDO_ITEMS)
        self.assertEqual(listed[0]["current_path"], paths[-1])
        self.assertFalse(section.get_note_undo(paths[0])["available"])
        self.assertFalse(section.get_note_undo(paths[2])["available"])
        self.assertTrue(section.get_note_undo(paths[3])["available"])
        self.assertTrue(section.get_note_undo(paths[-1])["available"])

    def test_undo_is_not_blocked_by_too_small_store_limit(self) -> None:
        section = self.make_section()
        saved = section.save_text("Limited", "first")
        with mock.patch.object(NoteUndoStore, "MAX_BYTES", 64):
            updated = section.update_note(saved["path"], text="second")
        self.assertTrue(updated["ok"])
        self.assertFalse(updated["undo_available"])
        self.assertEqual(section.read_note(saved["path"])["text"], "second")
        self.assertFalse(section.get_note_undo(saved["path"])["available"])

    def test_damaged_undo_file_is_empty_and_repaired_by_next_save(self) -> None:
        section = self.make_section()
        saved = section.save_text("Damaged", "first")
        first = section.update_note(saved["path"], text="second")
        undo_file = self.root / STATE_DIR / "note-undo.json"
        self.assertTrue(undo_file.is_file())
        undo_file.write_text("{not json", encoding="utf-8")
        self.assertFalse(section.get_note_undo(saved["path"])["available"])
        with self.assertRaises(LibraryError):
            section.undo_note_update(saved["path"], expected_version=first["version"])
        repaired = section.update_note(saved["path"], text="third")
        self.assertTrue(repaired["undo_available"])
        self.assertEqual(section.get_note_undo(saved["path"])["previous_preview"], "second")
        raw = json.loads(undo_file.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertEqual(len(raw["items"]), 1)

    def test_undo_file_permissions_and_link_refusal(self) -> None:
        section = self.make_section()
        saved = section.save_text("Private", "first")
        section.update_note(saved["path"], text="second")
        undo_file = self.root / STATE_DIR / "note-undo.json"
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(undo_file.stat().st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE((self.root / ".offgrid").stat().st_mode), 0o700
            )
        outside = self.root / "outside-undo.json"
        outside.write_text("keep", encoding="utf-8")
        backup = self.root / "undo-backup.json"
        backup.write_bytes(undo_file.read_bytes())
        undo_file.unlink()
        try:
            os.symlink(outside, undo_file)
        except (OSError, NotImplementedError):
            undo_file.write_bytes(backup.read_bytes())
            self.skipTest("symbolic links are not available here")
        try:
            self.assertFalse(section.get_note_undo(saved["path"])["available"])
            # The note edit still succeeds; only the undo is skipped.
            updated = section.update_note(saved["path"], text="third")
            self.assertTrue(updated["ok"])
            self.assertFalse(updated["undo_available"])
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep")
        finally:
            try:
                undo_file.unlink()
            except OSError:
                pass
            undo_file.write_bytes(backup.read_bytes())


class NoteDraftTests(TempRoot):
    def test_drafts_save_load_list_and_persist_across_sections(self) -> None:
        section = self.make_section()
        new_draft = section.save_note_draft(
            NEW_NOTE_DRAFT_KEY,
            "  New field note  ",
            "Line one\r\nLine two\rLine three",
            ["field", "Field", "two words"],
        )
        self.assertTrue(new_draft["ok"])
        self.assertEqual(new_draft["key"], "new")
        self.assertEqual(new_draft["path"], "new")
        self.assertEqual(new_draft["title"], "New field note")
        self.assertEqual(new_draft["text"], "Line one\nLine two\nLine three")
        self.assertEqual(new_draft["tags"], ["field", "two words"])
        self.assertEqual(new_draft["bytes"], len(new_draft["text"].encode("utf-8")))
        self.assertTrue(new_draft["updated_at"])

        note_draft = section.save_note_draft(
            "notes/water.md",
            "Water",
            "Filter, then boil.",
            "field, water",
        )
        self.assertEqual(note_draft["key"], "notes/water.md")
        self.assertEqual(note_draft["tags"], ["field", "water"])
        # A draft never creates or edits the note itself.
        self.assertFalse((self.root / "offgrid-library" / "notes" / "water.md").exists())

        drafts = section.list_note_drafts()
        self.assertEqual(
            [item["key"] for item in drafts], ["notes/water.md", NEW_NOTE_DRAFT_KEY]
        )
        for summary in drafts:
            self.assertNotIn("text", summary)
            self.assertEqual(
                set(summary),
                {"key", "path", "title", "tags", "updated_at", "bytes", "preview"},
            )
        self.assertEqual(drafts[0]["preview"], "Filter, then boil.")
        self.assertEqual(drafts[1]["preview"], "Line one Line two Line three")

        full = section.get_note_draft("notes/water.md")
        self.assertEqual(full["text"], "Filter, then boil.")
        self.assertEqual(section.get_note_draft("notes/missing.md"), None)

        # A fresh section instance reads the same private state file.
        reloaded = self.make_section()
        self.assertEqual(reloaded.list_note_drafts(), drafts)
        self.assertEqual(reloaded.get_note_draft("new")["text"], "Line one\nLine two\nLine three")

        updated = reloaded.save_note_draft(
            "notes/water.md", "Water updated", "Boil for one minute.", []
        )
        self.assertEqual(updated["text"], "Boil for one minute.")
        self.assertEqual(len(reloaded.list_note_drafts()), 2)
        self.assertEqual(reloaded.get_note_draft("notes/water.md")["title"], "Water updated")

        deleted = reloaded.delete_note_draft("notes/water.md")
        self.assertEqual(
            deleted, {"ok": True, "key": "notes/water.md", "deleted": True}
        )
        self.assertEqual(reloaded.get_note_draft("notes/water.md"), None)
        self.assertEqual(
            reloaded.delete_note_draft("notes/water.md"),
            {"ok": True, "key": "notes/water.md", "deleted": False},
        )
        self.assertEqual(len(reloaded.list_note_drafts()), 1)

    def test_draft_validation_and_limits(self) -> None:
        section = self.make_section()
        empty = section.save_note_draft("new", "", "", [])
        self.assertEqual(empty["title"], "")
        self.assertEqual(empty["text"], "")
        self.assertEqual(empty["bytes"], 0)

        long_title = section.save_note_draft("new", "T" * 120, "body")
        self.assertEqual(len(long_title["title"]), 80)
        cleaned = section.save_note_draft(
            "notes/clean.md", "Line\x00Break\x07Title", "ok", ["  tag  ", "TAG"]
        )
        self.assertNotIn("\x00", cleaned["title"])
        self.assertNotIn("\x07", cleaned["title"])
        self.assertEqual(cleaned["tags"], ["tag"])

        biggest = section.save_note_draft("notes/big.md", "Big", "x" * 500_000)
        self.assertEqual(biggest["bytes"], 500_000)

        bad_cases = (
            ("../outside.md", "t", "x", []),
            ("notes/../outside.md", "t", "x", []),
            ("notes/sub/note.md", "t", "x", []),
            ("other/note.md", "t", "x", []),
            ("notes/.hidden.md", "t", "x", []),
            ("notes\\note.md", "t", "x", []),
            ("notes/note.txt", "t", "x", []),
            ("", "t", "x", []),
            (42, "t", "x", []),
            ("new", 42, "x", []),
            ("new", "t", 42, []),
            ("new", "t", "x" * 500_001, []),
            ("new", "t", "x", 42),
            ("new", "t", "x", [1]),
            ("new", "t", "x", ["x" * 33]),
            ("new", "t", "x", [f"tag{index}" for index in range(13)]),
        )
        for key, title, text, tags in bad_cases:
            with self.subTest(key=key, title=title, tags=tags), self.assertRaises(LibraryError):
                section.save_note_draft(key, title, text, tags)
        for bad in ("../outside.md", 42, ""):
            with self.subTest(bad=bad), self.assertRaises(LibraryError):
                section.get_note_draft(bad)
            with self.subTest(bad=bad), self.assertRaises(LibraryError):
                section.delete_note_draft(bad)

    def test_drafts_are_bounded_by_item_count(self) -> None:
        section = self.make_section()
        for index in range(MAX_DRAFT_ITEMS + 5):
            section.save_note_draft(f"notes/draft-{index}.md", f"Draft {index}", "text")
        listed = section.list_note_drafts()
        self.assertEqual(len(listed), MAX_DRAFT_ITEMS)
        self.assertEqual(listed[0]["key"], f"notes/draft-{MAX_DRAFT_ITEMS + 4}.md")
        self.assertIsNone(section.get_note_draft("notes/draft-0.md"))
        self.assertIsNone(section.get_note_draft("notes/draft-4.md"))
        self.assertIsNotNone(section.get_note_draft("notes/draft-5.md"))

    def test_draft_store_enforces_byte_cap_and_reports_oversize(self) -> None:
        section = self.make_section()
        with mock.patch.object(NoteDraftStore, "MAX_BYTES", 600):
            first = section.save_note_draft("notes/one.md", "One", "a" * 200)
            self.assertTrue(first["ok"])
            second = section.save_note_draft("notes/two.md", "Two", "b" * 200)
            self.assertTrue(second["ok"])
            keys = [item["key"] for item in section.list_note_drafts()]
            self.assertEqual(keys, ["notes/two.md"])
            with self.assertRaises(LibraryError):
                section.save_note_draft("notes/three.md", "Three", "c" * 700)
            store = NoteDraftStore(self.root)
            with mock.patch.object(NoteDraftStore, "MAX_BYTES", 100):
                with self.assertRaises(NoteDraftError):
                    store.save("notes/four.md", "Four", "d" * 300)
            self.assertIsNotNone(section.get_note_draft("notes/two.md"))

    def test_draft_file_permissions_corruption_and_link_refusal(self) -> None:
        section = self.make_section()
        section.save_note_draft("new", "Draft", "local text")
        draft_file = self.root / STATE_DIR / "note-drafts.json"
        self.assertTrue(draft_file.is_file())
        self.assertLessEqual(draft_file.stat().st_size, MAX_DRAFT_BYTES)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(draft_file.stat().st_mode), 0o600)

        draft_file.write_text("not json at all", encoding="utf-8")
        self.assertEqual(section.list_note_drafts(), [])
        self.assertIsNone(section.get_note_draft("new"))
        repaired = section.save_note_draft("new", "Draft", "fresh")
        self.assertTrue(repaired["ok"])
        self.assertEqual(section.get_note_draft("new")["text"], "fresh")

        outside = self.root / "outside-drafts.json"
        outside.write_text("keep", encoding="utf-8")
        backup = self.root / "drafts-backup.json"
        backup.write_bytes(draft_file.read_bytes())
        draft_file.unlink()
        try:
            os.symlink(outside, draft_file)
        except (OSError, NotImplementedError):
            draft_file.write_bytes(backup.read_bytes())
            self.skipTest("symbolic links are not available here")
        try:
            self.assertEqual(section.list_note_drafts(), [])
            self.assertIsNone(section.get_note_draft("new"))
            with self.assertRaises(LibraryError):
                section.save_note_draft("new", "Draft", "blocked")
            with self.assertRaises(LibraryError):
                section.delete_note_draft("new")
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep")
        finally:
            try:
                draft_file.unlink()
            except OSError:
                pass
            draft_file.write_bytes(backup.read_bytes())


if __name__ == "__main__":
    unittest.main()
