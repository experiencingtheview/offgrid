"""Wall-phone mode: manifest, fullscreen and wake-lock wiring."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = REPO_ROOT / "offgrid" / "web"
WALL_JS = WEB_ROOT / "offgrid-wall.js"
WALL_CSS = WEB_ROOT / "offgrid-wall.css"
MANIFEST = WEB_ROOT / "offgrid.webmanifest"


class WallModeTests(unittest.TestCase):
    def test_manifest_installs_studio_as_a_standalone_app(self):
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

        self.assertEqual(manifest["name"], "OffGrid Studio")
        self.assertEqual(manifest["short_name"], "OffGrid")
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["scope"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["background_color"], "#111316")
        self.assertEqual(manifest["theme_color"], "#111316")
        icons = manifest["icons"]
        png_sizes = {
            icon["sizes"]
            for icon in icons
            if icon["type"] == "image/png" and icon["purpose"] == "any"
        }
        self.assertEqual(png_sizes, {"192x192", "512x512"})
        self.assertTrue(
            any(icon.get("purpose") == "maskable" for icon in icons)
        )
        svg = next(icon for icon in icons if icon["type"] == "image/svg+xml")
        self.assertEqual(svg["src"], "/offgrid.svg")
        self.assertEqual(svg["sizes"], "any")

    def test_javascript_adds_the_button_before_logout(self):
        script = WALL_JS.read_text(encoding="utf-8")

        self.assertIn('button.id = "offgrid-wall-toggle"', script)
        self.assertIn("actions.insertBefore(button, logout || null)", script)
        self.assertIn('button.setAttribute("aria-pressed", "false")', script)
        self.assertIn('button.textContent = active ? "Exit wall" : "Wall"', script)

    def test_javascript_uses_fullscreen_and_screen_wake_lock(self):
        script = WALL_JS.read_text(encoding="utf-8")

        for expected in (
            "document.documentElement.requestFullscreen",
            "document.exitFullscreen",
            'navigator.wakeLock.request("screen")',
            'document.addEventListener("fullscreenchange"',
            'document.addEventListener("webkitfullscreenchange"',
            'document.addEventListener("visibilitychange"',
            'window.addEventListener("pagehide"',
            "offgrid-wall-mode",
        ):
            self.assertIn(expected, script)

    def test_css_styles_the_wall_state(self):
        styles = WALL_CSS.read_text(encoding="utf-8")

        self.assertIn('#offgrid-wall-toggle[aria-pressed="true"]', styles)
        self.assertIn("body.offgrid-wall-mode", styles)
        self.assertIn("#ff8a3d", styles)

    def test_javascript_parses_with_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, "--check", str(WALL_JS)],
            cwd=WEB_ROOT,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
