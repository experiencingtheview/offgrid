"""Static and fixture checks for the real-browser Companion link check."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "companion_browser_check.mjs"
FIXTURE = REPO_ROOT / "scripts" / "companion_browser_fixture.py"


class CompanionBrowserCheckTests(unittest.TestCase):
    def test_files_exist_and_have_markers(self) -> None:
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(FIXTURE.is_file())
        script = SCRIPT.read_text(encoding="utf-8")
        fixture = FIXTURE.read_text(encoding="utf-8")
        self.assertIn("COMPANION_BROWSER_CHECK_OK", script)
        self.assertIn("COMPANION_BROWSER_CHECK_FAIL", script)
        self.assertIn("DevToolsActivePort", script)
        self.assertIn("Emulation.setDeviceMetricsOverride", script)
        self.assertIn("Emulation.setUserAgentOverride", script)
        self.assertIn("Emulation.setTouchEmulationEnabled", script)
        self.assertIn("Runtime.exceptionThrown", script)
        self.assertIn("WebSocket", script)
        # Phone-width layout, both pairing paths and the sealed relay inbox.
        self.assertIn("width: 390", script)
        self.assertIn("mobile: true", script)
        self.assertIn("Input.insertText", script)
        self.assertIn("Pair this phone", script)
        self.assertIn("Check relay inbox", script)
        self.assertIn("Linked to Personal phone", script)
        self.assertIn("Opened 1 sealed packet", script)
        self.assertIn("No sealed packets are waiting on the relay", script)
        self.assertIn("Porch sensor hot", script)
        self.assertIn("horizontal overflow", script)
        self.assertIn("link_pairing", fixture)
        self.assertIn("add_alert", fixture)
        self.assertIn("relay_stats", fixture)
        self.assertIn("pair_companion_link", fixture)
        self.assertIn("RelayServer", fixture)
        self.assertIn("PhoneGateway", fixture)
        self.assertIn("127.0.0.1", fixture)
        # No third-party Node packages or remote assets.
        self.assertNotIn('from "playwright', script)
        self.assertNotIn('require("', script)
        self.assertNotIn("https://", script)
        self.assertNotIn("http://", script.replace("http://127.0.0.1", ""))

    def test_node_syntax(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        completed = subprocess.run(
            [node, "--check", str(SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def _read_json_line(self, stream) -> dict:
        for _ in range(20):
            line = stream.readline().strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                return value
        self.fail("fixture did not print a JSON line")

    def test_fixture_starts_and_answers_commands(self) -> None:
        python = os.environ.get("PYTHON") or sys.executable
        if not python:
            self.skipTest("python executable is not available")
        process = subprocess.Popen(
            [python, "-u", str(FIXTURE)],
            cwd=str(REPO_ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertIsNotNone(process.stdout)
            self.assertIsNotNone(process.stdin)
            info = self._read_json_line(process.stdout)
            self.assertTrue(info.get("ready"))
            self.assertGreater(int(info["port"]), 0)
            self.assertIn("/phone/pair/companion?code=", info["pair_url"])
            self.assertTrue(str(info["relay_url"]).startswith("http://127.0.0.1:"))

            process.stdin.write(json.dumps({"id": 1, "cmd": "link_pairing"}) + "\n")
            process.stdin.flush()
            pairing = self._read_json_line(process.stdout)
            self.assertTrue(pairing.get("ok"))
            self.assertTrue(str(pairing["qr_text"]).startswith("offgrid-link:"))
            self.assertIn("/phone/companion/?link=", pairing["url"])

            process.stdin.write(json.dumps({"id": 2, "cmd": "relay_stats"}) + "\n")
            process.stdin.flush()
            stats = self._read_json_line(process.stdout)
            self.assertTrue(stats.get("ok"))
            self.assertEqual(stats["stats"]["envelopes"], 0)
        finally:
            try:
                if process.stdin:
                    process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            if process.stdout:
                process.stdout.close()
            if process.stderr:
                process.stderr.close()


if __name__ == "__main__":
    unittest.main()
