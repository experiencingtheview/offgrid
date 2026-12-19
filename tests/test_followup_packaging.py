"""Packaging and documentation checks for the follow-up docs and phone check."""

import inspect
import os
import stat
import unittest
from pathlib import Path

from offgrid import _bundle, fullbundle, portable

REPO_ROOT = Path(__file__).resolve().parent.parent
NEW_DOCS = (
    "MODEL_PROOF.md",
    "FIELD_PACK.md",
    "COMMAND_BACKUP.md",
    "SAFETY_EVAL.md",
    "REAL_DEVICE_PROOF.md",
)
REAL_CHECK_SCRIPT = "scripts/termux_real_check.sh"


class FollowupPackagingTests(unittest.TestCase):
    def test_new_docs_and_real_check_script_exist(self):
        for name in NEW_DOCS:
            path = REPO_ROOT / "docs" / name
            self.assertTrue(path.is_file(), path)
            self.assertGreater(path.stat().st_size, 200, path)
            self.assertIn(f"docs/{name}", _bundle.MIN_ASSETS)
            self.assertIn(name, fullbundle.DOC_ASSETS)
        self.assertTrue((REPO_ROOT / REAL_CHECK_SCRIPT).is_file())
        self.assertIn(REAL_CHECK_SCRIPT, _bundle.MIN_ASSETS)

    def test_bundle_assets_are_complete_in_this_checkout(self):
        self.assertEqual(_bundle.missing_assets(REPO_ROOT), [])
        self.assertEqual(_bundle.source_root(), REPO_ROOT)
        for name in fullbundle.DOC_ASSETS:
            self.assertTrue((REPO_ROOT / "docs" / name).is_file(), name)

    @unittest.skipUnless(os.name == "posix", "execute bits are POSIX metadata")
    def test_real_check_script_has_execute_bit(self):
        path = REPO_ROOT / REAL_CHECK_SCRIPT
        mode = stat.S_IMODE(path.stat().st_mode)
        self.assertTrue(mode & stat.S_IXUSR, f"{REAL_CHECK_SCRIPT} is not executable")

    def test_portable_bundle_copies_new_docs_and_marks_check_script(self):
        self.assertIn(REAL_CHECK_SCRIPT, portable.BUNDLE_EXECUTABLE_PATHS)
        source = inspect.getsource(portable.build_bundle)
        for name in NEW_DOCS:
            self.assertIn(f'"docs/{name}"', source)

    def test_wheel_data_files_include_new_docs_and_check_script(self):
        text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        scripts_line = next(
            line for line in text.splitlines() if line.startswith('"share/offgrid/scripts"')
        )
        docs_line = next(
            line for line in text.splitlines() if line.startswith('"share/offgrid/docs"')
        )
        self.assertIn(f'"{REAL_CHECK_SCRIPT}"', scripts_line)
        for name in NEW_DOCS:
            self.assertIn(f'"docs/{name}"', docs_line)
        self.assertIn(REAL_CHECK_SCRIPT, _bundle.MIN_ASSETS)

    def test_ci_archive_checks_name_new_docs_and_script(self):
        tests_workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        release_workflow = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn(REAL_CHECK_SCRIPT, tests_workflow)
        for name in NEW_DOCS:
            self.assertIn(f"docs/{name}", tests_workflow)
        self.assertIn("termux_real_check.sh", release_workflow)
        for name in NEW_DOCS:
            self.assertIn(name, release_workflow)

    def test_phone_guides_link_the_real_device_proof(self):
        features = (REPO_ROOT / "docs" / "TERMUX_FEATURES.md").read_text(
            encoding="utf-8"
        )
        hub = (REPO_ROOT / "docs" / "TERMUX_HUB.md").read_text(encoding="utf-8")
        proof = (REPO_ROOT / "docs" / "REAL_DEVICE_PROOF.md").read_text(
            encoding="utf-8"
        )
        for text in (features, hub):
            self.assertIn("[REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md)", text)
            self.assertIn("scripts/termux_real_check.sh", text)
            self.assertIn("one real", text)
        self.assertIn("one real Android phone", proof)
        self.assertIn("scripts/termux_real_check.sh", proof)
        self.assertIn("read-only", proof)


if __name__ == "__main__":
    unittest.main()
