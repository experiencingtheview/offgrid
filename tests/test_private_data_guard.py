"""Tests for the private-data guard over files and public ZIP archives."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "private_data_guard.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("private_data_guard", SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PrivateDataGuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = _load_guard()

    def test_terms_are_read_from_environment_and_file_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "terms.txt"
            path.write_text("owner-name\nowner-name\nsecond-term\n", encoding="utf-8")
            terms = self.guard.load_private_terms(
                {
                    "OFFGRID_PRIVATE_TERMS": "owner-name, third-term",
                    "OFFGRID_PRIVATE_TERMS_FILE": str(path),
                }
            )
        self.assertEqual(
            [term.casefold() for term in terms],
            ["owner-name", "third-term", "second-term"],
        )

    def test_private_term_matches_text_without_returning_the_term(self):
        term = "secret" + "owner"
        findings = self.guard.findings_in_text(
            "contact " + term + " today\n", [term], path="README.md"
        )
        self.assertEqual(
            findings, [("README.md", 1, "private deny-list match")]
        )
        self.assertNotIn(term, " ".join(str(item) for item in findings))

    def test_local_account_paths_are_flagged_but_placeholders_are_not(self):
        real = "C:" + "/Users/" + "realperson" + "/project"
        posix = "/" + "home/" + "realperson" + "/project"
        self.assertEqual(
            self.guard.findings_in_text(real, [], path="notes.txt"),
            [("notes.txt", 1, "local account path")],
        )
        self.assertEqual(
            self.guard.findings_in_text(posix, [], path="notes.txt"),
            [("notes.txt", 1, "local account path")],
        )
        safe = [
            "C:/Users/user/project",
            "/home/alice/project",
            "/v1/offgrid/home/scan",
            "/home/web_user/cache",
        ]
        for line in safe:
            with self.subTest(line=line):
                self.assertEqual(
                    self.guard.findings_in_text(line, [], path="notes.txt"), []
                )

    def test_zip_members_are_scanned_and_binary_members_are_skipped(self):
        term = "secret" + "owner"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "public.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("bundle/notes.txt", "written by " + term + "\n")
                bundle.writestr("bundle/app.bin", b"\x00" + term.encode("utf-8"))
            findings = self.guard.scan_paths(root, [archive], [term])
        self.assertEqual(len(findings), 1)
        path, line, rule = findings[0]
        self.assertTrue(path.endswith("public.zip!bundle/notes.txt"), path)
        self.assertEqual((line, rule), (1, "private deny-list match"))
        self.assertNotIn(term, path)

    def test_clean_tree_and_public_archive_have_no_findings(self):
        files = self.guard.tracked_files(ROOT)
        self.assertTrue(files)
        self.assertEqual(self.guard.scan_paths(ROOT, files, []), [])

    def test_public_zip_members_are_scanned(self):
        archives = sorted((ROOT / "public").glob("*.zip"))
        if not archives:
            self.skipTest("no public archive in this checkout")
        for archive in archives:
            with self.subTest(archive=archive.name):
                self.assertEqual(
                    self.guard.findings_in_zip(archive, []), []
                )


if __name__ == "__main__":
    unittest.main()
