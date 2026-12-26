import http.client
import json
import time
import tempfile
import threading
import types
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

from offgrid.phone import PhoneGateway, _url_host, phone_icon_png, qr_svg
from tests.http_wire import exchange, request_bytes


def _config(root: Path, **overrides):
    values = dict(
        workspace=str(root),
        devices_file=".offgrid/devices.json",
        phone_sessions_file=".offgrid/phone-sessions.json",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        verbose=0,
        color=False,
    )
    values.update(overrides)
    return types.SimpleNamespace(**values)


def _write_devices(root: Path, policy: str = "auto") -> None:
    directory = root / ".offgrid"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "devices.json").write_text(
        json.dumps(
            {
                "policy": policy,
                "devices": [
                    {
                        "name": "cabin",
                        "adapter": "simulator",
                        "values": {
                            "porch_light": False,
                            "fan": False,
                            "battery": 88,
                            "target": 20,
                            "front_lock": False,
                            "read_only_switch": False,
                        },
                        "points": {
                            "porch_light": {
                                "kind": "light",
                                "writable": True,
                                "description": "Porch light",
                            },
                            "fan": {"kind": "fan", "writable": True},
                            "battery": {"kind": "gauge", "unit": "%"},
                            "target": {
                                "kind": "number",
                                "writable": True,
                                "min": 5,
                                "max": 30,
                            },
                            "front_lock": {
                                "kind": "lock",
                                "writable": True,
                                "dangerous": True,
                            },
                            "read_only_switch": {"kind": "switch", "writable": False},
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(port, path, method="GET", payload=None, headers=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


class PhoneGatewayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        _write_devices(self.root)
        self.gateway = PhoneGateway(
            self.root,
            _config(self.root),
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
        )
        self.pairing = self.gateway.pair()
        self.port = self.gateway.port

    def tearDown(self):
        self.gateway.stop(revoke=True)
        self.temp.cleanup()

    def _cookie(self):
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(self.pairing["url"], timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 302)
            self.assertEqual(exc.headers.get("Location"), "/phone/")
            return exc.headers["Set-Cookie"].split(";", 1)[0]
        self.fail("the pairing redirect was followed")

    def test_pairing_urls_are_one_use_and_expire(self):
        status, _, _ = request(self.port, "/phone/pair?code=wrong")
        self.assertEqual(status, 403)

        header = self.gateway.summary()["pairing"]
        self.assertTrue(header["qr_svg"].startswith("<svg"))
        cookie = self._cookie()
        self.assertIn("offgrid_phone=", cookie)

        status, _, body = request(self.port, self.pairing["url"].split(f":{self.port}", 1)[1])
        self.assertEqual(status, 410)
        self.assertIn(b"already used", body)

        new_pairing = self.gateway.pair()
        self.gateway._pair_expires = time.time() - 1
        status, _, _ = request(
            self.port, new_pairing["url"].split(f":{self.port}", 1)[1]
        )
        self.assertEqual(status, 410)

    def test_home_api_requires_a_pairing_cookie(self):
        status, _, body = request(self.port, "/phone/api/home")
        self.assertEqual(status, 401)
        self.assertIn(b"pair", body)

        cookie = self._cookie()
        status, headers, body = request(
            self.port, "/phone/api/home", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        self.assertIn("no-store", headers["Cache-Control"])
        data = json.loads(body)
        self.assertTrue(data["connected"])
        self.assertTrue(data["controls_enabled"])
        self.assertEqual(
            {item["point"] for item in data["controls"]},
            {"porch_light", "fan"},
        )
        self.assertNotIn(b"token", body.lower())
        self.assertNotIn(b"offgrid_phone", body)

    def test_safe_controls_are_limited_and_audited(self):
        cookie = self._cookie()

        status, _, _ = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "target", "value": True},
            {"Cookie": cookie},
        )
        self.assertEqual(status, 403)

        status, _, _ = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "front_lock", "value": True},
            {"Cookie": cookie},
        )
        self.assertEqual(status, 403)

        status, _, _ = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "read_only_switch", "value": True},
            {"Cookie": cookie},
        )
        self.assertEqual(status, 403)

        status, _, body = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "porch_light", "value": True},
            {"Cookie": cookie},
        )
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertTrue(data["control"]["confirmed"])

        status, _, body = request(
            self.port, "/phone/api/home", headers={"Cookie": cookie}
        )
        data = json.loads(body)
        light = next(
            item for item in data["devices"][0]["points"] if item["name"] == "porch_light"
        )
        self.assertTrue(light["state"])

        audit = self.root / ".offgrid" / "devices-audit.jsonl"
        records = [json.loads(line) for line in audit.read_text().splitlines()]
        self.assertTrue(any(item["source"] == "phone" for item in records))

    def test_control_post_requires_cookie_and_same_origin(self):
        status, _, _ = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "porch_light", "value": True},
        )
        self.assertEqual(status, 401)

        cookie = self._cookie()
        status, _, _ = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "porch_light", "value": True},
            {"Cookie": cookie, "Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)

        status, _, _ = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "porch_light", "value": "maybe"},
            {"Cookie": cookie},
        )
        self.assertEqual(status, 400)

    def test_read_only_policy_hides_and_refuses_controls(self):
        self.gateway.stop(revoke=True)
        _write_devices(self.root, "read-only")
        self.gateway = PhoneGateway(
            self.root,
            _config(self.root),
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
        )
        self.pairing = self.gateway.pair()
        self.port = self.gateway.port
        cookie = self._cookie()
        status, _, body = request(
            self.port, "/phone/api/home", headers={"Cookie": cookie}
        )
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["read_only"])
        self.assertEqual(data["controls"], [])

        status, _, _ = request(
            self.port,
            "/phone/api/control",
            "POST",
            {"device": "cabin", "point": "porch_light", "value": True},
            {"Cookie": cookie},
        )
        self.assertEqual(status, 403)

    def test_pairing_can_survive_a_gateway_restart_until_revoked(self):
        cookie = self._cookie()
        old_port = self.port
        self.gateway.stop(revoke=False)
        self.gateway = PhoneGateway(
            self.root,
            _config(self.root),
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
        )
        self.gateway.start()
        self.port = self.gateway.port
        status, _, _ = request(self.port, "/phone/api/home", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertNotEqual(old_port, 0)

        self.gateway.stop(revoke=True)
        self.gateway = PhoneGateway(
            self.root,
            _config(self.root),
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
        )
        self.gateway.start()
        self.port = self.gateway.port
        status, _, _ = request(self.port, "/phone/api/home", headers={"Cookie": cookie})
        self.assertEqual(status, 401)

    def test_secure_camera_endpoint_requires_pairing_and_returns_https_ticket(self):
        status, _, _ = request(self.port, "/phone/api/secure", "POST", {})
        self.assertEqual(status, 401)
        cookie = self._cookie()
        with mock.patch.object(
            self.gateway, "start_secure", return_value="https://192.168.1.20:8791/phone/secure?code=one"
        ):
            status, _, body = request(
                self.port,
                "/phone/api/secure",
                "POST",
                {},
                {"Cookie": cookie},
            )
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["url"].startswith("https://"))
        self.assertIn("certificate", data["note"])

    def test_static_phone_page_has_installable_assets(self):
        status, headers, body = request(self.port, "/phone/")
        text = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("OffGrid Home", text)
        self.assertIn('rel="manifest"', text)
        self.assertIn("No account, cloud service or telemetry", text)
        self.assertIn("AR field", text)
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])

        status, headers, body = request(self.port, "/phone/manifest.webmanifest")
        manifest = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(manifest["start_url"], "/phone/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertIn("manifest+json", headers["Content-Type"])
        self.assertTrue(manifest["icons"])

        status, headers, body = request(self.port, "/phone/icon-192.png")
        self.assertEqual(status, 200)
        self.assertIn("image/png", headers["Content-Type"])
        self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
        status, _, body = request(self.port, "/phone/service-worker.js")
        self.assertEqual(status, 200)
        self.assertIn(b"offgrid-phone", body)

    def test_ar_api_and_field_page_require_pairing(self):
        status, _, _ = request(self.port, "/phone/api/ar")
        self.assertEqual(status, 401)
        status, _, _ = request(self.port, "/phone/ar/")
        self.assertEqual(status, 200)

        cookie = self._cookie()
        status, headers, body = request(
            self.port, "/phone/api/ar", headers={"Cookie": cookie}
        )
        self.assertEqual(status, 200)
        self.assertIn("media-src", headers["Content-Security-Policy"])
        data = json.loads(body)
        self.assertEqual(data["app"], "OffGrid AR")
        self.assertGreaterEqual(data["summary"]["components"], 6)
        cabin = next(item for item in data["components"] if item["id"] == "device:cabin")
        self.assertGreaterEqual(len(cabin["parts"]), 6)
        self.assertNotIn(b"offgrid_phone", body)

        status, headers, page = request(self.port, "/phone/ar/")
        self.assertEqual(status, 200)
        self.assertIn(b"AR Field", page)
        self.assertIn("media-src", headers["Content-Security-Policy"])
        status, _, script = request(self.port, "/phone/ar.js")
        self.assertEqual(status, 200)
        self.assertIn(b"navigator.mediaDevices.getUserMedia", script)
        status, _, styles = request(self.port, "/phone/ar.css")
        self.assertEqual(status, 200)
        self.assertIn(b".ar-label", styles)

    def test_only_local_clients_are_allowed(self):
        self.assertFalse(self.gateway._client_allowed("8.8.8.8"))
        self.assertFalse(self.gateway._client_allowed("0.0.0.0"))
        self.assertFalse(self.gateway._client_allowed("224.0.0.1"))
        self.assertTrue(self.gateway._client_allowed("127.0.0.1"))
        self.assertTrue(self.gateway._client_allowed("192.168.1.20"))
        self.assertTrue(self.gateway._client_allowed("::1"))

    def test_foreign_host_and_control_bytes_are_refused(self):
        status, _, _ = request(
            self.port, "/phone/api/home", headers={"Host": "rebind.example"}
        )
        self.assertEqual(status, 403)
        status, _, _ = request(self.port, "/phone/%00")
        self.assertEqual(status, 400)

    def test_malformed_absolute_url_path_is_a_clean_400_and_closes(self):
        for method in ("GET", "POST"):
            first = request_bytes(
                self.port,
                "http://[::1",
                method=method,
                body=b"{}" if method == "POST" else b"",
                headers={"Content-Type": "application/json"}
                if method == "POST"
                else None,
            )
            second = request_bytes(self.port, "/phone/")
            status, _, body, closed = exchange(self.port, first + second)
            self.assertEqual(status, 400, body)
            self.assertIn(b"invalid request path", body)
            self.assertTrue(closed, f"{method} connection stayed open")

    def test_chunked_control_body_is_refused_without_pipelining(self):
        cookie = self._cookie()
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest("POST", "/phone/api/control")
        connection.putheader("Host", f"127.0.0.1:{self.port}")
        connection.putheader("Cookie", cookie)
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Transfer-Encoding", "chunked")
        connection.endheaders()
        response = connection.getresponse()
        body = response.read()
        self.assertEqual(response.status, 400, body)
        self.assertIn("chunked", body.decode("utf-8").lower())
        connection.close()

    def test_ipv6_secure_url_is_bracketed(self):
        self.assertEqual(self.gateway._host_name("[::1]:8790"), "::1")
        self.assertEqual(_url_host("::1"), "[::1]")

    def test_qr_and_icon_are_self_contained(self):
        svg = qr_svg("http://192.168.1.20:8790/phone/pair?code=local")
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn('fill="#101114"', svg)
        self.assertIn("viewBox=", svg)
        self.assertNotIn("http://", svg.split(">", 1)[1])

        icon = phone_icon_png(192)
        self.assertEqual(icon[:8], b"\x89PNG\r\n\x1a\n")
        self.assertIn(b"IHDR", icon)
        self.assertIn(b"IEND", icon)

    def test_phone_icon_png_is_generated_once_per_size(self):
        phone_icon_png.cache_clear()
        first = phone_icon_png(512)
        second = phone_icon_png(512)
        self.assertIs(first, second)
        self.assertEqual(phone_icon_png.cache_info().misses, 1)
        self.assertGreaterEqual(phone_icon_png.cache_info().hits, 1)


if __name__ == "__main__":
    unittest.main()
