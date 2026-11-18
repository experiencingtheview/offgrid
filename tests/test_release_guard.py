"""Tests for the offline release mirror guard and server."""

import json
import os
import shutil
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from offgrid import fullbundle, release_guard, runtime_identity
from offgrid.downloads import sha256_file
from offgrid.python_tree_digests import PLATFORM_ORDER, PinnedArchive

ROOT = Path(__file__).resolve().parent.parent


def _make_archive(path: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "python"
        binary = source / "bin" / "python3"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        (source / "lib").mkdir()
        (source / "lib" / "os.py").write_text("value = 1\n", encoding="utf-8")
        with tarfile.open(path, "w:gz") as archive:
            archive.add(source, arcname="python")


def _digest(path: Path) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fullbundle.extract(path, root)
        return runtime_identity.tree_digest(root / "python").digest


def _table(digests) -> str:
    return "\n".join(f"{key} {digests[key]}" for key in PLATFORM_ORDER) + "\n"


def _hardware() -> dict:
    return {
        "os": "Linux",
        "machine": "x86_64",
        "cpu_count": 8,
        "ram_gb": 16.0,
        "disk_free_gb": 100.0,
    }


@unittest.skipUnless(os.name == "posix", "the mirror guard uses POSIX tar modes")
class GuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archives = self.root / "archives"
        self.archives.mkdir()
        source = self.root / "source.tar.gz"
        _make_archive(source)
        self.digest = _digest(source)
        self.pins = {}
        for key in PLATFORM_ORDER:
            archive = self.archives / f"{key}.tar.gz"
            shutil.copy2(source, archive)
            self.pins[key] = PinnedArchive(
                key, f"https://example.invalid/{key}.tar.gz", sha256_file(archive)
            )
        self.table = self.root / "python-tree-digests.txt"
        self.table.write_text(_table({key: self.digest for key in PLATFORM_ORDER}))
        patcher = patch.object(release_guard.hardware, "observe", return_value=_hardware())
        self.addCleanup(patcher.stop)
        patcher.start()

    def tearDown(self):
        self.temp.cleanup()

    def guard(self, *, fix: bool = True, table: Path = None):
        return release_guard.ReleaseGuard(
            ROOT,
            self.archives,
            table=table or self.table,
            pins=self.pins,
            fix=fix,
        )

    def test_repairs_a_stale_table_from_verified_local_archives(self):
        self.table.write_text(_table({key: "0" * 64 for key in PLATFORM_ORDER}))
        report = self.guard().run()
        self.assertTrue(report.healthy, report.as_text())
        self.assertIn("python-tree-digests", report.fixed)
        self.assertTrue(any(note.level == "fixed" for note in report.notifications))
        repaired = release_guard.parse_table(self.table.read_text(encoding="utf-8"))
        self.assertEqual(set(repaired), set(PLATFORM_ORDER))
        self.assertTrue(all(value == self.digest for value in repaired.values()))
        again = self.guard().run()
        self.assertTrue(again.healthy, again.as_text())
        self.assertFalse(again.notifications)

    def test_creates_a_missing_table(self):
        self.table.unlink()
        report = self.guard().run()
        self.assertTrue(report.healthy, report.as_text())
        self.assertIn("python-tree-digests", report.fixed)
        self.assertTrue(self.table.is_file())

    def test_repairs_a_malformed_table(self):
        self.table.write_text("this is not a digest table\n", encoding="utf-8")
        report = self.guard().run()
        self.assertTrue(report.healthy, report.as_text())
        self.assertIn("python-tree-digests", report.fixed)
        self.assertTrue(self.table.read_text(encoding="utf-8").strip())

    def test_missing_archive_is_flagged_and_table_is_left_alone(self):
        (self.archives / "linux-x64.tar.gz").unlink()
        before = self.table.read_text(encoding="utf-8")
        report = self.guard().run()
        self.assertFalse(report.healthy)
        self.assertIn("archives", report.needs_human)
        self.assertTrue(any(note.needs_human for note in report.notifications))
        self.assertEqual(self.table.read_text(encoding="utf-8"), before)

    def test_corrupt_archive_is_flagged(self):
        (self.archives / "linux-x64.tar.gz").write_bytes(b"corrupt")
        report = self.guard().run()
        self.assertFalse(report.healthy)
        self.assertIn("archives", report.needs_human)
        self.assertIn("does not match its pin", report.as_text())

    def test_no_fix_reports_stale_table_instead_of_writing(self):
        stale = _table({key: "0" * 64 for key in PLATFORM_ORDER})
        self.table.write_text(stale, encoding="utf-8")
        report = self.guard(fix=False).run()
        self.assertFalse(report.healthy)
        self.assertIn("python-tree-digests", report.needs_human)
        self.assertEqual(self.table.read_text(encoding="utf-8"), stale)

    def test_notification_store_deduplicates_and_writes_jsonl(self):
        (self.archives / "linux-x64.tar.gz").unlink()
        report = self.guard().run()
        store = release_guard.NotificationStore(self.root / "state")
        first = store.record(report)
        second = store.record(self.guard().run())
        self.assertTrue(first)
        self.assertFalse(second)
        lines = (self.root / "state" / release_guard.NOTIFICATIONS_NAME).read_text(
            encoding="utf-8"
        ).splitlines()
        self.assertEqual(len(lines), len(first))
        self.assertTrue(all(json.loads(line)["needs_human"] for line in lines))
        shutil.copy2(self.root / "source.tar.gz", self.archives / "linux-x64.tar.gz")
        recovered = store.record(self.guard().run())
        self.assertTrue(any(item.level == "resolved" for item in recovered))


@unittest.skipUnless(os.name == "posix", "the mirror guard uses POSIX tar modes")
class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archives = self.root / "archives"
        self.archives.mkdir()
        source = self.root / "source.tar.gz"
        _make_archive(source)
        self.digest = _digest(source)
        self.pins = {}
        for key in PLATFORM_ORDER:
            archive = self.archives / f"{key}.tar.gz"
            shutil.copy2(source, archive)
            self.pins[key] = PinnedArchive(
                key, f"https://example.invalid/{key}.tar.gz", sha256_file(archive)
            )
        self.table = self.root / "python-tree-digests.txt"
        self.table.write_text(_table({key: self.digest for key in PLATFORM_ORDER}))
        patcher = patch.object(release_guard.hardware, "observe", return_value=_hardware())
        self.addCleanup(patcher.stop)
        patcher.start()
        self.guard = release_guard.ReleaseGuard(
            ROOT, self.archives, table=self.table, pins=self.pins
        )
        self.server = release_guard.ReleaseGuardServer(self.guard, port=0)
        self.addCleanup(self.server.stop)

    def tearDown(self):
        self.temp.cleanup()

    def get(self, path: str) -> bytes:
        with urllib.request.urlopen(self.server.url + path, timeout=5) as response:
            return response.read()

    def test_dashboard_status_health_and_table_are_served(self):
        self.server.start()
        status = json.loads(self.get("/api/status"))
        self.assertTrue(status["healthy"], status)
        self.assertEqual(status["schema"], release_guard.SCHEMA)
        self.assertIn("python-tree-digests", [check["name"] for check in status["checks"]])
        health = self.get("/health")
        self.assertTrue(json.loads(health)["healthy"])
        page = self.get("/").decode("utf-8")
        self.assertIn("OffGrid release guard", page)
        table = self.get("/artifacts/python-tree-digests.txt").decode("utf-8")
        self.assertIn("linux-x64", table)
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.get("/artifacts/../../etc/passwd")
        self.assertEqual(exc.exception.code, 404)

    def test_health_is_503_when_the_mirror_needs_a_human(self):
        (self.archives / "windows-x64.tar.gz").unlink()
        self.server.start()
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.get("/health")
        self.assertEqual(exc.exception.code, 503)
        status = json.loads(self.get("/api/status"))
        self.assertIn("archives", status["needs_human"])


if __name__ == "__main__":
    unittest.main()
