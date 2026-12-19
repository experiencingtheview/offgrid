"""Tests for the Command Center storage and privacy report."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from offgrid.control_privacy import build_storage_report


class StoragePrivacyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-privacy-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True)
        self.app_root = Path(self.tmp.name) / "app"
        self.app_root.mkdir(parents=True)

    def _app(self, **kwargs):
        config = SimpleNamespace(library_dir=kwargs.get("library_dir", "offgrid-library"))
        runtime = SimpleNamespace(app_root=kwargs.get("app_root", self.app_root))
        return SimpleNamespace(root=self.root, config=config, runtime=runtime)

    def _area(self, report, key):
        return next(item for item in report["areas"] if item["key"] == key)

    def test_counts_known_areas_and_missing_areas(self):
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True)
        (state / "profile.json").write_bytes(b"{}\n")
        (state / "chat_history.json").write_bytes(b"12345")
        notes = self.root / "offgrid-library" / "notes"
        notes.mkdir(parents=True)
        (notes / "note.md").write_text("hello", encoding="utf-8")
        (self.app_root / "models").mkdir(parents=True)
        (self.app_root / "models" / "small.gguf").write_bytes(b"x" * 100)

        report = build_storage_report(self._app(), clock=lambda: 1_700_000_000.0)

        self.assertTrue(report["ok"])
        self.assertEqual(report["generated_at"], "2023-11-14T22:13:20Z")
        self.assertEqual(self._area(report, "state")["files"], 2)
        self.assertEqual(self._area(report, "state")["bytes"], 8)
        self.assertEqual(self._area(report, "state")["path"], ".offgrid/command-center")
        self.assertEqual(self._area(report, "notes")["files"], 1)
        self.assertEqual(self._area(report, "notes")["bytes"], 5)
        self.assertEqual(self._area(report, "models")["files"], 1)
        self.assertEqual(self._area(report, "models")["bytes"], 100)
        self.assertEqual(self._area(report, "models")["path"], str(self.app_root / "models"))
        missing = self._area(report, "guides")
        self.assertFalse(missing["exists"])
        self.assertEqual(missing["files"], 0)
        self.assertEqual(missing["bytes"], 0)
        self.assertIn("No local folder", missing["note"])
        self.assertEqual(report["total_files"], 4)
        self.assertEqual(report["total_bytes"], 113)
        self.assertTrue(any("telemetry" in line.lower() for line in report["privacy"]))

    def test_skips_secret_looking_files_links_and_ignored_dirs(self):
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True)
        (state / "profile.json").write_text("{}", encoding="utf-8")
        (state / "hub-access.json").write_text("secret", encoding="utf-8")
        (state / "api-token.json").write_text("secret", encoding="utf-8")
        (state / "private.pem").write_text("secret", encoding="utf-8")
        ignored = self.root / ".offgrid" / "guides" / ".git"
        ignored.mkdir(parents=True)
        (ignored / "config").write_text("git data", encoding="utf-8")
        guides = self.root / ".offgrid" / "guides"
        (guides / "guide.md").write_text("read me", encoding="utf-8")

        outside = Path(self.tmp.name) / "outside.txt"
        outside.write_text("outside data", encoding="utf-8")
        link_path = guides / "link.txt"
        linked = False
        try:
            os.symlink(outside, link_path)
            linked = True
        except (OSError, NotImplementedError):
            linked = False

        report = build_storage_report(self._app())

        self.assertEqual(report["secret_files_excluded"], 3)
        self.assertEqual(self._area(report, "state")["files"], 1)
        self.assertEqual(self._area(report, "guides")["files"], 1)
        if linked:
            self.assertEqual(self._area(report, "guides")["bytes"], len("read me"))
        self.assertEqual(report["total_files"], 2)

    def test_skips_linked_area_and_non_folder_area(self):
        linked_root = Path(self.tmp.name) / "elsewhere"
        linked_root.mkdir()
        (linked_root / "data.txt").write_text("data", encoding="utf-8")
        state_parent = self.root / ".offgrid"
        state_parent.mkdir()
        state_link = state_parent / "command-center"
        linked = False
        try:
            os.symlink(linked_root, state_link, target_is_directory=True)
            linked = True
        except (OSError, NotImplementedError):
            linked = False
        if not linked:
            state_link.mkdir()
            (state_link / "profile.json").write_text("{}", encoding="utf-8")
        projects = self.root / "projects"
        projects.write_text("not a folder", encoding="utf-8")

        report = build_storage_report(self._app())

        state = self._area(report, "state")
        if linked:
            self.assertFalse(state["exists"])
            self.assertIn("Skipped", state["note"])
        else:
            self.assertTrue(state["exists"])
        project = self._area(report, "projects")
        self.assertFalse(project["exists"])
        self.assertIn("not a folder", project["note"])

    def test_handles_bad_clock_and_odd_paths(self):
        report = build_storage_report(
            SimpleNamespace(root=self.root, config=None, runtime=None),
            clock=lambda: (_ for _ in ()).throw(ValueError("bad clock")),
        )
        self.assertTrue(report["ok"])
        self.assertTrue(report["generated_at"].endswith("Z"))
        area_paths = {item["key"]: item["path"] for item in report["areas"]}
        self.assertEqual(area_paths["notes"], "offgrid-library/notes")
        self.assertEqual(area_paths["models"], "models")

    def test_file_cap_bounds_large_folders(self):
        state = self.root / ".offgrid" / "command-center"
        state.mkdir(parents=True)
        for index in range(25):
            (state / f"file-{index}.json").write_text("{}", encoding="utf-8")
        import offgrid.control_privacy as privacy

        old_cap = privacy.MAX_FILES
        try:
            privacy.MAX_FILES = 10
            report = build_storage_report(self._app())
        finally:
            privacy.MAX_FILES = old_cap
        self.assertTrue(report["truncated"])
        self.assertLessEqual(report["total_files"], 10)
        self.assertIn("scan limit", self._area(report, "state")["note"])


if __name__ == "__main__":
    unittest.main()
