"""Meshtastic alert bridge: private channel, own-nodes coverage, test mode, no simulation."""

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from offgrid import meshtastic as mesh
from offgrid.http_servers import OffGridHTTPServer

KEY = "00112233445566778899aabbccddeeff"
OTHER_KEY = "ffeeddccbbaa99887766554433221100"


class ChannelTests(unittest.TestCase):
    def test_private_channel_requires_16_or_32_byte_hex_key(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(mesh.MeshtasticError):
                mesh.save_channel(temp, "alerts", "short")
            with self.assertRaises(mesh.MeshtasticError):
                mesh.save_channel(temp, "alerts", "z" * 32)
            view = mesh.save_channel(temp, "alerts", KEY)
            self.assertEqual(view["name"], "alerts")
            self.assertTrue(view["private"])
            self.assertTrue(view["key_set"])
            self.assertNotIn(KEY, json.dumps(view))
            loaded = mesh.load_channel(temp)
            self.assertEqual(loaded["key"], KEY)
            self.assertEqual(loaded["name"], "alerts")

    def test_public_longfast_requires_explicit_allow(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(mesh.MeshtasticError):
                mesh.save_channel(temp, "LongFast", "")
            view = mesh.save_channel(temp, "LongFast", "", allow_public=True)
            self.assertTrue(view["public"])
            self.assertIn("bonus", view["warning"].lower())
            self.assertIn("public", view["warning"].lower())

    def test_coverage_mentions_customer_nodes_and_never_strangers(self):
        line = mesh.COVERAGE_LINE.lower()
        self.assertIn("nodes you own", line)
        self.assertIn("does not promise", line)
        self.assertIn("other people's nodes", line)
        self.assertNotIn("guaranteed", line)


class AlertTests(unittest.TestCase):
    def test_test_mode_does_not_send(self):
        with tempfile.TemporaryDirectory() as temp:
            mesh.save_channel(temp, "alerts", KEY)
            result = mesh.send_alert(temp, text="Tank low", send=False)
            self.assertEqual(result["mode"], "test")
            self.assertFalse(result["sent"])
            self.assertIn("nothing was sent", "\n".join(result["plain"]).lower())

    def test_simulated_hub_state_is_refused(self):
        with self.assertRaises(mesh.MeshtasticError) as caught:
            mesh.alerts_from_hub_state({"simulated": True, "alerts": [{"title": "Low battery"}]})
        self.assertIn("SIMULATED", str(caught.exception))

    def test_real_hub_alerts_are_formatted_conservatively(self):
        alerts = mesh.alerts_from_hub_state(
            {
                "simulated": False,
                "alerts": [
                    {"key": "propane", "severity": "warning", "title": "Propane low", "detail": "12%"},
                    {"key": "smoke", "severity": "critical", "title": "Smoke alarm", "detail": "Cabin"},
                ],
            }
        )
        self.assertEqual(len(alerts), 2)
        critical = [a for a in alerts if a["severity"] == "critical"][0]
        text = mesh.format_alert_text(critical)
        self.assertIn("OFFGRID ALERT", text)
        self.assertIn("emergency services", text)

    def test_send_posts_to_local_gateway_only(self):
        received = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("content-length", "0"))
                received["path"] = self.path
                received["body"] = json.loads(self.rfile.read(length))
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def log_message(self, *args):
                pass

        server = OffGridHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/send"
            with tempfile.TemporaryDirectory() as temp:
                mesh.save_channel(temp, "alerts", KEY)
                result = mesh.send_alert(temp, text="Water low", gateway=url, send=True)
                self.assertTrue(result["sent"])
                self.assertEqual(received["body"]["channel"], "alerts")
                self.assertEqual(received["body"]["text"], "Water low")
                self.assertEqual(received["body"]["key"], KEY)
                self.assertFalse(result["simulated"])
            self.assertEqual(received["path"], "/send")
        finally:
            server.shutdown()
            server.server_close()

    def test_remote_gateway_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            mesh.save_channel(temp, "alerts", KEY)
            with self.assertRaises(mesh.MeshtasticError):
                mesh.send_alert(temp, text="Water low", gateway="http://203.0.113.9/send", send=True)

    def test_bridge_status_is_plain_and_never_shows_key(self):
        with tempfile.TemporaryDirectory() as temp:
            status = mesh.bridge_status(temp)
            text = "\n".join(mesh.format_status(status))
            self.assertIn("test mode by default", text)
            mesh.save_channel(temp, "alerts", KEY)
            status = mesh.bridge_status(temp)
            self.assertNotIn(KEY, json.dumps(status))
            text = "\n".join(mesh.format_status(status))
            self.assertIn("private", text)


if __name__ == "__main__":
    unittest.main()
