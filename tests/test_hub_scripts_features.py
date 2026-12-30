"""Tests for the Termux hub/script follow-up features.

Covers the new HTTPS launch flags, owner helper commands, voice-helper
supervision, guard pause/resume/unavailable events and notifications, and the
watchpet/boot behavior around pauses and HTTPS.  Runtime tests use a temporary
fake app root and POSIX shell commands, like the existing launcher tests.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _wait_for(predicate, timeout: float = 10.0, message: str = "condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {message}")


class HubScriptsStaticTests(unittest.TestCase):
    def test_scripts_parse_and_help_lists_new_commands(self):
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("sh is not installed")
        for name in ("termux_hub.sh", "termux_watchpet.sh", "termux_boot_open.sh"):
            proc = subprocess.run(
                [sh, "-n", f"scripts/{name}"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")

        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "HOME": tmp}
            proc = subprocess.run(
                [sh, "scripts/termux_hub.sh", "--help"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for expected in (
            "--https",
            "--update <ZIP>",
            "--self-test",
            "--backup <FILE>",
            "--restore <FILE>",
            "--pair [LABEL]",
            "--devices",
            "--revoke <ID>",
            "--revoke-all",
            "OFFGRID_HUB_HTTPS",
            "OFFGRID_HUB_TLS_ADDRESS",
            "OFFGRID_HUB_VOICE_AUTOSTART",
            "OFFGRID_REASONING",
        ):
            self.assertIn(expected, proc.stdout)

    def test_hub_scripts_parse_and_static_wiring(self):
        hub = (REPO_ROOT / "scripts" / "termux_hub.sh").read_text(encoding="utf-8")
        watchpet = (REPO_ROOT / "scripts" / "termux_watchpet.sh").read_text(
            encoding="utf-8"
        )
        boot = (REPO_ROOT / "scripts" / "termux_boot_open.sh").read_text(
            encoding="utf-8"
        )
        for expected in (
            "HUB_HTTPS=0",
            'HTTPS_FILE="$STATE_DIR/hub-https"',
            '--https --tls-address "${OFFGRID_HUB_TLS_ADDRESS:-}"',
            'OFFGRID_HUB_STATE_DIR="$STATE_DIR"',
            "hub-https",
            "http://127.0.0.1:%s/health",
            "https://127.0.0.1:%s/health",
            "ssl._create_unverified_context()",
            "termux_voice.sh",
            "--start",
            "--stop",
            "record_guard_event",
            "guard_enter_pause",
            "guard_leave_pause",
            "guard_unavailable",
            "OffGrid paused",
            "OffGrid resumed",
            "OffGrid guard unavailable",
            "show_last_guard_event",
            "last event: none",
            '--self-test)',
            '--pair)',
            '--backup)',
            '--restore)',
            "termux_selftest.py",
            "termux_pair.py",
            "termux_backup.py",
            'OFFGRID_REASONING="${OFFGRID_REASONING:-off}"',
            "export OFFGRID_REASONING",
        ):
            self.assertIn(expected, hub)
        # The Studio launch in both the fleet and local branches gets the
        # state directory so Studio reads the same guard-events.json file.
        self.assertGreaterEqual(hub.count('OFFGRID_HUB_STATE_DIR="$STATE_DIR"'), 2)
        self.assertNotIn('echo "$OFFGRID_HUB_STATE_DIR"', hub)

        for expected in (
            "hub_https()",
            "https://127.0.0.1:%s/health",
            "ssl._create_unverified_context()",
            "start_voice_helper()",
            "termux_voice.sh",
            "PAUSE_FILE",
            "record paused",
        ):
            self.assertIn(expected, watchpet)
        # A pause marker must be respected even when the supervisor is gone.
        self.assertIn('if [ -s "$PAUSE_FILE" ]; then', watchpet)
        self.assertNotIn('if [ -s "$PAUSE_FILE" ] && [ "$running" = "1" ]; then', watchpet)

        for expected in (
            "hub_https()",
            "scheme=https",
            "ssl._create_unverified_context()",
            "start_voice_helper()",
            "termux_voice.sh",
            "battery-pause",
            "curl -kfsS --max-time 2",
            'URL="$scheme://127.0.0.1:$PORT/"',
            "scheme=https",
        ):
            self.assertIn(expected, boot)

    def test_shared_state_defaults_are_unchanged(self):
        hub = (REPO_ROOT / "scripts" / "termux_hub.sh").read_text(encoding="utf-8")
        watchpet = (REPO_ROOT / "scripts" / "termux_watchpet.sh").read_text(
            encoding="utf-8"
        )
        for expected in (
            'STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"',
            'PAUSE_FILE="$STATE_DIR/battery-pause"',
            'STOPPED_FILE="$STATE_DIR/user-stopped"',
            'WAKELOCK_FILE="$STATE_DIR/wakelock"',
            'MODE_FILE="$STATE_DIR/hub-mode"',
            'FLEET_MODE_FILE="$STATE_DIR/fleet-mode"',
            'OFFGRID_HUB_BATTERY_MIN:-20',
            'OFFGRID_HUB_BATTERY_RESUME:-30',
        ):
            self.assertIn(expected, hub)
        for expected in (
            'STATE_DIR="${OFFGRID_HUB_STATE_DIR:-$HOME/.offgrid/termux-hub}"',
            'JOB_FILE="$STATE_DIR/watchpet-job"',
            'WRAPPER="$STATE_DIR/watchpet-job.sh"',
            'RESULT_FILE="$STATE_DIR/watchpet-last"',
            'JOB_ID="${OFFGRID_WATCHDOG_JOB_ID:-8099}"',
            "PERIOD_MS=900000",
        ):
            self.assertIn(expected, watchpet)


@unittest.skipUnless(os.name == "posix", "Termux helper runtime uses POSIX shell")
class HubScriptsRuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        for name in (
            "termux_hub.sh",
            "termux_watchpet.sh",
            "termux_boot_open.sh",
            "termux_battery.py",
        ):
            shutil.copy2(REPO_ROOT / "scripts" / name, self.scripts / name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.state = self.home / ".offgrid" / "termux-hub"
        self.ports: list[int] = []

    def tearDown(self):
        for process in getattr(self, "_processes", []):
            if process.poll() is None:
                process.kill()
            if process.stdout is not None:
                process.stdout.close()

    def _track(self, process):
        self._processes = getattr(self, "_processes", [])
        self._processes.append(process)
        return process

    def _fake_offgrid(self, script: str | None = None) -> None:
        text = script or (
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$@" > "$OFFGRID_TEST_ARGS"\n'
            'printf \'%s\\n\' "${OFFGRID_HUB_STATE_DIR:-}" > "$OFFGRID_TEST_STATE_ENV"\n'
            'if [ -n "${OFFGRID_TEST_REASONING_ENV:-}" ]; then\n'
            '  printf \'%s\\n\' "${OFFGRID_REASONING:-unset}" > "$OFFGRID_TEST_REASONING_ENV"\n'
            "fi\n"
            "exec sleep 60\n"
        )
        path = self.root / "OffGrid.sh"
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def _fake_voice(self) -> Path:
        log = self.root / "voice.log"
        voice = self.scripts / "termux_voice.sh"
        voice.write_text(
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$*" >> "$OFFGRID_TEST_VOICE_LOG"\n'
            "exit 0\n",
            encoding="utf-8",
        )
        voice.chmod(0o755)
        return log

    def _write_tool(self, name: str, text: str) -> Path:
        path = self.bin / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
        return path

    def _base_env(self, **extra):
        env = {
            **os.environ,
            "HOME": str(self.home),
            "TERMUX_VERSION": "0.118",
            "PREFIX": "/data/data/com.termux",
            "OFFGRID_HUB_LOCAL_ONLY": "1",
            "OFFGRID_HUB_BATTERY_GUARD": "0",
            "OFFGRID_HUB_FLEET": "0",
            "OFFGRID_HUB_VOICE_AUTOSTART": "0",
            "OFFGRID_HUB_STATE_DIR": str(self.state),
        }
        for name in (
            "OFFGRID_HUB_HTTPS",
            "OFFGRID_HUB_TLS_ADDRESS",
            "OFFGRID_HUB_PORT",
            "OFFGRID_HUB_KEY_FILE",
            "OFFGRID_HUB_LOG",
            "OFFGRID_MODEL_PID_FILE",
            "OFFGRID_HUB_BATTERY_MIN",
            "OFFGRID_HUB_BATTERY_RESUME",
            "OFFGRID_HUB_BATTERY_MAX",
            "OFFGRID_HUB_MAX_TEMP_C",
            "OFFGRID_HUB_RESUME_TEMP_C",
            "OFFGRID_HUB_BATTERY_INTERVAL",
            "OFFGRID_HUB_CHARGE_OFF",
            "OFFGRID_HUB_CHARGE_ON",
            "OFFGRID_REASONING",
        ):
            env.pop(name, None)
        env.update(extra)
        return env

    def test_https_start_passes_flags_keeps_state_and_starts_and_stops_voice(self):
        self._fake_offgrid()
        voice_log = self._fake_voice()
        port = _free_port()
        self.ports.append(port)
        args = self.root / "args"
        state_env = self.root / "state-env"
        reasoning_env = self.root / "reasoning-env"
        env = self._base_env(
            OFFGRID_HUB_PORT=str(port),
            OFFGRID_HUB_HTTPS="yes",
            OFFGRID_HUB_TLS_ADDRESS="192.168.1.50",
            OFFGRID_HUB_VOICE_AUTOSTART="1",
            OFFGRID_TEST_ARGS=str(args),
            OFFGRID_TEST_STATE_ENV=str(state_env),
            OFFGRID_TEST_VOICE_LOG=str(voice_log),
            OFFGRID_TEST_REASONING_ENV=str(reasoning_env),
        )
        process = self._track(
            subprocess.Popen(
                ["sh", str(self.scripts / "termux_hub.sh")],
                cwd=self.root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        )
        _wait_for(lambda: args.is_file() and args.stat().st_size, message="studio args")
        _wait_for(
            lambda: voice_log.is_file() and "--start" in voice_log.read_text(encoding="utf-8"),
            message="voice helper start",
        )
        argv = args.read_text(encoding="utf-8").splitlines()
        self.assertIn("--https", argv)
        self.assertIn("--tls-address", argv)
        self.assertEqual(argv[argv.index("--tls-address") + 1], "192.168.1.50")
        self.assertEqual(state_env.read_text(encoding="utf-8").strip(), str(self.state))
        self.assertEqual(reasoning_env.read_text(encoding="utf-8").strip(), "off")
        self.assertEqual(
            (self.state / "hub-https").read_text(encoding="utf-8").strip(), "1"
        )

        # A status call without OFFGRID_HUB_HTTPS reads the saved mode and
        # reports the HTTPS URL plus the new last-event line.
        status_env = dict(env)
        status_env.pop("OFFGRID_HUB_HTTPS")
        status = subprocess.run(
            ["sh", str(self.scripts / "termux_hub.sh"), "--status"],
            cwd=self.root,
            env=status_env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn(f"https://127.0.0.1:{port}", status.stdout)
        self.assertIn("last event:", status.stdout)

        stopped = subprocess.run(
            ["sh", str(self.scripts / "termux_hub.sh"), "--stop"],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        _wait_for(
            lambda: "--stop" in voice_log.read_text(encoding="utf-8"),
            message="voice helper stop",
        )
        process.wait(timeout=10)

    def test_reasoning_override_reaches_studio(self):
        self._fake_offgrid()
        port = _free_port()
        self.ports.append(port)
        args = self.root / "args"
        reasoning_env = self.root / "reasoning-env"
        env = self._base_env(
            OFFGRID_HUB_PORT=str(port),
            OFFGRID_REASONING="auto",
            OFFGRID_TEST_ARGS=str(args),
            OFFGRID_TEST_STATE_ENV=str(self.root / "state-env"),
            OFFGRID_TEST_REASONING_ENV=str(reasoning_env),
        )
        process = self._track(
            subprocess.Popen(
                ["sh", str(self.scripts / "termux_hub.sh")],
                cwd=self.root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        )
        _wait_for(
            lambda: args.is_file() and args.stat().st_size,
            message="studio args",
        )
        _wait_for(
            lambda: reasoning_env.is_file() and reasoning_env.stat().st_size,
            message="reasoning env",
        )
        self.assertEqual(reasoning_env.read_text(encoding="utf-8").strip(), "auto")
        stopped = subprocess.run(
            ["sh", str(self.scripts / "termux_hub.sh"), "--stop"],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        process.wait(timeout=10)

    def test_owner_commands_forward_arguments_and_errors(self):
        log = self.root / "helper.log"

        def fake_helper(name: str, body: str) -> None:
            path = self.scripts / name
            path.write_text(
                "import json, os, sys\n"
                f"name = {name!r}\n"
                "with open(os.environ['OFFGRID_TEST_HELPER_LOG'], 'a', encoding='utf-8') as h:\n"
                "    h.write(name + ' ' + json.dumps(sys.argv[1:]) + '\\n')\n"
                + body,
                encoding="utf-8",
            )

        fake_helper(
            "termux_selftest.py",
            "print('selftest-ran')\n",
        )
        fake_helper(
            "termux_pair.py",
            "print('pair-ran')\n",
        )
        fake_helper(
            "termux_backup.py",
            "rc = int(os.environ.get('OFFGRID_TEST_BACKUP_RC', '0'))\n"
            "print('backup-ran', rc)\n"
            "raise SystemExit(rc)\n",
        )
        port = _free_port()
        self.ports.append(port)
        env = {
            **os.environ,
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "OFFGRID_TEST_HELPER_LOG": str(log),
        }
        for name in (
            "OFFGRID_HUB_STATE_DIR",
            "OFFGRID_HUB_KEY_FILE",
            "OFFGRID_HUB_LOG",
            "OFFGRID_HUB_PORT",
            "OFFGRID_HUB_HTTPS",
            "OFFGRID_HUB_CHARGE_OFF",
            "OFFGRID_HUB_CHARGE_ON",
        ):
            env.pop(name, None)
        env["OFFGRID_HUB_PORT"] = str(port)

        def run(*args, extra=None):
            return subprocess.run(
                ["sh", str(self.scripts / "termux_hub.sh"), *args],
                cwd=self.root,
                env={**env, **(extra or {})},
                capture_output=True,
                text=True,
                timeout=20,
            )

        result = run("--self-test", "--json", "--timeout", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selftest-ran", result.stdout)
        calls = log.read_text(encoding="utf-8").splitlines()
        last = json.loads(calls[-1].split(" ", 1)[1])
        self.assertEqual(
            last,
            [
                "--root",
                str(self.root),
                "--port",
                str(port),
                "--json",
                "--timeout",
                "1",
            ],
        )

        for args, expected in (
            (("--pair", "Kitchen tablet"), ["--root", str(self.root), "create", "--label", "Kitchen tablet"]),
            (("--pair",), ["--root", str(self.root), "create"]),
            (("--devices",), ["--root", str(self.root), "devices"]),
            (("--revoke", "dev-123"), ["--root", str(self.root), "revoke", "dev-123"]),
            (("--revoke-all",), ["--root", str(self.root), "revoke-all"]),
        ):
            result = run(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(calls[-1].split(" ", 1)[1]), expected)

        for args in (
            ("--pair", "one", "two"),
            ("--revoke",),
            ("--revoke-all", "extra"),
            ("--backup",),
            ("--restore",),
        ):
            result = run(*args)
            self.assertEqual(result.returncode, 2, args)
            self.assertIn("usage:", result.stderr)

        out = str(self.root / "backup.ogbackup")
        result = run("--backup", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            json.loads(calls[-1].split(" ", 1)[1]),
            [
                "backup",
                "--root",
                str(self.root),
                "--state-dir",
                str(self.state),
                "--out",
                out,
            ],
        )

        archive = str(self.root / "backup.ogbackup")
        result = run("--restore", archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Encrypted backup restored", result.stdout)
        self.assertIn("The hub was not running", result.stdout)
        calls = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            json.loads(calls[-1].split(" ", 1)[1]),
            [
                "restore",
                archive,
                "--root",
                str(self.root),
                "--state-dir",
                str(self.state),
                "--replace",
            ],
        )

        failed = run("--restore", archive, extra={"OFFGRID_TEST_BACKUP_RC": "7"})
        self.assertEqual(failed.returncode, 7, failed.stderr)
        self.assertIn("Restore failed", failed.stdout)

    def test_watchpet_does_not_restart_when_paused_without_a_running_hub(self):
        notices = self.root / "notices"
        started = self.root / "started"
        self._write_tool(
            "termux-notification",
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$*" >> "$OFFGRID_TEST_NOTICES"\n',
        )
        hub = self.scripts / "termux_hub.sh"
        hub.write_text(
            "#!/bin/sh\n"
            'case "${1:-}" in\n'
            "  --status-code) exit 1 ;;\n"
            "  --stop) exit 0 ;;\n"
            "  *) : > \"$OFFGRID_TEST_STARTED\"; exit 0 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        hub.chmod(0o755)
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "battery-pause").write_text("battery is at 15%\n", encoding="utf-8")
        env = {
            **os.environ,
            "HOME": str(self.home),
            "TERMUX_VERSION": "0.118",
            "PREFIX": "/data/data/com.termux",
            "OFFGRID_HUB_STATE_DIR": str(self.state),
            "OFFGRID_HUB_PORT": str(_free_port()),
            "OFFGRID_TEST_NOTICES": str(notices),
            "OFFGRID_TEST_STARTED": str(started),
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        result = subprocess.run(
            ["sh", str(self.scripts / "termux_watchpet.sh"), "--check"],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "status=paused",
            (self.state / "watchpet-last").read_text(encoding="utf-8"),
        )
        self.assertFalse(notices.exists(), "a guard pause must not notify as down")
        self.assertFalse(started.exists(), "a guard pause must not restart the hub")

    def test_boot_open_uses_saved_https_and_starts_voice_helper(self):
        voice_log = self._fake_voice()
        state = self.home / ".offgrid" / "termux-hub"
        state.mkdir(parents=True)
        (state / "hub-https").write_text("1\n", encoding="utf-8")
        port = _free_port()
        self.ports.append(port)
        env = {
            **os.environ,
            "HOME": str(self.home),
            "TERMUX_VERSION": "0.118",
            "PREFIX": "/data/data/com.termux",
            "OFFGRID_HUB_STATE_DIR": str(state),
            "OFFGRID_HUB_PORT": str(port),
            "OFFGRID_BOOT_WAIT_SECONDS": "1",
            "OFFGRID_TEST_VOICE_LOG": str(voice_log),
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        result = subprocess.run(
            ["sh", str(self.scripts / "termux_boot_open.sh")],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        log = (state / "boot-open.log").read_text(encoding="utf-8")
        self.assertIn(f"https://127.0.0.1:{port}/", log)
        self.assertIn("voice helper start requested", log)
        self.assertIn("--start", voice_log.read_text(encoding="utf-8"))

    def test_guard_pause_resume_records_events_and_notifications(self):
        self._fake_offgrid()
        args = self.root / "args"
        notices = self.root / "notices"
        battery_json = self.root / "battery.json"
        battery_json.write_text(
            json.dumps(
                {
                    "percentage": 25,
                    "status": "DISCHARGING",
                    "plugged": "UNPLUGGED",
                    "temperature": 31.0,
                    "health": "GOOD",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self._write_tool(
            "termux-battery-status",
            "#!/bin/sh\ncat \"$OFFGRID_TEST_BATTERY_JSON\"\n",
        )
        self._write_tool(
            "termux-notification",
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_NOTICES\"\n",
        )
        port = _free_port()
        self.ports.append(port)
        python_path = str(REPO_ROOT)
        if os.environ.get("PYTHONPATH"):
            python_path += os.pathsep + os.environ["PYTHONPATH"]
        env = self._base_env(
            OFFGRID_HUB_PORT=str(port),
            OFFGRID_HUB_BATTERY_GUARD="1",
            OFFGRID_HUB_BATTERY_INTERVAL="1",
            OFFGRID_HUB_VOICE_AUTOSTART="0",
            OFFGRID_TEST_ARGS=str(args),
            OFFGRID_TEST_NOTICES=str(notices),
            OFFGRID_TEST_BATTERY_JSON=str(battery_json),
            OFFGRID_POWER_SUPPLY_PATH=str(self.root / "missing-power"),
            PYTHONPATH=python_path,
            PATH=f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
        )
        process = self._track(
            subprocess.Popen(
                ["sh", str(self.scripts / "termux_hub.sh")],
                cwd=self.root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        )
        _wait_for(lambda: args.is_file() and args.stat().st_size, message="studio start")

        battery_json.write_text(
            json.dumps(
                {
                    "percentage": 10,
                    "status": "DISCHARGING",
                    "plugged": "UNPLUGGED",
                    "temperature": 31.0,
                    "health": "GOOD",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        pause_file = self.state / "battery-pause"
        _wait_for(pause_file.exists, timeout=15, message="battery pause marker")
        events_file = self.state / "guard-events.json"
        _wait_for(events_file.is_file, timeout=10, message="guard events file")
        events = json.loads(events_file.read_text(encoding="utf-8"))
        kinds = [event["kind"] for event in events["events"]]
        self.assertIn("paused", kinds)
        paused = [event for event in events["events"] if event["kind"] == "paused"][-1]
        self.assertIn("10%", paused["reason"])
        _wait_for(
            lambda: notices.is_file()
            and "OffGrid paused" in notices.read_text(encoding="utf-8"),
            message="paused notification",
        )
        notice_text = notices.read_text(encoding="utf-8")
        self.assertIn("OffGrid paused", notice_text)
        self.assertIn("10%", notice_text)

        battery_json.write_text(
            json.dumps(
                {
                    "percentage": 35,
                    "status": "DISCHARGING",
                    "plugged": "UNPLUGGED",
                    "temperature": 31.0,
                    "health": "GOOD",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        _wait_for(
            lambda: not pause_file.exists() and args.stat().st_mtime > 0,
            timeout=15,
            message="battery resume",
        )
        _wait_for(
            lambda: "resumed"
            in [
                event["kind"]
                for event in json.loads(events_file.read_text(encoding="utf-8"))["events"]
            ],
            timeout=10,
            message="resumed guard event",
        )
        _wait_for(
            lambda: notices.is_file()
            and "OffGrid resumed" in notices.read_text(encoding="utf-8"),
            message="resumed notification",
        )
        notice_text = notices.read_text(encoding="utf-8")
        self.assertIn("OffGrid resumed", notice_text)

        stopped = subprocess.run(
            ["sh", str(self.scripts / "termux_hub.sh"), "--stop"],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        process.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
