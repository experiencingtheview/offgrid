"""Checks for the one-phone real-device proof checklist and read-only helper."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DOC = REPO_ROOT / "docs" / "REAL_DEVICE_PROOF.md"
SCRIPT = REPO_ROOT / "scripts" / "termux_real_check.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "tests.yml"
POSIX_TEST_MODULES = (
    "tests.test_termux_hub_pairing",
    "tests.test_termux_hub_lifecycle",
    "tests.test_termux_update",
    "tests.test_termux_wall",
    "tests.test_termux_repair",
    "tests.test_termux_battery",
    "tests.test_termux_selftest",
    "tests.test_termux_voice",
)


def _load_parallel_runner():
    script = REPO_ROOT / "scripts" / "run_tests_parallel.py"
    spec = importlib.util.spec_from_file_location("run_tests_parallel", script)
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RealDeviceProofDocTests(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")
        self.lower = self.text.lower()

    def test_checklist_covers_every_required_phone_proof(self):
        for needle in (
            "Termux from F-Droid",
            "pairing and revoke",
            "update and rollback",
            "TLS fingerprint and secure context",
            "Local wake",
            "Local talk",
            "spoken replies",
            "battery pause and resume",
            "encrypted backup and restore",
            "evidence",
            "Windows cannot run the Termux POSIX shell tests",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle.lower(), self.lower)

    def test_checklist_has_exact_commands_and_expected_results(self):
        for command in (
            "sh scripts/termux_setup.sh",
            "sh scripts/termux_hub.sh",
            "sh scripts/termux_hub.sh --status",
            "sh scripts/termux_hub.sh --pair",
            "sh scripts/termux_hub.sh --devices",
            "sh scripts/termux_hub.sh --revoke",
            "sh scripts/termux_hub.sh --revoke-all",
            "sh scripts/termux_hub.sh --stop",
            "sh scripts/termux_hub.sh --https",
            "sh scripts/termux_hub.sh --update",
            "sh scripts/termux_hub.sh --backup",
            "sh scripts/termux_hub.sh --restore",
            "sh scripts/termux_voice_setup.sh --install --wake-model --tts-model",
            "sh scripts/termux_voice.sh --start",
            "sh scripts/termux_voice.sh --status",
            "sh scripts/termux_voice.sh --check-tts",
            "python3 scripts/termux_selftest.py",
            "python3 scripts/termux_battery.py probe",
            "python3 scripts/termux_backup.py list",
            "sh scripts/termux_real_check.sh",
            "openssl x509 -in .offgrid/studio-tls/studio.crt",
        ):
            with self.subTest(command=command):
                self.assertIn(command, self.text)
        self.assertIn("Expected:", self.text)
        self.assertIn("Record:", self.text)

    def test_checklist_marks_automated_windows_limits_and_rollback(self):
        self.assertIn("What is automated and what is manual", self.text)
        self.assertIn("Windows cannot", self.text)
        self.assertIn("No extra Linux job is added here", self.text)
        self.assertIn("Rollback **after the new hub fails its health check**", self.text)
        self.assertIn("never edit a valid release to force it", self.text)
        self.assertIn("not exercised", self.text)
        # The proof record must not ask for secrets or actual secret values.
        for forbidden in (
            "Authorization: Bearer ",
            "OFFGRID_BACKUP_PASSWORD=",
            "-----BEGIN PRIVATE KEY-----",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.text)
        self.assertIn("Never record or share", self.text)
        self.assertIn("Do not add it to\nthis git repository", self.text)

    def test_linux_ci_job_already_runs_posix_shell_tests(self):
        workflow = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
        start = workflow.index("\n  test:\n")
        end = workflow.index("\n  windows_test:\n", start)
        test_job = workflow[start:end]
        self.assertIn("runs-on: ${{ matrix.os }}", test_job)
        self.assertIn("ubuntu-22.04", test_job)
        self.assertIn("ubuntu-latest", test_job)
        self.assertIn("python3 scripts/run_tests_parallel.py --jobs 4", test_job)
        self.assertNotIn("continue-on-error", test_job)

        runner = _load_parallel_runner()
        modules = runner.test_modules(REPO_ROOT)
        for name in POSIX_TEST_MODULES:
            with self.subTest(module=name):
                self.assertIn(name, modules)
                file_name = REPO_ROOT / "tests" / (name.split(".", 1)[1] + ".py")
                text = file_name.read_text(encoding="utf-8")
                self.assertIn("skip", text)
                self.assertTrue(
                    'os.name == "posix"' in text or 'os.name != "nt"' in text,
                    f"{name} does not mark its POSIX shell tests as skipped on Windows",
                )

        # The Windows job runs the same modules, where the POSIX-only tests skip.
        windows_job = workflow[workflow.index("\n  windows_test:\n") :]
        windows_job = windows_job[: windows_job.index("\n  rv-hub:\n")]
        self.assertIn("runs-on: ${{ matrix.os }}", windows_job)
        self.assertIn("windows-latest", windows_job)
        self.assertIn("python scripts/run_tests_parallel.py --jobs 4", windows_job)


class RealCheckScriptTests(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")

    def test_script_is_read_only_and_covers_status_selftest_and_probe(self):
        self.assertTrue(self.text.startswith("#!/bin/sh\n"))
        for needle in (
            "PYTHONDONTWRITEBYTECODE=1",
            "scripts/termux_hub.sh --status",
            "scripts/termux_selftest.py",
            "scripts/termux_battery.py probe",
            "probe",
            "exit status",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.text)
        for forbidden in (
            "--stop",
            "--start",
            "--update",
            "--pair",
            "--devices",
            "--revoke",
            "--backup",
            "--restore",
            "--sign-out-all",
            "--yes",
            "--https",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.text)
        self.assertIn("--help", self.text)

    @unittest.skipIf(os.name == "nt", "POSIX shell checks are skipped on Windows")
    def test_script_syntax_and_help_on_posix(self):
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("sh is not installed")
        syntax = subprocess.run(
            [sh, "-n", str(SCRIPT)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        help_run = subprocess.run(
            [sh, str(SCRIPT), "--help"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(help_run.returncode, 0, help_run.stderr)
        self.assertIn("termux_real_check.sh", help_run.stdout)
        self.assertIn("REAL_DEVICE_PROOF.md", help_run.stdout)

        bad = subprocess.run(
            [sh, str(SCRIPT), "--unknown"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn("unknown option", bad.stderr)


if __name__ == "__main__":
    unittest.main()
