"""Wall-phone helpers: opening the page, restarting the hub and checking it."""

import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from offgrid.http_servers import OffGridHTTPServer

REPO_ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.name == "posix", "wall helpers use a POSIX shell")
class WallPhoneTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        for name in ("termux_wall.sh", "termux_boot_open.sh"):
            target = self.scripts / name
            shutil.copy2(REPO_ROOT / "scripts" / name, target)
            target.chmod(0o755)

        self.home = self.root / "home"
        self.home.mkdir()
        self.state = self.home / ".offgrid" / "termux-hub"
        self.state.mkdir(parents=True)
        self.key = self.state / "studio-key"
        self.key.write_text("test-key\n", encoding="utf-8")
        self.key.chmod(0o600)

        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.hub_log = self.root / "hub.log"
        self.open_log = self.root / "open.log"
        self.started = self.root / "started"

        hub = self.scripts / "termux_hub.sh"
        hub.write_text(
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$*" >> "$OFFGRID_TEST_HUB_LOG"\n'
            'case "${1:-}" in\n'
            '  --status) echo "fake hub status" ;;\n'
            '  --key-mode) echo "600" ;;\n'
            '  --stop) echo "fake hub stopped" ;;\n'
            '  *) : > "$OFFGRID_TEST_STARTED"; echo "fake hub started" ;;\n'
            "esac\n"
            "exit 0\n",
            encoding="utf-8",
        )
        hub.chmod(0o755)

        self._write_tool(
            "am",
            "#!/bin/sh\n"
            'printf \'am %s\\n\' "$*" >> "$OFFGRID_TEST_OPEN_LOG"\n',
        )
        self._write_tool(
            "termux-open-url",
            "#!/bin/sh\n"
            'printf \'termux-open-url %s\\n\' "$*" >> "$OFFGRID_TEST_OPEN_LOG"\n',
        )

        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "TERMUX_VERSION": "0.118",
            "PREFIX": "/data/data/com.termux",
            "PATH": f"{self.bin}{os.pathsep}/usr/bin:/bin",
            "OFFGRID_HUB_STATE_DIR": str(self.state),
            "OFFGRID_HUB_PORT": "8099",
            "OFFGRID_TEST_HUB_LOG": str(self.hub_log),
            "OFFGRID_TEST_OPEN_LOG": str(self.open_log),
            "OFFGRID_TEST_STARTED": str(self.started),
        }

    def _write_tool(self, name, text):
        path = self.bin / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def run_wall(self, *args, env=None):
        return subprocess.run(
            ["sh", str(self.scripts / "termux_wall.sh"), *args],
            cwd=self.root,
            env=env or self.env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def run_boot(self, env):
        return subprocess.run(
            ["sh", str(self.scripts / "termux_boot_open.sh")],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_help_works_without_termux(self):
        env = dict(self.env)
        env.pop("TERMUX_VERSION", None)
        env["PREFIX"] = "/usr"

        result = self.run_wall("--help", env=env)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("status|open|restart|doctor", result.stdout)

    def test_refuses_a_desktop_terminal(self):
        env = dict(self.env)
        env.pop("TERMUX_VERSION", None)
        env["PREFIX"] = "/usr"

        result = self.run_wall("status", env=env)

        self.assertEqual(result.returncode, 1)
        self.assertIn("inside Termux", result.stderr)

    def test_status_uses_the_hub_status(self):
        result = self.run_wall("status")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fake hub status", result.stdout)
        self.assertIn("--status", self.hub_log.read_text(encoding="utf-8"))

    def test_open_prefers_termux_open_url(self):
        result = self.run_wall("open")

        self.assertEqual(result.returncode, 0, result.stderr)
        opened = self.open_log.read_text(encoding="utf-8")
        self.assertIn("termux-open-url http://127.0.0.1:8099/", opened)
        self.assertNotIn("am http://127.0.0.1:8099/", opened)

    def test_open_falls_back_to_am(self):
        tool = self.bin / "termux-open-url"
        tool.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        tool.chmod(0o755)

        result = self.run_wall("open")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "am start -a android.intent.action.VIEW -d http://127.0.0.1:8099/",
            self.open_log.read_text(encoding="utf-8"),
        )

    def test_restart_stops_then_starts_in_the_background(self):
        result = self.run_wall("restart")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Restarted the hub", result.stdout)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.started.exists():
            time.sleep(0.05)
        self.assertTrue(self.started.exists(), "the background hub did not start")
        log = self.hub_log.read_text(encoding="utf-8")
        self.assertIn("--stop", log)

    def test_doctor_reports_the_wall_setup(self):
        boot = self.home / ".termux" / "boot"
        boot.mkdir(parents=True)
        (boot / "offgrid.sh").write_text("#!/bin/sh\n", encoding="utf-8")

        result = self.run_wall("doctor")

        self.assertEqual(result.returncode, 0, result.stderr)
        for expected in (
            "fake hub status",
            "boot hook:",
            "open tools:",
            "key mode: 600",
            "disk free:",
        ):
            self.assertIn(expected, result.stdout)

    def test_boot_open_waits_for_health_and_opens_the_page(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = OffGridHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = dict(self.env)
        env["OFFGRID_HUB_PORT"] = str(server.server_address[1])
        env["OFFGRID_BOOT_WAIT_SECONDS"] = "3"

        result = self.run_boot(env)

        self.assertEqual(result.returncode, 0, result.stderr)
        opened = self.open_log.read_text(encoding="utf-8")
        self.assertIn(f"http://127.0.0.1:{env['OFFGRID_HUB_PORT']}/", opened)
        log = (self.state / "boot-open.log").read_text(encoding="utf-8")
        self.assertIn("opened", log)

    def test_boot_open_fails_safely_without_the_hub(self):
        env = dict(self.env)
        env["OFFGRID_HUB_PORT"] = "1"
        env["OFFGRID_BOOT_WAIT_SECONDS"] = "1"

        result = self.run_boot(env)

        self.assertEqual(result.returncode, 1)
        log = (self.state / "boot-open.log").read_text(encoding="utf-8")
        self.assertIn("did not answer", log)
        self.assertFalse(self.open_log.exists(), "the hub opener must not run without a hub")

    def test_scripts_parse(self):
        for name in ("termux_wall.sh", "termux_boot_open.sh"):
            result = subprocess.run(
                ["sh", "-n", str(self.scripts / name)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
