"""Phone companion tests: QR pairing, local PWA, actions, report, fallback."""

from __future__ import annotations

import json
import re
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request
import urllib.parse
from datetime import datetime
from pathlib import Path
from unittest import mock

from offgrid.companion_apps import ALLOWED_LINK_HOSTS
from offgrid.companion_link import (
    b64d,
    b64e,
    derive_shared_key,
    generate_keypair,
    x25519,
)
from offgrid.field_convoy import Convoy
from offgrid.phone import FIELD_ASSET_VERSION, PhoneError, PhoneGateway
from offgrid.phone_companion import CompanionError, PhoneCompanion

ROOT = Path(__file__).resolve().parents[1]
PHONE_DIR = ROOT / "offgrid" / "web" / "phone"


def _config(root: Path) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        workspace=str(root),
        devices_file=".offgrid/devices.json",
        phone_sessions_file=".offgrid/phone-sessions.json",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        verbose=0,
        color=False,
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(port: int, path: str, method: str = "GET", headers=None, payload=None):
    data = None
    headers = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def error_message(body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return body.decode("utf-8", errors="replace")
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or "")
        if isinstance(err, str):
            return err
        if data.get("message"):
            return str(data["message"])
    return str(data)


def write_devices(root: Path, *, policy: str = "read-only") -> None:
    path = root / ".offgrid" / "devices.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "policy": policy,
        "devices": [
            {
                "name": "home",
                "adapter": "simulator",
                "values": {"porch_temperature": 72.0, "porch_light": False},
                "points": {
                    "porch_temperature": {
                        "kind": "sensor",
                        "unit": "F",
                        "description": "Porch temperature",
                    },
                    "porch_light": {
                        "kind": "light",
                        "writable": True,
                        "description": "Porch light",
                    },
                },
            }
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


class CompanionAssetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (PHONE_DIR / "companion.html").read_text(encoding="utf-8")
        self.css = (PHONE_DIR / "companion.css").read_text(encoding="utf-8")
        self.js = (PHONE_DIR / "companion.js").read_text(encoding="utf-8")
        self.link_js = (PHONE_DIR / "companion-link.js").read_text(encoding="utf-8")
        self.manifest = json.loads(
            (PHONE_DIR / "companion-manifest.webmanifest").read_text(encoding="utf-8")
        )
        self.sw = (PHONE_DIR / "service-worker.js").read_text(encoding="utf-8")
        self.phone = (ROOT / "offgrid" / "phone.py").read_text(encoding="utf-8")

    def test_companion_asset_files_have_required_markers_and_match_version(self) -> None:
        self.assertIn('src="./companion-link.js"', self.html)
        for marker in (
            'id="companion-link-form"',
            'id="companion-link-code"',
            'id="companion-link-inbox-refresh"',
            'id="companion-link-inbox"',
            'id="companion-offline"',
            'id="companion-mode-home"',
            'id="companion-mode-leaving"',
            'id="companion-alerts"',
            'id="companion-report-text"',
            'id="companion-talk-form"',
            'id="companion-fallback-toggle"',
            'id="companion-link-status"',
            'id="companion-link-tunnel"',
            'id="companion-link-wan"',
            'id="companion-link-policy"',
            'id="companion-link-queue"',
            'id="companion-link-home"',
            'id="companion-link-away"',
            'id="companion-link-push"',
            "Encrypted phone link",
            'id="companion-apps"',
            'href="./companion-manifest.webmanifest"',
            'src="./companion.js"',
            "Add to Home Screen",
            "local phone command center",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)
        self.assertEqual(self.manifest["name"], "OffGrid Companion")
        self.assertEqual(self.manifest["display"], "standalone")
        self.assertEqual(self.manifest["start_url"], "./")
        for icon in self.manifest["icons"]:
            self.assertTrue(icon["src"].startswith("../icon-"))
        self.assertIn(f'FIELD_ASSET_VERSION = "{FIELD_ASSET_VERSION}"', self.phone)
        # The phone server fills the asset version and cache name from phone.py.
        self.assertIn('const ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__"', self.sw)
        self.assertIn('const CACHE = "__OFFGRID_FIELD_CACHE_NAME__"', self.sw)
        self.assertNotIn("CACHE_VERSION", self.sw)
        for asset in (
            "/phone/companion/",
            "/phone/companion/companion.css",
            "/phone/companion/companion.js",
            "/phone/companion/companion-link.js",
            "/phone/companion/companion-manifest.webmanifest",
        ):
            with self.subTest(asset=asset):
                self.assertIn(f'"{asset}"', self.sw)
        self.assertIn('url.pathname.startsWith("/phone/companion/")', self.sw)

    def test_companion_assets_use_no_external_urls_or_innerhtml(self) -> None:
        for name, text in (
            ("companion.html", self.html),
            ("companion.css", self.css),
            ("companion.js", self.js),
            ("companion-link.js", self.link_js),
            ("companion-manifest.webmanifest", json.dumps(self.manifest)),
        ):
            with self.subTest(name=name):
                self.assertNotIn("http://", text)
                self.assertNotIn("https://", text)
                self.assertNotIn("innerHTML", text)
                self.assertNotIn("XMLHttpRequest", text)
                self.assertNotIn("WebSocket", text)
                self.assertNotIn("sendBeacon", text)
        self.assertIn("/phone/api/companion", self.js)
        self.assertIn("/phone/api/companion/apps", self.js)
        self.assertIn("offgrid-companion-copy-v1", self.js)
        self.assertIn("localStorage", self.js)
        self.assertIn("observed_switch", self.js)
        self.assertIn("user_confirmed", self.js)
        self.assertIn("No internet now - queue it", self.js)
        self.assertIn("online: false", self.js)
        self.assertIn("renderLink", self.js)
        self.assertIn("link_probe", self.js)
        self.assertIn("relay_push", self.js)
        for marker in (
            "offgrid-companion-link-v1",
            "link_pair",
            "/v1/relay/pull",
            "/v1/relay/ack",
            "pairWithLinkCode",
            "checkRelayInbox",
            "openSealed",
            "relayBase",
            "parsed.host",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.js)
        # The browser URL object uses host, not Python's netloc name.
        self.assertNotIn("netloc", self.js)
        for marker in ("x25519", "openSealed", "deriveSharedKey", "offgrid-link:"):
            with self.subTest(link_marker=marker):
                self.assertIn(marker, self.link_js)
        self.assertNotIn("speechSynthesis", self.js)
        self.assertNotIn("SpeechRecognition", self.js)
        for url in re.findall(r'href="([^"]+)"', self.html):
            self.assertTrue(url.startswith("./") or url.startswith("../"), url)

    def test_offline_setup_path_modules_do_not_open_network_clients(self) -> None:
        companion_apps = (ROOT / "offgrid" / "companion_apps.py").read_text(encoding="utf-8")
        guided = (ROOT / "offgrid" / "guided_setup.py").read_text(encoding="utf-8")
        backend = (ROOT / "offgrid" / "phone_companion.py").read_text(encoding="utf-8")
        for name, source in (
            ("companion_apps.py", companion_apps),
            ("guided_setup.py", guided),
            ("phone_companion.py", backend),
        ):
            with self.subTest(name=name):
                for forbidden in (
                    "import socket",
                    "urllib.request",
                    "http.client",
                    "import requests",
                    "from requests",
                    "import httpx",
                ):
                    self.assertNotIn(forbidden, source)
        self.assertIn("OffGrid needs no internet", "OffGrid needs no internet")
        self.assertIn("offline_safe", guided)


class CompanionGatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.gateway = PhoneGateway(
            self.root,
            _config(self.root),
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
        )
        self.addCleanup(self.gateway.stop, True)
        self.gateway.start()
        self.port = self.gateway.port

    def _claim_path(self, path: str):
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(f"http://127.0.0.1:{self.port}{path}", timeout=10)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()
        self.fail("pairing redirect should not follow")

    def _companion_session(self):
        pairing = self.gateway.pair_companion()
        path = pairing["url"].split(f":{self.port}", 1)[1]
        code, headers, body = self._claim_path(path)
        self.assertEqual(code, 302)
        self.assertEqual(headers.get("Location"), "/phone/companion/?paired=1")
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        return pairing, cookie

    def _get_companion(self, cookie: str, query: str = "platform=android&online=1"):
        status, _headers, body = request(
            self.port, f"/phone/api/companion?{query}", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200, body[:200])
        return json.loads(body)

    def _post(self, path: str, cookie: str, payload=None):
        status, _headers, body = request(
            self.port, path, method="POST", headers={"Cookie": cookie}, payload=payload or {}
        )
        return status, body

    def test_qr_pairing_opens_companion_with_cookie_and_pwa_assets(self) -> None:
        pairing, cookie = self._companion_session()
        self.assertTrue(urllib.parse.urlsplit(pairing["url"]).hostname in ("127.0.0.1", "localhost"))
        self.assertIn("/phone/pair/companion?code=", pairing["url"])
        self.assertTrue(pairing["qr_svg"].startswith("<svg"))
        self.assertTrue(pairing["companion_url"].endswith("/phone/companion/"))
        self.assertIn("/phone/api/companion", pairing["pairing_test"])
        self.assertIn("Add to Home Screen", pairing["install_note"])
        self.assertLessEqual(pairing["expires_in"], 600)
        self.assertGreater(pairing["expires_in"], 0)
        self.assertTrue(cookie.startswith("offgrid_phone="))

        status, headers, body = request(
            self.port, "/phone/companion/?paired=1", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        page = body.decode("utf-8")
        self.assertIn("OffGrid Companion", page)
        self.assertIn("companion.js", page)
        for path, content_type in (
            ("/phone/companion/companion.css", "text/css"),
            ("/phone/companion/companion.js", "text/javascript"),
            ("/phone/companion/companion-manifest.webmanifest", "application/manifest+json"),
        ):
            with self.subTest(path=path):
                status, headers, body = request(self.port, path)
                self.assertEqual(status, 200)
                self.assertIn(content_type, headers.get("Content-Type", ""))
                csp = headers.get("Content-Security-Policy", "")
                self.assertIn("connect-src 'self'", csp)
        # /phone/companion redirects to the trailing slash page.
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(f"http://127.0.0.1:{self.port}/phone/companion", timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/phone/companion/")

        snap = self._get_companion(cookie)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["app"], "OffGrid Companion")
        self.assertEqual(snap["mode"], "home")
        self.assertEqual(snap["alerts"], [])
        self.assertEqual(snap["unread"], 0)
        self.assertIn("local network", snap["privacy"])
        self.assertEqual([a["id"] for a in snap["apps"]["apps"]], ["meshtastic", "meshcore", "atak"])
        self.assertIn("local", snap["offline_note"].lower())
        self.assertTrue(snap["report"]["text"])
        offline = self._get_companion(cookie, "platform=android&online=0")
        self.assertFalse(offline["apps"]["online"])

    def test_pairing_requires_cookie_and_code_is_one_time(self) -> None:
        status, _headers, body = request(self.port, "/phone/api/companion")
        self.assertEqual(status, 401)
        status, _headers, body = request(
            self.port,
            "/phone/api/companion",
            method="POST",
            payload={"action": "mode", "value": "leaving"},
        )
        self.assertEqual(status, 401)

        pairing = self.gateway.pair_companion()
        path = pairing["url"].split(f":{self.port}", 1)[1]
        code, headers, _body = self._claim_path(path)
        self.assertEqual(code, 302)
        self.assertEqual(headers.get("Location"), "/phone/companion/?paired=1")
        code2, _headers, body = self._claim_path(path)
        self.assertEqual(code2, 410)
        self.assertIn("already used or replaced", body.decode("utf-8", errors="replace"))
        with self.assertRaises(PhoneError) as caught:
            self.gateway.claim_companion(urllib.parse.parse_qs(urllib.parse.urlsplit(pairing["url"]).query)["code"][0])
        self.assertEqual(caught.exception.status, 410)
        with self.assertRaises(PhoneError) as caught:
            self.gateway.claim_companion("")
        self.assertEqual(caught.exception.status, 400)

        fresh = self.gateway.pair_companion()
        self.assertNotEqual(fresh["url"], pairing["url"])
        self.gateway._companion_pair_expires = time.time() - 1
        with self.assertRaises(PhoneError) as caught:
            self.gateway.claim_companion(
                urllib.parse.parse_qs(urllib.parse.urlsplit(fresh["url"]).query)["code"][0]
            )
        self.assertEqual(caught.exception.status, 410)

    def test_companion_pair_pages_are_desktop_only_and_show_qr(self) -> None:
        status, _headers, body = request(self.port, "/phone/companion-pair/")
        self.assertEqual(status, 200)
        page = body.decode("utf-8")
        for marker in (
            "Pair OffGrid Companion",
            'id="companion-pair-qr"',
            'id="companion-pair-url"',
            'id="companion-pair-test"',
            'id="companion-pair-install-note"',
            "No account and no cloud",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, page)
        self.assertIn("<svg", page)
        status, _headers, body = request(self.port, "/phone/api/companion-pair")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIn("/phone/pair/companion?code=", data["url"])
        self.assertTrue(data["qr_svg"].startswith("<svg"))

        with mock.patch("offgrid.phone._is_loopback_client", return_value=False):
            for path in ("/phone/companion-pair/", "/phone/api/companion-pair"):
                with self.subTest(path=path):
                    status, _headers, body = request(self.port, path)
                    self.assertEqual(status, 403)
                    self.assertIn("computer only", body.decode("utf-8"))

        summary = self.gateway.summary()
        self.assertIn("companion", summary)
        self.assertEqual(summary["companion"]["url"], f"http://127.0.0.1:{self.port}/phone/companion/")
        self.assertIn("privacy", summary["companion"])
        self.assertIn("/phone/pair/companion", summary["companion"]["pairing"]["url"])

    def test_companion_actions_mode_alerts_talk_report_and_fallback(self) -> None:
        _pairing, cookie = self._companion_session()
        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "mode", "value": "leaving"}
        )
        self.assertEqual(status, 200, body[:200])
        data = json.loads(body)
        self.assertEqual(data["mode"], "leaving")
        self.assertIn("Leaving mode is on", data["message"])
        self.assertEqual(self._get_companion(cookie)["mode"], "leaving")

        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "mode", "value": "sideways"}
        )
        self.assertEqual(status, 400)
        self.assertIn("home or leaving", error_message(body))

        backend = self.gateway._companion_backend()
        alert = backend.add_alert("critical", "Smoke alarm", "Check the kitchen")
        snap = self._get_companion(cookie)
        self.assertEqual(snap["unread"], 1)
        self.assertEqual(snap["alerts"][0]["title"], "Smoke alarm")
        self.assertEqual(snap["alerts"][0]["level"], "critical")
        status, body = self._post("/phone/api/companion", cookie, {"action": "ack", "id": alert["id"]})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["alert"]["read"])
        self.assertEqual(self._get_companion(cookie)["unread"], 0)
        status, body = self._post("/phone/api/companion", cookie, {"action": "ack", "id": "missing"})
        self.assertEqual(status, 400)
        self.assertIn("not found", error_message(body))

        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "talk", "text": "status"}
        )
        self.assertEqual(status, 200)
        talk = json.loads(body)
        self.assertIn("Mode:", talk["reply"])
        self.assertTrue(talk["local_only"])
        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "talk", "text": "leaving"}
        )
        self.assertEqual(status, 200)
        self.assertIn("Leaving mode is on", json.loads(body)["reply"])
        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "talk", "text": "home"}
        )
        self.assertIn("Home mode is on", json.loads(body)["reply"])

        backend.add_alert("warning", "Power out", "Grid down")
        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "report", "force": True}
        )
        self.assertEqual(status, 200)
        report = json.loads(body)
        self.assertIn("OffGrid nightly report", report["text"])
        self.assertIn("Power out", report["text"])
        self.assertNotIn("Smoke alarm", report["text"])  # already marked seen
        self.assertRegex(report["date"], r"^\d{4}-\d{2}-\d{2}$")

        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "fallback", "enabled": True}
        )
        self.assertEqual(status, 400)
        self.assertIn("convoy", error_message(body).lower())
        self.assertFalse(self._get_companion(cookie)["fallback"]["enabled"])

        status, body = self._post("/phone/api/companion", cookie, {"action": "explode"})
        self.assertEqual(status, 400)
        self.assertIn("Unknown companion action", error_message(body))

    def test_companion_link_actions_and_personal_phone_refusal(self) -> None:
        _pairing, cookie = self._companion_session()
        snap = self._get_companion(cookie)
        link = snap["link"]
        self.assertFalse(link["paired"])
        self.assertFalse(link["personal_phone"]["kiosk_locked"])
        self.assertIn("never locks", link["personal_phone"]["policy"])
        self.assertTrue(link["tunnel"]["outbound_only"])
        self.assertTrue(link["tunnel"]["cgnat_safe"])
        self.assertTrue(link["wan"]["local_traffic_never_leaves_lan"])
        self.assertFalse(link["wan"]["video_relayed"])

        status, body = self._post(
            "/phone/api/companion",
            cookie,
            {"action": "link_probe", "lan_up": True, "relay_up": False},
        )
        self.assertEqual(status, 200, body[:200])
        probed = json.loads(body)
        self.assertEqual(probed["link"]["path"], "lan")
        self.assertFalse(probed["link"]["wan_available"])
        self.assertTrue(probed["link"]["local_only"])
        self.assertIn("WAN is down", probed["message"])

        status, body = self._post(
            "/phone/api/companion",
            cookie,
            {"action": "link_probe", "lan_up": False, "relay_up": True},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["link"]["path"], "relay")

        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "relay_push"}
        )
        self.assertEqual(status, 200)
        pushed = json.loads(body)
        self.assertEqual(pushed["status"], "not_paired")
        self.assertFalse(pushed["link"]["paired"])

        status, body = self._post(
            "/phone/api/companion",
            cookie,
            {"action": "link_probe", "lan_up": "yes", "relay_up": True},
        )
        self.assertEqual(status, 400)
        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "link_probe", "lan_up": True}
        )
        self.assertEqual(status, 400)
        self.assertIn("lan_up and relay_up", error_message(body))

        for action in ("kiosk", "wall_lock", "fullscreen", "lock_screen", "pin_lock"):
            with self.subTest(action=action):
                status, body = self._post(
                    "/phone/api/companion", cookie, {"action": action}
                )
                self.assertEqual(status, 403)
                self.assertIn("never locks", error_message(body))

        summary = self.gateway.summary()
        self.assertIn("link", summary["companion"])
        self.assertFalse(summary["companion"]["link"]["paired"])

    def test_companion_link_pairs_phone_and_refuses_bad_codes(self) -> None:
        _pairing, cookie = self._companion_session()
        link = self.gateway.companion_link()
        pairing = link.create_pairing()
        phone_private, phone_public = generate_keypair()
        status, body = self._post(
            "/phone/api/companion",
            cookie,
            {
                "action": "link_pair",
                "qr_text": pairing["qr_text"],
                "phone_public_key": b64e(phone_public),
                "label": "Zach phone",
            },
        )
        self.assertEqual(status, 200, body[:200])
        claimed = json.loads(body)
        self.assertTrue(claimed["ok"])
        self.assertTrue(claimed["mailbox"].startswith("mb-"))
        self.assertTrue(claimed["pull_key"])
        shared = derive_shared_key(
            x25519(phone_private, b64d(claimed["hub_public_key"])),
            claimed["pair_id"],
        )
        self.assertEqual(len(shared), 32)
        snap = self._get_companion(cookie)
        self.assertTrue(snap["link"]["paired"])
        self.assertEqual(snap["link"]["device"]["label"], "Zach phone")

        status, body = self._post(
            "/phone/api/companion",
            cookie,
            {
                "action": "link_pair",
                "qr_text": pairing["qr_text"],
                "phone_public_key": b64e(phone_public),
            },
        )
        self.assertEqual(status, 400)
        self.assertIn("already used", error_message(body))

        status, body = self._post(
            "/phone/api/companion",
            cookie,
            {"action": "link_pair", "qr_text": "not-a-code", "phone_public_key": b64e(phone_public)},
        )
        self.assertEqual(status, 400)
        self.assertIn("not an OffGrid link pairing code", error_message(body))

        fresh = link.create_pairing()
        status, body = self._post(
            "/phone/api/companion",
            cookie,
            {"action": "link_pair", "qr_text": fresh["qr_text"], "phone_public_key": b64e(b"short")},
        )
        self.assertEqual(status, 400)
        status, body = self._post(
            "/phone/api/companion", cookie, {"action": "link_pair", "qr_text": fresh["qr_text"]}
        )
        self.assertEqual(status, 400)

    def test_companion_apps_checklist_over_http(self) -> None:
        _pairing, cookie = self._companion_session()
        path = "/phone/api/companion/apps"

        status, body = self._post(
            path,
            cookie,
            {"action": "open_store", "app_id": "meshtastic", "platform": "android", "online": True},
        )
        self.assertEqual(status, 200, body[:200])
        opened = json.loads(body)
        self.assertIn("play.google.com/store/apps/details?id=com.geeksville.mesh", opened["store_url"])
        self.assertFalse(opened["app"]["verified"])
        self.assertFalse(opened["app"]["installed"])
        self.assertEqual(opened["app"]["status"], "link_opened")

        status, body = self._post(
            path, cookie, {"action": "config_step", "app_id": "meshtastic", "step_id": "region", "done": True}
        )
        self.assertEqual(status, 400)
        self.assertIn("Confirm that Meshtastic opens", error_message(body))

        status, body = self._post(
            path, cookie, {"action": "begin_verify", "app_id": "meshtastic", "platform": "android"}
        )
        self.assertEqual(status, 200)
        started = json.loads(body)
        attempt_id = started["attempt_id"]
        self.assertTrue(attempt_id)
        status, body = self._post(
            path,
            cookie,
            {
                "action": "record_open_check",
                "app_id": "meshtastic",
                "attempt_id": attempt_id,
                "observed_switch": True,
                "user_confirmed": False,
                "platform": "android",
            },
        )
        self.assertEqual(status, 200)
        not_yet = json.loads(body)
        self.assertFalse(not_yet["verified"])
        self.assertFalse(not_yet["app"]["installed"])
        status, body = self._post(
            path,
            cookie,
            {
                "action": "record_open_check",
                "app_id": "meshtastic",
                "attempt_id": attempt_id,
                "observed_switch": True,
                "user_confirmed": True,
                "platform": "android",
            },
        )
        self.assertEqual(status, 200)
        verified = json.loads(body)
        self.assertTrue(verified["verified"])
        self.assertTrue(verified["app"]["installed"])
        for step_id in ("open", "region", "preset"):
            status, body = self._post(
                path,
                cookie,
                {"action": "config_step", "app_id": "meshtastic", "step_id": step_id, "done": True},
            )
            self.assertEqual(status, 200, body[:200])
        self.assertTrue(json.loads(body)["app"]["config_complete"])

        # MeshCore offline queue then resume when internet returns.
        status, body = self._post(
            path,
            cookie,
            {"action": "open_store", "app_id": "meshcore", "platform": "android", "online": False},
        )
        self.assertEqual(status, 200)
        queued = json.loads(body)
        self.assertTrue(queued["deferred"])
        self.assertNotIn("store_url", queued)
        self.assertFalse(queued["app"]["verified"])
        status, body = self._post(
            path,
            cookie,
            {"action": "resume", "app_id": "meshcore", "platform": "android", "online": False},
        )
        self.assertEqual(status, 400)
        self.assertIn("still offline", error_message(body).lower())
        status, body = self._post(
            path,
            cookie,
            {"action": "resume", "app_id": "meshcore", "platform": "android", "online": True},
        )
        self.assertEqual(status, 200)
        resumed = json.loads(body)
        self.assertIn("id=com.liamcottle.meshcore.android", resumed["store_url"])
        self.assertEqual(resumed["app"]["status"], "not_started")
        self.assertFalse(resumed["app"]["installed"])
        self.assertIn("has not installed", resumed["message"])

        # iOS links come from the server; ATAK uses the official TAK page.
        status, body = self._post(
            path,
            cookie,
            {"action": "open_store", "app_id": "atak", "platform": "ios", "online": True},
        )
        self.assertEqual(status, 200)
        opened_atak = json.loads(body)
        self.assertEqual(opened_atak["store_url"], "https://tak.gov/")
        self.assertFalse(opened_atak["app"]["installed"])
        status, body = self._post(path, cookie, {"action": "skip", "app_id": "atak", "platform": "android"})
        self.assertEqual(status, 200)
        skipped = json.loads(body)
        self.assertTrue(skipped["app"]["skipped"])
        self.assertFalse(skipped["app"]["installed"])

        snap = self._get_companion(cookie)
        apps = {item["id"]: item for item in snap["apps"]["apps"]}
        self.assertEqual(apps["meshtastic"]["status"], "verified")
        self.assertTrue(apps["meshtastic"]["config_complete"])
        self.assertEqual(apps["meshtastic"]["status_label"], "Opens correctly")
        self.assertEqual(apps["meshcore"]["status"], "not_started")
        self.assertEqual(apps["atak"]["status"], "skipped")
        self.assertEqual(snap["apps"]["pending"], [])

    def test_snapshot_contains_no_secrets_and_only_official_store_links(self) -> None:
        _pairing, cookie = self._companion_session()
        secret = "ha-secret-token-xyz-123"
        token_path = self.root / ".offgrid" / "home-assistant-home.token"
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(secret + "\n", encoding="utf-8")
        status, body = self._post(
            "/phone/api/companion/apps",
            cookie,
            {"action": "open_store", "app_id": "meshtastic", "platform": "android", "online": True},
        )
        self.assertEqual(status, 200)
        snap = self._get_companion(cookie)
        text = json.dumps(snap)
        self.assertNotIn(secret, text)
        for value in re.findall(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"']+", text):
            parsed = urllib.parse.urlsplit(value)
            with self.subTest(url=value):
                self.assertEqual(parsed.scheme, "https")
                self.assertIn(parsed.hostname, ALLOWED_LINK_HOSTS)


class CompanionBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_mode_and_alert_state_round_trip(self) -> None:
        companion = PhoneCompanion(self.root)
        self.assertEqual(companion.snapshot()["mode"], "home")
        leaving = companion.set_mode("leaving")
        self.assertTrue(leaving["ok"])
        self.assertEqual(leaving["mode"], "leaving")
        self.assertEqual(leaving["mode_label"], "Leaving")
        self.assertIn("Leaving mode is on", leaving["message"])
        home = companion.set_mode("home")
        self.assertEqual(home["mode"], "home")
        with self.assertRaises(CompanionError):
            companion.set_mode("away")
        with self.assertRaises(CompanionError):
            companion.set_mode(None)

        with self.assertRaises(CompanionError):
            companion.add_alert("emergency", "Fire", "")
        with self.assertRaises(CompanionError):
            companion.add_alert("warning", "   ", "")
        first = companion.add_alert("warning", "Back door open", "Check the back door", now=1000.0)
        self.assertEqual(first["level"], "warning")
        self.assertFalse(first["read"])
        self.assertEqual(first["created_at"], "1970-01-01T00:16:40Z")
        again = companion.add_alert("critical", "Other", "", key="back-door")
        self.assertFalse(again.get("duplicate", False))
        duplicate = companion.add_alert("warning", "Back door open", "", key="back-door")
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["id"], again["id"])
        snap = companion.snapshot()
        self.assertEqual(snap["alerts"][0]["title"], "Other")
        self.assertEqual(snap["unread"], 2)
        acked = companion.ack(first["id"])
        self.assertTrue(acked["alert"]["read"])
        self.assertEqual(companion.snapshot()["unread"], 1)
        with self.assertRaises(CompanionError):
            companion.ack("missing")
        deduped = companion.add_alert("warning", "Back door open", "", key="back-door")
        self.assertTrue(deduped["duplicate"])
        self.assertEqual(deduped["id"], again["id"])
        saved = (self.root / ".offgrid" / "phone-companion.json").read_text(encoding="utf-8")
        self.assertIn("Back door open", saved)

    def test_failed_device_reading_raises_one_warning_alert(self) -> None:
        path = self.root / ".offgrid" / "devices.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "policy": "read-only",
                    "devices": [
                        {
                            "name": "home",
                            "adapter": "simulator",
                            "values": {},
                            "points": {
                                "porch_temperature": {
                                    "kind": "sensor",
                                    "unit": "F",
                                    "description": "Porch temperature",
                                }
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        companion = PhoneCompanion(self.root)
        snap = companion.snapshot()
        self.assertEqual(snap["home"]["failed"], 1)
        self.assertEqual(snap["unread"], 1)
        alert = snap["alerts"][0]
        self.assertEqual(alert["level"], "warning")
        self.assertEqual(alert["source"], "home")
        self.assertEqual(alert["title"], "Porch temperature is not answering")
        self.assertEqual(alert["key"], "home-failure:home.porch_temperature")

        # The same failed reading is not raised again on later refreshes.
        self.assertEqual(len(companion.snapshot()["alerts"]), 1)
        companion.ack(alert["id"])
        self.assertEqual(len(companion.snapshot()["alerts"]), 1)

    def test_talk_to_the_house_modes_report_status_and_safe_controls(self) -> None:
        write_devices(self.root, policy="read-only")
        companion = PhoneCompanion(self.root)
        with self.assertRaises(CompanionError):
            companion.talk("   ")
        leaving = companion.talk("I am leaving")
        self.assertIn("Leaving mode is on", leaving["reply"])
        self.assertEqual(leaving["mode"], "leaving")
        home = companion.talk("I'm home")
        self.assertIn("Home mode is on", home["reply"])
        status = companion.talk("status")
        self.assertIn("Mode: Home", status["reply"])
        self.assertIn("1 devices connected", status["reply"])
        self.assertIn("2 readings OK", status["reply"])
        self.assertIn("0 failed", status["reply"])
        report = companion.talk("nightly report")
        self.assertIn("Nightly report for", report["reply"])
        unknown = companion.talk("make me a sandwich")
        self.assertIn("did not understand", unknown["reply"])
        read_only = companion.talk("turn on the porch light")
        self.assertIn("House control is not available", read_only["reply"])
        self.assertIn("Enable safe phone control", read_only["reply"])
        self.assertTrue(read_only["local_only"])
        snap = companion.snapshot()
        self.assertGreaterEqual(len(snap["talks"]), 6)
        self.assertEqual(snap["talks"][0]["text"], "turn on the porch light")
        self.assertEqual(snap["home"]["device_count"], 1)
        self.assertEqual(len(snap["home"]["readings"]), 2)

        write_devices(self.root, policy="auto")
        auto = PhoneCompanion(self.root)
        on = auto.talk("turn on the porch light")
        self.assertIn("Turned Porch light on", on["reply"])
        off = auto.talk("switch porch light off")
        self.assertIn("Turned Porch light off", off["reply"])
        calls = []
        callback = lambda device, point, value: calls.append((device, point, value)) or {"ok": True}
        via_callback = auto.talk("turn on porch light please", control=callback)
        self.assertEqual(calls, [("home", "porch_light", True)])
        self.assertIn("Turned Porch light on", via_callback["reply"])
        failed_callback = lambda device, point, value: {"ok": False, "detail": "no answer"}
        failed = auto.talk("turn off porch light", control=failed_callback)
        self.assertIn("did not confirm", failed["reply"])
        self.assertIn("no answer", failed["reply"])

    def test_talk_lists_only_safe_controls(self) -> None:
        path = self.root / ".offgrid" / "devices.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "policy": "auto",
                    "devices": [
                        {
                            "name": "home",
                            "adapter": "simulator",
                            "values": {"porch_light": False, "water_heater": False, "fan": False},
                            "points": {
                                "porch_light": {
                                    "kind": "light",
                                    "writable": True,
                                    "description": "Porch light",
                                },
                                "water_heater": {
                                    "kind": "switch",
                                    "writable": True,
                                    "dangerous": True,
                                    "description": "Water heater",
                                },
                                "fan": {
                                    "kind": "fan",
                                    "writable": True,
                                    "description": "Bedroom fan",
                                },
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        companion = PhoneCompanion(self.root)
        calls = []
        callback = lambda device, point, value: calls.append((point, value)) or {"ok": True}
        heater = companion.talk("turn on the water heater", control=callback)
        self.assertEqual(calls, [])
        self.assertIn("Porch light", heater["reply"])
        self.assertIn("Bedroom fan", heater["reply"])
        self.assertNotIn("Water heater", heater["reply"])
        fan = companion.talk("turn off the bedroom fan", control=callback)
        self.assertEqual(calls, [("fan", False)])
        self.assertIn("Turned Bedroom fan off", fan["reply"])

    def test_nightly_report_is_local_and_uses_the_schedule(self) -> None:
        write_devices(self.root, policy="read-only")
        companion = PhoneCompanion(self.root)
        companion.set_mode("leaving")
        alert = companion.add_alert("warning", "Garage motion", "Garage sensor saw motion")
        morning = datetime(2026, 12, 30, 10, 0, 0).timestamp()
        first = companion.nightly_report(now=morning)
        self.assertEqual(first["date"], "2026-12-30")
        self.assertEqual(first["schedule"], "21:00")
        self.assertIn("OffGrid nightly report for 2026-12-30", first["text"])
        self.assertIn("House mode: Leaving", first["text"])
        self.assertIn("Porch temperature: 72 F", first["text"])
        self.assertIn("Garage motion", first["text"])
        self.assertIn("Built on this local network", first["text"])
        self.assertIn("1 devices", first["summary"])
        self.assertIn("1 unread alerts", first["summary"])
        self.assertNotIn("http", first["text"])
        self.assertEqual(first["scheduled_date"], "")

        companion.add_alert("critical", "Smoke alarm", "Kitchen")
        evening = datetime(2026, 12, 30, 21, 5, 0).timestamp()
        second = companion.nightly_report(now=evening)
        self.assertTrue(second["due"])
        self.assertEqual(second["scheduled_date"], "2026-12-30")
        self.assertIn("Smoke alarm", second["text"])
        self.assertIn("2 unread alerts", second["summary"])
        cached = companion.nightly_report(now=evening + 60)
        self.assertFalse(cached["due"])
        self.assertEqual(cached["generated_at"], second["generated_at"])
        forced = companion.nightly_report(force=True, now=evening + 120)
        self.assertTrue(forced["due"])
        self.assertEqual(forced["scheduled_date"], "2026-12-30")

        empty_temp = tempfile.TemporaryDirectory()
        self.addCleanup(empty_temp.cleanup)
        empty_root = Path(empty_temp.name)
        empty = PhoneCompanion(empty_root)
        empty.add_alert("notice", "Hello", "No devices yet")
        report = empty.nightly_report(now=morning)
        self.assertIn("Home devices: none connected yet.", report["text"])
        self.assertIn("no home devices", report["summary"])
        self.assertIn("Hello", report["text"])
        self.assertTrue(alert["id"])

    def test_snapshot_offline_flag_and_platform_validation(self) -> None:
        companion = PhoneCompanion(self.root)
        online = companion.snapshot(platform="android", online=False)
        self.assertFalse(online["apps"]["online"])
        self.assertEqual(online["apps"]["platform"], "android")
        weird = companion.snapshot(platform="toaster", online=True)
        self.assertEqual(weird["apps"]["platform"], "other")
        with self.assertRaises(CompanionError):
            companion.snapshot(online="yes")


class MeshtasticFallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = 1_800_000_000.0
        self.companion = PhoneCompanion(self.root, clock=lambda: self.base)

    def _ready_convoy(self) -> Convoy:
        convoy = Convoy(self.root)
        convoy.create("Camp Convoy")
        convoy.set_share("alerts", True)
        return convoy

    def test_enable_requires_convoy_with_alerts_shared(self) -> None:
        with self.assertRaises(CompanionError) as caught:
            self.companion.set_fallback(True)
        self.assertIn("convoy", str(caught.exception).lower())
        self.assertFalse(self.companion.meshtastic_status()["enabled"])
        convoy = Convoy(self.root)
        convoy.create("Camp Convoy")
        with self.assertRaises(CompanionError):
            self.companion.set_fallback(True)  # alerts sharing still off
        convoy.set_share("alerts", True)
        enabled = self.companion.set_fallback(True)
        self.assertTrue(enabled["ok"])
        self.assertTrue(enabled["fallback"]["ready"])
        self.assertEqual(enabled["fallback"]["convoy_name"], "Camp Convoy")
        self.assertIn("queued to the convoy bridge", enabled["message"].lower())
        with self.assertRaises(CompanionError):
            self.companion.set_fallback("yes")
        off = self.companion.set_fallback(False)
        self.assertFalse(off["enabled"])
        self.assertIn("off", off["message"].lower())

    def test_queue_only_sends_unacknowledged_warning_and_critical_alerts(self) -> None:
        self._ready_convoy()
        self.companion.set_fallback(True)
        warning = self.companion.add_alert("warning", "Gate open", "Side gate", now=self.base)
        critical = self.companion.add_alert("critical", "Smoke", "Kitchen", now=self.base)
        notice = self.companion.add_alert("notice", "All good", "", now=self.base)
        recent = self.companion.add_alert("warning", "Too new", "", now=self.base + 290)
        acked = self.companion.add_alert("warning", "Already seen", "", now=self.base - 500)
        self.companion.ack(acked["id"])

        run = self.companion.queue_meshtastic_fallback(now=self.base + 300, min_age=120)
        self.assertTrue(run["ok"])
        self.assertEqual(run["sent"], 2)
        self.assertEqual(run["status"], "queued")
        self.assertIn("Delivery is not confirmed", run["message"])
        self.assertIn("no real radio hardware", run["message"].lower())
        radio = self.root / ".offgrid" / "field" / "convoy-radio" / "radio.jsonl"
        self.assertTrue(radio.is_file())
        radio_text = radio.read_text(encoding="utf-8")
        self.assertIn("alert", radio_text)

        snap = self.companion.snapshot()
        by_id = {alert["id"]: alert for alert in snap["alerts"]}
        self.assertEqual(by_id[warning["id"]]["mesh"]["status"], "queued")
        self.assertEqual(by_id[critical["id"]]["mesh"]["status"], "queued")
        self.assertEqual(by_id[notice["id"]]["mesh"], {})
        self.assertEqual(by_id[recent["id"]]["mesh"], {})
        self.assertEqual(by_id[acked["id"]]["mesh"], {})
        self.assertTrue(snap["fallback"]["enabled"])
        self.assertTrue(snap["fallback"]["ready"])
        self.assertIn("does not", snap["fallback"]["note"].lower())

        second = self.companion.queue_meshtastic_fallback(now=self.base + 500, min_age=120)
        self.assertEqual(second["sent"], 1)
        third = self.companion.queue_meshtastic_fallback(now=self.base + 500, min_age=120)
        self.assertEqual(third["sent"], 0)
        self.assertEqual(third["status"], "idle")

    def test_snapshot_never_leaks_convoy_key_or_channel(self) -> None:
        self._ready_convoy()
        self.companion.set_fallback(True)
        convoy_state = json.loads(
            (self.root / ".offgrid" / "field" / "convoy.json").read_text(encoding="utf-8")
        )["convoy"]
        key = convoy_state["key"]
        channel = convoy_state["channel"]
        self.companion.add_alert("critical", "Alert", "Body", now=self.base)
        self.companion.queue_meshtastic_fallback(now=self.base + 400, min_age=120)
        text = json.dumps(self.companion.snapshot())
        self.assertNotIn(key, text)
        self.assertNotIn(channel, text)
        self.assertNotIn("share_alerts", text)
        self.assertEqual(self.companion.meshtastic_status()["convoy_name"], "Camp Convoy")

    def test_leaving_mode_snapshot_queues_old_alerts_automatically(self) -> None:
        self._ready_convoy()
        self.companion.set_fallback(True)
        self.companion.set_mode("leaving")
        old = self.companion.add_alert("warning", "Late alert", "", now=self.base - 300)
        recent = self.companion.add_alert("warning", "New alert", "", now=self.base - 10)
        snap = self.companion.snapshot()
        by_id = {alert["id"]: alert for alert in snap["alerts"]}
        self.assertEqual(by_id[old["id"]]["mesh"]["status"], "queued")
        self.assertEqual(by_id[recent["id"]]["mesh"], {})
        self.assertTrue(snap["fallback"]["enabled"])

        # Home mode never auto-queues; only an explicit request can send.
        self.companion.set_mode("home")
        during_home = self.companion.add_alert(
            "critical", "Home alert", "", now=self.base - 900
        )
        home_snap = self.companion.snapshot()
        home_by_id = {alert["id"]: alert for alert in home_snap["alerts"]}
        self.assertEqual(home_by_id[during_home["id"]]["mesh"], {})
        explicit = self.companion.queue_meshtastic_fallback(now=self.base, min_age=120)
        self.assertEqual(explicit["sent"], 1)

    def test_turning_off_share_stops_queueing_honestly(self) -> None:
        convoy = self._ready_convoy()
        self.companion.set_fallback(True)
        convoy.set_share("alerts", False)
        self.companion.add_alert("warning", "Gate open", "", now=self.base)
        run = self.companion.queue_meshtastic_fallback(now=self.base + 500, min_age=0)
        self.assertEqual(run["sent"], 0)
        self.assertEqual(run["status"], "not_configured")
        self.assertIn("not ready yet", run["message"])
        self.assertFalse(self.companion.meshtastic_status()["ready"])

    def test_fallback_off_never_queues(self) -> None:
        self._ready_convoy()
        self.companion.add_alert("critical", "Smoke", "", now=self.base)
        run = self.companion.queue_meshtastic_fallback(now=self.base + 500, min_age=0)
        self.assertEqual(run["sent"], 0)
        self.assertEqual(run["status"], "off")
        self.assertIn("off", run["message"].lower())


if __name__ == "__main__":
    unittest.main()
