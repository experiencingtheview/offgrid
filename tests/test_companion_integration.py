"""Integration tests: Command Center routes/UI and phone-hub setup checklist."""

from __future__ import annotations

import json
import re
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from offgrid.control_center import ControlCenterApp
from offgrid.easy import EasyServer, _is_android_termux
from offgrid.phone import PhoneError, PhoneGateway

ROOT = Path(__file__).resolve().parents[1]
CONTROL_DIR = ROOT / "offgrid" / "web" / "control"
WEB_DIR = ROOT / "offgrid" / "web"


class FakeGateway:
    def __init__(self) -> None:
        self.calls = 0
        self.fail = False

    def pair_companion(self):
        self.calls += 1
        if self.fail:
            raise PhoneError("Phone access could not start on port 8790.", 503)
        return {
            "url": "http://192.168.1.20:8790/phone/pair/companion?code=test-code",
            "qr_svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 4"></svg>',
            "companion_url": "http://192.168.1.20:8790/phone/companion/",
            "api_url": "/phone/api/companion",
            "expires_at": 1_800_000_600,
            "expires_in": 600,
            "address": "192.168.1.20",
            "port": 8790,
            "install_note": "Install needs HTTPS or localhost. Use Add to Home Screen instead.",
            "pairing_test": "After pairing, the Companion page loads /phone/api/companion.",
            "privacy": "This page stays on your local network. No account, cloud service or telemetry is used.",
        }


class ControlCompanionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.gateway = FakeGateway()
        self.app = ControlCenterApp(
            self.root,
            clock=lambda: 1_800_000_000.0,
            companion_gateway=self.gateway,
        )

    def test_guided_setup_routes_work_through_command_center(self) -> None:
        status, data = self.app.handle_get("/api/guided-setup")
        self.assertEqual(status, 200)
        self.assertEqual(data["step"], "start")
        self.assertTrue(data["offline_safe"])
        self.assertIn("Show me more", [c["label"] for c in data["controls"]])
        self.assertIn("I've got this", [c["label"] for c in data["controls"]])

        def post(payload):
            return self.app.handle_post("/api/guided-setup", payload)

        status, data = post({"action": "begin"})
        self.assertEqual(status, 200)
        self.assertEqual(data["step"], "start")
        status, data = post({"action": "show_more"})
        self.assertEqual(status, 200)
        self.assertIn("devices.json", data["detail"])
        status, data = post({"action": "got_it"})
        self.assertEqual(status, 200)
        self.assertEqual(data["depth"], "quick")
        self.assertEqual(data["step"], "source")
        status, data = post({"action": "source", "source": "demo"})
        self.assertEqual(status, 200)
        self.assertEqual(data["step"], "pair")
        status, data = post({"action": "pair"})
        self.assertEqual(status, 200)
        self.assertEqual(data["step"], "verify")
        status, data = post({"action": "verify"})
        self.assertEqual(status, 200)
        self.assertEqual(data["step"], "done")
        self.assertTrue(data["completed"])
        self.assertEqual(data["reading"]["value"], "68.5")
        self.assertEqual(data["reading"]["unit"], "F")
        self.assertIn("68.5", " ".join(data["body"]))
        self.assertTrue((self.root / ".offgrid" / "devices.json").is_file())

        status, data = post({"action": "restart"})
        self.assertEqual(status, 200)
        self.assertEqual(data["step"], "start")
        self.assertEqual(data["depth"], "quick")

        status, data = post({"action": "explode"})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        self.assertIn("unknown guided setup action", data["error"])
        status, data = post({"action": "source", "source": "carrier-pigeon"})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        status, data = post({"action": "begin", "extra": True})
        self.assertEqual(status, 400)
        self.assertIn("unknown guided setup field", data["error"])
        status, data = self.app.handle_post("/api/guided-setup", {})
        self.assertEqual(status, 400)
        self.assertIn("action is required", data["error"])

    def test_companion_link_routes_expose_snapshot_tunnel_pairing_and_audit(self) -> None:
        status, data = self.app.handle_get("/api/companion/link")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertFalse(data["link"]["paired"])
        self.assertTrue(data["packet_audit"]["ok"])
        self.assertTrue(data["packet_audit"]["local_traffic_stays_on_lan"])
        rows = {row["kind"]: row for row in data["packet_audit"]["rows"]}
        self.assertFalse(rows["video"]["relayed"])
        self.assertTrue(rows["video"]["on_demand"])
        for kind in ("alert", "message", "report_summary", "ack"):
            self.assertLessEqual(rows[kind]["limit"], 1024)
            self.assertLessEqual(rows[kind]["bytes"], rows[kind]["limit"])

        status, data = self.app.handle_post(
            "/api/companion/link",
            {
                "action": "configure_tunnel",
                "relay": "relay.example.net:51820",
                "lan_cidrs": "192.168.1.0/24",
                "relay_url": "relay.example.net",
            },
        )
        self.assertEqual(status, 200, data)
        tunnel = data["link"]["tunnel"]
        self.assertTrue(tunnel["configured"])
        self.assertTrue(tunnel["cgnat_safe"])
        self.assertTrue(tunnel["outbound_only"])
        self.assertFalse(tunnel["port_forwarding_required"])
        self.assertEqual(
            tunnel["phone_allowed_ips"], ["10.77.0.0/24", "192.168.1.0/24"]
        )
        self.assertTrue(data["phone_qr_svg"].startswith("<svg"))
        self.assertTrue(data["packet_audit"]["ok"])
        self.assertNotIn("push_key", json.dumps(data["link"]))
        conf = (self.root / ".offgrid" / "companion-link" / "hub.conf").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("ListenPort", conf)
        self.assertIn("PersistentKeepalive = 25", conf)
        self.assertNotIn("0.0.0.0/0", conf)
        keys = json.loads(
            (self.root / ".offgrid" / "companion-link" / "keys.json").read_text(
                encoding="utf-8"
            )
        )
        snapshot_text = json.dumps(data["link"])
        for private_name in ("hub_private", "phone_private", "relay_private"):
            self.assertNotIn(keys["tunnel"][private_name], snapshot_text)
        self.assertNotIn(keys["tunnel"]["hub_private"], json.dumps(data))
        self.assertNotIn(keys["tunnel"]["relay_private"], json.dumps(data))
        self.assertEqual(data["phone_config"], (self.root / ".offgrid" / "companion-link" / "phone.conf").read_text(encoding="utf-8"))

        status, data = self.app.handle_post(
            "/api/companion/link",
            {"action": "configure_tunnel", "relay": "192.168.1.9:51820"},
        )
        self.assertEqual(status, 400)
        status, data = self.app.handle_post(
            "/api/companion/link",
            {
                "action": "configure_tunnel",
                "relay": "relay.example.net:51820",
                "lan_cidrs": "0.0.0.0/0",
            },
        )
        self.assertEqual(status, 400)

        status, data = self.app.handle_post(
            "/api/companion/link", {"action": "wan_mode", "mode": "metered"}
        )
        self.assertEqual(status, 200)
        self.assertIn("Mini", data["link"]["wan"]["label"])
        self.assertFalse(data["link"]["wan"]["video_relayed"])
        status, data = self.app.handle_post(
            "/api/companion/link", {"action": "wan_mode", "mode": "free"}
        )
        self.assertEqual(status, 400)

        status, data = self.app.handle_post(
            "/api/companion/link", {"action": "link_pairing"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["qr_text"].startswith("offgrid-link:"))
        self.assertTrue(data["qr_svg"].startswith("<svg"))
        self.assertNotIn("push_key", data)

        status, data = self.app.handle_post(
            "/api/companion/link",
            {"action": "link_probe", "lan_up": True, "relay_up": False},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["link"]["path"], "lan")
        self.assertFalse(data["link"]["wan_available"])
        self.assertTrue(data["link"]["local_only"])
        self.assertIn("WAN is down", data["message"])
        self.assertTrue(data["packet_audit"]["ok"])

        status, data = self.app.handle_post(
            "/api/companion/link",
            {"action": "link_probe", "lan_up": False, "relay_up": True},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["link"]["path"], "relay")

        status, data = self.app.handle_post(
            "/api/companion/link", {"action": "relay_push"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "not_paired")
        self.assertIn("packet_audit", data)

        status, data = self.app.handle_post(
            "/api/companion/link", {"action": "explode"}
        )
        self.assertEqual(status, 400)
        self.assertIn("unknown companion link action", data["error"])
        status, data = self.app.handle_post(
            "/api/companion/link",
            {"action": "wan_mode", "mode": "metered", "extra": 1},
        )
        self.assertEqual(status, 400)
        self.assertIn("unknown companion link field", data["error"])
        status, data = self.app.handle_post("/api/companion/link", {})
        self.assertEqual(status, 400)
        self.assertIn("action is required", data["error"])

    def test_companion_pair_route_returns_qr_payload(self) -> None:
        status, data = self.app.handle_post("/api/companion/pair", {})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["url"], "http://192.168.1.20:8790/phone/pair/companion?code=test-code")
        self.assertIn("<svg", data["qr_svg"])
        self.assertTrue(data["companion_url"].endswith("/phone/companion/"))
        self.assertIn("privacy", data)
        self.assertEqual(self.gateway.calls, 1)
        status, data = self.app.handle_post("/api/companion/pair", {"extra": 1})
        self.assertEqual(status, 400)
        self.assertIn("empty object", data["error"])
        self.assertEqual(self.gateway.calls, 1)

        self.gateway.fail = True
        status, data = self.app.handle_post("/api/companion/pair", {})
        self.assertEqual(status, 503)
        self.assertFalse(data["ok"])
        self.assertIn("could not start", data["error"])

    def test_companion_pair_route_uses_real_gateway_when_not_injected(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "real"
        root.mkdir(parents=True, exist_ok=True)
        config = types.SimpleNamespace(
            workspace=str(root),
            devices_file=".offgrid/devices.json",
            phone_sessions_file=".offgrid/phone-sessions.json",
            device_policy="",
            device_timeout=2,
            allow_dangerous_devices=False,
            verbose=0,
            color=False,
        )
        gateway = PhoneGateway(
            root, config, port=0, bind_host="127.0.0.1", address="127.0.0.1"
        )
        self.addCleanup(gateway.stop, True)
        app = ControlCenterApp(root, clock=lambda: 1_800_000_000.0, companion_gateway=gateway)
        status, data = app.handle_post("/api/companion/pair", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertIn(f":{gateway.port}/phone/pair/companion?code=", data["url"])
        self.assertIn("/phone/companion/", data["companion_url"])
        self.assertIn("companion", gateway.summary())
        status, data = app.handle_post("/api/companion/link", {"action": "link_pairing"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["qr_text"].startswith("offgrid-link:"))
        self.assertTrue(data["qr_svg"].startswith("<svg"))
        self.assertIn("/phone/companion/?link=", data["url"])
        self.assertIn("offgrid-link", data["pairing_url"])
        self.assertFalse(data["link"]["paired"])
        status, data = app.handle_get("/api/companion/link")
        self.assertEqual(status, 200)
        self.assertFalse(data["link"]["paired"])
        status, data = app.handle_get("/api/guided-setup")
        self.assertEqual(status, 200)
        self.assertEqual(data["step"], "start")

    def test_control_assets_expose_guided_and_companion_cards(self) -> None:
        index = (CONTROL_DIR / "index.html").read_text(encoding="utf-8")
        script = (CONTROL_DIR / "control-companion.js").read_text(encoding="utf-8")
        init = (CONTROL_DIR / "control-init.js").read_text(encoding="utf-8")
        self.assertEqual(index.count("./control-companion.js"), 1)
        self.assertLess(
            index.index("./control-companion.js"), index.index("./control-init.js")
        )
        for marker in (
            'id="companion-card"',
            'id="companion-pair-button"',
            'id="companion-pair-result"',
            'id="companion-pair-qr"',
            'id="companion-pair-url"',
            'id="companion-pair-expiry"',
            'id="companion-pair-test"',
            'id="companion-error"',
            'id="companion-link-panel"',
            'id="companion-link-relay"',
            'id="companion-link-lan"',
            'id="companion-link-relay-url"',
            'id="companion-link-wan-mode"',
            'id="companion-link-setup"',
            'id="companion-link-pair"',
            'id="companion-link-push"',
            'id="companion-link-refresh"',
            'id="companion-link-config-qr"',
            'id="companion-link-pair-qr"',
            'id="companion-link-pair-text"',
            'id="companion-link-status"',
            'id="companion-link-tunnel"',
            'id="companion-link-audit"',
            'id="companion-link-note"',
            'id="companion-link-error"',
            'id="guided-setup-card"',
            'id="guided-progress"',
            'id="guided-title"',
            'id="guided-body"',
            'id="guided-detail"',
            'id="guided-controls"',
            'id="guided-choices"',
            'id="guided-connect-form"',
            'id="guided-url"',
            'id="guided-token"',
            'id="guided-entities"',
            'id="guided-pair"',
            'id="guided-verify"',
            'id="guided-reading"',
            'id="guided-note"',
            'id="guided-error"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, index)
        self.assertIn("bindCompanion();", init)
        self.assertIn("bindGuidedSetup();", init)
        for marker in (
            "/api/guided-setup",
            "/api/companion/pair",
            "/api/companion/link",
            "configure_tunnel",
            "wan_mode",
            "link_pairing",
            "relay_push",
            "renderCompanionLink",
            "bindCompanionLink",
            "DOMParser",
            "companion-pair-url",
            "guided-token",
            "control.action",
            "renderGuidedSetup",
            "bindGuidedSetup",
            "pairPhoneCompanion",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        for marker in ("no data leaves your network", "No account, no cloud"):
            with self.subTest(marker=marker):
                self.assertIn(marker, index)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("https://", script)
        self.assertNotIn("http://", script)
        self.assertNotIn("innerHTML", index)
        self.assertNotIn("https://", index)
        for match in re.findall(r"http://[^\s\"'<>]+", index):
            with self.subTest(url=match):
                self.assertTrue(
                    match.startswith("http://192.168.") or match.startswith("http://127.0.0.1:")
                )
        self.assertIn("Show companion QR code", index)
        self.assertIn("Guided first sensor setup", index)
        self.assertNotIn("onsubmit=", index)
        self.assertNotIn("onclick=", index)


class EasyAppsController:
    def __init__(self, root: Path) -> None:
        self.workspace_root = root

    def status(self):
        return {"ready": False, "stage": "needs-model", "android": True, "message": "No model yet."}


class EasyPhoneHubAppsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.controller = EasyAppsController(self.root)
        self.server = EasyServer(self.controller)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)

    def _stop(self) -> None:
        self.server.stop()
        self.thread.join(timeout=5)

    def request(self, path: str, *, method: str = "GET", payload=None):
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.server.url.rstrip("/") + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_phone_hub_checklist_api_and_state(self) -> None:
        status, data = self.request("/api/apps?platform=android&online=1")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["surface"], "phone_hub")
        self.assertEqual([app["id"] for app in data["apps"]], ["meshtastic", "meshcore", "atak"])
        self.assertEqual(
            [app["status"] for app in data["apps"]], ["not_started", "not_started", "not_started"]
        )
        self.assertTrue(all(not app["installed"] for app in data["apps"]))
        for app in data["apps"]:
            self.assertIn("play.google.com", app["store"]["url"])

        # No silent install: opening the store link is not "verified".
        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={"action": "open_store", "app_id": "meshtastic", "platform": "android", "online": True},
        )
        self.assertEqual(status, 200)
        self.assertIn("id=com.geeksville.mesh", data["store_url"])
        self.assertEqual(data["app"]["status"], "link_opened")
        self.assertFalse(data["app"]["verified"])
        self.assertFalse(data["app"]["installed"])

        # Offline deferral.
        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={"action": "open_store", "app_id": "meshcore", "platform": "android", "online": False},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["deferred"])
        self.assertFalse(data["app"]["installed"])
        status, data = self.request("/api/apps?platform=android&online=0")
        self.assertFalse(data["online"])
        self.assertEqual(data["pending"], [{"id": "meshcore", "name": "MeshCore"}])
        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={"action": "resume", "app_id": "meshcore", "platform": "android", "online": True},
        )
        self.assertEqual(status, 200)
        self.assertIn("id=com.liamcottle.meshcore.android", data["store_url"])
        self.assertFalse(data["app"]["installed"])

        # Open verification: both observations are required.
        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={"action": "begin_verify", "app_id": "meshtastic", "platform": "android"},
        )
        self.assertEqual(status, 200)
        attempt = data["attempt_id"]
        self.assertTrue(attempt)
        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={
                "action": "record_open_check",
                "app_id": "meshtastic",
                "attempt_id": attempt,
                "observed_switch": True,
                "user_confirmed": False,
                "platform": "android",
            },
        )
        self.assertEqual(status, 200)
        self.assertFalse(data["verified"])
        self.assertFalse(data["app"]["installed"])
        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={
                "action": "record_open_check",
                "app_id": "meshtastic",
                "attempt_id": attempt,
                "observed_switch": True,
                "user_confirmed": True,
                "platform": "android",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["verified"])
        self.assertTrue(data["app"]["installed"])

        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={
                "action": "config_step",
                "app_id": "meshtastic",
                "step_id": "region",
                "done": True,
            },
        )
        self.assertEqual(status, 200)
        step = next(item for item in data["app"]["config_steps"] if item["id"] == "region")
        self.assertTrue(step["done"])
        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={"action": "skip_config", "app_id": "meshtastic"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["app"]["config_skipped"])

        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={"action": "skip", "app_id": "atak"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["app"]["skipped"])
        self.assertFalse(data["app"]["installed"])

        status, data = self.request(
            "/api/apps",
            method="POST",
            payload={"action": "open_store", "app_id": "atak", "platform": "android", "online": True},
        )
        self.assertEqual(status, 200)
        self.assertIn("id=com.atakmap.app.civ", data["store_url"])

        status, data = self.request(
            "/api/apps", method="POST", payload={"action": "nonsense"}
        )
        self.assertEqual(status, 400)
        self.assertIn("unknown app checklist action", data["error"]["message"])
        status, data = self.request("/api/apps?platform=android", method="POST", payload={})
        self.assertEqual(status, 400)
        self.assertIn("unknown app checklist action", data["error"]["message"])

        status, data = self.request("/api/status")
        self.assertTrue(data["android"])

    def test_phone_hub_setup_page_and_script_markers(self) -> None:
        page = (WEB_DIR / "setup.html").read_text(encoding="utf-8")
        script = (WEB_DIR / "setup.js").read_text(encoding="utf-8")
        easy = (ROOT / "offgrid" / "easy.py").read_text(encoding="utf-8")
        for marker in (
            'id="phone-apps" class="phone-apps" hidden',
            'id="phone-apps-list"',
            'id="phone-apps-status"',
            'id="phone-apps-error"',
            'id="phone-apps-refresh"',
            "Install your mesh apps",
            "OffGrid never installs apps",
            "Meshtastic, MeshCore and ATAK",
            "after it opens on this phone",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, page)
        for marker in (
            "/api/apps",
            "status && status.android",
            'action: "open_store"',
            'action: "resume"',
            "begin_verify",
            "observed_switch",
            "user_confirmed",
            "config_step",
            "skip_config",
            "Check that it opens",
            "Skip first-open steps",
            "Queue - no internet now",
            "Internet is back - clear queue",
            "pagehide",
            "!androidHub",
            "OffGrid is ready. Use the phone app checklist",
            "Queued for the next internet connection",
            "OffGrid has not installed it",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, script)
        for marker in (
            '"android": _is_android_termux()',
            '"/api/apps"',
            '"phone_hub"',
            "ChecklistStore",
            "and not _is_android_termux()",
            "apply_action(\"phone_hub\"",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, easy)
        for text, name in ((page, "setup.html"), (script, "setup.js")):
            with self.subTest(name=name):
                self.assertNotIn("http://", text)
                self.assertNotIn("innerHTML", text)
                self.assertNotIn("https://", text)
        self.assertEqual(_is_android_termux(), _is_android_termux())



class CompanionDocsTests(unittest.TestCase):
    def test_guide_covers_controls_features_checklist_and_limits(self) -> None:
        doc = (ROOT / "docs" / "PHONE_COMPANION.md").read_text(encoding="utf-8")
        for phrase in (
            "Show me more",
            "I've got this",
            "Skip ahead",
            "68.5 F",
            "Show companion QR code",
            "single use",
            "Add to Home Screen",
            "House mode",
            "Nightly report",
            "Talk to the house",
            "Meshtastic fallback",
            "offgrid convoy create",
            "offgrid convoy share alerts on",
            "does not confirm radio",
            "No silent installs",
            "Check that it opens",
            "Yes, it opened",
            "United States (US)",
            "LongFast",
            "offline map tiles for",
            "Meshtastic plugin",
            "Needs internet once",
            "No internet now - queue it",
            "Leaving mode",
            "Skipped",
            "Phone apps to install",
            "Install your mesh apps",
            "Open OffGrid",
            "clear queue",
            "com.geeksville.mesh",
            "com.liamcottle.meshcore.android",
            "com.atakmap.app.civ",
            "tak.gov",
            "Manual checks on real phones",
            "Encrypted phone link",
            "WireGuard-class",
            "Starlink CGNAT",
            "outbound only",
            "no port forwarding",
            "never kiosk-locked",
            "Starlink Residential",
            "Starlink Mini",
            "metered",
            "tiny sealed packets",
            "Video stays on demand",
            "local traffic never leaves the LAN",
            "packet-size audit",
            "Pair this phone",
            "Check relay inbox",
            "IP forwarding",
            "tests/test_companion_link.py",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, doc)
        self.assertIsNone(re.search(r"C:[/\\]Users", doc))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("[docs/PHONE_COMPANION.md](docs/PHONE_COMPANION.md)", readme)
        self.assertIn("Show me more", readme)
        self.assertIn("Guided setup, phone companion and auto-install checklist round", changelog)
        self.assertIn("Companion app priority round", changelog)
        self.assertIn("tests/test_companion_link.py", changelog)
        self.assertIn("docs/PHONE_COMPANION.md", changelog)
        self.assertIn('"docs/PHONE_COMPANION.md"', pyproject)


if __name__ == "__main__":
    unittest.main()
