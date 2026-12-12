"""Lifecycle commands for the Termux hub that do not start a server."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
HUB = REPO_ROOT / "scripts" / "termux_hub.sh"


@unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
class TermuxHubLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home"
        self.home.mkdir()
        self.state = self.home / ".offgrid" / "termux-hub"
        self.state.mkdir(parents=True)

    def run_hub(self, *args):
        env = {
            "HOME": str(self.home),
            "PATH": "/usr/bin:/bin",
        }
        return subprocess.run(
            ["sh", str(HUB), *args],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_help_lists_lifecycle_commands(self):
        result = self.run_hub("--help")

        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("--status", "--stop", "--sign-out-all", "--stay-signed-in"):
            self.assertIn(command, result.stdout)

    def test_help_documents_the_local_only_mode(self):
        result = self.run_hub("--help")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OFFGRID_HUB_LOCAL_ONLY", result.stdout)

    def test_status_warns_about_an_open_key_file(self):
        key = self.state / "studio-key"
        key.write_text("test-key\n", encoding="utf-8")
        key.chmod(0o644)

        result = self.run_hub("--status")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("key file mode is 644", result.stdout)
        self.assertIn("chmod 600", result.stdout)

    def test_key_mode_is_machine_readable(self):
        key = self.state / "studio-key"
        missing = self.run_hub("--key-mode")
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertEqual(missing.stdout.strip(), "missing")

        key.write_text("test-key\n", encoding="utf-8")
        key.chmod(0o600)
        private = self.run_hub("--key-mode")
        self.assertEqual(private.returncode, 0, private.stderr)
        self.assertEqual(private.stdout.strip(), "600")

        key.chmod(0o644)
        open_mode = self.run_hub("--key-mode")
        self.assertEqual(open_mode.returncode, 0, open_mode.stderr)
        self.assertEqual(open_mode.stdout.strip(), "644")

    def test_status_code_reports_a_stopped_hub(self):
        result = self.run_hub("--status-code")

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_read_only_queries_ignore_charge_setup_warnings(self):
        key = self.state / "studio-key"
        key.write_text("test-key\n", encoding="utf-8")
        key.chmod(0o600)
        (self.state / "charge-config.json").write_text("{broken", encoding="utf-8")

        key_mode = self.run_hub("--key-mode")
        self.assertEqual(key_mode.returncode, 0, key_mode.stderr)
        self.assertEqual(key_mode.stdout.strip(), "600")
        self.assertNotIn("Warning", key_mode.stdout)

        status_code = self.run_hub("--status-code")
        self.assertEqual(status_code.returncode, 1, status_code.stderr)
        self.assertEqual(status_code.stdout, "")

    def test_unknown_option_fails_with_a_hint(self):
        result = self.run_hub("--not-a-command")

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("unknown option: --not-a-command", result.stderr)
        self.assertIn("--help", result.stderr)

    def test_stop_with_no_hub_reports_and_clears_state(self):
        stale = self.state / "supervisor.pid"
        stale.write_text("999999 1 -\n", encoding="utf-8")

        result = self.run_hub("--stop")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OffGrid hub is not running.", result.stdout)
        self.assertFalse(stale.exists())
        self.assertTrue((self.state / "user-stopped").is_file())

    def test_stop_with_stale_pid_files_removes_them(self):
        names = ("supervisor.pid", "studio.pid", "llama.pid")
        for name in names:
            (self.state / name).write_text("999999 1 -\n", encoding="utf-8")

        result = self.run_hub("--stop")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OffGrid hub is not running.", result.stdout)
        for name in names:
            self.assertFalse((self.state / name).exists(), name)
        self.assertTrue((self.state / "user-stopped").is_file())
