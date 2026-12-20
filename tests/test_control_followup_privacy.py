"""Tests for the Command Center trash preview, cleanup and path-masking follow-ups."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from offgrid.control_cleanup import (
    CleanupError,
    cleanup_old_trash,
    cleanup_partial_downloads,
)
from offgrid.control_privacy import (
    build_storage_report,
    mask_private_text,
    privacy_report_text,
)
from offgrid.control_readiness import build_readiness_report, readiness_report_text
from offgrid.control_trash import (
    EXPIRING_SOON_SECONDS,
    MAX_PREVIEW_CHARS,
    RETENTION_DAYS,
    RETENTION_SECONDS,
    ControlTrash,
    TrashError,
)


class _Clock:
    def __init__(self, value: float = 1_700_000_000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


class TrashPreviewExpiryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-trash-followup-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True)
        self.clock = _Clock()
        self.trash = ControlTrash(self.root, clock=self.clock)

    def test_preview_is_kind_specific_bounded_and_secret_free(self) -> None:
        note = self.trash.add(
            "note",
            "Water notes",
            {
                "note": {
                    "text": "First line\nSecond line password=hunter2secret",
                    "tags": ["water"],
                }
            },
        )
        self.assertNotIn("payload", note)
        preview = note["preview"]
        self.assertEqual(preview["unit"], "lines")
        self.assertEqual(preview["count"], 2)
        self.assertEqual(preview["lines"], 2)
        self.assertGreater(preview["chars"], 10)
        self.assertIn("First line", preview["text"])
        self.assertNotIn("hunter2secret", preview["text"])
        self.assertTrue(note["expires_at"].endswith("Z"))
        self.assertEqual(note["expires_at"], "2023-12-14T22:13:20Z")
        self.assertFalse(note["expiring_soon"])

        chat = self.trash.add(
            "chat",
            "Saved chat",
            {
                "thread": {
                    "messages": [
                        {"role": "user", "content": "Hello there"},
                        {"role": "assistant", "content": "General Kenobi"},
                    ]
                }
            },
        )
        self.assertEqual(chat["preview"]["unit"], "messages")
        self.assertEqual(chat["preview"]["count"], 2)
        self.assertIn("user:", chat["preview"]["text"])
        self.assertIn("assistant:", chat["preview"]["text"])

        manual = self.trash.add(
            "manual",
            "Repair guide",
            {"manual": {"text": "line one\nline two\nline three", "truncated": True}},
        )
        self.assertEqual(manual["preview"]["unit"], "lines")
        self.assertEqual(manual["preview"]["count"], 3)
        self.assertTrue(manual["preview"]["truncated"])

        fetched = self.trash.preview(note["id"])
        self.assertEqual(fetched["preview"], preview)
        self.assertEqual(fetched["expires_at"], note["expires_at"])
        with self.assertRaisesRegex(TrashError, "not found"):
            self.trash.preview("trash-missing")
        with self.assertRaises(TrashError):
            self.trash.preview("")

    def test_long_preview_is_capped_without_losing_counts(self) -> None:
        long_text = ("A" * 1000) + "\n" + ("B" * 1000)
        summary = self.trash.add("note", "Long", {"note": {"text": long_text}})
        preview = summary["preview"]
        self.assertLessEqual(len(preview["text"]), MAX_PREVIEW_CHARS)
        self.assertTrue(preview["truncated"])
        self.assertEqual(preview["chars"], len(long_text))
        self.assertEqual(preview["lines"], 2)

    def test_expiring_soon_mark_and_automatic_cleanup_on_list(self) -> None:
        added = self.trash.add("note", "Old note", {"note": {"text": "body"}})
        base = self.clock.value
        self.clock.value = base + RETENTION_SECONDS - EXPIRING_SOON_SECONDS + 1
        listed = self.trash.list()
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["expiring_soon"])
        self.clock.value = base + RETENTION_SECONDS + 1
        self.assertEqual(self.trash.list(), [])
        self.assertEqual(self.trash.count(), 0)
        self.assertIsNone(self.trash.get(added["id"]))
        stored = self.root / ".offgrid" / "command-center" / "trash.json"
        self.assertIn('"items": []', stored.read_text(encoding="utf-8"))

    def test_add_and_get_skip_expired_items(self) -> None:
        first = self.trash.add("note", "First", {"note": {"text": "one"}})
        self.clock.value += RETENTION_SECONDS + 10
        second = self.trash.add("note", "Second", {"note": {"text": "two"}})
        self.assertIsNone(self.trash.get(first["id"]))
        self.assertIsNotNone(self.trash.get(second["id"]))
        self.assertEqual([item["id"] for item in self.trash.list()], [second["id"]])

    def test_get_hides_and_purges_expired_item(self) -> None:
        added = self.trash.add("note", "Old", {"note": {"text": "one"}})
        self.clock.value += RETENTION_SECONDS + 1
        self.assertIsNone(self.trash.get(added["id"]))
        self.assertEqual(self.trash.count(), 0)
        # Explicit purge on an empty store stays harmless.
        self.assertEqual(self.trash.purge_expired(), 0)

    def test_manual_and_chat_entries_can_be_restored_before_expiry(self) -> None:
        manual = self.trash.add("manual", "Guide", {"manual": {"text": "steps"}})
        self.clock.value += RETENTION_SECONDS - 60
        self.assertIsNotNone(self.trash.get(manual["id"]))
        self.assertTrue(self.trash.preview(manual["id"])["expiring_soon"])
        self.clock.value += 120
        with self.assertRaisesRegex(TrashError, "not found"):
            self.trash.remove(manual["id"])


class CleanupHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-cleanup-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.workspace = self.base / "workspace"
        self.workspace.mkdir(parents=True)
        self.app_root = self.base / "app"
        self.app_root.mkdir(parents=True)
        self.downloads = self.app_root / ".downloads"
        self.downloads.mkdir(parents=True)
        self.status = {"active": False}
        runtime = SimpleNamespace(
            app_root=self.app_root,
            downloads_dir=self.downloads,
            models_dir=self.app_root / "models",
            private_models_dir=self.workspace / ".offgrid" / "command-center" / "models",
            provision_status=lambda: dict(self.status),
        )
        self.app = SimpleNamespace(root=self.workspace, runtime=runtime)

    def test_partial_cleanup_requires_confirm_and_only_removes_parts(self) -> None:
        part = self.downloads / "runtime.tar.gz.part"
        part.write_bytes(b"x" * 120)
        nested = self.downloads / "sub" / "model.gguf.part"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(b"y" * 30)
        keep = self.downloads / "runtime.tar.gz"
        keep.write_bytes(b"keep")
        note = self.downloads / "notes.txt"
        note.write_text("keep", encoding="utf-8")
        # A .part file outside download staging must not be touched.
        outside = self.workspace / "model.gguf.part"
        outside.write_bytes(b"z" * 50)
        # The legacy app_root/downloads staging folder is also recognized.
        legacy = self.app_root / "downloads"
        legacy.mkdir()
        legacy_part = legacy / "old.bin.part"
        legacy_part.write_bytes(b"q" * 10)

        with self.assertRaisesRegex(CleanupError, "confirm=true"):
            cleanup_partial_downloads(self.app)
        self.assertTrue(part.exists())
        with self.assertRaises(CleanupError):
            cleanup_partial_downloads(self.app, confirm="yes")
        self.assertTrue(part.exists())

        result = cleanup_partial_downloads(self.app, confirm=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["removed"], 3)
        self.assertEqual(result["freed_bytes"], 160)
        self.assertEqual(
            sorted(result["removed_files"]),
            sorted([".downloads/runtime.tar.gz.part", ".downloads/sub/model.gguf.part", "downloads/old.bin.part"]),
        )
        self.assertFalse(part.exists())
        self.assertFalse(nested.exists())
        self.assertFalse(legacy_part.exists())
        self.assertTrue(keep.exists())
        self.assertTrue(note.exists())
        self.assertTrue(outside.exists())

    def test_partial_cleanup_removes_model_and_private_model_parts(self) -> None:
        model_part = self.app.runtime.models_dir / "model.gguf.part"
        model_part.parent.mkdir(parents=True)
        model_part.write_bytes(b"m" * 40)
        private_part = self.app.runtime.private_models_dir / "private.gguf.part"
        private_part.parent.mkdir(parents=True)
        private_part.write_bytes(b"p" * 20)
        completed = self.app.runtime.models_dir / "model.gguf"
        completed.write_bytes(b"done")

        result = cleanup_partial_downloads(self.app, confirm=True)
        self.assertEqual(result["removed"], 2)
        self.assertEqual(result["freed_bytes"], 60)
        self.assertFalse(model_part.exists())
        self.assertFalse(private_part.exists())
        self.assertTrue(completed.exists())
        self.assertIn("models/model.gguf.part", result["removed_files"])
        self.assertIn(".offgrid/command-center/models/private.gguf.part", result["removed_files"])

    def test_partial_cleanup_blocks_during_active_download(self) -> None:
        part = self.downloads / "active.part"
        part.write_bytes(b"x" * 5)
        self.status["active"] = True
        with self.assertRaisesRegex(CleanupError, "download is running"):
            cleanup_partial_downloads(self.app, confirm=True)
        self.assertTrue(part.exists())

    def test_partial_cleanup_refuses_links(self) -> None:
        outside_dir = self.base / "outside"
        outside_dir.mkdir()
        outside_part = outside_dir / "secret.part"
        outside_part.write_bytes(b"outside")
        linked_dir = self.app_root / "downloads"
        try:
            os.symlink(outside_dir, linked_dir, target_is_directory=True)
            linked_file = self.downloads / "link.part"
            os.symlink(outside_part, linked_file)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available for this user")
        result = cleanup_partial_downloads(self.app, confirm=True)
        self.assertEqual(result["removed"], 0)
        self.assertTrue(outside_part.exists())
        self.assertTrue(any("link" in item.lower() for item in result["skipped"]))

    def test_partial_cleanup_accepts_plain_workspace_path(self) -> None:
        staging = self.workspace / ".downloads"
        staging.mkdir()
        part = staging / "thing.part"
        part.write_bytes(b"abc")
        result = cleanup_partial_downloads(self.workspace, confirm=True)
        self.assertEqual(result["removed"], 1)
        self.assertEqual(result["freed_bytes"], 3)
        self.assertFalse(part.exists())

    def test_old_trash_cleanup_requires_confirm_and_only_removes_expired(self) -> None:
        clock = _Clock()
        trash = ControlTrash(self.workspace, clock=clock)
        old = trash.add("note", "Old", {"note": {"text": "old"}})
        clock.value += 10 * 24 * 60 * 60
        new = trash.add("note", "New", {"note": {"text": "new"}})
        # Old item is 31 days old; the newer item is only 21 days old.
        clock.value += (RETENTION_DAYS - 9) * 24 * 60 * 60 + 1
        app = SimpleNamespace(_trash_store=lambda: trash)

        with self.assertRaisesRegex(CleanupError, "confirm=true"):
            cleanup_old_trash(app)
        result = cleanup_old_trash(app, confirm=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["removed"], 1)
        self.assertEqual(result["count"], 1)
        self.assertIsNone(trash.get(old["id"]))
        self.assertIsNotNone(trash.get(new["id"]))
        # Once the newer item ages out too, the next cleanup removes it.
        clock.value += 11 * 24 * 60 * 60
        second = cleanup_old_trash(trash, confirm=True)
        self.assertEqual(second["removed"], 1)
        self.assertEqual(second["count"], 0)
        self.assertIsNone(trash.get(new["id"]))
        with self.assertRaises(CleanupError):
            cleanup_old_trash(SimpleNamespace(), confirm=True)


class PathMaskingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-mask-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.workspace = self.base / "workspace"
        self.workspace.mkdir()
        self.fake_home = self.base / "home" / "PrivateUser"
        self.fake_home.mkdir(parents=True)
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.fake_home),
                "USERPROFILE": str(self.fake_home),
                "HOMEDRIVE": "",
                "HOMEPATH": "",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_mask_replaces_home_and_common_user_folders(self) -> None:
        text = f"open {self.fake_home}/secret/file.txt failed"
        masked = mask_private_text(text)
        self.assertIn("~/secret/file.txt", masked)
        self.assertNotIn(str(self.fake_home), masked)
        self.assertNotIn("PrivateUser", masked)

        windows_path = (
            "C:" + "\\Users\\" + "AnotherPerson" + "\\AppData\\OffGrid\\x.json"
        )
        windows = mask_private_text(windows_path)
        self.assertEqual(windows, r"~\AppData\OffGrid\x.json")
        self.assertNotIn("AnotherPerson", windows)
        linux = mask_private_text("See /home/someone/.config and /Users/someone/Library/x")
        self.assertEqual(linux, "See ~/.config and ~/Library/x")
        self.assertEqual(mask_private_text(""), "")
        self.assertEqual(mask_private_text(None), "")

    def test_mask_replaces_workspace_root_first(self) -> None:
        workspace = self.fake_home / "work" / "offgrid"
        text = f"profile at {workspace}/.offgrid/profile.json"
        masked = mask_private_text(text, root=workspace)
        self.assertIn("<workspace>/.offgrid/profile.json", masked)
        self.assertNotIn("PrivateUser", masked)

    def test_privacy_report_has_masked_copy_and_keeps_raw_fields(self) -> None:
        app_root = self.fake_home / "app"
        (app_root / "models").mkdir(parents=True)
        (app_root / "models" / "small.gguf").write_bytes(b"x" * 25)
        config = SimpleNamespace(library_dir="offgrid-library")
        runtime = SimpleNamespace(app_root=app_root)
        app = SimpleNamespace(root=self.workspace, config=config, runtime=runtime)
        report = build_storage_report(app, clock=lambda: 1_700_000_000.0)
        models = next(item for item in report["areas"] if item["key"] == "models")
        self.assertEqual(models["path"], str(app_root / "models"))
        self.assertTrue(models["report_path"].startswith("~"))
        self.assertNotIn("PrivateUser", models["report_path"])
        self.assertNotIn(str(self.fake_home), models["report_path"])
        self.assertTrue(report["private_paths_masked"])
        copy_text = report["report_text"]
        self.assertIn("OffGrid local storage and privacy report", copy_text)
        self.assertIn(models["report_path"], copy_text)
        self.assertNotIn("PrivateUser", copy_text)
        self.assertNotIn(str(self.fake_home), copy_text)
        self.assertEqual(privacy_report_text(report), copy_text)

    def test_readiness_report_masks_paths_in_messages_and_copy(self) -> None:
        profile_path = self.fake_home / ".offgrid" / "command-center" / "profile.json"
        backup_name = str(self.fake_home / "backup.ogcb")

        class Profiles:
            def load(self):
                raise RuntimeError(f"could not open {profile_path}")

        class Runtime:
            def status(self):
                return {
                    "runtime_found": True,
                    "runtime_integrity": "verified",
                    "model_found": True,
                    "state": "stopped",
                    "on_demand": True,
                }

        class Library:
            def list_manuals(self):
                return []

        class App:
            root = self.workspace
            profiles = Profiles()
            runtime = Runtime()
            library = Library()

            def _backup_meta(self):
                return {
                    "last_backup_at": "2023-11-13T22:13:20Z",
                    "last_backup_name": backup_name,
                }

            def _security_summary(self):
                return {"overall": "pass", "summary": "security pass"}

            def _power_decision(self):
                return {"heavy_jobs_paused": False, "reasons": []}

        report = build_readiness_report(App(), clock=lambda: 1_700_000_000.0)
        checks = {item["id"]: item for item in report["checks"]}
        setup_detail = checks["setup"]["detail"]
        self.assertIn("could not open ~", setup_detail)
        self.assertIn("profile.json", setup_detail)
        self.assertNotIn("PrivateUser", setup_detail)
        self.assertNotIn(str(self.fake_home), setup_detail)
        backup_detail = checks["backup"]["detail"]
        self.assertIn("~", backup_detail)
        self.assertIn("backup.ogcb", backup_detail)
        self.assertNotIn("PrivateUser", backup_detail)
        self.assertTrue(report["private_paths_masked"])
        copy_text = report["report_text"]
        self.assertIn("OffGrid Command Center readiness report", copy_text)
        self.assertIn("backup.ogcb", copy_text)
        self.assertIn("~", copy_text)
        self.assertNotIn("PrivateUser", copy_text)
        self.assertNotIn(str(self.fake_home), copy_text)
        self.assertEqual(readiness_report_text(report), copy_text)
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
