import http.client
import json
import os
import shutil
import ssl
import tempfile
import types
import unittest
import urllib.parse
from pathlib import Path

from offgrid import ar
from offgrid.devices import DeviceManager
from offgrid.phone import PhoneGateway, ensure_phone_certificate


def _config(root: Path, **overrides):
    values = dict(
        workspace=str(root),
        devices_file=".offgrid/devices.json",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        verbose=0,
        color=False,
    )
    values.update(overrides)
    return types.SimpleNamespace(**values)


def _write_devices(root: Path) -> None:
    directory = root / ".offgrid"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "devices.json").write_text(
        json.dumps(
            {
                "policy": "read-only",
                "devices": [
                    {
                        "name": "cabin",
                        "adapter": "simulator",
                        "url": "http://user:secret@192.168.1.50/api?token=hidden",
                        "values": {
                            "porch_light": False,
                            "battery": 88,
                            "temperature": 99,
                        },
                        "points": {
                            "porch_light": {
                                "kind": "light",
                                "writable": False,
                                "description": "Porch light",
                            },
                            "battery": {"kind": "gauge", "unit": "%"},
                            "temperature": {
                                "kind": "sensor",
                                "unit": "C",
                                "min": 0,
                                "max": 40,
                            },
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


class ArSnapshotTests(unittest.TestCase):
    def test_snapshot_includes_system_and_every_device_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_devices(root)
            manager = DeviceManager(root, _config(root))
            data = ar.snapshot(
                root,
                manager,
                phone_address="192.168.1.20",
                phone_port=8790,
                now=1_700_000_000,
            )

        self.assertEqual(data["app"], "OffGrid AR")
        self.assertEqual(data["phone"]["address"], "192.168.1.20")
        self.assertEqual(data["summary"]["system_components"], 6)
        self.assertEqual(data["summary"]["wifi_components"], 1)
        self.assertEqual(data["summary"]["parts_checked"], 3)
        self.assertEqual(data["summary"]["errors"], 0)
        self.assertGreaterEqual(data["summary"]["warnings"], 1)

        system_ids = {item["id"] for item in data["components"] if item["source"] == "system"}
        self.assertEqual(
            system_ids,
            {
                "system:cpu",
                "system:memory",
                "system:storage",
                "system:graphics",
                "system:network",
                "system:platform",
            },
        )
        cabin = next(item for item in data["components"] if item["id"] == "device:cabin")
        self.assertEqual(cabin["subtitle"], "simulator")
        self.assertEqual({part["name"] for part in cabin["parts"]}, {"porch_light", "battery", "temperature"})
        temperature = next(part for part in cabin["parts"] if part["name"] == "temperature")
        self.assertEqual(temperature["status"], "warning")
        self.assertIn("Above safe range", temperature["detail"])
        self.assertEqual(cabin["network"]["endpoint"], "http://192.168.1.50")

        encoded = json.dumps(data)
        self.assertNotIn("secret", encoded)
        self.assertNotIn("hidden", encoded)
        self.assertNotIn("offgrid_phone", encoded)

    def test_endpoint_and_warning_sanitizers_remove_credentials(self):
        secret = "top" + "secret"
        self.assertEqual(
            ar._endpoint(f"http://user:password@192.168.1.50/api?token={secret}"),
            "http://192.168.1.50",
        )
        self.assertEqual(ar._endpoint(f"user:password@cabin:502?token={secret}"), "cabin:502")
        self.assertEqual(ar._endpoint("http://cabin:bad"), "http://cabin")
        self.assertNotIn(secret, ar._text(f"Authorization: Bearer {secret}"))
        self.assertNotIn(
            "password", ar._text(f"fetch https://user:password@example.test/{secret}")
        )

    def test_devices_outside_the_local_network_are_not_advertised(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / ".offgrid"
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "devices.json").write_text(
                json.dumps(
                    {
                        "allow_public": True,
                        "devices": [
                            {
                                "name": "remote",
                                "adapter": "http",
                                "url": "https://example.com",
                                "points": {
                                    "reading": {
                                        "kind": "sensor",
                                        "read": {"path": "/"},
                                    }
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            manager = DeviceManager(root, _config(root))
            data = ar.snapshot(root, manager, now=1_700_000_000)

        self.assertFalse(data["connected"])
        self.assertEqual(data["summary"]["wifi_components"], 0)
        self.assertFalse(any(item["id"] == "device:remote" for item in data["components"]))
        self.assertTrue(any("outside the local network" in item for item in data["warnings"]))

    def test_device_warnings_are_sanitized_in_the_phone_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_devices(root)
            manager = DeviceManager(root, _config(root))
            manager.warnings.append("Authorization: Bearer topsecret")
            data = ar.snapshot(root, manager, now=1_700_000_000)

        self.assertNotIn("topsecret", json.dumps(data))

    @unittest.skipUnless(shutil.which("openssl"), "openssl is required for local HTTPS")
    def test_secure_phone_camera_path_uses_tls_and_one_use_ticket(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os_root = root / ".offgrid"
            os_root.mkdir(parents=True, exist_ok=True)
            (os_root / "devices.json").write_text(
                json.dumps({"policy": "read-only", "devices": []}), encoding="utf-8"
            )
            gateway = PhoneGateway(
                root,
                _config(root),
                port=0,
                bind_host="127.0.0.1",
                address="127.0.0.1",
                secure_port=0,
            )
            try:
                certificate, key = ensure_phone_certificate(root, "127.0.0.1")
                self.assertTrue(certificate.is_file())
                self.assertTrue(key.is_file())
                if os.name == "posix":
                    self.assertEqual(key.stat().st_mode & 0o077, 0)
                context = ssl._create_unverified_context()
                context.load_verify_locations(cafile=str(certificate))

                ticket = gateway.start_secure()
                parsed = urllib.parse.urlparse(ticket)
                self.assertEqual(parsed.scheme, "https")
                code = urllib.parse.parse_qs(parsed.query)["code"][0]
                connection = http.client.HTTPSConnection(
                    "127.0.0.1", gateway.secure_port, context=ssl._create_unverified_context()
                )
                connection.request("GET", f"/phone/secure?code={code}")
                response = connection.getresponse()
                response.read()
                self.assertEqual(response.status, 302)
                cookie = response.getheader("Set-Cookie").split(";", 1)[0]
                self.assertIn("Secure", response.getheader("Set-Cookie"))
                connection.request(
                    "GET",
                    "/phone/api/ar",
                    headers={"Cookie": cookie, "Host": f"127.0.0.1:{gateway.secure_port}"},
                )
                response = connection.getresponse()
                body = response.read()
                self.assertEqual(response.status, 200, body)
                self.assertEqual(json.loads(body)["app"], "OffGrid AR")
                connection.close()

                # The ticket is one-use even if the code is replayed.
                connection = http.client.HTTPSConnection(
                    "127.0.0.1", gateway.secure_port, context=ssl._create_unverified_context()
                )
                connection.request("GET", f"/phone/secure?code={code}")
                response = connection.getresponse()
                response.read()
                self.assertIn(response.status, {403, 410})
                connection.close()
            finally:
                gateway.stop(revoke=True)

    def test_snapshot_works_without_configured_devices(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = DeviceManager(root, _config(root))
            data = ar.snapshot(root, manager, now=1_700_000_000)

        self.assertFalse(data["connected"])
        self.assertEqual(data["summary"]["wifi_components"], 0)
        self.assertEqual(len(data["components"]), data["summary"]["system_components"])
        self.assertTrue(data["message"])


if __name__ == "__main__":
    unittest.main()
