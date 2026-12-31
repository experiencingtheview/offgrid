"""Round 14: Decade Archive preservation and checksums."""

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from offgrid import decade_archive as da


class DecadeArchiveTests(unittest.TestCase):
    def _source(self, root: Path) -> Path:
        src = root / "source"
        src.mkdir()
        (src / "a.txt").write_text("hello archive\n", encoding="utf-8")
        sub = src / "sub"
        sub.mkdir()
        (sub / "b.bin").write_bytes(b"\x00\x01\x02data")
        return src

    def test_baseline_hashes_manifest_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ws = root / "ws"
            ws.mkdir()
            src = self._source(root)
            manifest = root / "manifest.json"
            result = da.baseline(ws, src, name="Family photos", output=manifest)
            archive = result["archive"]
            self.assertEqual(archive["file_count"], 2)
            self.assertEqual(archive["id"], "archive-1")
            self.assertTrue(manifest.is_file())
            data = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "offgrid.decade-archive-manifest/1")
            self.assertEqual(data["file_count"], 2)
            self.assertEqual(len(data["files"]), 2)
            for row in data["files"]:
                self.assertEqual(len(row["sha256"]), 64)
                self.assertGreater(row["size"], 0)
            self.assertIn("Keep at least three copies", result["note"])
            with self.assertRaises(da.ArchiveError):
                da.baseline(ws, src, output=manifest)
            self.assertEqual(da.status(ws)["count"], 1)
            self.assertEqual(len(da.status(ws)["archives"][0]["copies"]), 0)

    def test_verify_detects_unchanged_changed_missing_and_new(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ws = root / "ws"
            ws.mkdir()
            src = self._source(root)
            da.baseline(ws, src, name="Records")
            good = da.verify(ws, "archive-1")
            self.assertTrue(good["ok"])
            self.assertEqual(good["unchanged"], 2)
            self.assertEqual(good["changed"], [])
            self.assertEqual(good["missing"], [])
            (src / "a.txt").write_text("changed\n", encoding="utf-8")
            changed = da.verify(ws, "archive-1")
            self.assertFalse(changed["ok"])
            self.assertEqual(changed["changed"], ["a.txt"])
            self.assertIn("does not match", changed["message"])
            self.assertIn("MISMATCH", "\n".join(da.format_verify(changed)))
            (src / "sub" / "b.bin").unlink()
            (src / "new.txt").write_text("new\n", encoding="utf-8")
            mixed = da.verify(ws, "archive-1")
            self.assertFalse(mixed["ok"])
            self.assertEqual(mixed["missing"], ["sub/b.bin"])
            self.assertEqual(mixed["changed"], ["a.txt"])
            self.assertEqual(mixed["new_files"], ["new.txt"])
            self.assertIn("CHANGED: a.txt", "\n".join(da.format_verify(mixed)))
            self.assertIn("MISSING: sub/b.bin", "\n".join(da.format_verify(mixed)))
            self.assertIn("NEW (not in baseline): new.txt", "\n".join(da.format_verify(mixed)))
            with self.assertRaises(da.ArchiveError):
                da.verify(ws, "archive-99")

    def test_empty_or_missing_folders_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ws = root / "ws"
            ws.mkdir()
            src = self._source(root)
            empty = root / "empty"
            empty.mkdir()
            with self.assertRaises(da.ArchiveError):
                da.baseline(ws, empty)
            with self.assertRaises(da.ArchiveError):
                da.baseline(ws, root / "missing")
            with self.assertRaises(da.ArchiveError):
                da.baseline(ws, ws)
            self.assertTrue(src.is_dir())

    def test_symlinks_skipped_and_rejected_as_folders(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ws = root / "ws"
            ws.mkdir()
            src = self._source(root)
            link = src / "link.txt"
            try:
                os.symlink(src / "a.txt", link)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {exc}")
            result = da.baseline(ws, src)
            self.assertEqual(result["archive"]["skipped_symlinks"], 1)
            self.assertEqual(result["archive"]["file_count"], 2)
            with self.assertRaises(da.ArchiveError):
                da.scan_folder(link)

    def test_copies_and_status_preservation_checklist(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ws = root / "ws"
            ws.mkdir()
            src = self._source(root)
            da.baseline(ws, src, name="Letters", now=datetime(2026, 12, 21))
            first = da.add_copy(ws, "archive-1", location="Off-site safe at sister's house", media="usb", verified_on="2026-12-02", now=datetime(2026, 12, 21))
            self.assertEqual(first["copy_count"], 2)
            self.assertEqual(first["media_kinds"], 1)
            status_one = da.status(ws, now=datetime(2026, 12, 21))
            row = status_one["archives"][0]
            self.assertEqual(row["backup_copies_recorded"], 1)
            self.assertTrue(any("two backup copies" in step for step in row["missing_steps"]))
            second = da.add_copy(ws, "archive-1", location="Off-site safe at brother's house", media="external_disk", verified_on="2026-12-03", now=datetime(2026, 12, 21))
            self.assertEqual(second["copy_count"], 3)
            self.assertEqual(second["media_kinds"], 2)
            status = da.status(ws, now=datetime(2026, 12, 21))
            row = status["archives"][0]
            self.assertEqual(row["missing_steps"], [])
            self.assertFalse(row["verify_due"])
            text = "\n".join(da.format_status(status))
            self.assertIn("Decade Archive preservation status", text)
            self.assertIn("Backup copies recorded: 2", text)
            self.assertIn("three copies", text)
            self.assertIn("loc.gov", text)
            due = da.status(ws, now=datetime(2027, 12, 22))
            self.assertTrue(due["archives"][0]["verify_due"])
            with self.assertRaises(da.ArchiveError):
                da.add_copy(ws, "archive-1", location="Future", media="usb", verified_on="2027-01-01", now=datetime(2026, 12, 21))
            with self.assertRaises(da.ArchiveError):
                da.add_copy(ws, "archive-99", location="x", media="usb")
            with self.assertRaises(da.ArchiveError):
                da.add_copy(ws, "archive-1", location="", media="usb")


if __name__ == "__main__":
    unittest.main()
