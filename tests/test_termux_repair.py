"""Repair checks and recovery runbook for the phone hub."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "termux_repair.sh"
RUNBOOK = REPO_ROOT / "docs" / "PHONE_RECOVERY.md"


class RepairCheckTests(unittest.TestCase):
    def test_repair_script_and_runbook_exist(self):
        self.assertTrue(SCRIPT.is_file(), SCRIPT)
        self.assertTrue(RUNBOOK.is_file(), RUNBOOK)

    def test_repair_script_covers_the_required_checks(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for expected in (
            "termux_hub.sh --status",
            "python3 -m offgrid doctor --json",
            "timeout 30",
            "sh -n",
            "--key-mode",
            "--status-code",
            "chmod 600",
            "df -Pk",
            "studio-key",
            "studio-hub.log",
            "termux_setup.sh",
            "termux_wall.sh",
            "termux_voice.sh",
            "PHONE_RECOVERY.md",
            "This check changes no chats, models, key, sessions or logs.",
        ):
            self.assertIn(expected, text)

    def test_runbook_covers_each_recovery_step(self):
        text = RUNBOOK.read_text(encoding="utf-8")
        for expected in (
            "termux_repair.sh",
            "termux_hub.sh --status",
            "http://127.0.0.1:8099",
            "termux_wall.sh restart",
            "--sign-out-all --yes",
            "reboot",
            "Wi-Fi",
            "termux_setup.sh",
            "doctor",
            "tail -n 100",
            "termux_voice.sh",
            "Local talk",
            "Local wake",
            "Wall",
        ):
            self.assertIn(expected, text)

    def test_recovery_text_does_not_delete_user_data(self):
        for path in (SCRIPT, RUNBOOK):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("rm -rf", text, path)
            self.assertNotIn("--no-preserve-root", text, path)

    @unittest.skipUnless(os.name == "posix", "The repair script uses a POSIX shell")
    def test_repair_script_syntax(self):
        result = subprocess.run(
            ["sh", "-n", str(SCRIPT)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(os.name == "posix", "The repair script uses a POSIX shell")
    def test_repair_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    @unittest.skipUnless(os.name == "posix", "The repair script uses a POSIX shell")
    def test_help_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "HOME": tmp}
            result = subprocess.run(
                ["sh", str(SCRIPT), "--help"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Usage:", result.stdout)
            self.assertFalse((Path(tmp) / ".offgrid").exists())


if __name__ == "__main__":
    unittest.main()
