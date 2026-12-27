import hashlib
import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import tarfile
import threading
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from offgrid import launch, runtime_identity
from offgrid.http_servers import OffGridHTTPServer

REPO_ROOT = Path(__file__).resolve().parent.parent
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
CSCRIPT = shutil.which("cscript.exe") or shutil.which("cscript")
if not CSCRIPT and os.name == "nt":
    CSCRIPT = str(
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32"
        / "cscript.exe"
    )


def powershell_command(*arguments):
    """Build a PowerShell call that matches the Windows launcher."""
    command = [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive"]
    if os.name == "nt":
        # The launcher passes Bypass; a default Restricted policy must not
        # break the verifier test on Windows.
        command += ["-ExecutionPolicy", "Bypass"]
    return command + list(arguments)

FAKE_OFFGRID = """#!/bin/sh
printf '%s\\n' "$@" > "$OFFGRID_TEST_ARGS"
existing=""
if [ -r "${OFFGRID_MODEL_PID_FILE:-}" ]; then
  read -r existing _ < "$OFFGRID_MODEL_PID_FILE" || true
fi
if [ -n "$existing" ] && kill -0 "$existing" 2>/dev/null; then
  sleep 60
  exit 0
fi
sleep 60 &
pid=$!
stat=$(cat "/proc/$pid/stat") || exit 1
rest=${stat##*) }
set -- $rest
start=-
if [ "$#" -ge 20 ]; then
  shift 19
  start=$1
fi
boot=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || true)
[ -n "$boot" ] || boot=-
printf '%s %s %s\\n' "$pid" "$start" "$boot" > "$OFFGRID_MODEL_PID_FILE"
sleep 60
"""


class LaunchCommandTests(unittest.TestCase):
    def test_no_args_starts_easy_setup(self):
        with patch("offgrid.launch.cli_main", return_value=0) as cli:
            self.assertEqual(launch.main([]), 0)
        cli.assert_called_once_with(["easy"])

    def test_explicit_command_passes_through(self):
        with patch("offgrid.launch.cli_main", return_value=7) as cli:
            self.assertEqual(launch.main(["doctor", "--json"]), 7)
        cli.assert_called_once_with(["doctor", "--json"])


class ShellLauncherTests(unittest.TestCase):
    def test_root_launchers_exist(self):
        for name in ("OffGrid.sh", "OffGrid.command", "OffGrid.bat"):
            self.assertTrue((REPO_ROOT / name).is_file(), name)

    def test_windows_launcher_uses_private_runtime_and_bootstraps(self):
        launcher = (REPO_ROOT / "launch" / "offgrid.bat").read_text(encoding="utf-8")
        # Probe every command with `call` so a test shim can return.
        for expected in (
            "call py -3",
            "call python",
            "call python3",
            "bootstrap.ps1",
            "runtime\\python\\python.exe",
            "goto old_python",
            "goto no_python",
            'set "PYARGS="',
            "OFFGRID_ENDPOINT=%BASE%",
            "easy",
            "pause",
        ):
            self.assertIn(expected, launcher)
        top = (REPO_ROOT / "OffGrid.bat").read_text(encoding="utf-8")
        self.assertIn("launch\\offgrid.bat", top)
        self.assertIn("Extract the whole zip", top)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_launcher_installs_native_engine_and_starts_setup(self):
        path = REPO_ROOT / "scripts" / "termux_setup.sh"
        self.assertTrue(path.is_file())
        self.assertTrue(os.access(path, os.X_OK))
        text = path.read_text(encoding="utf-8")
        for expected in (
            "TERMUX_VERSION",
            "pkg install -y python",
            "pkg install -y llama-cpp",
            "command -v llama-server",
            "pkg install -y libc++",
            "llama-server --version",
            "exec sh \"$ROOT/OffGrid.sh\"",
        ):
            self.assertIn(expected, text)
        proc = subprocess.run(
            ["sh", "-n", str(path)], capture_output=True, text=True, timeout=20
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_launcher_upgrades_a_broken_cpp_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            setup = scripts / "termux_setup.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_setup.sh", setup)

            bin_dir = root / "bin"
            bin_dir.mkdir()
            fixed = root / "runtime-fixed"
            pkg_log = root / "pkg.log"
            pkg = bin_dir / "pkg"
            pkg.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_PKG_LOG\"\n"
                "if [ \"$1\" = install ] && [ \"$3\" = libc++ ]; then\n"
                "  : > \"$OFFGRID_TEST_FIXED\"\n"
                "fi\n",
                encoding="utf-8",
            )
            pkg.chmod(0o755)
            python = bin_dir / "python3"
            python.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            python.chmod(0o755)
            llama = bin_dir / "llama-server"
            llama.write_text(
                "#!/bin/sh\n"
                "if [ ! -f \"$OFFGRID_TEST_FIXED\" ]; then\n"
                "  echo 'cannot locate symbol' >&2\n"
                "  exit 127\n"
                "fi\n"
                "echo 'version: fake'\n",
                encoding="utf-8",
            )
            llama.chmod(0o755)

            args = root / "args"
            (root / "OffGrid.sh").write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$OFFGRID_TEST_ARGS\"\n",
                encoding="utf-8",
            )
            env = {
                **os.environ,
                "HOME": str(root / "home"),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin",
                "OFFGRID_TEST_FIXED": str(fixed),
                "OFFGRID_TEST_PKG_LOG": str(pkg_log),
                "OFFGRID_TEST_ARGS": str(args),
            }
            result = subprocess.run(
                ["sh", str(setup)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("install -y libc++", pkg_log.read_text(encoding="utf-8"))
            self.assertEqual(args.read_text(encoding="utf-8").strip(), "")

    def test_shell_launcher_points_studio_at_the_started_model(self):
        launcher = (REPO_ROOT / "launch" / "offgrid.sh").read_text(encoding="utf-8")
        self.assertIn('export OFFGRID_ENDPOINT="$BASE"', launcher)
        self.assertIn("probe; then", launcher)

    def test_termux_hub_setup_docs_cover_the_no_google_path(self):
        doc = (REPO_ROOT / "docs" / "TERMUX_HUB.md").read_text(encoding="utf-8")
        for expected in (
            "no-root, no-wipe",
            "F-Droid",
            "Google account",
            "termux_hub.sh",
            "termux_watchpet.sh",
            "--status",
            "--stop",
            "--sign-out-all",
            "sign out all",
            "--yes",
            "studio-key",
            "wake lock",
            "battery optimization",
            "Battery and thermal guard",
            "Charge limit with a switched socket or relay",
            "termux-api",
            "pauses Studio at 20%",
            "$HOME/.offgrid/termux-hub/studio-key",
            "$HOME/.offgrid/termux-hub/studio-hub.log",
            "LAN ready",
            "OFFGRID_HUB_FLEET",
            "fleet serve",
            "fleet scan",
            "windows_fleet_startup.ps1",
            "What still has to be tested",
        ):
            self.assertIn(expected, doc)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_status_reports_battery_and_pause_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            home = root / "home"
            home.mkdir()
            battery = root / "battery.json"
            battery.write_text(
                '{"percentage": 15, "status": "DISCHARGING", '
                '"plugged": "UNPLUGGED", "temperature": 31.0, '
                '"health": "GOOD"}\n',
                encoding="utf-8",
            )
            fake = root / "bin" / "termux-battery-status"
            fake.write_text(
                "#!/bin/sh\ncat \"$OFFGRID_TEST_BATTERY_JSON\"\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            env = {
                **os.environ,
                "HOME": str(home),
                "OFFGRID_TEST_BATTERY_JSON": str(battery),
                "PATH": f"{root / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
            }
            status = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIn("battery: 15%", status.stdout)
            self.assertIn("would pause", status.stdout)
            self.assertIn("20%", status.stdout)

            battery.write_text(
                '{"percentage": 85, "status": "CHARGING", '
                '"plugged": "PLUGGED_AC", "temperature": 46.0, '
                '"health": "GOOD"}\n',
                encoding="utf-8",
            )
            status = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIn("temperature", status.stdout)
            self.assertIn("unplug near 80%", status.stdout)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_status_reports_saved_sign_in_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            battery = root / "power_supply" / "battery"
            battery.mkdir(parents=True)
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "present").write_text("1\n", encoding="utf-8")
            (battery / "capacity").write_text("50\n", encoding="utf-8")
            (battery / "status").write_text("Discharging\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "OFFGRID_POWER_SUPPLY_PATH": str(root / "power_supply"),
                "PATH": "/usr/bin:/bin",
            }
            limits = home / ".offgrid" / "termux-hub" / "session-limits"
            limits.parent.mkdir(parents=True)
            limits.write_text(
                "idle=315360000\nttl=315360000\n", encoding="utf-8"
            )

            def status():
                return subprocess.run(
                    [
                        "sh",
                        str(REPO_ROOT / "scripts" / "termux_hub.sh"),
                        "--status",
                    ],
                    cwd=REPO_ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )

            saved = status()
            self.assertEqual(saved.returncode, 0, saved.stderr)
            self.assertIn(
                "sign-in limits: 315360000 s idle, 315360000 s total (saved)",
                saved.stdout,
            )
            self.assertNotIn("saved file is invalid", saved.stdout)

            limits.unlink()
            defaults = status()
            self.assertEqual(defaults.returncode, 0, defaults.stderr)
            self.assertIn("sign-in limits: not saved", defaults.stdout)
            self.assertIn("7 days idle, 30 days total", defaults.stdout)

            for raw in (
                "idle=0\nttl=0\n",
                "idle=2592000\nttl=604800\n",
                "idle=315360000\nttl=oops\n",
                "idle=315360000\n",
            ):
                limits.write_text(raw, encoding="utf-8")
                invalid = status()
                self.assertEqual(invalid.returncode, 0, invalid.stderr)
                self.assertIn(
                    f"sign-in limits: saved file is invalid: {limits}",
                    invalid.stdout,
                )
                self.assertEqual(
                    invalid.stdout.count("saved file is invalid"),
                    1,
                    invalid.stdout,
                )

            limits.unlink()
            target = root / "session-limits-target"
            target.write_text(
                "idle=315360000\nttl=315360000\n", encoding="utf-8"
            )
            limits.symlink_to(target)
            symlink = status()
            self.assertEqual(symlink.returncode, 0, symlink.stderr)
            self.assertIn(
                f"sign-in limits: cannot read {limits} (not a regular file)",
                symlink.stdout,
            )
            limits.unlink()
            limits.mkdir()
            directory = status()
            self.assertEqual(directory.returncode, 0, directory.stderr)
            self.assertIn(
                f"sign-in limits: cannot read {limits} (not a regular file)",
                directory.stdout,
            )

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_sign_out_all_removes_sessions_and_rotates_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            state = home / ".offgrid" / "termux-hub"
            state.mkdir(parents=True)
            key = state / "studio-key"
            key.write_text("old-ten-year-key\n", encoding="utf-8")
            key.chmod(0o600)
            sessions = state / "studio-sessions.json"
            sessions.write_text('{"version": 1, "sessions": {}}\n', encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            }
            for name in (
                "OFFGRID_HUB_STATE_DIR",
                "OFFGRID_HUB_KEY_FILE",
                "OFFGRID_HUB_LOG",
                "OFFGRID_HUB_PORT",
                "OFFGRID_MODEL_PID_FILE",
            ):
                env.pop(name, None)
            env["OFFGRID_HUB_PORT"] = "18102"

            def sign_out(extra_env=None, yes=True):
                run_env = dict(env)
                run_env.update(extra_env or {})
                command = [
                    "sh",
                    str(REPO_ROOT / "scripts" / "termux_hub.sh"),
                    "--sign-out-all",
                ]
                if yes:
                    command.append("--yes")
                return subprocess.run(
                    command,
                    cwd=REPO_ROOT,
                    env=run_env,
                    capture_output=True,
                    text=True,
                    stdin=subprocess.DEVNULL,
                    timeout=20,
                )

            unconfirmed = sign_out(yes=False)
            self.assertEqual(unconfirmed.returncode, 2)
            self.assertIn("add --yes", unconfirmed.stderr)
            self.assertEqual(
                key.read_text(encoding="utf-8").strip(), "old-ten-year-key"
            )
            self.assertTrue(sessions.exists())

            first = sign_out()
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("Signed out every device.", first.stdout)
            self.assertIn("Start the hub again", first.stdout)
            self.assertFalse(sessions.exists())
            first_key = key.read_text(encoding="utf-8").strip()
            self.assertNotEqual(first_key, "old-ten-year-key")
            self.assertGreaterEqual(len(first_key), 32)
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(first_key, first.stdout)

            second = sign_out()
            self.assertEqual(second.returncode, 0, second.stderr)
            second_key = key.read_text(encoding="utf-8").strip()
            self.assertNotEqual(second_key, first_key)

            outside = root / "outside-key"
            outside.write_text("keep this\n", encoding="utf-8")
            key.unlink()
            key.symlink_to(outside)
            refused = sign_out()
            self.assertEqual(refused.returncode, 2)
            self.assertIn("symlink", refused.stderr)
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep this\n")

            key.unlink()
            key.write_text("keep this key\n", encoding="utf-8")
            key.chmod(0o600)
            sessions.write_text('{"version": 1, "sessions": {}}\n', encoding="utf-8")

            class StudioProbe(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"ok")

                def log_message(self, *args):
                    pass

            dummy = OffGridHTTPServer(("127.0.0.1", 0), StudioProbe)
            thread = threading.Thread(target=dummy.serve_forever, daemon=True)
            thread.start()
            try:
                busy = sign_out(
                    {"OFFGRID_HUB_PORT": str(dummy.server_address[1])}
                )
                self.assertEqual(busy.returncode, 2)
                self.assertIn("still answers", busy.stderr)
                self.assertTrue(sessions.exists())
                self.assertEqual(
                    key.read_text(encoding="utf-8").strip(), "keep this key"
                )
            finally:
                dummy.shutdown()
                dummy.server_close()
                thread.join(timeout=5)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_sign_out_all_accepts_the_typed_phrase(self):
        import pty
        import select

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            state = home / ".offgrid" / "termux-hub"
            state.mkdir(parents=True)
            key = state / "studio-key"
            key.write_text("old-key\n", encoding="utf-8")
            key.chmod(0o600)
            sessions = state / "studio-sessions.json"
            sessions.write_text('{"version": 1, "sessions": {}}\n', encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            }
            for name in (
                "OFFGRID_HUB_STATE_DIR",
                "OFFGRID_HUB_KEY_FILE",
                "OFFGRID_HUB_LOG",
                "OFFGRID_MODEL_PID_FILE",
            ):
                env.pop(name, None)
            env["OFFGRID_HUB_PORT"] = "18103"

            master, slave = pty.openpty()
            proc = subprocess.Popen(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--sign-out-all"],
                cwd=REPO_ROOT,
                env=env,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                close_fds=True,
            )
            os.close(slave)
            output = b""

            def drain(timeout):
                nonlocal output
                ready, _, _ = select.select([master], [], [], timeout)
                if not ready:
                    return False
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    return False
                if not chunk:
                    return False
                output += chunk
                return True

            try:
                deadline = time.monotonic() + 15
                while b'Type "sign out all" to continue: ' not in output:
                    if time.monotonic() > deadline:
                        self.fail("the confirmation prompt did not appear")
                    drain(0.5)
                os.write(master, b"sign out all\n")
                deadline = time.monotonic() + 20
                while proc.poll() is None and time.monotonic() < deadline:
                    drain(0.5)
                while drain(0.1):
                    pass
            finally:
                os.close(master)
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)

            text = output.decode("utf-8", "replace")
            self.assertEqual(proc.returncode, 0, text)
            self.assertIn("Confirmed.", text)
            self.assertIn("Signed out every device.", text)
            self.assertFalse(sessions.exists())
            self.assertNotEqual(key.read_text(encoding="utf-8").strip(), "old-key")

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_watchpet_installs_and_restarts_a_stopped_hub(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_watchpet.sh",
                scripts / "termux_watchpet.sh",
            )
            hub = scripts / "termux_hub.sh"
            hub.write_text(
                "#!/bin/sh\n"
                "if [ \"${1:-}\" = \"--stop\" ]; then exit 0; fi\n"
                "if [ \"${1:-}\" = \"--status\" ]; then\n"
                "  if [ \"${OFFGRID_TEST_HUB_RUNNING:-0}\" = \"1\" ]; then\n"
                "    printf '%s\\n' 'OffGrid hub process is running (pid 1).'\n"
                "  else\n"
                "    printf '%s\\n' 'OffGrid hub is not running.'\n"
                "  fi\n"
                "  exit 0\n"
                "fi\n"
                "if [ \"${1:-}\" = \"--status-code\" ]; then\n"
                "  [ \"${OFFGRID_TEST_HUB_RUNNING:-0}\" = \"1\" ] && exit 0 || exit 1\n"
                "fi\n"
                "if [ \"${OFFGRID_TEST_HUB_FAIL:-0}\" = \"1\" ]; then exit 0; fi\n"
                "printf 'mode=%s\\nport=%s\\nstate=%s\\n' \"${OFFGRID_HUB_CHAT_ONLY:-unset}\" \"${OFFGRID_HUB_PORT:-unset}\" \"${OFFGRID_HUB_STATE_DIR:-unset}\" > \"$OFFGRID_TEST_HUB_ENV\"\n"
                "python3 \"$(dirname \"$0\")/health_server.py\" \"${OFFGRID_HUB_PORT:-8099}\" &\n"
                "echo $! > \"$OFFGRID_TEST_HUB_PID\"\n"
                "wait\n",
                encoding="utf-8",
            )
            hub.chmod(0o755)
            (scripts / "health_server.py").write_text(
                "import sys\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "from http.server import BaseHTTPRequestHandler\n"
                "from offgrid.http_servers import OffGridHTTPServer\n"
                "\n"
                "class Handler(BaseHTTPRequestHandler):\n"
                "    def do_GET(self):\n"
                "        self.send_response(200)\n"
                "        self.end_headers()\n"
                "        self.wfile.write(b'ok')\n"
                "\n"
                "    def log_message(self, *args):\n"
                "        pass\n"
                "\n"
                "OffGridHTTPServer(('127.0.0.1', int(sys.argv[1])), Handler).serve_forever()\n",
                encoding="utf-8",
            )
            home = root / "home"
            home.mkdir()
            state = root / "custom" / "termux-hub"
            state.mkdir(parents=True)
            notices = root / "notices.log"
            hub_pid = root / "hub.pid"
            hub_env = root / "hub-env"
            scheduler_log = root / "scheduler.log"
            bin_dir = root / "bin"
            bin_dir.mkdir()
            notification = bin_dir / "termux-notification"
            notification.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_NOTICES\"\n",
                encoding="utf-8",
            )
            notification.chmod(0o755)
            scheduler = bin_dir / "termux-job-scheduler"
            scheduler.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_SCHEDULER\"\n",
                encoding="utf-8",
            )
            scheduler.chmod(0o755)

            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]

            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux/files/usr",
                "OFFGRID_HUB_PORT": str(port),
                "OFFGRID_HUB_STATE_DIR": str(state),
                "OFFGRID_TEST_NOTICES": str(notices),
                "OFFGRID_TEST_SCHEDULER": str(scheduler_log),
                "OFFGRID_TEST_HUB_PID": str(hub_pid),
                "OFFGRID_TEST_HUB_ENV": str(hub_env),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            }
            for name in (
                "OFFGRID_HUB_KEY_FILE",
                "OFFGRID_HUB_LOG",
                "OFFGRID_MODEL_PID_FILE",
            ):
                env.pop(name, None)

            def run(action="--check", extra_env=None):
                run_env = dict(env)
                run_env.update(extra_env or {})
                return subprocess.run(
                    ["sh", str(scripts / "termux_watchpet.sh"), action],
                    cwd=root,
                    env=run_env,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )

            def stop_fake():
                if not hub_pid.exists():
                    return
                try:
                    os.kill(int(hub_pid.read_text().strip()), signal.SIGTERM)
                except (ProcessLookupError, ValueError):
                    pass
                try:
                    hub_pid.unlink()
                except FileNotFoundError:
                    pass

            installed = run("--install")
            self.assertEqual(installed.returncode, 0, installed.stderr)
            scheduler_seen = scheduler_log.read_text(encoding="utf-8")
            self.assertIn("--job-id 8099", scheduler_seen)
            self.assertIn("--period-ms 900000", scheduler_seen)
            self.assertIn("--persisted true", scheduler_seen)
            wrapper = state / "watchpet-job.sh"
            self.assertTrue(wrapper.is_file())
            self.assertEqual(wrapper.stat().st_mode & 0o777, 0o700)
            wrapper_text = wrapper.read_text(encoding="utf-8")
            self.assertIn("--check", wrapper_text)
            self.assertIn(f'OFFGRID_HUB_PORT="{port}"', wrapper_text)
            self.assertIn(f'OFFGRID_HUB_STATE_DIR="{state}"', wrapper_text)

            (state / "battery-pause").write_text("battery is at 15%\n", encoding="utf-8")
            paused = run("--check", {"OFFGRID_TEST_HUB_RUNNING": "1"})
            self.assertEqual(paused.returncode, 0, paused.stderr)
            self.assertFalse(notices.exists())
            self.assertIn(
                "status=paused", (state / "watchpet-last").read_text(encoding="utf-8")
            )
            (state / "battery-pause").unlink()

            (state / "user-stopped").write_text("1\n", encoding="utf-8")
            stopped = run("--check")
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            self.assertFalse(notices.exists())
            self.assertIn(
                "status=stopped", (state / "watchpet-last").read_text(encoding="utf-8")
            )
            (state / "user-stopped").unlink()
            (state / "hub-mode").write_text("full-team\n", encoding="utf-8")

            try:
                restarted = run("--check")
                self.assertEqual(restarted.returncode, 0, restarted.stderr)
                seen = notices.read_text(encoding="utf-8")
                self.assertIn("OffGrid hub is down", seen)
                self.assertIn("OffGrid hub is back", seen)
                self.assertIn(
                    "status=restarted",
                    (state / "watchpet-last").read_text(encoding="utf-8"),
                )
                seen_env = hub_env.read_text(encoding="utf-8")
                self.assertIn("mode=0", seen_env)
                self.assertIn(f"port={port}", seen_env)
                self.assertIn(f"state={state}", seen_env)

                stop_fake()
                time.sleep(1)
                wrapper_env = {
                    key: value
                    for key, value in env.items()
                    if key not in ("OFFGRID_HUB_PORT", "OFFGRID_HUB_STATE_DIR")
                }
                wrapped = subprocess.run(
                    ["sh", str(wrapper)],
                    cwd=root,
                    env=wrapper_env,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                self.assertEqual(wrapped.returncode, 0, wrapped.stderr)
                wrapped_env = hub_env.read_text(encoding="utf-8")
                self.assertIn(f"port={port}", wrapped_env)
                self.assertIn(f"state={state}", wrapped_env)

                stop_fake()
                time.sleep(1)
                failed = run(
                    "--check",
                    {
                        "OFFGRID_TEST_HUB_FAIL": "1",
                        "OFFGRID_WATCHDOG_WAIT_SECONDS": "2",
                    },
                )
                self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
                self.assertIn(
                    "status=failed",
                    (state / "watchpet-last").read_text(encoding="utf-8"),
                )
                self.assertIn(
                    "OffGrid hub is still down",
                    notices.read_text(encoding="utf-8"),
                )
                status = run("--status")
                self.assertEqual(status.returncode, 0, status.stderr)
                self.assertIn("is installed", status.stdout)
                self.assertIn("status=failed", status.stdout)

                removed = run("--remove")
                self.assertEqual(removed.returncode, 0, removed.stderr)
                self.assertIn(
                    "--cancel --job-id 8099",
                    scheduler_log.read_text(encoding="utf-8"),
                )
                self.assertFalse(wrapper.exists())
                self.assertFalse((state / "watchpet-job").exists())
                status = run("--status")
                self.assertIn("is not installed", status.stdout)
            finally:
                stop_fake()

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_watchpet_refuses_outside_termux(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_watchpet.sh",
                scripts / "termux_watchpet.sh",
            )
            home = root / "home"
            home.mkdir()
            env = {
                **os.environ,
                "HOME": str(home),
                "PREFIX": "/usr",
                "PATH": os.environ.get("PATH", ""),
            }
            env.pop("TERMUX_VERSION", None)
            result = subprocess.run(
                ["sh", str(scripts / "termux_watchpet.sh"), "--check"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("run this inside Termux", result.stderr)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_status_falls_back_to_sysfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            battery = root / "power_supply" / "battery"
            battery.mkdir(parents=True)
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "present").write_text("1\n", encoding="utf-8")
            (battery / "capacity").write_text("45\n", encoding="utf-8")
            (battery / "status").write_text("Discharging\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "OFFGRID_POWER_SUPPLY_PATH": str(root / "power_supply"),
                "PATH": "/usr/bin:/bin",
            }
            for raw_temp in ("320", "3200", "32000"):
                (battery / "temp").write_text(raw_temp + "\n", encoding="utf-8")
                status = subprocess.run(
                    ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                    cwd=REPO_ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(status.returncode, 0, status.stderr)
                self.assertIn("battery: 45%", status.stdout)
                self.assertIn("32.0 C", status.stdout)
                self.assertIn("allows the hub", status.stdout)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_status_keeps_battery_when_temperature_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            battery = root / "power_supply" / "battery"
            battery.mkdir(parents=True)
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "present").write_text("1\n", encoding="utf-8")
            (battery / "capacity").write_text("10\n", encoding="utf-8")
            (battery / "status").write_text("Discharging\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")
            (battery / "temp").write_text("-1\n", encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "OFFGRID_POWER_SUPPLY_PATH": str(root / "power_supply"),
                "PATH": "/usr/bin:/bin",
            }
            status = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIn("battery: 10%", status.stdout)
            self.assertIn("temperature reading is invalid", status.stdout)
            self.assertNotIn("battery: unavailable", status.stdout)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_status_survives_unreadable_battery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            env = {
                **os.environ,
                "HOME": str(home),
                "OFFGRID_POWER_SUPPLY_PATH": str(root / "missing"),
                "PATH": "/usr/bin:/bin",
            }
            status = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIn("battery: unavailable", status.stdout)
            self.assertIn("guard:   disabled", status.stdout)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_status_reports_invalid_guard_without_shell_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_HUB_BATTERY_GUARD": "abc",
                "OFFGRID_POWER_SUPPLY_PATH": str(root / "missing"),
                "PATH": "/usr/bin:/bin",
            }
            status = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIn("bad battery policy", status.stdout)
            self.assertIn("correct the battery settings", status.stdout)
            self.assertNotIn("integer expected", status.stderr)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_status_shows_a_configured_charge_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            battery = root / "battery.json"
            battery.write_text(
                '{"percentage": 85, "status": "DISCHARGING", '
                '"plugged": "PLUGGED_USB", "temperature": 32.0, '
                '"health": "GOOD"}\n',
                encoding="utf-8",
            )
            fake = root / "bin" / "termux-battery-status"
            fake.parent.mkdir()
            fake.write_text(
                "#!/bin/sh\ncat \"$OFFGRID_TEST_BATTERY_JSON\"\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            state = home / ".offgrid" / "termux-hub"
            state.mkdir(parents=True)
            (state / "charge-state").write_text(
                '{"state": "off", "battery": 85}\n', encoding="utf-8"
            )
            env = {
                **os.environ,
                "HOME": str(home),
                "OFFGRID_TEST_BATTERY_JSON": str(battery),
                "OFFGRID_HUB_STATE_DIR": str(state),
                "OFFGRID_HUB_CHARGE_OFF": "true",
                "OFFGRID_HUB_CHARGE_ON": "true",
                "PATH": f"{root / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
            }
            status = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIn("charge limit: switch off", status.stdout)
            self.assertIn("stop at 80%", status.stdout)
            self.assertNotIn("unplug near 80%", status.stdout)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_rejects_a_half_charge_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_HUB_CHARGE_OFF": "true",
                "PATH": "/usr/bin:/bin",
            }
            result = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("set both", result.stderr)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_rejects_invalid_thermal_thresholds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_HUB_MAX_TEMP_C": "45.5.5",
            }
            result = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh")],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("temperatures must satisfy", result.stderr)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_termux_hub_pauses_and_resumes_on_battery_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "termux_hub.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_hub.sh", launcher)
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_battery.py",
                root / "scripts" / "termux_battery.py",
            )
            home = root / "home"
            home.mkdir()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            args = root / "args"
            level = root / "level"
            state = home / ".offgrid" / "termux-hub"
            level.write_text("25\n", encoding="utf-8")
            (root / "OffGrid.sh").write_text(FAKE_OFFGRID, encoding="utf-8")
            battery = bin_dir / "termux-battery-status"
            battery.write_text(
                r'''#!/bin/sh
level=$(cat "$OFFGRID_TEST_BATTERY_LEVEL")
temp=$(cat "$OFFGRID_TEST_BATTERY_TEMP")
printf '{"percentage": %s, "status": "DISCHARGING", "plugged": "UNPLUGGED", "temperature": %s, "health": "GOOD"}\n' "$level" "$temp"
''',
                encoding="utf-8",
            )
            battery.chmod(0o755)
            state.mkdir(parents=True)
            (state / "wakelock").write_text("", encoding="utf-8")
            wake_log = root / "wake.log"
            for command, event in (
                ("termux-wake-lock", "lock"),
                ("termux-wake-unlock", "unlock"),
            ):
                helper = bin_dir / command
                helper.write_text(
                    f"#!/bin/sh\nprintf '{event}\\n' "
                    '>> "$OFFGRID_TEST_WAKE_LOG"\n',
                    encoding="utf-8",
                )
                helper.chmod(0o755)
            (root / "temp").write_text("32.0\n", encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_TEST_ARGS": str(args),
                "OFFGRID_TEST_BATTERY_LEVEL": str(level),
                "OFFGRID_TEST_BATTERY_TEMP": str(root / "temp"),
                "OFFGRID_POWER_SUPPLY_PATH": str(root / "missing-power"),
                "OFFGRID_HUB_PORT": "18100",
                "OFFGRID_HUB_BATTERY_INTERVAL": "1",
                "OFFGRID_TEST_WAKE_LOG": str(wake_log),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            }
            for name in ("OFFGRID_MODEL_PID_FILE",):
                env.pop(name, None)
            process = subprocess.Popen(
                ["sh", str(launcher)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )

            def wait_for(path: Path, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if path.is_file() and path.stat().st_size:
                        return
                    time.sleep(0.05)
                self.fail(f"timed out waiting for {path}")

            def wait_dead(pid: int, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        return
                    time.sleep(0.05)
                self.fail(f"process {pid} is still alive")

            def wait_absent(path: Path, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if not path.exists():
                        return
                    time.sleep(0.05)
                self.fail(f"timed out waiting for {path} to be removed")

            supervisor = child = model = new_child = newer_child = 0
            try:
                wait_for(state / "studio.pid")
                wait_for(state / "llama.pid")
                wait_for(args)
                self.assertIn("lock\n", wake_log.read_text(encoding="utf-8"))
                supervisor = int((state / "supervisor.pid").read_text().split()[0])
                child = int((state / "studio.pid").read_text().split()[0])
                model = int((state / "llama.pid").read_text().split()[0])

                level.write_text("10\n", encoding="utf-8")
                wait_for(state / "battery-pause")
                wait_dead(child)
                wait_dead(model)
                wait_absent(state / "studio.pid")
                self.assertTrue((state / "supervisor.pid").exists())
                self.assertIn("unlock\n", wake_log.read_text(encoding="utf-8"))

                second = subprocess.run(
                    ["sh", str(launcher)],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertNotEqual(second.returncode, 0)
                self.assertIn("already running", second.stderr)
                self.assertTrue((state / "battery-pause").exists())

                status = subprocess.run(
                    ["sh", str(launcher), "--status"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(status.returncode, 0, status.stderr)
                self.assertIn("guard:   paused", status.stdout)

                # A sensor that disappears while paused must not silently
                # resume Studio with no protection.
                missing = root / "battery-missing"
                battery.rename(missing)
                try:
                    time.sleep(2.5)
                    self.assertTrue((state / "battery-pause").exists())
                    self.assertFalse((state / "studio.pid").exists())
                    paused_status = subprocess.run(
                        ["sh", str(launcher), "--status"],
                        cwd=root,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                    self.assertEqual(
                        paused_status.returncode, 0, paused_status.stderr
                    )
                    self.assertIn("guard:   paused", paused_status.stdout)
                    self.assertIn("keeping the pause", paused_status.stdout)
                    self.assertNotIn("guard:   disabled", paused_status.stdout)
                finally:
                    missing.rename(battery)

                level.write_text("35\n", encoding="utf-8")
                wait_for(state / "studio.pid")
                new_child = int((state / "studio.pid").read_text().split()[0])
                self.assertNotEqual(new_child, child)
                self.assertTrue((state / "supervisor.pid").exists())
                self.assertFalse((state / "battery-pause").exists())
                self.assertGreaterEqual(
                    wake_log.read_text(encoding="utf-8").count("lock\n"), 2
                )

                (root / "temp").write_text("46.0\n", encoding="utf-8")
                wait_for(state / "battery-pause")
                wait_dead(new_child)
                wait_absent(state / "studio.pid")
                self.assertIn(
                    "45 C", (state / "battery-pause").read_text(encoding="utf-8")
                )
                (root / "temp").write_text("39.0\n", encoding="utf-8")
                wait_for(state / "studio.pid")
                newer_child = int(
                    (state / "studio.pid").read_text().split()[0]
                )
                self.assertNotEqual(newer_child, new_child)
                self.assertFalse((state / "battery-pause").exists())
                self.assertGreaterEqual(
                    wake_log.read_text(encoding="utf-8").count("lock\n"), 3
                )

                stopped = subprocess.run(
                    ["sh", str(launcher), "--stop"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                wait_dead(newer_child)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                for pid in (supervisor, child, model, new_child, newer_child):
                    if pid:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if process.stdout is not None:
                    process.stdout.close()

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_termux_hub_posts_80_percent_charge_notification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "termux_hub.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_hub.sh", launcher)
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_battery.py",
                root / "scripts" / "termux_battery.py",
            )
            home = root / "home"
            home.mkdir()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            args = root / "args"
            notices = root / "notices.log"
            removed = root / "removed.log"
            count_file = root / "notify-count"
            battery_json = root / "battery.json"
            battery_json.write_text(
                '{"percentage": 85, "status": "CHARGING", '
                '"plugged": "PLUGGED_USB", "temperature": 31.0, '
                '"health": "GOOD"}\n',
                encoding="utf-8",
            )
            (root / "OffGrid.sh").write_text(FAKE_OFFGRID, encoding="utf-8")
            battery = bin_dir / "termux-battery-status"
            battery.write_text(
                "#!/bin/sh\ncat \"$OFFGRID_TEST_BATTERY_JSON\"\n",
                encoding="utf-8",
            )
            battery.chmod(0o755)
            notification = bin_dir / "termux-notification"
            notification.write_text(
                "#!/bin/sh\n"
                "case \"$*\" in\n"
                "  *'unplug near 80%'*)\n"
                "    count=0\n"
                "    if [ -f \"$OFFGRID_TEST_NOTIFY_COUNT\" ]; then\n"
                "      read -r count < \"$OFFGRID_TEST_NOTIFY_COUNT\"\n"
                "    fi\n"
                "    count=$((count + 1))\n"
                "    printf '%s\\n' \"$count\" > \"$OFFGRID_TEST_NOTIFY_COUNT\"\n"
                "    [ \"$count\" -ge 2 ] || exit 1\n"
                "    ;;\n"
                "esac\n"
                "printf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_NOTICES\"\n",
                encoding="utf-8",
            )
            notification.chmod(0o755)
            remove = bin_dir / "termux-notification-remove"
            remove.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_REMOVED\"\n",
                encoding="utf-8",
            )
            remove.chmod(0o755)
            for name in ("termux-wake-lock", "termux-wake-unlock"):
                helper = bin_dir / name
                helper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                helper.chmod(0o755)
            state = home / ".offgrid" / "termux-hub"
            state.mkdir(parents=True)
            (state / "wakelock").write_text("", encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_TEST_ARGS": str(args),
                "OFFGRID_TEST_NOTICES": str(notices),
                "OFFGRID_TEST_REMOVED": str(removed),
                "OFFGRID_TEST_NOTIFY_COUNT": str(count_file),
                "OFFGRID_TEST_BATTERY_JSON": str(battery_json),
                "OFFGRID_HUB_PORT": "18101",
                "OFFGRID_HUB_BATTERY_INTERVAL": "1",
                "OFFGRID_POWER_SUPPLY_PATH": str(root / "missing-power"),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            }
            env.pop("OFFGRID_MODEL_PID_FILE", None)
            process = subprocess.Popen(
                ["sh", str(launcher)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            try:
                deadline = time.time() + 15
                seen = ""
                while time.time() < deadline and process.poll() is None:
                    if notices.is_file():
                        seen = notices.read_text(encoding="utf-8")
                        if "Unplug the phone" in seen:
                            break
                    time.sleep(0.05)
                self.assertIn("Unplug the phone", seen)
                self.assertIn("unplug near 80%", seen)
                self.assertIn("--priority high", seen)
                self.assertGreaterEqual(
                    int(count_file.read_text(encoding="utf-8").strip()), 2
                )

                battery_json.write_text(
                    '{"percentage": 70, "status": "DISCHARGING", '
                    '"plugged": "UNPLUGGED", "temperature": 31.0, '
                    '"health": "GOOD"}\n',
                    encoding="utf-8",
                )
                deadline = time.time() + 15
                removed_text = ""
                while time.time() < deadline and process.poll() is None:
                    if removed.is_file():
                        removed_text = removed.read_text(encoding="utf-8")
                        if "offgrid-hub-charge" in removed_text:
                            break
                    time.sleep(0.05)
                self.assertIn("offgrid-hub-charge", removed_text)
            finally:
                try:
                    subprocess.run(
                        ["sh", str(launcher), "--stop"],
                        cwd=root,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                except subprocess.TimeoutExpired:
                    pass
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                if process.stdout is not None:
                    process.stdout.close()

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_launcher_is_keyed_and_supervised(self):
        path = REPO_ROOT / "scripts" / "termux_hub.sh"
        self.assertTrue(path.is_file())
        self.assertTrue(os.access(path, os.X_OK))
        text = path.read_text(encoding="utf-8")
        for expected in (
            "TERMUX_VERSION",
            'HUB_HOST="0.0.0.0"',
            'HUB_HOST="127.0.0.1"',
            '--host "$HUB_HOST"',
            "--access-key-file",
            "--session-file",
            "--session-idle-seconds",
            "--session-ttl-seconds",
            "studio-sessions.json",
            "--chat-only",
            "--fleet",
            "OFFGRID_HUB_CHAT_ONLY",
            "OFFGRID_HUB_FLEET",
            "fleet-mode",
            "watch_lan",
            "report_lan_url",
            "LAN_NOTIFIED_IP",
            "LAN_WARNED",
            "LAN_WARN_AFTER",
            "LAN lost; waiting for Wi-Fi.",
            "OffGrid hub is on the phone only",
            "timeout 10",
            "sleep 10",
            "termux-notification",
            "notify_charge",
            "handle_charge_notice",
            "termux-notification-remove",
            "Unplug the phone",
            "LAN ready",
            "termux-wifi-connectioninfo",
            "hub-mode",
            "full-team",
            "--no-open",
            "--status",
            "--stop",
            "--sign-out-all",
            "termux-wake-lock",
            "termux-wake-unlock",
            "OFFGRID_HUB_BATTERY_GUARD",
            "OFFGRID_HUB_BATTERY_MIN",
            "termux_battery.py",
            "battery_check",
            "chmod 600",
            "studio-hub.log",
            "$HOME/.offgrid/termux-hub",
            "trap on_int INT",
        ):
            self.assertIn(expected, text)
        proc = subprocess.run(
            ["sh", "-n", str(path)], capture_output=True, text=True, timeout=20
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        help_proc = subprocess.run(
            ["sh", str(path), "--help"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("--status", help_proc.stdout)
        self.assertIn("--sign-out-all", help_proc.stdout)
        self.assertIn("sign out all", help_proc.stdout)
        self.assertIn("--yes", help_proc.stdout)
        self.assertIn("--stay-signed-in", help_proc.stdout)
        self.assertIn("OFFGRID_HUB_CHAT_ONLY", help_proc.stdout)
        self.assertIn("OFFGRID_HUB_FLEET", help_proc.stdout)

        env = dict(os.environ)
        env.pop("TERMUX_VERSION", None)
        env.pop("PREFIX", None)
        refused = subprocess.run(
            ["sh", str(path)],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(refused.returncode, 2)
        self.assertIn("inside Termux", refused.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "scripts" / "termux_hub.sh"
            copy.parent.mkdir()
            shutil.copy2(path, copy)
            (Path(tmp) / "home").mkdir()
            stop_env = {**env, "HOME": str(Path(tmp) / "home")}
            stopped = subprocess.run(
                ["sh", str(copy), "--stop"],
                cwd=copy.parent.parent,
                env=stop_env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            self.assertIn("not running", stopped.stdout)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    def test_termux_hub_lan_report_retries_and_reports_rejoin(self):
        path = REPO_ROOT / "scripts" / "termux_hub.sh"
        text = path.read_text(encoding="utf-8")
        start = text.index("report_lan_url() {")
        end = text.index("\n}\n", start)
        function = text[start:end + 2]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            notification = bin_dir / "termux-notification"
            notification.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_NOTICES\"\n"
                "if [ -f \"$OFFGRID_TEST_NOTIFY_FAIL\" ]; then\n"
                "  rm -f \"$OFFGRID_TEST_NOTIFY_FAIL\"\n"
                "  exit 1\n"
                "fi\n",
                encoding="utf-8",
            )
            notification.chmod(0o755)
            notices = root / "notices"
            fail_once = root / "fail-once"
            log = root / "log"
            harness = root / "harness.sh"
            harness.write_text(
                "#!/bin/sh\n"
                "set -u\n"
                'LAN_REPORTED_IP=""\n'
                'LAN_NOTIFIED_IP=""\n'
                "LAN_WARNED=0\n"
                "LAN_NO_IP_CHECKS=0\n"
                "LAN_WARN_AFTER=6\n"
                "PORT=8099\n"
                "say() { printf '%s\\n' \"$*\" >> \"$OFFGRID_TEST_LOG\"; }\n"
                "lan_ip() {\n"
                '  [ -n "${OFFGRID_TEST_IP:-}" ] && printf \'%s\\n\' "$OFFGRID_TEST_IP"\n'
                "}\n"
                + function
                + "\nfor ip in \"$@\"; do\n"
                + "  OFFGRID_TEST_IP=$ip\n"
                + "  report_lan_url || true\n"
                + "done\n",
                encoding="utf-8",
            )
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "OFFGRID_TEST_NOTICES": str(notices),
                "OFFGRID_TEST_NOTIFY_FAIL": str(fail_once),
                "OFFGRID_TEST_LOG": str(log),
            }

            def run(*ips):
                proc = subprocess.run(
                    ["sh", str(harness), *ips],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

            run("")
            self.assertFalse(notices.exists())
            self.assertFalse(log.exists())

            fail_once.touch()
            run("192.168.1.50", "192.168.1.50", "192.168.1.50", "", "192.168.1.50")
            log_text = log.read_text()
            self.assertIn("LAN ready: http://192.168.1.50:8099", log_text)
            self.assertIn("LAN lost; waiting for Wi-Fi.", log_text)
            self.assertEqual(log_text.count("LAN ready"), 2)
            notices_text = notices.read_text()
            self.assertIn("OffGrid hub is on the phone only", notices_text)
            self.assertEqual(notices_text.count("--id offgrid-hub-lan"), 4)

            run("", "", "", "", "", "")
            self.assertEqual(notices.read_text().count("--id offgrid-hub-lan"), 5)
            self.assertEqual(log.read_text().count("LAN ready"), 2)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_termux_hub_tracks_and_stops_its_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "termux_hub.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_hub.sh", launcher)
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_battery.py",
                root / "scripts" / "termux_battery.py",
            )
            home = root / "home"
            home.mkdir()
            args = root / "args"
            fake = root / "OffGrid.sh"
            fake.write_text(FAKE_OFFGRID, encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_TEST_ARGS": str(args),
                "OFFGRID_HUB_PORT": "18099",
                "OFFGRID_HUB_BATTERY_GUARD": "0",
                "OFFGRID_HUB_FLEET": "1",
            }
            env.pop("OFFGRID_MODEL_PID_FILE", None)
            process = subprocess.Popen(
                ["sh", str(launcher)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            state = home / ".offgrid" / "termux-hub"

            def wait_for(path: Path, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if path.is_file():
                        return
                    time.sleep(0.05)
                self.fail(f"timed out waiting for {path}")

            def wait_dead(pid: int, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        return
                    time.sleep(0.05)
                self.fail(f"process {pid} is still alive")

            supervisor = child = model = 0
            try:
                wait_for(state / "supervisor.pid")
                wait_for(state / "studio.pid")
                wait_for(state / "llama.pid")
                wait_for(args)
                supervisor = int((state / "supervisor.pid").read_text().split()[0])
                child = int((state / "studio.pid").read_text().split()[0])
                model = int((state / "llama.pid").read_text().split()[0])
                key = state / "studio-key"
                self.assertEqual(key.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    args.read_text(encoding="utf-8").splitlines(),
                    [
                        "studio",
                        "--host",
                        "0.0.0.0",
                        "--port",
                        "18099",
                        "--access-key-file",
                        str(key),
                        "--session-file",
                        str(state / "studio-sessions.json"),
                        "--session-idle-seconds",
                        "604800",
                        "--session-ttl-seconds",
                        "2592000",
                        "--no-open",
                        "--fleet",
                        "--chat-only",
                    ],
                )
                self.assertEqual(
                    (state / "hub-mode").read_text(encoding="utf-8").strip(),
                    "chat-only",
                )
                self.assertEqual(
                    (state / "fleet-mode").read_text(encoding="utf-8").strip(),
                    "fleet",
                )
                for mode_env in (env, {**env, "OFFGRID_HUB_CHAT_ONLY": "0"}):
                    status = subprocess.run(
                        ["sh", str(launcher), "--status"],
                        cwd=root,
                        env=mode_env,
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                    self.assertEqual(status.returncode, 0, status.stderr)
                    self.assertIn("is running", status.stdout)
                    self.assertIn("chat only", status.stdout)
                    self.assertIn("compute: fleet", status.stdout)
                    self.assertIn("peers:", status.stdout)

                os.kill(supervisor, signal.SIGKILL)
                process.wait(timeout=10)
                for pid in (child, model):
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        self.fail(f"child {pid} exited unexpectedly")

                stopped = subprocess.run(
                    ["sh", str(launcher), "--stop"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                wait_dead(child)
                wait_dead(model)
                self.assertFalse((state / "supervisor.pid").exists())
                self.assertFalse((state / "studio.pid").exists())
                self.assertFalse((state / "llama.pid").exists())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                for pid in (supervisor, child, model):
                    if pid:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if process.stdout is not None:
                    process.stdout.close()
                if process.stderr is not None:
                    process.stderr.close()

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_termux_hub_stay_signed_in_is_saved_for_later_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "termux_hub.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_hub.sh", launcher)
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_battery.py",
                root / "scripts" / "termux_battery.py",
            )
            home = root / "home"
            home.mkdir()
            args = root / "args"
            (root / "OffGrid.sh").write_text(FAKE_OFFGRID, encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_TEST_ARGS": str(args),
                "OFFGRID_HUB_PORT": "18098",
                "OFFGRID_HUB_BATTERY_GUARD": "0",
            }
            env.pop("OFFGRID_MODEL_PID_FILE", None)
            env.pop("OFFGRID_HUB_SESSION_IDLE_SECONDS", None)
            env.pop("OFFGRID_HUB_SESSION_TTL_SECONDS", None)
            state = home / ".offgrid" / "termux-hub"
            limits = state / "session-limits"
            processes = []

            def wait_for(path: Path, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if path.is_file():
                        return
                    time.sleep(0.05)
                self.fail(f"timed out waiting for {path}")

            def start(*extra: str):
                args.unlink(missing_ok=True)
                process = subprocess.Popen(
                    ["sh", str(launcher), *extra],
                    cwd=root,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                processes.append(process)
                wait_for(args)
                return process

            def stop() -> None:
                stopped = subprocess.run(
                    ["sh", str(launcher), "--stop"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(stopped.returncode, 0, stopped.stderr)

            try:
                start("--stay-signed-in")
                self.assertEqual(
                    limits.read_text(encoding="utf-8"),
                    "idle=315360000\nttl=315360000\n",
                )
                self.assertEqual(limits.stat().st_mode & 0o777, 0o600)
                saved = args.read_text(encoding="utf-8").splitlines()
                self.assertEqual(
                    saved[saved.index("--session-idle-seconds") + 1],
                    "315360000",
                )
                self.assertEqual(
                    saved[saved.index("--session-ttl-seconds") + 1],
                    "315360000",
                )
                stop()

                start()
                while_running = subprocess.run(
                    ["sh", str(launcher), "--stay-signed-in"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(while_running.returncode, 2)
                self.assertIn("already running", while_running.stderr)
                self.assertEqual(
                    limits.read_text(encoding="utf-8"),
                    "idle=315360000\nttl=315360000\n",
                )
                stop()

                start()
                later = args.read_text(encoding="utf-8").splitlines()
                self.assertEqual(
                    later[later.index("--session-idle-seconds") + 1],
                    "315360000",
                )
                self.assertEqual(
                    later[later.index("--session-ttl-seconds") + 1],
                    "315360000",
                )
                stop()
            finally:
                try:
                    subprocess.run(
                        ["sh", str(launcher), "--stop"],
                        cwd=root,
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=20,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
                for process in processes:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=10)
                    if process.stdout is not None:
                        process.stdout.close()
                    if process.stderr is not None:
                        process.stderr.close()

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_termux_hub_keeps_a_live_model_after_studio_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "termux_hub.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_hub.sh", launcher)
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_battery.py",
                root / "scripts" / "termux_battery.py",
            )
            home = root / "home"
            home.mkdir()
            args = root / "args"
            (root / "OffGrid.sh").write_text(FAKE_OFFGRID, encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_TEST_ARGS": str(args),
                "OFFGRID_HUB_PORT": "18097",
                "OFFGRID_HUB_BATTERY_GUARD": "0",
            }
            env.pop("OFFGRID_MODEL_PID_FILE", None)
            state = home / ".offgrid" / "termux-hub"
            process = subprocess.Popen(
                ["sh", str(launcher)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

            def wait_for(path: Path, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if path.is_file():
                        return
                    time.sleep(0.05)
                self.fail(f"timed out waiting for {path}")

            def wait_absent(path: Path, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if not path.exists():
                        return
                    time.sleep(0.05)
                self.fail(f"timed out waiting for {path} to be removed")

            def wait_dead(pid: int, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        return
                    time.sleep(0.05)
                self.fail(f"process {pid} is still alive")

            supervisor = child = model = restarted = 0
            try:
                wait_for(state / "supervisor.pid")
                wait_for(state / "studio.pid")
                wait_for(state / "llama.pid")
                supervisor = int((state / "supervisor.pid").read_text().split()[0])
                child = int((state / "studio.pid").read_text().split()[0])
                model = int((state / "llama.pid").read_text().split()[0])

                os.kill(child, signal.SIGKILL)
                wait_absent(state / "studio.pid")
                self.assertTrue((state / "llama.pid").exists())
                os.kill(model, 0)

                # The supervisor restarts Studio after five seconds.  The fake
                # launcher reuses a live model record, so this proves the hub
                # kept the original model PID instead of starting a second one.
                wait_for(state / "studio.pid", timeout=15)
                restarted = int(
                    (state / "studio.pid").read_text().split()[0]
                )
                self.assertNotEqual(restarted, child)
                self.assertEqual(
                    int((state / "llama.pid").read_text().split()[0]), model
                )
                os.kill(model, 0)

                stopped = subprocess.run(
                    ["sh", str(launcher), "--stop"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                wait_dead(model)
                self.assertFalse((state / "llama.pid").exists())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                for pid in (supervisor, child, model, restarted):
                    if pid:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if process.stdout is not None:
                    process.stdout.close()
                if process.stderr is not None:
                    process.stderr.close()

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_termux_hub_cleans_up_when_the_terminal_hangs_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "termux_hub.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_hub.sh", launcher)
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_battery.py",
                root / "scripts" / "termux_battery.py",
            )
            home = root / "home"
            home.mkdir()
            args = root / "args"
            (root / "OffGrid.sh").write_text(FAKE_OFFGRID, encoding="utf-8")
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_TEST_ARGS": str(args),
                "OFFGRID_HUB_PORT": "18098",
                "OFFGRID_HUB_BATTERY_GUARD": "0",
            }
            env.pop("OFFGRID_MODEL_PID_FILE", None)
            state = home / ".offgrid" / "termux-hub"
            process = subprocess.Popen(
                ["sh", str(launcher)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

            def wait_for(path: Path, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if path.is_file():
                        return
                    time.sleep(0.05)
                self.fail(f"timed out waiting for {path}")

            def wait_dead(pid: int, timeout: float = 10) -> None:
                deadline = time.time() + timeout
                while time.time() < deadline:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        return
                    time.sleep(0.05)
                self.fail(f"process {pid} is still alive")

            supervisor = child = model = 0
            try:
                wait_for(state / "supervisor.pid")
                wait_for(state / "studio.pid")
                wait_for(state / "llama.pid")
                supervisor = int((state / "supervisor.pid").read_text().split()[0])
                child = int((state / "studio.pid").read_text().split()[0])
                model = int((state / "llama.pid").read_text().split()[0])
                os.kill(supervisor, signal.SIGHUP)
                process.wait(timeout=10)
                wait_dead(child)
                wait_dead(model)
                self.assertFalse((state / "supervisor.pid").exists())
                self.assertFalse((state / "studio.pid").exists())
                self.assertFalse((state / "llama.pid").exists())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                for pid in (supervisor, child, model):
                    if pid:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if process.stdout is not None:
                    process.stdout.close()
                if process.stderr is not None:
                    process.stderr.close()

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_termux_hub_does_not_kill_a_pid_from_a_previous_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            state = home / ".offgrid" / "termux-hub"
            state.mkdir(parents=True)
            sleeper = subprocess.Popen(["sleep", "60"])
            try:
                stat = Path(f"/proc/{sleeper.pid}/stat").read_text()
                rest = stat.rsplit(") ", 1)[1].split()
                start = rest[19]
                (state / "studio.pid").write_text(
                    f"{sleeper.pid} {start} 00000000-0000-0000-0000-000000000000\n"
                )
                env = {**os.environ, "HOME": str(home)}
                env.pop("TERMUX_VERSION", None)
                env.pop("PREFIX", None)
                status = subprocess.run(
                    ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--status"],
                    cwd=REPO_ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(status.returncode, 0, status.stderr)
                self.assertNotIn("leftover", status.stdout)
                stopped = subprocess.run(
                    ["sh", str(REPO_ROOT / "scripts" / "termux_hub.sh"), "--stop"],
                    cwd=REPO_ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                self.assertIsNone(sleeper.poll())
                self.assertFalse((state / "studio.pid").exists())
            finally:
                sleeper.kill()
                sleeper.wait(timeout=10)

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipIf(os.environ.get("TERMUX_VERSION"), "already inside Termux")
    def test_termux_launcher_refuses_a_desktop_terminal(self):
        env = dict(os.environ)
        env.pop("TERMUX_VERSION", None)
        env.pop("PREFIX", None)
        proc = subprocess.run(
            ["sh", str(REPO_ROOT / "scripts" / "termux_setup.sh")],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("inside Termux", proc.stderr)

    def test_termux_shell_launcher_uses_the_system_engine(self):
        launcher = (REPO_ROOT / "launch" / "offgrid.sh").read_text(encoding="utf-8")
        self.assertIn("IS_TERMUX=0", launcher)
        self.assertIn("*com.termux*", launcher)
        self.assertIn('command -v llama-server', launcher)
        self.assertIn("OFFGRID_MODEL_PID_FILE", launcher)

    def test_bootstrap_files_validate_the_runtime(self):
        self.assertTrue((REPO_ROOT / "launch" / "bootstrap.sh").is_file())
        self.assertTrue((REPO_ROOT / "launch" / "bootstrap.ps1").is_file())
        shell = (REPO_ROOT / "launch" / "bootstrap.sh").read_text(encoding="utf-8")
        self.assertIn("runtime/python", shell)
        # The verifier runs before the first version probe of the private tree.
        self.assertLess(
            shell.index('verify_tree "$RUNTIME"'),
            shell.index('"$RUNTIME/bin/python3" -c'),
        )
        self.assertIn("$LASTEXITCODE", (REPO_ROOT / "launch" / "bootstrap.ps1").read_text(encoding="utf-8"))
        self.assertIn("sys.version_info", (REPO_ROOT / "launch" / "bootstrap.ps1").read_text(encoding="utf-8"))

    def test_shipped_python_tree_digests_cover_every_pinned_platform(self):
        table = (REPO_ROOT / "launch" / "python-tree-digests.txt").read_text(
            encoding="utf-8"
        )
        entries = {}
        for line in table.splitlines():
            if not line or line.startswith("#"):
                continue
            key, digest = line.split()
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
            self.assertNotIn(key, entries, f"duplicate digest entry for {key}")
            entries[key] = digest
        self.assertEqual(
            set(entries),
            {
                "darwin-arm64",
                "darwin-x64",
                "linux-arm64",
                "linux-x64",
                "windows-arm64",
                "windows-x64",
            },
        )

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_shell_verifier_reads_runtime_without_executing_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            shutil.copy2(REPO_ROOT / "launch" / "bootstrap.sh", launch / "bootstrap.sh")
            runtime = root / "runtime" / "python"
            (runtime / "bin").mkdir(parents=True)
            marker = root / "executed.txt"
            python = runtime / "bin" / "python3"
            python.write_text(
                "#!/bin/sh\nprintf ran > \"$OFFGRID_TEST_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            expected = runtime_identity.tree_digest(runtime).digest
            env = {
                **os.environ,
                "OFFGRID_TEST_MARKER": str(marker),
                "OFFGRID_RUNTIME_TREE_DIGEST": expected,
            }

            proc = subprocess.run(
                ["sh", str(launch / "bootstrap.sh"), "--verify-only", str(runtime)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(marker.exists(), "verification executed the private runtime")

            python.write_text("tampered\n", encoding="utf-8")
            proc = subprocess.run(
                ["sh", str(launch / "bootstrap.sh"), "--verify-only", str(runtime)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("integrity check", proc.stderr)
            self.assertFalse(marker.exists(), "tampered runtime was executed")

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_shell_bootstrap_does_not_execute_a_damaged_existing_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            shutil.copy2(REPO_ROOT / "launch" / "bootstrap.sh", launch / "bootstrap.sh")
            old_marker = root / "old-executed.txt"
            new_marker = root / "new-executed.txt"
            runtime = root / "runtime" / "python"
            (runtime / "bin").mkdir(parents=True)
            old_python = runtime / "bin" / "python3"
            old_python.write_text(
                "#!/bin/sh\nprintf old > \"$OFFGRID_OLD_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            old_python.chmod(0o755)

            valid = root / "valid" / "python"
            (valid / "bin").mkdir(parents=True)
            new_python = valid / "bin" / "python3"
            new_python.write_text(
                "#!/bin/sh\nprintf new > \"$OFFGRID_NEW_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            new_python.chmod(0o755)
            expected = runtime_identity.tree_digest(valid).digest

            archive = root / ".downloads" / "python-runtime.tar.gz"
            archive.parent.mkdir(parents=True)
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(valid, arcname="python")
            body = archive.read_bytes()
            env = {
                **os.environ,
                "OFFGRID_OLD_MARKER": str(old_marker),
                "OFFGRID_NEW_MARKER": str(new_marker),
                "OFFGRID_RUNTIME_SHA256": hashlib.sha256(body).hexdigest(),
                "OFFGRID_RUNTIME_TREE_DIGEST": expected,
            }
            proc = subprocess.run(
                ["sh", str(launch / "bootstrap.sh")],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(old_marker.exists(), "damaged runtime was executed")
            self.assertTrue(new_marker.exists(), "the verified runtime was not installed")

    def test_posix_launcher_rejects_a_tampered_private_runtime_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            for name in ("offgrid.sh", "bootstrap.sh"):
                shutil.copy2(REPO_ROOT / "launch" / name, launch / name)
            (launch / "offgrid.sh").chmod(0o755)
            runtime = root / "runtime" / "python"
            (runtime / "bin").mkdir(parents=True)
            marker = root / "executed.txt"
            python = runtime / "bin" / "python3"
            python.write_text(
                "#!/bin/sh\nprintf ran > \"$OFFGRID_TEST_MARKER\"\nexit 0\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{root / 'empty-bin'}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_TEST_MARKER": str(marker),
                # Deliberately mismatch the fake runtime tree.
                "OFFGRID_RUNTIME_TREE_DIGEST": "0" * 64,
                "OFFGRID_NO_SERVER": "1",
            }
            (root / "empty-bin").mkdir()
            proc = subprocess.run(
                ["sh", str(launch / "offgrid.sh"), "doctor"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("integrity check", proc.stderr)
            self.assertFalse(marker.exists(), "launcher executed a tampered runtime")

    @unittest.skipUnless(POWERSHELL, "PowerShell is not installed")
    def test_powershell_verifier_reads_runtime_without_executing_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launch = root / "launch"
            launch.mkdir()
            shutil.copy2(REPO_ROOT / "launch" / "bootstrap.ps1", launch / "bootstrap.ps1")
            runtime = root / "runtime" / "python"
            runtime.mkdir(parents=True)
            (runtime / "python.exe").write_text("not an executable here\n", encoding="utf-8")
            marker = root / "executed.txt"
            expected = runtime_identity.tree_digest(runtime).digest
            env = {
                **os.environ,
                "OFFGRID_TEST_MARKER": str(marker),
                "OFFGRID_RUNTIME_TREE_DIGEST": expected,
            }
            proc = subprocess.run(
                powershell_command(
                    "-File",
                    str(launch / "bootstrap.ps1"),
                    "-VerifyOnly",
                    "-RuntimePath",
                    str(runtime),
                ),
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertFalse(marker.exists(), "PowerShell verification executed the runtime")

            (runtime / "python.exe").write_text("tampered\n", encoding="utf-8")
            proc = subprocess.run(
                powershell_command(
                    "-File",
                    str(launch / "bootstrap.ps1"),
                    "-VerifyOnly",
                    "-RuntimePath",
                    str(runtime),
                ),
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(marker.exists(), "tampered runtime was executed")

    def test_windows_launcher_verifies_before_running_python(self):
        launcher = (REPO_ROOT / "launch" / "offgrid.bat").read_text(encoding="utf-8")
        self.assertIn("-VerifyOnly", launcher)
        self.assertLess(launcher.index("call :verify_private"), launcher.index(":check_python"))
        self.assertIn(":private_bad", launcher)

    def test_bootstraps_verify_resume_and_recover_from_interruptions(self):
        shell = (REPO_ROOT / "launch" / "bootstrap.sh").read_text(encoding="utf-8")
        for expected in (
            "-C -",
            "--retry",
            ".part",
            "EXPECTED_SHA256",
            "sha256sum",
            "shasum",
            "A partial download is kept",
            "Free at least 512 MB",
        ):
            self.assertIn(expected, shell)

        powershell = (REPO_ROOT / "launch" / "bootstrap.ps1").read_text(encoding="utf-8")
        for expected in (
            "HttpWebRequest",
            "AddRange",
            "System.Security.Cryptography.SHA256",
            "Start-Sleep",
            ".part",
            "ExpectedSha256",
            "A partial download is kept",
            "Free at least 512 MB",
        ):
            self.assertIn(expected, powershell)
        self.assertNotIn("$input", powershell)

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_bootstrap_shell_parses_with_sh(self):
        proc = subprocess.run(
            ["sh", "-n", str(REPO_ROOT / "launch" / "bootstrap.sh")],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_windows_ci_runs_the_first_run_smoke_test(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("windows_easy_bootstrap:", workflow)
        self.assertIn("tests/windows_easy_smoke.ps1", workflow)

    def test_macos_ci_jobs_use_the_intel_runner_label(self):
        from tests.test_ci_ruleset import _job_blocks, _matrix_values

        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        blocks = _job_blocks(workflow)
        # GitHub's hosted arm64 macOS runners can stay queued and cancel the
        # required macOS checks. Every macOS job must use the Intel image.
        runners = set()
        for job_id, lines in blocks.items():
            matrix = _matrix_values(job_id, lines)
            for line in lines:
                if not line.strip().startswith("runs-on:"):
                    continue
                value = line.split("runs-on:", 1)[1].strip()
                if value == "${{ matrix.runner }}":
                    runners.update(matrix.get("runner", []))
                elif value == "${{ matrix.os }}":
                    runners.update(matrix.get("os", []))
                else:
                    runners.add(value)
        for arm64_label in ("macos-latest", "macos-15", "macos-26"):
            self.assertNotIn(arm64_label, runners)
        self.assertIn("macos-26-intel", runners)
        for job_id in ("portable_easy_bootstrap", "platform-smoke"):
            lines = blocks[job_id]
            matrix = _matrix_values(job_id, lines)
            self.assertIn("macos-latest", matrix.get("os", []))
            self.assertIn("macos-26-intel", matrix.get("runner", []))
            self.assertIn("runs-on: ${{ matrix.runner }}", "\n".join(lines))
        for job_id in ("macos_tree_digest", "macos_desktop", "macos_followups"):
            self.assertIn("runs-on: macos-26-intel", "\n".join(blocks[job_id]))

    def test_macos_ci_runs_tree_digest_parity_with_bsd_tools(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("macos_tree_digest:", workflow)
        self.assertIn("macOS BSD tree digest parity", workflow)
        start = workflow.index("macos_tree_digest:")
        end = workflow.find("\n  windows_tree_digest:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertIn("runs-on: macos-26-intel", job)
        self.assertIn("stat -f", job)
        self.assertIn("readlink", job)
        self.assertIn("shasum", job)
        self.assertIn("PATH=/usr/bin:/bin", job)
        self.assertIn(
            "tests.test_tree_digest_launchers.ShellBootstrapTreeDigestTests", job
        )

    def test_windows_ci_runs_tree_digest_parity_under_bootstrap_powershell(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("windows_tree_digest:", workflow)
        self.assertIn("Windows PowerShell tree digest parity", workflow)
        start = workflow.index("windows_tree_digest:")
        end = workflow.find("\n  windows_desktop:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertIn("Get-Command powershell.exe", job)
        self.assertIn("5.1.", job)
        self.assertIn("OFFGRID_TEST_POWERSHELL", job)
        self.assertIn("tests.test_tree_digest_launchers", job)

    def test_windows_ci_executes_the_launcher_without_python(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("windows_launcher_no_python:", workflow)
        self.assertIn("Windows launcher without Python", workflow)
        self.assertIn("tests/windows_launcher_no_python.ps1", workflow)
        start = workflow.index("windows_launcher_no_python:")
        end = workflow.find("\n  windows_easy_bootstrap:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertNotIn("setup-python", job)
        script = (REPO_ROOT / "tests" / "windows_launcher_no_python.ps1").read_text(encoding="utf-8")
        for expected in (
            "call `\"$Launcher`\" < nul",
            "launch\\offgrid.bat is missing",
            "first run needs a private Python runtime",
            "bootstrap-ran.txt",
            "runtime\\python\\python.exe",
            "models",
            "OFFGRID_ENDPOINT",
            "OFFGRID_NO_SERVER",
        ):
            self.assertIn(expected, script)

    def test_windows_ci_proves_a_tampered_private_runtime_is_never_executed(self):
        workflow = (
            REPO_ROOT / ".github" / "workflows" / "tests.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("tests/windows_launcher_runtime_tamper.ps1", workflow)
        start = workflow.index("windows_launcher:")
        end = workflow.index("\n  windows_launcher_no_python:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertIn("tests/windows_launcher_runtime_tamper.ps1", job)

        script = (
            REPO_ROOT / "tests" / "windows_launcher_runtime_tamper.ps1"
        ).read_text(encoding="utf-8")
        for expected in (
            "OFFGRID_TEST_MARKER",
            "runtime_identity",
            "python-tree-digests.txt",
            "OffGrid.bat",
            "Add-Content",
            "private Python runtime failed its integrity check",
            "python.exe",
        ):
            self.assertIn(expected, script)

    def test_windows_ci_runs_the_bootstrap_checksum_regression_test(self):
        workflow = (
            REPO_ROOT / ".github" / "workflows" / "tests.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("tests/windows_bootstrap_checksum.ps1", workflow)
        start = workflow.index("windows_launcher:")
        end = workflow.index("\n  windows_launcher_no_python:", start)
        self.assertGreater(end, start)
        job = workflow[start:end]
        self.assertIn("tests/windows_bootstrap_checksum.ps1", job)

        script = (
            REPO_ROOT / "tests" / "windows_bootstrap_checksum.ps1"
        ).read_text(encoding="utf-8")
        for expected in (
            "Get-FileHash",
            "PSModulePath",
            "Get-Sha256",
            "Test-Checksum",
            "cannot compute the SHA-256",
            "Windows PowerShell 5.1",
        ):
            self.assertIn(expected, script)

    def test_linux_smoke_isolates_the_runner_python(self):
        script = (REPO_ROOT / "tests" / "linux_easy_smoke.sh").read_text(encoding="utf-8")
        # The Ubuntu runner has Python in /usr/bin, and /bin is normally a
        # symlink to it, so neither directory may remain on PATH.
        self.assertIn('PATH="$BIN"', script)
        self.assertNotIn('PATH="$BIN:/bin"', script)
        self.assertIn("for name in python python3 py", script)

    def test_portable_ci_builds_extracts_and_runs_the_release_zip(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("portable_easy_bootstrap:", workflow)
        self.assertIn("Portable release setup on ${{ matrix.os }}", workflow)

        package_start = workflow.index("  package:")
        package_end = workflow.index("\n  portable_easy_bootstrap:", package_start)
        package = workflow[package_start:package_end]
        self.assertIn("actions/upload-artifact@", package)
        self.assertIn("name: offgrid-portable-zip", package)
        self.assertIn("path: /tmp/offgrid-portable.zip", package)
        self.assertIn("Verify the install manifest", package)
        self.assertIn("/tmp/offgrid-venv/bin/python", package)
        self.assertIn("from offgrid.install_manifest import verify_zip", package)
        self.assertIn("installed-wheel bundle manifest verified", package)
        self.assertLess(
            package.index("offgrid distribute"),
            package.index("from offgrid.install_manifest import verify_zip"),
        )
        self.assertLess(
            package.index("from offgrid.install_manifest import verify_zip"),
            package.index("actions/upload-artifact@"),
        )

        start = workflow.index("portable_easy_bootstrap:")
        end = workflow.index("\n  platform-smoke:", start)
        job = workflow[start:end]
        self.assertIn("needs: [package, windows_runtime_archive]", job)
        self.assertIn("matrix.os", job)
        self.assertIn("launcher: linux", job)
        self.assertIn("launcher: macos", job)
        self.assertIn("launcher: windows", job)
        self.assertIn("actions/download-artifact@", job)
        self.assertIn("name: offgrid-portable-zip", job)
        self.assertIn("tests/portable_zip_smoke.sh", job)
        self.assertIn("tests/portable_zip_smoke.ps1", job)
        self.assertNotIn("setup-python", job)
        self.assertIn("OFFGRID_ENDPOINT", job)
        self.assertIn("OFFGRID_NO_SERVER", job)
        self.assertIn("PORTABLE_EASY_RESULT", workflow)

        posix = (REPO_ROOT / "tests" / "portable_zip_smoke.sh").read_text(encoding="utf-8")
        for expected in (
            "unzip",
            "OffGrid.sh",
            "OffGrid.command",
            "launch/offgrid.sh",
            "offgrid.pyz",
            "-x \"$ROOT/$relative\"",
            ".gguf",
            "linux_easy_smoke.sh",
            "macos_easy_smoke.sh",
            'sh "$HERE/$SMOKE" "$ROOT"',
        ):
            self.assertIn(expected, posix)

        windows = (REPO_ROOT / "tests" / "portable_zip_smoke.ps1").read_text(encoding="utf-8")
        for expected in (
            "Expand-Archive",
            "ExternalAttributes",
            "OffGrid.bat",
            "launch\\offgrid.bat",
            "windows_easy_smoke.ps1",
            ".gguf",
            "runtime\\python",
        ):
            self.assertIn(expected, windows)

    def test_easy_smokes_accept_an_extracted_root(self):
        for name in ("macos_easy_smoke.sh", "linux_easy_smoke.sh"):
            script = (REPO_ROOT / "tests" / name).read_text(encoding="utf-8")
            self.assertIn('ROOT=$(cd "${1:-$HERE/..}" && pwd)', script)

    def test_easy_smokes_bound_the_launcher_wait_and_clean_it_up(self):
        workflow = (
            REPO_ROOT / ".github" / "workflows" / "tests.yml"
        ).read_text(encoding="utf-8")
        start = workflow.index("portable_easy_bootstrap:")
        end = workflow.index("\n  platform-smoke:", start)
        job = workflow[start:end]
        # The watchdog caps a macOS run at 20 minutes and a Linux run at 10,
        # so both must fail with logs before the 30 minute job timeout.
        self.assertIn("timeout-minutes: 30", job)

        cases = (
            ("macos_easy_smoke.sh", "macOS", "OffGrid.command", "900"),
            ("linux_easy_smoke.sh", "Linux", "OffGrid.sh", "300"),
        )
        for name, label, launcher, timeout in cases:
            script = (REPO_ROOT / "tests" / name).read_text(encoding="utf-8")
            # The launcher must replace the background subshell so cleanup
            # stops the setup server itself instead of leaving an orphan.
            self.assertIn(f"exec ./{launcher}", script)
            self.assertIn(f"SETUP_TIMEOUT={timeout}", script)
            self.assertIn("HARD_TIMEOUT=$((SETUP_TIMEOUT + 300))", script)
            self.assertIn("Still waiting for the setup page", script)
            self.assertIn(f'echo "{label} one-click setup smoke test failed: still running', script)
            self.assertIn('kill -TERM "$MAIN_PID"', script)
            self.assertIn('kill -KILL "$MAIN_PID"', script)
            self.assertIn('kill "$WATCHDOG_PID"', script)
            # The watchdog sleeps must not inherit the step output pipes, or a
            # leftover sleep keeps the CI step open after the script exits.
            self.assertIn('sleep "$HARD_TIMEOUT" </dev/null >/dev/null 2>&1', script)
            self.assertIn("sleep 15 </dev/null >/dev/null 2>&1", script)
            # The watchdog must stop its own sleep child when cleanup sends TERM.
            self.assertIn("SLEEP_PID=", script)
            self.assertIn("SLEEP_PID=$!", script)
            self.assertIn('kill "$SLEEP_PID"', script)
            self.assertIn('wait "$SLEEP_PID" || exit 0', script)
            self.assertIn("trap 'if [ -n \"${SLEEP_PID:-}\" ]", script)
            # The wait loop measures real elapsed seconds, not loop attempts.
            self.assertIn("START_TIME=$(date +%s)", script)
            self.assertIn("now=$(date +%s)", script)
            self.assertIn("attempt=$((now - START_TIME))", script)
            self.assertIn("next_notice=$((attempt + 30))", script)
            # Each heartbeat includes the current launcher stage when there is one.
            self.assertIn("grep -E 'OffGrid|Python is ready'", script)
            self.assertIn("Still waiting for the setup page (${attempt}s elapsed): $stage", script)

    def test_macos_smoke_accepts_a_prepared_runtime_archive(self):
        macos = (REPO_ROOT / "tests" / "macos_easy_smoke.sh").read_text(encoding="utf-8")
        self.assertIn("OFFGRID_SMOKE_RUNTIME_ARCHIVE", macos)
        self.assertIn('"$ROOT/.downloads/python-runtime.tar.gz"', macos)
        self.assertIn("the prepared Python archive is missing or unreadable", macos)
        self.assertIn('OFFGRID_RUNTIME_URL="http://127.0.0.1:1/', macos)
        self.assertIn("export OFFGRID_RUNTIME_URL", macos)
        self.assertLess(
            macos.index("OFFGRID_SMOKE_RUNTIME_ARCHIVE"),
            macos.index("exec ./OffGrid.command"),
            "the prepared archive must be in place before the launcher starts",
        )
        linux = (REPO_ROOT / "tests" / "linux_easy_smoke.sh").read_text(encoding="utf-8")
        self.assertNotIn(
            "OFFGRID_SMOKE_RUNTIME_ARCHIVE",
            linux,
            "Linux CI must keep testing the real runtime download",
        )

    def test_shell_bootstrap_tree_digest_and_progress_stages(self):
        shell = (REPO_ROOT / "launch" / "bootstrap.sh").read_text(encoding="utf-8")
        # Read execute bits and byte size with one stat call per file and pick
        # the SHA-256 tool once instead of probing the PATH for every file.
        self.assertIn("stat -c '%a %s'", shell)
        self.assertIn("stat -f '%Lp %z'", shell)
        self.assertNotIn("wc -c", shell)
        self.assertIn("SHA256_TOOL=sha256sum", shell)
        self.assertIn("SHA256_TOOL=shasum", shell)
        self.assertIn("SHA256_TOOL=/usr/bin/shasum", shell)
        self.assertIn("SHA256_TOOL=openssl", shell)
        self.assertIn("SHA256_TOOL=/usr/bin/openssl", shell)
        self.assertIn("sha256_hash()", shell)
        # Long first runs heartbeat the current stage from stdout.
        downloaded = shell.index("OffGrid: verifying the downloaded Python runtime...")
        self.assertLess(downloaded, shell.index('verify_tree "$STAGING"'))
        installing = shell.index("OffGrid: installing the Python runtime...")
        self.assertLess(downloaded, installing)
        self.assertLess(installing, shell.index('mv "$STAGING" "$RUNTIME"'))
        installed = shell.index("OffGrid: verifying the installed Python runtime...")
        self.assertGreater(installed, installing)
        self.assertLess(installed, shell.index('verify_tree "$RUNTIME"', installing))

    def test_ci_jobs_reuse_the_verified_wheel_artifact(self):
        from tests.test_ci_ruleset import _job_blocks

        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("pip install --upgrade pip", workflow)
        self.assertNotIn("python -m pip install .", workflow)
        blocks = _job_blocks(workflow)
        package = "\n".join(blocks["package"])
        self.assertIn("name: offgrid-wheel", package)
        self.assertIn("path: /tmp/offgrid-dist/offgrid-*.whl", package)
        self.assertIn("timeout-minutes: 5", package)
        for job_id in (
            "platform-smoke",
            "windows_desktop",
            "macos_desktop",
            "linux_desktop",
        ):
            job = "\n".join(blocks[job_id])
            self.assertIn("needs: package", job, job_id)
            self.assertIn("name: offgrid-wheel", job, job_id)
            self.assertIn("--no-index --no-deps --find-links", job, job_id)
            self.assertIn("timeout-minutes: 3", job, job_id)
            self.assertIn("WHEEL_DIR: ${{ runner.temp }}/offgrid-wheel", job, job_id)

    def test_ci_macos_smoke_reuses_the_verified_runtime_archive(self):
        from tests.test_ci_ruleset import _job_blocks

        workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        blocks = _job_blocks(workflow)
        runtime_job = "\n".join(blocks["windows_runtime_archive"])
        self.assertIn("scripts/reproducible_python_tree_digests.py", runtime_job)
        self.assertIn('--archive-dir "$RUNNER_TEMP/runtime-archives"', runtime_job)
        self.assertIn(
            "sh launch/bootstrap.sh --verify-only", runtime_job
        )
        self.assertIn("for platform in darwin-arm64 darwin-x64 linux-arm64 linux-x64", runtime_job)
        self.assertIn("name: macos-python-runtime", runtime_job)
        self.assertIn("runtime-archives/darwin-x64.tar.gz", runtime_job)
        self.assertIn("--connect-timeout 20 --max-time 600", runtime_job)
        # The curl limit matches the download step, and the job fits both steps.
        self.assertIn("timeout-minutes: 10", runtime_job)
        self.assertIn("timeout-minutes: 15", runtime_job)
        self.assertIn("timeout-minutes: 30", runtime_job)
        smoke_job = "\n".join(blocks["portable_easy_bootstrap"])
        self.assertIn("Download the verified macOS runtime archive", smoke_job)
        self.assertIn("if: runner.os == 'macOS'", smoke_job)
        self.assertIn("name: macos-python-runtime", smoke_job)
        self.assertIn("OFFGRID_SMOKE_RUNTIME_ARCHIVE: \"${{ runner.os == 'macOS' &&", smoke_job)
        self.assertIn(
            "format('{0}/macos-python-runtime/darwin-x64.tar.gz', runner.temp) || ''",
            smoke_job,
        )
        self.assertNotIn("OFFGRID_SMOKE_RUNTIME_ARCHIVE: ${{ runner.temp }}", smoke_job)
        self.assertIn("if: failure() || cancelled()", smoke_job)

    def test_weekly_macos_workflow_covers_arm64_and_full_suite(self):
        deep = (REPO_ROOT / ".github" / "workflows" / "macos-deep.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("schedule:", deep)
        self.assertIn("workflow_dispatch:", deep)
        self.assertIn("runs-on: macos-latest", deep)
        self.assertIn("./tests/macos_easy_smoke.sh", deep)
        self.assertIn("scripts/run_tests_parallel.py --jobs 4", deep)
        self.assertIn("runs-on: macos-26-intel", deep)
        self.assertIn("timeout-minutes: 25", deep)
        self.assertIn("timeout-minutes: 40", deep)

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_smoke_scripts_parse_with_sh(self):
        for name in (
            "macos_easy_smoke.sh",
            "linux_easy_smoke.sh",
            "portable_zip_smoke.sh",
        ):
            proc = subprocess.run(
                ["sh", "-n", str(REPO_ROOT / "tests" / name)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_launcher_defaults_to_easy_and_passes_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO_ROOT / "launch", root / "launch")
            shutil.copy2(REPO_ROOT / "OffGrid.sh", root / "OffGrid.sh")
            (root / "OffGrid.sh").chmod(0o755)
            (root / "launch" / "offgrid.sh").chmod(0o755)

            bin_dir = root / "bin"
            bin_dir.mkdir()
            record = root / "args.txt"
            fake = bin_dir / "python3"
            fake.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$OFFGRID_TEST_ARGS\"\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_NO_SERVER": "1",
                "OFFGRID_TEST_ARGS": str(record),
            }

            proc = subprocess.run(
                [str(root / "OffGrid.sh")],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                record.read_text(encoding="utf-8").splitlines(),
                ["-m", "offgrid", "easy"],
            )

            proc = subprocess.run(
                [str(root / "OffGrid.sh"), "doctor"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                record.read_text(encoding="utf-8").splitlines(),
                ["-m", "offgrid", "doctor"],
            )

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_launcher_rejects_a_stale_model_pid_before_waiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO_ROOT / "launch", root / "launch")
            shutil.copy2(REPO_ROOT / "OffGrid.sh", root / "OffGrid.sh")
            (root / "OffGrid.sh").chmod(0o755)
            (root / "launch" / "offgrid.sh").chmod(0o755)

            bin_dir = root / "bin"
            bin_dir.mkdir()
            record = root / "args.txt"
            fake = bin_dir / "python3"
            fake.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"-\" ]; then exit 1; fi\n"
                "printf '%s\\n' \"$@\" > \"$OFFGRID_TEST_ARGS\"\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            (root / "run").mkdir()
            # This PID is alive, but its start time and boot ID are deliberately
            # wrong.  The launcher must not spend a minute waiting on it.
            (root / "run" / "llama.pid").write_text(
                f"{os.getpid()} 0 stale-boot\n", encoding="utf-8"
            )
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_MODEL_PID_FILE": str(root / "run" / "llama.pid"),
                "OFFGRID_NO_SERVER": "1",
                "OFFGRID_TEST_ARGS": str(record),
            }

            started = time.monotonic()
            proc = subprocess.run(
                [str(root / "OffGrid.sh"), "doctor"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertLess(time.monotonic() - started, 10)
            self.assertEqual(
                record.read_text(encoding="utf-8").splitlines(),
                ["-m", "offgrid", "doctor"],
            )


class FleetModelLauncherTests(unittest.TestCase):
    """The launcher can start only the model, and still points Studio at it."""

    def _copy_launcher(self, root: Path) -> None:
        shutil.copytree(REPO_ROOT / "launch", root / "launch")
        shutil.copy2(REPO_ROOT / "OffGrid.sh", root / "OffGrid.sh")
        (root / "OffGrid.sh").chmod(0o755)
        (root / "launch" / "offgrid.sh").chmod(0o755)

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_model_only_mode_starts_the_model_without_studio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_launcher(root)
            (root / "models").mkdir()
            (root / "models" / "test.gguf").write_bytes(b"fake")
            started = root / "model-started"
            server = root / "runtime" / "llama" / "llama-server"
            server.parent.mkdir(parents=True)
            server.write_text(
                "#!/bin/sh\n"
                "printf started > \"$OFFGRID_TEST_MODEL_STARTED\"\n"
                "exec sleep 60\n",
                encoding="utf-8",
            )
            server.chmod(0o755)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            record = root / "args.txt"
            python = bin_dir / "python3"
            python.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"-c\" ]; then exit 0; fi\n"
                "if [ \"$1\" = \"-\" ]; then\n"
                "  [ -f \"$OFFGRID_TEST_MODEL_STARTED\" ] && exit 0\n"
                "  exit 1\n"
                "fi\n"
                "printf '%s\\n' \"$@\" > \"$OFFGRID_TEST_ARGS\"\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            pid_file = root / "run" / "llama.pid"
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_TEST_ARGS": str(record),
                "OFFGRID_TEST_MODEL_STARTED": str(started),
                "OFFGRID_MODEL_PID_FILE": str(pid_file),
            }
            proc = subprocess.run(
                ["sh", str(root / "OffGrid.sh"), "__model-start"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            deadline = time.monotonic() + 5
            while not started.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(started.exists())
            self.assertFalse(record.exists())
            self.assertTrue(pid_file.exists())
            pid = int(pid_file.read_text(encoding="utf-8").split()[0])
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_two_model_starts_keep_one_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_launcher(root)
            (root / "models").mkdir()
            (root / "models" / "test.gguf").write_bytes(b"fake")
            started = root / "model-started"
            starts = root / "starts"
            server = root / "runtime" / "llama" / "llama-server"
            server.parent.mkdir(parents=True)
            server.write_text(
                "#!/bin/sh\n"
                "printf 'start\\n' >> \"$OFFGRID_TEST_STARTS\"\n"
                "printf started > \"$OFFGRID_TEST_MODEL_STARTED\"\n"
                "exec sleep 60\n",
                encoding="utf-8",
            )
            server.chmod(0o755)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            record = root / "args.txt"
            python = bin_dir / "python3"
            python.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"-c\" ]; then exit 0; fi\n"
                "if [ \"$1\" = \"-\" ]; then\n"
                "  [ -f \"$OFFGRID_TEST_MODEL_STARTED\" ] && exit 0\n"
                "  exit 1\n"
                "fi\n"
                "printf '%s\\n' \"$@\" > \"$OFFGRID_TEST_ARGS\"\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            pid_file = root / "run" / "llama.pid"
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_TEST_ARGS": str(record),
                "OFFGRID_TEST_STARTS": str(starts),
                "OFFGRID_TEST_MODEL_STARTED": str(started),
                "OFFGRID_MODEL_PID_FILE": str(pid_file),
            }
            first = subprocess.Popen(
                ["sh", str(root / "OffGrid.sh"), "__model-start"],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            second = subprocess.Popen(
                ["sh", str(root / "OffGrid.sh"), "__model-start"],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            _, first_error = first.communicate(timeout=20)
            _, second_error = second.communicate(timeout=20)
            self.assertEqual(first.returncode, 0, first_error)
            self.assertEqual(second.returncode, 0, second_error)
            self.assertEqual(starts.read_text(encoding="utf-8").splitlines(), ["start"])
            self.assertTrue(pid_file.exists())
            self.assertFalse(record.exists())
            pid = int(pid_file.read_text(encoding="utf-8").split()[0])
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    @unittest.skipUnless(os.name == "posix", "shell launchers are POSIX-only")
    def test_a_skipped_model_still_points_studio_at_the_fallback_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_launcher(root)
            (root / "models").mkdir()
            (root / "models" / "test.gguf").write_bytes(b"fake")
            server = root / "runtime" / "llama" / "llama-server"
            server.parent.mkdir(parents=True)
            server.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            server.chmod(0o755)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            record = root / "args.txt"
            python = bin_dir / "python3"
            python.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"-c\" ]; then exit 0; fi\n"
                "if [ \"$1\" = \"-\" ]; then exit 1; fi\n"
                "printf 'endpoint=%s\\nargs=%s\\n' "
                "\"${OFFGRID_ENDPOINT:-}\" \"$*\" > \"$OFFGRID_TEST_ARGS\"\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "OFFGRID_TEST_ARGS": str(record),
                "OFFGRID_NO_SERVER": "1",
            }
            env.pop("OFFGRID_ENDPOINT", None)
            env.pop("OFFGRID_PORT", None)
            proc = subprocess.run(
                ["sh", str(root / "OffGrid.sh"), "studio", "--fleet", "--chat-only"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            recorded = record.read_text(encoding="utf-8").splitlines()
            self.assertEqual(recorded[0], "endpoint=http://127.0.0.1:8089/v1")
            self.assertEqual(
                recorded[1], "args=-m offgrid studio --fleet --chat-only"
            )


class TermuxHubFleetModelTests(unittest.TestCase):
    """The phone model follows the peers while the hub runs."""

    @unittest.skipUnless(os.name == "posix", "Termux uses a POSIX shell")
    @unittest.skipUnless(os.path.isdir("/proc"), "requires /proc process identity")
    def test_fleet_hub_keeps_the_model_off_and_starts_it_when_the_peer_sleeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "termux_hub.sh"
            shutil.copy2(REPO_ROOT / "scripts" / "termux_hub.sh", launcher)
            shutil.copy2(
                REPO_ROOT / "scripts" / "termux_battery.py",
                root / "scripts" / "termux_battery.py",
            )
            home = root / "home"
            home.mkdir()
            (root / ".offgrid").mkdir()
            extra = (
                "printf 'no_server=%s endpoint=%s args=%s\\n' "
                '"${OFFGRID_NO_SERVER:-}" "${OFFGRID_ENDPOINT:-}" "$*" '
                '>> "$OFFGRID_TEST_ENV_LOG"\n'
                'if [ -n "${OFFGRID_NO_SERVER:-}" ]; then\n'
                "  sleep 60\n"
                "  exit 0\n"
                "fi\n"
                'existing=""'
            )
            fake = root / "OffGrid.sh"
            fake.write_text(FAKE_OFFGRID.replace('existing=""', extra), encoding="utf-8")
            args = root / "args"
            env_log = root / "env.log"
            env = {
                **os.environ,
                "HOME": str(home),
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux",
                "OFFGRID_TEST_ARGS": str(args),
                "OFFGRID_TEST_ENV_LOG": str(env_log),
                "OFFGRID_HUB_BATTERY_GUARD": "0",
                "OFFGRID_HUB_FLEET": "1",
                "OFFGRID_HUB_FLEET_INTERVAL": "1",
                "PYTHONPATH": str(REPO_ROOT),
            }
            for name in (
                "OFFGRID_MODEL_PID_FILE",
                "OFFGRID_NO_SERVER",
                "OFFGRID_ENDPOINT",
                "OFFGRID_PORT",
                "OFFGRID_HUB_KEY_FILE",
                "OFFGRID_HUB_LOG",
                "OFFGRID_HUB_STATE_DIR",
            ):
                env.pop(name, None)

            peer_up = [False]
            slots_busy = [False]
            slots_seen = []

            class Peer(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    if not peer_up[0]:
                        self.send_response(503)
                        self.end_headers()
                        return
                    body = json.dumps(
                        {
                            "offgrid": 1,
                            "name": "desk",
                            "tier": "capable",
                            "models": ["peer-model"],
                            "ram_gb": 16,
                            "vram_gb": 0,
                            "accelerators": [],
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *args):
                    pass

            class Slots(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    path = self.path.split("?", 1)[0].rstrip("/") or "/"
                    if path == "/slots":
                        slots_seen.append(bool(slots_busy[0]))
                        status = 200
                        body = json.dumps(
                            [{"is_processing": slots_busy[0]}]
                        ).encode("utf-8")
                    elif path == "/health":
                        status = 200
                        body = b'{"ok": true}'
                    else:
                        status = 404
                        body = b'{"error": "not found"}'
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *args):
                    pass

            peer = OffGridHTTPServer(("127.0.0.1", 0), Peer)
            peer_thread = threading.Thread(target=peer.serve_forever, daemon=True)
            peer_thread.start()
            studio = OffGridHTTPServer(("127.0.0.1", 0), Slots)
            studio_thread = threading.Thread(target=studio.serve_forever, daemon=True)
            studio_thread.start()
            env["OFFGRID_HUB_PORT"] = str(studio.server_address[1])
            try:
                (root / ".offgrid" / "fleet.json").write_text(
                    json.dumps(
                        {
                            "peers": [
                                {
                                    "name": "desk",
                                    "url": "http://127.0.0.1:%s"
                                    % peer.server_address[1],
                                    "token": "",
                                }
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                process = subprocess.Popen(
                    ["sh", str(launcher)],
                    cwd=root,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                state = home / ".offgrid" / "termux-hub"

                def wait_for(path: Path, timeout: float = 10) -> None:
                    deadline = time.time() + timeout
                    while time.time() < deadline:
                        if path.is_file():
                            return
                        time.sleep(0.05)
                    self.fail(f"timed out waiting for {path}")

                def wait_gone(path: Path, timeout: float = 10) -> None:
                    deadline = time.time() + timeout
                    while time.time() < deadline:
                        if not path.exists():
                            return
                        time.sleep(0.05)
                    self.fail(f"timed out waiting for {path} to go")

                def wait_dead(pid: int, timeout: float = 10) -> None:
                    deadline = time.time() + timeout
                    while time.time() < deadline:
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            return
                        # A killed model is a zombie until its wrapper exits.
                        # Like the hub's pid_alive, treat that as dead.
                        try:
                            stat = Path(f"/proc/{pid}/stat").read_text(
                                encoding="utf-8"
                            )
                            state = stat.rsplit(")", 1)[1].split()[0]
                        except (IndexError, OSError):
                            return
                        if state == "Z":
                            return
                        time.sleep(0.05)
                    self.fail(f"process {pid} is still alive")

                def wait_log_line(needle: str, timeout: float = 20) -> None:
                    deadline = time.time() + timeout
                    while time.time() < deadline:
                        if env_log.is_file() and needle in env_log.read_text(
                            encoding="utf-8"
                        ):
                            return
                        time.sleep(0.05)
                    self.fail(f"timed out waiting for {needle!r} in {env_log}")

                def wait_until(predicate, message: str, timeout: float = 10) -> None:
                    deadline = time.time() + timeout
                    while time.time() < deadline:
                        if predicate():
                            return
                        time.sleep(0.05)
                    self.fail(message)

                supervisor = child = model = 0
                try:
                    # 1. No peer: Studio starts the phone model before it loads.
                    wait_for(state / "supervisor.pid")
                    wait_for(state / "studio.pid")
                    wait_for(state / "llama.pid")
                    # The watcher starts before the model; this only covers
                    # a slow runner.
                    wait_for(state / "fleet-watch.pid", timeout=10)
                    wait_for(env_log)
                    model = int(
                        (state / "llama.pid").read_text(encoding="utf-8").split()[0]
                    )
                    self.assertNotIn(
                        "no_server=1", env_log.read_text(encoding="utf-8")
                    )

                    # 2. The peer wakes: the watcher stops the idle phone model.
                    peer_up[0] = True
                    wait_gone(state / "llama.pid", timeout=10)
                    wait_dead(model)

                    # 3. A Studio restart with the peer awake skips the model.
                    child = int(
                        (state / "studio.pid").read_text(encoding="utf-8").split()[0]
                    )
                    os.kill(child, signal.SIGKILL)
                    wait_log_line("no_server=1", timeout=10)
                    wait_gone(state / "llama.pid", timeout=10)

                    # 4. The peer sleeps: the watcher brings the model back.
                    peer_up[0] = False
                    wait_for(state / "llama.pid", timeout=15)
                    self.assertIn(
                        "__model-start", args.read_text(encoding="utf-8")
                    )
                    model = int(
                        (state / "llama.pid").read_text(encoding="utf-8").split()[0]
                    )

                    # 5. The peer returns during a chat: keep the model.
                    slots_busy[0] = True
                    peer_up[0] = True
                    wait_until(
                        lambda: True in slots_seen,
                        "the watcher did not check Studio while it was busy",
                        timeout=10,
                    )
                    self.assertTrue((state / "llama.pid").exists())
                    os.kill(model, 0)

                    # 5b. The key is missing: the busy check cannot run,
                    # so the watcher keeps the model.  The helper unit test
                    # covers status 2; this checks the watcher's decision.
                    key = state / "studio-key"
                    saved_key = state / "studio-key.saved"
                    key.rename(saved_key)
                    try:
                        # Let the watcher see the missing key while Studio
                        # still looks busy, then mark Studio idle.
                        time.sleep(2.5)
                        slots_busy[0] = False
                        time.sleep(2.5)
                        self.assertTrue((state / "llama.pid").exists())
                        os.kill(model, 0)
                    finally:
                        saved_key.rename(key)

                    # 6. The chat ends: stop the model and save RAM.
                    slots_busy[0] = False
                    wait_gone(state / "llama.pid", timeout=15)
                    wait_dead(model)

                    supervisor = int(
                        (state / "supervisor.pid").read_text().split()[0]
                    )
                    child = int((state / "studio.pid").read_text().split()[0])
                finally:
                    subprocess.run(
                        ["sh", str(launcher), "--stop"],
                        cwd=root,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=10)
                    for pid in (supervisor, child, model):
                        if pid:
                            try:
                                os.kill(pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                    if process.stdout is not None:
                        process.stdout.close()
                    if process.stderr is not None:
                        process.stderr.close()
            finally:
                studio.shutdown()
                studio.server_close()
                studio_thread.join(timeout=5)
                peer.shutdown()
                peer.server_close()
                peer_thread.join(timeout=5)


@unittest.skipUnless(
    os.name == "nt" and POWERSHELL and CSCRIPT,
    "Windows PowerShell and Windows Script Host are needed",
)
class WindowsFleetStartupTests(unittest.TestCase):
    """Start the saved fleet peer at sign-in without changing its token."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / "Off Grid Folder"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / ".offgrid").mkdir()
        self.startup = base / "Startup Folder"
        self.task_name = "OffGrid Fleet Peer Test %s" % os.getpid()
        self.vbs = self.root / "scripts" / "windows_fleet_peer.vbs"
        shutil.copy2(
            REPO_ROOT / "scripts" / "windows_fleet_peer.vbs", self.vbs
        )
        self.launcher = self.root / "OffGrid.bat"
        self.launcher.write_bytes(
            b'@echo off\r\n'
            b'echo %* > "%~dp0args.txt"\r\n'
            b'echo %OFFGRID_FLEET_TOKEN% > "%~dp0token-env.txt"\r\n'
            b'exit /b 0\r\n'
        )
        self.token = self.root / ".offgrid" / "fleet-token"
        self.token.write_text("saved-phone-token\n", encoding="ascii")

    def _wrapper(self, *extra):
        env = os.environ.copy()
        env["OFFGRID_PEER_ONCE"] = "1"
        return subprocess.run(
            [CSCRIPT, "//nologo", str(self.vbs), *extra],
            cwd=str(self.root),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def _installer(self, action, *extra):
        arguments = powershell_command(
            "-File",
            str(REPO_ROOT / "scripts" / "windows_fleet_startup.ps1"),
            "-Root",
            str(self.root),
            "-StartupFolder",
            str(self.startup),
            "-TaskName",
            self.task_name,
        )
        arguments.extend(extra)
        arguments.append(action)
        return subprocess.run(
            arguments,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=90,
        )

    def _status_with_prelude(self, prelude):
        def quote(value):
            return "'" + str(value).replace("'", "''") + "'"

        script = REPO_ROOT / "scripts" / "windows_fleet_startup.ps1"
        command = (
            f"{prelude}; & {quote(script)} -Status -Root {quote(self.root)} "
            f"-StartupFolder {quote(self.startup)} -TaskName {quote(self.task_name)}"
        )
        return subprocess.run(
            powershell_command("-Command", command),
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=90,
        )

    def _assert_blocked(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Windows blocked the check", result.stdout)
        self.assertNotIn("Not installed", result.stdout)

    def test_wrapper_starts_fleet_serve_with_the_saved_token(self):
        before = self.token.read_bytes()

        result = self._wrapper()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (self.root / "args.txt").read_text(
            encoding="utf-8", errors="replace"
        )
        self.assertIn("fleet serve", args)
        self.assertIn("--no-token-hint", args)
        token_env = (self.root / "token-env.txt").read_text(
            encoding="utf-8", errors="replace"
        ).strip()
        self.assertEqual(token_env, "saved-phone-token")
        self.assertEqual(self.token.read_bytes(), before)
        log = (self.root / "logs" / "fleet-peer.log").read_text(
            encoding="utf-8", errors="replace"
        )
        self.assertNotIn("saved-phone-token", log)

    def test_wrapper_refuses_a_missing_token_without_starting(self):
        self.token.unlink()

        result = self._wrapper()

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "args.txt").exists())
        log = (self.root / "logs" / "fleet-peer.log").read_text(
            encoding="utf-8", errors="replace"
        )
        self.assertIn("token", log.lower())

    def test_installer_installs_status_and_removes_without_changing_token(self):
        before = self.token.read_bytes()

        result = self._installer("-SignIn")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        shortcut = self.startup / "OffGrid Fleet Peer.lnk"
        self.assertTrue(shortcut.is_file())
        self.assertIn("phone's saved token", result.stdout)
        self.assertEqual(self.token.read_bytes(), before)

        status = self._installer("-Status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("Installed at sign-in:", status.stdout)

        removed = self._installer("-Remove")
        self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
        self.assertFalse(shortcut.exists())
        self.assertEqual(self.token.read_bytes(), before)

    def test_installer_refuses_a_missing_token(self):
        self.token.unlink()

        result = self._installer("-SignIn")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.startup / "OffGrid Fleet Peer.lnk").exists())
        self.assertIn("token", (result.stdout + result.stderr).lower())

    def test_wrapper_uses_the_saved_port(self):
        result = self._wrapper("--port", "8899")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (self.root / "args.txt").read_text(
            encoding="utf-8", errors="replace"
        )
        self.assertIn("--port 8899", args)

    def test_installer_accepts_the_saved_port(self):
        result = self._installer("-SignIn", "-Port", "8899")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Port: 8899", result.stdout)

    def test_status_reports_an_empty_token(self):
        self.token.write_text("", encoding="ascii")

        result = self._installer("-Status")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Not installed", result.stdout)
        self.assertIn("missing or empty", result.stdout)

    def test_status_says_windows_blocked_the_check_on_access_denied(self):
        prelude = (
            "function Get-ScheduledTask { [CmdletBinding()] param([string]$TaskName); "
            "$PSCmdlet.WriteError("
            "[System.Management.Automation.ErrorRecord]::new("
            "[System.UnauthorizedAccessException]::new('Access is denied.'), "
            "'AccessDenied', "
            "[System.Management.Automation.ErrorCategory]::PermissionDenied, "
            "$null)) }"
        )

        result = self._status_with_prelude(prelude)

        self._assert_blocked(result)

    def test_status_says_windows_blocked_when_the_task_query_throws(self):
        prelude = (
            "function Get-ScheduledTask { [CmdletBinding()] param([string]$TaskName); "
            "throw [System.UnauthorizedAccessException]::new('Access is denied.') }"
        )

        result = self._status_with_prelude(prelude)

        self._assert_blocked(result)

    def test_status_says_windows_blocked_when_the_shortcut_is_blocked(self):
        prelude = (
            "function Get-ScheduledTask { [CmdletBinding()] param([string]$TaskName); "
            "$null }; "
            "function Get-ChildItem { [CmdletBinding()] param([string]$LiteralPath, "
            "[switch]$Force); "
            "throw [System.UnauthorizedAccessException]::new('Access is denied.') }"
        )

        result = self._status_with_prelude(prelude)

        self._assert_blocked(result)

    def test_status_says_windows_blocked_when_the_shortcut_read_is_blocked(self):
        prelude = (
            "function Get-ScheduledTask { [CmdletBinding()] param([string]$TaskName); "
            "$null }; "
            "function Get-ChildItem { [CmdletBinding()] param([string]$LiteralPath, "
            "[switch]$Force); $null }; "
            "function Get-Item { [CmdletBinding()] param([string]$LiteralPath); "
            "throw [System.UnauthorizedAccessException]::new('Access is denied.') }"
        )

        result = self._status_with_prelude(prelude)

        self._assert_blocked(result)

    def test_status_stops_on_an_unexpected_task_query_error(self):
        prelude = (
            "function Get-ScheduledTask { [CmdletBinding()] param([string]$TaskName); "
            "$PSCmdlet.WriteError("
            "[System.Management.Automation.ErrorRecord]::new("
            "[System.InvalidOperationException]::new('query failed'), "
            "'QueryFailed', "
            "[System.Management.Automation.ErrorCategory]::InvalidOperation, "
            "$null)) }"
        )

        result = self._status_with_prelude(prelude)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("query failed", result.stdout + result.stderr)
        self.assertNotIn("Not installed", result.stdout)

    def test_status_stops_on_a_terminating_task_query_error(self):
        prelude = (
            "function Get-ScheduledTask { [CmdletBinding()] param([string]$TaskName); "
            "throw [System.InvalidOperationException]::new('query failed') }"
        )

        result = self._status_with_prelude(prelude)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("query failed", result.stdout + result.stderr)
        self.assertNotIn("Not installed", result.stdout)

    def test_scripts_keep_the_token_and_start_the_peer(self):
        vbs = (REPO_ROOT / "scripts" / "windows_fleet_peer.vbs").read_text(
            encoding="utf-8"
        )
        ps1 = (
            REPO_ROOT / "scripts" / "windows_fleet_startup.ps1"
        ).read_text(encoding="utf-8")

        for expected in (
            "fleet-token",
            "fleet serve --no-token-hint",
            "--port",
            "logPath & \".old\"",
            "OFFGRID_PEER_ONCE",
            "OFFGRID_FLEET_TOKEN",
            "will not create a new token",
            "WScript.Quit 1",
            "Restarting it in 15 seconds",
        ):
            self.assertIn(expected, vbs)
        for expected in (
            "-Install",
            "-SignIn",
            "-Remove",
            "-Status",
            "fleet-token",
            "GetFolderPath(\"Startup\")",
            "wscript.exe",
            "CreateShortcut",
            "New-ScheduledTaskTrigger",
            "-AtStartup",
            "Register-ScheduledTask",
            "Unregister-ScheduledTask",
            "Get-ScheduledTask",
            "Get-TaskMatchesWrapper",
            "Get-ShortcutMatchesWrapper",
            "-UserId \"SYSTEM\"",
            "The installer will not make a new token",
            "kept; the phone's saved token is not changed",
            "already installed",
            "It was not removed.",
            "SYSTEM has full control",
            "Port: 8776",
        ):
            self.assertIn(expected, ps1)


class TermuxHubBusyHelperTests(unittest.TestCase):
    """The shell busy helper must compile and report check errors."""

    def test_the_busy_helper_compiles(self):
        script = (REPO_ROOT / "scripts" / "termux_hub.sh").read_text(
            encoding="utf-8"
        )
        start = script.index("studio_busy() {")
        marker = "  busy_code='"
        begin = script.index(marker, start) + len(marker)
        end = script.index("'\n", begin)
        compile(script[begin:end], "termux_hub.studio_busy", "exec")

    @unittest.skipUnless(os.name == "posix", "the busy helper uses a POSIX shell")
    def test_missing_python_or_key_is_an_error(self):
        script = (REPO_ROOT / "scripts" / "termux_hub.sh").read_text(
            encoding="utf-8"
        )
        start = script.index("studio_busy() {")
        end = script.index("\n}\n", start) + 3
        function = script[start:end]
        shell = shutil.which("sh") or "/bin/sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_bin = root / "empty-bin"
            empty_bin.mkdir()
            fake_bin = root / "fake-bin"
            fake_bin.mkdir()
            marker = root / "python-called"
            python = fake_bin / "python3"
            python.write_text(
                '#!/bin/sh\nprintf called > "$OFFGRID_TEST_PYTHON_CALLED"\nexit 1\n',
                encoding="utf-8",
            )
            python.chmod(0o755)
            key = root / "studio-key"
            key.write_text("test-key\n", encoding="utf-8")
            harness = root / "busy-check.sh"
            harness.write_text(
                "#!/bin/sh\n"
                'KEY_FILE="$OFFGRID_TEST_KEY"\n'
                + function
                + "\n"
                "studio_busy\n"
                "status=$?\n"
                'printf "%s\\n" "$status"\n',
                encoding="utf-8",
            )

            def check(path, key_file):
                env = {
                    "HOME": str(root),
                    "PATH": str(path),
                    "OFFGRID_TEST_KEY": str(key_file),
                    "OFFGRID_TEST_PYTHON_CALLED": str(marker),
                }
                return subprocess.run(
                    [shell, str(harness)],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )

            # 2 means "cannot check"; the watcher keeps the phone model.
            missing_python = check(empty_bin, key)
            self.assertEqual(
                missing_python.returncode, 0, missing_python.stderr
            )
            self.assertEqual(missing_python.stdout.strip(), "2")
            self.assertFalse(marker.exists())

            missing_key = check(fake_bin, root / "missing-key")
            self.assertEqual(missing_key.returncode, 0, missing_key.stderr)
            self.assertEqual(missing_key.stdout.strip(), "2")
            self.assertFalse(marker.exists())
