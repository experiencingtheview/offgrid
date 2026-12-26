"""Installable phone Field layout tests."""

from __future__ import annotations

import json
import tempfile
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from offgrid.phone import PhoneGateway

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


class PhoneFieldAssetTests(unittest.TestCase):
    def setUp(self):
        self.html = (PHONE_DIR / "field.html").read_text(encoding="utf-8")
        self.css = (PHONE_DIR / "field.css").read_text(encoding="utf-8")
        self.js = (PHONE_DIR / "field.js").read_text(encoding="utf-8")
        self.manifest = json.loads(
            (PHONE_DIR / "field-manifest.webmanifest").read_text(encoding="utf-8")
        )
        self.sw = (PHONE_DIR / "service-worker.js").read_text(encoding="utf-8")

    def test_field_assets_exist_and_are_local_only(self):
        for name in (
            "field.html",
            "field.css",
            "field.js",
            "field-manifest.webmanifest",
        ):
            with self.subTest(name=name):
                self.assertTrue((PHONE_DIR / name).is_file())
        combined = self.html + self.css + self.js
        self.assertNotIn("http://", combined)
        self.assertNotIn("https://", combined)
        self.assertNotIn("cdn.", combined)
        self.assertNotIn("innerHTML", self.js)
        self.assertNotRegex(self.html, r"<script(?![^>]*\bsrc=)[^>]*>")
        self.assertNotRegex(self.html, r"\son(?:click|change|submit|load)=")
        self.assertNotIn("@import", self.css)
        self.assertNotIn("url(http", self.css)

    def test_field_page_is_installable_and_phone_first(self):
        self.assertIn('rel="manifest"', self.html)
        self.assertIn("./field-manifest.webmanifest", self.html)
        self.assertIn('name="viewport"', self.html)
        self.assertIn("viewport-fit=cover", self.html)
        self.assertIn('name="apple-mobile-web-app-capable"', self.html)
        self.assertIn("./field.css", self.html)
        self.assertIn("./field.js", self.html)
        self.assertIn('href="../"', self.html)
        self.assertIn('href="../ar/"', self.html)
        self.assertIn("field-large-text", self.html)
        self.assertIn("field-read", self.html)
        self.assertIn("field-stop", self.html)
        self.assertIn("field-install", self.html)
        self.assertIn("/phone/api/field", self.js)
        self.assertIn("SpeechSynthesisUtterance", self.js)
        self.assertIn("No account, cloud service or telemetry", self.html)
        self.assertIn("this phone is not paired", self.js.lower())
        for marker in ("aria-label", "aria-live", "min-height: 44px"):
            self.assertIn(marker, self.html + self.css + self.js)

    def test_field_manifest_has_start_scope_and_icons(self):
        self.assertEqual(self.manifest["name"], "OffGrid Field")
        self.assertEqual(self.manifest["short_name"], "Field")
        self.assertEqual(self.manifest["start_url"], "/phone/field/")
        self.assertEqual(self.manifest["scope"], "/phone/field/")
        self.assertEqual(self.manifest["display"], "standalone")
        self.assertTrue(self.manifest["icons"])
        for icon in self.manifest["icons"]:
            self.assertTrue(icon["src"].startswith("/phone/"))
            self.assertIn(icon["sizes"], ("192x192", "512x512"))

    def test_links_in_home_and_ar_and_service_worker_cache(self):
        home = (PHONE_DIR / "index.html").read_text(encoding="utf-8")
        ar = (PHONE_DIR / "ar.html").read_text(encoding="utf-8")
        self.assertIn('href="./field/"', home)
        self.assertIn('href="../field/"', ar)
        self.assertIn('CACHE = "__OFFGRID_FIELD_CACHE_NAME__"', self.sw)
        for asset in (
            "/phone/field/",
            "/phone/field/field.html",
            "/phone/field/field.css",
            "/phone/field/field.js",
            "/phone/field/field-manifest.webmanifest",
        ):
            with self.subTest(asset=asset):
                self.assertIn(f'"{asset}"', self.sw)
        self.assertIn("/phone/field/", self.sw)
        self.assertIn("/phone/api/", self.sw)

    def test_phone_py_routes_field_page_and_api(self):
        source = (ROOT / "offgrid" / "phone.py").read_text(encoding="utf-8")
        for marker in (
            '"/phone/field"',
            '"/phone/field/"',
            '"/phone/field/field.css"',
            '"/phone/field/field.js"',
            '"/phone/field/field-manifest.webmanifest"',
            '"/phone/api/field"',
            "def field_snapshot",
            "card_plain_text",
            "checklist_plain_text",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, source)


class PhoneFieldRouteTests(unittest.TestCase):
    def setUp(self):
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

    def _cookie(self) -> str:
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(self.pairing["url"], timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/phone/")
            return exc.headers["Set-Cookie"].split(";", 1)[0]
        self.fail("pairing redirect should not follow")

    def test_field_page_assets_and_redirect_are_local(self):
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(f"http://127.0.0.1:{self.port}/phone/field", timeout=10)
            self.fail("the field redirect should not follow")
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/phone/field/")
        status, headers, body = request(self.port, "/phone/field/")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("OffGrid Field", text)
        self.assertIn('rel="manifest"', text)
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
        for path, marker in (
            ("/phone/field/field.css", ".field-text"),
            ("/phone/field/field.js", "/phone/api/field"),
            ("/phone/field/field-manifest.webmanifest", "/phone/field/"),
            ("/phone/field/manifest.webmanifest", "/phone/field/"),
        ):
            with self.subTest(path=path):
                status, _, asset = request(self.port, path)
                self.assertEqual(status, 200)
                self.assertIn(marker, asset.decode("utf-8"))

    def test_field_api_requires_pairing_and_returns_safe_cards(self):
        status, _, body = request(self.port, "/phone/api/field")
        self.assertEqual(status, 401)
        self.assertIn(b"pair", body)
        cookie = self._cookie()
        status, headers, body = request(
            self.port, "/phone/api/field", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        self.assertIn("no-store", headers["Cache-Control"])
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["app"], "OffGrid Field")
        self.assertGreaterEqual(len(data["cards"]), 4)
        self.assertGreaterEqual(len(data["checklists"]), 1)
        card = data["cards"][0]
        self.assertTrue(card["id"])
        self.assertTrue(card["title"])
        self.assertIn("CALL FIRST", card["text"])
        checklist = data["checklists"][0]
        self.assertIn("Checks:", checklist["text"])
        self.assertTrue(data["disclaimer"])
        self.assertNotIn(b"offgrid_phone", body)
        self.assertNotIn(b"token", body.lower())


if __name__ == "__main__":
    unittest.main()
