"""Follow-up tests for the phone Field pairing, versions, and checklist."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from offgrid.phone import (
    FIELD_ASSET_VERSION,
    FIELD_CACHE_NAME,
    FIELD_INSTALL_NOTE,
    PhoneGateway,
    _is_loopback_client,
)

ROOT = Path(__file__).resolve().parents[1]
PHONE_DIR = ROOT / "offgrid" / "web" / "phone"
CHECKLIST = ROOT / "docs" / "PHONE_FIELD_CHECKLIST.md"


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


def request(port: int, path: str, method: str = "GET", headers=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        method=method,
        headers=headers or {},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


class PhoneFieldFollowupAssetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (PHONE_DIR / "field.html").read_text(encoding="utf-8")
        self.css = (PHONE_DIR / "field.css").read_text(encoding="utf-8")
        self.js = (PHONE_DIR / "field.js").read_text(encoding="utf-8")
        self.sw = (PHONE_DIR / "service-worker.js").read_text(encoding="utf-8")
        self.phone = (ROOT / "offgrid" / "phone.py").read_text(encoding="utf-8")
        self.checklist = CHECKLIST.read_text(encoding="utf-8")

    def test_versions_match_across_phone_server_and_phone_assets(self) -> None:
        self.assertRegex(FIELD_ASSET_VERSION, r"^\d{4}-\d{2}-\d{2}\.\d+$")
        self.assertIn(f'FIELD_ASSET_VERSION = "{FIELD_ASSET_VERSION}"', self.phone)
        self.assertIn(f'FIELD_CACHE_NAME = "{FIELD_CACHE_NAME}"', self.phone)
        # Static JS files carry placeholders. The phone server fills them from
        # the single source above when it serves the files.
        self.assertIn('const FIELD_ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__"', self.js)
        self.assertNotIn(FIELD_ASSET_VERSION, self.js)
        self.assertIn('const ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__"', self.sw)
        self.assertIn('const CACHE = "__OFFGRID_FIELD_CACHE_NAME__"', self.sw)
        self.assertNotIn(FIELD_ASSET_VERSION, self.sw)
        self.assertNotIn(FIELD_CACHE_NAME, self.sw)
        self.assertNotIn("CACHE_VERSION", self.sw)
        self.assertIn('"asset_version": FIELD_ASSET_VERSION', self.phone)
        self.assertIn('"cache_version": FIELD_ASSET_VERSION', self.phone)

    def test_field_page_has_pairing_test_update_notice_and_install_note(self) -> None:
        for marker in (
            'id="field-update"',
            'id="field-update-copy"',
            'id="field-update-refresh"',
            "Refresh to update",
            "New Field version ready",
            'id="field-pair-status"',
            'id="field-test"',
            "Test pairing",
            "Install needs HTTPS or localhost",
            "Add to Home Screen",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.html)
        for marker in (
            "/phone/api/field",
            "Pairing test passed",
            "Pairing test failed",
            "FIELD_ASSET_VERSION",
            "showUpdateNotice",
            "controllerchange",
            "updatefound",
            "OFFGRID_FIELD_VERSION",
            "Install needs HTTPS or localhost",
            "Add to Home Screen",
            "pair_test=1",
            "OFFLINE_CACHE_KEY",
            "OFFLINE_STALE_SECONDS",
            "readOfflineCache",
            "writeOfflineCache",
            "Offline copy loaded",
            "Old offline copy loaded",
            "may be out of date",
            "clearOfflineCache",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.js)
        for marker in (".update-card", ".field-pair-status", ".field-test"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.css)
        for unsafe in ("innerHTML", "http://", "https://"):
            with self.subTest(unsafe=unsafe):
                self.assertNotIn(unsafe, self.html + self.css + self.js)

    def test_service_worker_answers_version_query(self) -> None:
        self.assertIn("OFFGRID_FIELD_VERSION", self.sw)
        self.assertIn("cacheVersion: ASSET_VERSION", self.sw)
        self.assertIn('CACHE = "__OFFGRID_FIELD_CACHE_NAME__"', self.sw)
        self.assertIn('ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__"', self.sw)
        self.assertNotIn("CACHE_VERSION", self.sw)

    def test_field_page_loads_offline_copy_from_last_saved_cards(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(ROOT / "tests" / "phone_field_offline.mjs")],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PHONE_FIELD_OFFLINE_OK", result.stdout)

    def test_phone_checklist_covers_real_phone_steps(self) -> None:
        for marker in (
            "real iPhone and a real Android phone",
            "Automated tests",
            "cannot replace",
            "Install and pairing",
            "Offline reload",
            "Large text",
            "Read-aloud",
            "Phone update notice",
            "| Check | iPhone | Android | Notes |",
            "Add to Home Screen",
            "HTTPS or localhost",
            "Pairing test passes",
            "Old offline copy",
            "24 hours",
            "may be out of date",
            "close and reopen",
            "Automated Node tests simulate closing and reopening",
            "Tester:",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.checklist)


class PhoneFieldFollowupRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.gateway = PhoneGateway(
            root,
            _config(root),
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
        )
        self.addCleanup(self.gateway.stop, True)
        self.pairing = self.gateway.pair()
        self.port = self.gateway.port

    def _claim_field_path(self, path: str) -> str:
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(f"http://127.0.0.1:{self.port}{path}", timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/phone/field/?paired=1")
            return exc.headers["Set-Cookie"].split(";", 1)[0]
        self.fail("field pairing redirect should not follow")

    def _field_cookie(self) -> str:
        pairing = self.gateway.pair_field()
        path = pairing["url"].split(f":{self.port}", 1)[1]
        return self._claim_field_path(path)

    def test_loopback_helper_only_accepts_local_clients(self) -> None:
        for address in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            with self.subTest(address=address):
                self.assertTrue(_is_loopback_client(address))
        for address in ("192.168.1.20", "8.8.8.8", "", "not-an-ip"):
            with self.subTest(address=address):
                self.assertFalse(_is_loopback_client(address))

    def test_field_snapshot_does_not_scan_saved_guides(self) -> None:
        from unittest import mock

        with mock.patch(
            "offgrid.guide.list_guides",
            side_effect=AssertionError("field snapshot should not scan guides"),
        ):
            snapshot = self.gateway.field_snapshot()
        self.assertEqual(
            [card["id"] for card in snapshot["cards"]],
            ["first_aid", "water", "fire", "power"],
        )
        self.assertTrue(snapshot["checklists"])
        for item in snapshot["checklists"]:
            self.assertNotIn("saved_guides", item)

    def test_pair_field_returns_qr_install_note_and_field_url(self) -> None:
        pairing = self.gateway.pair_field()
        self.assertIn("/phone/pair/field?code=", pairing["url"])
        self.assertTrue(pairing["qr_svg"].startswith("<svg"))
        self.assertEqual(pairing["field_url"], f"http://127.0.0.1:{self.port}/phone/field/")
        self.assertEqual(pairing["api_url"], "/phone/api/field")
        self.assertEqual(pairing["install_note"], FIELD_INSTALL_NOTE)
        self.assertIn("HTTPS or localhost", pairing["install_note"])
        self.assertIn("Add to Home Screen", pairing["install_note"])
        self.assertIn("/phone/api/field", pairing["pairing_test"])
        self.assertGreater(pairing["expires_in"], 0)

        summary = self.gateway.summary()
        field = summary["field"]
        self.assertEqual(field["asset_version"], FIELD_ASSET_VERSION)
        self.assertEqual(field["url"], pairing["field_url"])
        self.assertIsNotNone(field["pairing"])
        self.assertIn("/phone/pair/field", field["pairing"]["url"])

    def test_field_pairing_page_shows_qr_and_pairing_test_loopback_only(self) -> None:
        status, headers, body = request(self.port, "/phone/field-pair")
        # urllib follows the redirect to the page below; check the final page.
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        for marker in (
            "Pair OffGrid Field",
            'id="field-pair-qr"',
            "<svg",
            'id="field-pair-url"',
            "/phone/pair/field?code=",
            'id="field-pair-test"',
            "/phone/api/field",
            "Pairing test passed",
            'id="field-pair-install-note"',
            "Install needs HTTPS or localhost",
            "Add to Home Screen",
            "expires in about",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(request(self.port, "/phone/field-pair")[0], 200)
        status, _, direct = request(self.port, "/phone/field-pair/")
        self.assertEqual(status, 200)
        self.assertIn("/phone/pair/field?code=", direct.decode("utf-8"))

    def test_field_pairing_api_returns_json_without_cookie(self) -> None:
        status, headers, body = request(self.port, "/phone/api/field-pair")
        self.assertEqual(status, 200)
        self.assertIn("no-store", headers["Cache-Control"])
        data = json.loads(body)
        self.assertIn("/phone/pair/field?code=", data["url"])
        self.assertTrue(data["qr_svg"].startswith("<svg"))
        self.assertIn("field_url", data)
        self.assertIn("install_note", data)
        self.assertNotIn(b"offgrid_phone", body)

    def test_field_pair_code_is_one_use_and_redirects_to_field(self) -> None:
        pairing = self.gateway.pair_field()
        path = pairing["url"].split(f":{self.port}", 1)[1]
        status, _, _ = request(self.port, "/phone/pair/field?code=wrong")
        self.assertEqual(status, 403)
        cookie = self._claim_field_path(path)
        self.assertIn("offgrid_phone=", cookie)
        status, _, body = request(self.port, path)
        self.assertEqual(status, 410)
        self.assertIn(b"Field pairing", body)

        pairing = self.gateway.pair_field()
        self.gateway._field_pair_expires = time.time() - 1
        path = pairing["url"].split(f":{self.port}", 1)[1]
        status, _, body = request(self.port, path)
        self.assertEqual(status, 410)
        self.assertIn(b"expired", body)

    def test_field_api_reports_versions_and_keeps_pairing_secure(self) -> None:
        status, _, _ = request(self.port, "/phone/api/field")
        self.assertEqual(status, 401)

        cookie = self._field_cookie()
        status, headers, body = request(
            self.port, "/phone/api/field", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        self.assertIn("no-store", headers["Cache-Control"])
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["asset_version"], FIELD_ASSET_VERSION)
        self.assertEqual(data["cache_version"], FIELD_ASSET_VERSION)
        self.assertEqual(data["cache_name"], FIELD_CACHE_NAME)
        self.assertEqual(data["install_note"], FIELD_INSTALL_NOTE)
        self.assertIn("/phone/api/field", data["pairing_test"])
        self.assertNotIn(b"offgrid_phone", body)

    def test_static_field_assets_get_server_asset_version_and_cache_name(self) -> None:
        status, _, body = request(self.port, "/phone/field/field.js")
        self.assertEqual(status, 200)
        script = body.decode("utf-8")
        self.assertIn(f'const FIELD_ASSET_VERSION = "{FIELD_ASSET_VERSION}"', script)
        self.assertNotIn("__OFFGRID_FIELD_ASSET_VERSION__", script)

        status, _, body = request(self.port, "/phone/service-worker.js")
        self.assertEqual(status, 200)
        worker = body.decode("utf-8")
        self.assertIn(f'const CACHE = "{FIELD_CACHE_NAME}"', worker)
        self.assertIn(f'const ASSET_VERSION = "{FIELD_ASSET_VERSION}"', worker)
        self.assertIn("cacheVersion: ASSET_VERSION", worker)
        self.assertNotIn("__OFFGRID_FIELD_CACHE_NAME__", worker)
        self.assertNotIn("__OFFGRID_FIELD_ASSET_VERSION__", worker)

    def test_field_pairing_page_is_not_served_to_lan_clients(self) -> None:
        gateway = self.gateway

        class FakeHandler:
            client_address = ("192.168.1.50", 5555)
            path = "/phone/field-pair/"
            headers = {"Host": f"127.0.0.1:{self.port}"}
            close_connection = False

            def __init__(self) -> None:
                self.sent = []
                self.wfile = self

            def send_response(self, code: int) -> None:
                self.code = code

            def send_header(self, key: str, value: str) -> None:
                self.sent.append((key, value))

            def end_headers(self) -> None:
                pass

            def write(self, data: bytes) -> None:
                self.body = data

        handler = FakeHandler()
        gateway.handle_get(handler)  # type: ignore[arg-type]
        self.assertEqual(handler.code, 403)
        self.assertTrue(handler.close_connection)
        self.assertIn(b"computer only", handler.body)

    def test_existing_home_pairing_route_still_redirects_to_phone_home(self) -> None:
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(self.pairing["url"], timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/phone/")
        else:
            self.fail("home pairing redirect should not follow")


if __name__ == "__main__":
    unittest.main()
