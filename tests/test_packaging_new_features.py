"""Packaging and documentation checks for the new phone hub features."""

import os
import stat
import subprocess
import unittest
from pathlib import Path

from offgrid import portable

REPO_ROOT = Path(__file__).resolve().parent.parent
NEW_SCRIPTS = (
    "scripts/termux_backup.py",
    "scripts/termux_pair.py",
    "scripts/termux_selftest.py",
    "scripts/termux_update.py",
)


class NewFeaturePackagingTests(unittest.TestCase):
    def test_new_scripts_and_guide_are_in_pyproject_data_files(self):
        text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        for relative in NEW_SCRIPTS + (
            "docs/TERMUX_FEATURES.md",
            "docs/TERMUX_HUB.md",
            "docs/PHONE_RECOVERY.md",
        ):
            self.assertTrue((REPO_ROOT / relative).is_file(), relative)
            self.assertIn(f'"{relative}"', text)

    def test_new_scripts_are_marked_executable_for_the_portable_bundle(self):
        for relative in NEW_SCRIPTS:
            self.assertIn(relative, portable.BUNDLE_EXECUTABLE_PATHS)

    @unittest.skipUnless(os.name == "posix", "execute bits are POSIX metadata")
    def test_new_scripts_have_execute_bits(self):
        for relative in NEW_SCRIPTS:
            path = REPO_ROOT / relative
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertTrue(mode & stat.S_IXUSR, f"{relative} is not executable")

    def test_workflows_require_the_new_scripts_and_feature_guide(self):
        tests = (REPO_ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        release = (REPO_ROOT / ".github/workflows/release.yml").read_text(
            encoding="utf-8"
        )
        for relative in NEW_SCRIPTS:
            name = relative.rsplit("/", 1)[-1]
            self.assertIn(relative, tests)
            self.assertIn(name, release)
        self.assertIn("docs/TERMUX_FEATURES.md", tests)
        self.assertIn("TERMUX_FEATURES.md", release)

    def test_feature_guide_covers_all_eleven_items_and_hub_options(self):
        guide = (REPO_ROOT / "docs/TERMUX_FEATURES.md").read_text(encoding="utf-8")
        for phrase in (
            "--update",
            "--pair",
            "Hub → Devices",
            "--tts-model",
            "--https",
            "Hub → Chats",
            "--backup",
            "--restore",
            "Wall lock",
            "guard-events.json",
            "fleet wake",
            "fleet doctor",
            "termux_selftest.py",
            "termux-api fallback:",
            "defaults --json",
        ):
            self.assertIn(phrase, guide)
        hub = (REPO_ROOT / "docs/TERMUX_HUB.md").read_text(encoding="utf-8")
        recovery = (REPO_ROOT / "docs/PHONE_RECOVERY.md").read_text(encoding="utf-8")
        self.assertIn("TERMUX_FEATURES.md", hub)
        self.assertIn("TERMUX_FEATURES.md", recovery)

    def test_hub_help_lists_owner_commands_and_https(self):
        if not (os.name == "posix" or os.environ.get("MSYSTEM")):
            self.skipTest("needs a POSIX shell")
        result = subprocess.run(
            ["sh", str(REPO_ROOT / "scripts/termux_hub.sh"), "--help"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for option in (
            "--https",
            "--self-test",
            "--backup",
            "--restore",
            "--pair",
            "--devices",
            "--revoke",
            "--update",
        ):
            self.assertIn(option, result.stdout)


if __name__ == "__main__":
    unittest.main()
