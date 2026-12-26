"""Static and fixture checks for the real-browser Command Center check."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "control_browser_check.mjs"
FIXTURE = REPO_ROOT / "scripts" / "control_browser_fixture.py"


class ControlBrowserCheckTests(unittest.TestCase):
    def test_files_exist_and_have_markers(self) -> None:
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(FIXTURE.is_file())
        script = SCRIPT.read_text(encoding="utf-8")
        fixture = FIXTURE.read_text(encoding="utf-8")
        self.assertIn("CONTROL_BROWSER_CHECK_OK", script)
        self.assertIn("CONTROL_BROWSER_CHECK_FAIL", script)
        self.assertIn("DevToolsActivePort", script)
        self.assertIn("Emulation.setDeviceMetricsOverride", script)
        self.assertIn("Runtime.exceptionThrown", script)
        self.assertIn("WebSocket", script)
        # Chromium accessibility-tree names, phone-width overflow for every
        # view, and the real Field large-text control are part of the check.
        self.assertIn("Accessibility.getFullAXTree", script)
        self.assertIn("DOM.describeNode", script)
        self.assertIn("without an accessible name", script)
        self.assertIn("__offgrid_a11y_probe_button__", script)
        self.assertIn("__offgrid_a11y_probe_input__", script)
        # Keyboard-only use, broader control probes, contrast, reduced motion,
        # and 200% zoom layout are part of the check.
        self.assertIn("Input.dispatchKeyEvent", script)
        self.assertIn("positive tabindex", script)
        self.assertIn("no visible focus indicator", script)
        self.assertIn("focus was lost after opening", script)
        self.assertIn("__offgrid_a11y_probe_select__", script)
        self.assertIn("__offgrid_a11y_probe_textarea__", script)
        self.assertIn("__offgrid_a11y_probe_link_button__", script)
        self.assertIn("__offgrid_a11y_probe_checkbox__", script)
        self.assertIn("__offgrid_a11y_probe_radio__", script)
        self.assertIn("__offgrid_a11y_probe_tab__", script)
        self.assertIn("collectContrastIssues", script)
        self.assertIn("text contrast below WCAG AA", script)
        self.assertIn("__offgrid_contrast_probe__", script)
        self.assertIn("__offgrid_motion_probe__", script)
        self.assertIn("prefers-reduced-motion", script)
        self.assertIn("setEmulatedMedia", script)
        self.assertIn("long motion remains", script)
        self.assertIn("200% zoom", script)
        self.assertIn("field-large-text", script)
        self.assertIn("checkNoHorizontalOverflow", script)
        self.assertIn("assertVisibleInViewport", script)
        self.assertIn("make_server", fixture)
        self.assertIn("127.0.0.1", fixture)
        # No third-party Node packages or remote assets.
        self.assertNotIn("from \"playwright", script)
        self.assertNotIn("require(\"", script)
        self.assertNotIn("https://", script)
        self.assertNotIn("http://", script.replace("http://127.0.0.1", ""))

    def test_loopback_card_waits_for_saved_endpoint_refresh(self) -> None:
        script = SCRIPT.read_text(encoding="utf-8")
        clear_marker = "for (const id of ['local-endpoint-status', 'peer-status'])"
        wait_marker = "the saved model endpoint settings to load"
        self.assertIn(clear_marker, script)
        self.assertIn(wait_marker, script)
        clear_at = script.index(clear_marker)
        wait_at = script.index(wait_marker)
        # The views loop clears stale status text before it opens the System view.
        self.assertLess(script.rindex("for (const view of views)", 0, clear_at), clear_at)
        self.assertLess(clear_at, script.index('.nav-button[data-view="${view}"]', clear_at))
        # The wait for fresh saved settings must come before the loopback card.
        self.assertLess(clear_at, wait_at)
        self.assertLess(wait_at, script.index("the loopback endpoint check result and actions"))
        # Edits to the loopback fields dispatch input events so unsaved edits
        # are marked dirty before an automatic refresh can replace them.
        self.assertIn("url.dispatchEvent(new Event('input', { bubbles: true }));", script)
        self.assertIn("model.dispatchEvent(new Event('input', { bubbles: true }));", script)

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

    def test_fixture_starts_local_server_and_stops_on_stdin_close(self) -> None:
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
            line = process.stdout.readline().strip() if process.stdout else ""
            self.assertTrue(line, "fixture printed no startup line")
            info = json.loads(line)
            port = int(info["port"])
            self.assertGreater(port, 0)
            self.assertTrue(Path(info["root"]).is_dir())
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
                data = json.loads(response.read().decode("utf-8"))
            self.assertEqual(data.get("status"), "ok")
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
