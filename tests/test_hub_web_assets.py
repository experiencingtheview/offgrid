"""Static checks for the hub browser tools and pairing sign-in page."""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = REPO_ROOT / "offgrid" / "web"
INDEX = WEB_ROOT / "index.html"
LOGIN = WEB_ROOT / "login.html"
HUB_JS = WEB_ROOT / "offgrid-hub.js"
HUB_CSS = WEB_ROOT / "offgrid-hub.css"


class HubWebAssetTests(unittest.TestCase):
    def setUp(self):
        self.index = INDEX.read_text(encoding="utf-8")
        self.login = LOGIN.read_text(encoding="utf-8")
        self.script = HUB_JS.read_text(encoding="utf-8")
        self.styles = HUB_CSS.read_text(encoding="utf-8")

    def test_index_loads_hub_assets_without_duplicating_chat_bundle(self):
        self.assertIn('<link href="./offgrid-hub.css" rel="stylesheet">', self.index)
        self.assertIn('<script src="./offgrid-hub.js" defer></script>', self.index)
        self.assertLess(self.index.index("offgrid-hub.css"), self.index.index("</head>"))
        self.assertLess(self.index.index("offgrid-hub.js"), self.index.index("</head>"))
        self.assertEqual(self.index.count("./offgrid.min.js"), 1)
        self.assertIn('id="offgrid-badge"', self.index)
        self.assertTrue(HUB_JS.is_file() and HUB_JS.stat().st_size > 1000)
        self.assertTrue(HUB_CSS.is_file() and HUB_CSS.stat().st_size > 1000)

    def test_login_keeps_access_key_and_adds_pairing_code_path(self):
        self.assertIn('id="access-key"', self.login)
        self.assertIn('endpoint: "/v1/offgrid/session"', self.login)
        self.assertIn('id="pair-form"', self.login)
        self.assertIn('id="pair-code"', self.login)
        self.assertIn('name="pair_code"', self.login)
        self.assertIn('autocomplete="one-time-code"', self.login)
        self.assertIn('id="pair-device-label"', self.login)
        self.assertIn('name="device_label"', self.login)
        self.assertIn('endpoint: "/v1/offgrid/login"', self.login)
        self.assertIn("pair_code: code", self.login)
        self.assertIn("device_label: label", self.login)
        self.assertIn('credentials: "same-origin"', self.login)
        self.assertIn("Too many attempts", self.login)
        self.assertIn("window.location.replace(target)", self.login)
        # The existing local redirect guard must remain in place.
        self.assertIn('next.startsWith("/") && !next.startsWith("//")', self.login)
        self.assertNotIn("console.log", self.login)
        self.assertNotIn("innerHTML", self.login)

    def test_hub_script_covers_all_hub_endpoints(self):
        expected = (
            "/v1/offgrid/pair/code",
            "/v1/offgrid/devices",
            "/v1/offgrid/devices/revoke",
            "/v1/offgrid/devices/revoke-all",
            "/v1/offgrid/history",
            "/v1/offgrid/history/export",
            "/v1/offgrid/history/get",
            "/v1/offgrid/history/save",
            "/v1/offgrid/history/delete",
            "/v1/offgrid/history/delete-all",
            "/v1/offgrid/history/delete-memory",
            "/v1/offgrid/guard",
            "/v1/offgrid/chat/cancel",
            "/v1/offgrid/wall",
            "/v1/offgrid/wall/lock",
            "/v1/offgrid/wall/unlock",
            "/v1/offgrid/wall/pin",
            "/v1/offgrid/wall/auto-lock",
            "/v1/offgrid/wall/activity",
            "/v1/offgrid/tls",
            "/v1/offgrid/fleet",
            "/v1/offgrid/fleet/wake",
            "/v1/chat/completions",
        )
        for endpoint in expected:
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, self.script)

    def test_hub_script_uses_safe_dom_and_expected_features(self):
        self.assertIn('credentials: "same-origin"', self.script)
        self.assertIn("textContent", self.script)
        self.assertGreaterEqual(self.script.count("textContent"), 15)
        self.assertIn("AbortController", self.script)
        self.assertIn("MutationObserver", self.script)
        self.assertIn("DOMParser", self.script)
        self.assertIn("window.confirm(", self.script)
        self.assertIn("offgrid-hub-lock-overlay", self.script)
        self.assertIn("offgrid-hub-guard-banner", self.script)
        self.assertIn('src="./offgrid-wall.js" defer', self.index)  # existing wall control stays separate
        self.assertIn('src="./offgrid-voice.js" defer', self.index)
        # Untrusted chat and server text must not be rendered as HTML.
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            with self.subTest(unsafe=unsafe):
                self.assertNotIn(unsafe, self.script)
        # QR SVG is parsed and rebuilt from an allowlist, never assigned as HTML.
        self.assertIn("allowedElements", self.script)
        self.assertIn('"http://www.w3.org/2000/svg"', self.script)
        self.assertNotIn("createContextualFragment", self.script)
        self.assertNotIn("srcdoc", self.script)

    def test_wall_activity_and_idle_view_are_wired(self):
        self.assertIn('requestJson("/v1/offgrid/wall/activity"', self.script)
        self.assertIn("lastActivityReport", self.script)
        self.assertIn("reportWallActivity", self.script)
        self.assertIn("now - lastActivityReport < 10000", self.script)
        self.assertIn("markActivity(false)", self.script)
        self.assertIn('"click"', self.script)
        # Server returns idle_view; read it before older idle shapes.
        self.assertIn("root.idle_view", self.script)
        self.assertIn("nestedWall.idle_view", self.script)
        self.assertIn("status.idle_view", self.script)
        self.assertLess(self.script.index("root.idle_view"), self.script.index("root.idle,"))
        self.assertIn("wallState.idle.latest_title", self.script)

    def test_shared_chat_ids_and_cancel_are_wired(self):
        self.assertIn('"X-OffGrid-Conversation"', self.script)
        self.assertIn('"X-OffGrid-Request-Id"', self.script)
        self.assertIn("conversationIdFromPayload", self.script)
        self.assertIn("requestBody.conversation_id = currentConversation.id", self.script)
        self.assertIn("request_id: clientRequestId", self.script)
        self.assertIn("parseSseResponse", self.script)
        self.assertIn("currentConversation.id = String(responseConversationId)", self.script)
        self.assertIn("historyConversations.some", self.script)
        # Stop aborts the browser read and asks Studio to cancel the request.
        self.assertIn("cancelRequested = true", self.script)
        self.assertIn("sendController.abort()", self.script)
        self.assertIn("body: { id: requestId }", self.script)
        self.assertIn("Cancellation requested; the local model may finish its current step.", self.script)
        # A new chat adopts the server id; do not unconditionally save twice.
        self.assertIn("if (listed)", self.script)
        self.assertIn("await loadHistory()", self.script)

    def test_hub_styles_cover_panel_banner_overlay_and_wake_button(self):
        for selector in (
            "#offgrid-hub-toggle",
            "#offgrid-hub-panel",
            "#offgrid-hub-guard-banner",
            "#offgrid-hub-lock-overlay",
            "body.offgrid-hub-locked",
            "#offgrid-badge .offgrid-hub-wake",
            "#offgrid-hub-panel .offgrid-hub-tabs",
            "#offgrid-hub-panel .offgrid-hub-messages",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.styles)
        self.assertIn("@media (max-width: 520px)", self.styles)
        self.assertIn("[hidden]", self.styles)

    def test_scripts_have_valid_javascript_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "offgrid-hub.js"
            script_path.write_text(self.script, encoding="utf-8")
            result = subprocess.run(
                [node, "--check", str(script_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            inline = re.findall(r"<script>(.*?)</script>", self.login, re.S)
            self.assertEqual(len(inline), 1)
            login_path = Path(tmp) / "login-inline.js"
            login_path.write_text(inline[0], encoding="utf-8")
            result = subprocess.run(
                [node, "--check", str(login_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
