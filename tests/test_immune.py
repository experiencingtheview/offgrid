import io
import json
import secrets
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from offgrid import immune
from offgrid.studio import StudioServer


class FakeClock:
    def __init__(self, now: float = 1_700_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def request_info(
    source: str = "203.0.113.9",
    *,
    path: str = "/",
    service: str = "studio",
) -> immune.RequestInfo:
    return immune.RequestInfo(
        service=service,
        source=source,
        method="GET",
        path=path,
        host="127.0.0.1:8099",
        fingerprint="test-fingerprint",
    )


class SentinelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / ".offgrid" / "immune"
        self.clock = FakeClock()
        self.sentinel = immune.Sentinel(self.state, clock=self.clock)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_probe_is_logged_alerted_and_profiled(self) -> None:
        event = self.sentinel.observe(request_info(path="/.env"), 404)
        self.assertIn("probe", event["reasons"])
        self.assertEqual(event["severity"], "high")
        report = self.sentinel.snapshot()
        self.assertEqual(report["events_recorded"], 1)
        self.assertEqual(report["alerts"][-1]["reason"], "probe")
        self.assertEqual(report["offenders"][0]["probes"], 1)
        self.assertTrue((self.state / immune.EVENT_FILE).is_file())
        self.assertTrue((self.state / immune.ALERT_FILE).is_file())

    def test_repeated_auth_failures_block_an_external_source(self) -> None:
        info = request_info()
        for _ in range(immune.AUTH_BLOCK):
            self.sentinel.observe(info, 401)
        self.assertTrue(self.sentinel.blocked(info.source))
        report = self.sentinel.snapshot()
        self.assertEqual(len(report["active_blocks"]), 1)
        self.assertGreaterEqual(report["active_blocks"][0]["retry_after"], 1)
        self.assertEqual(report["alerts"][-1]["action"], "block")

    def test_loopback_is_alerted_but_never_auto_blocked(self) -> None:
        info = request_info("127.0.0.1")
        for _ in range(immune.AUTH_BLOCK + 6):
            self.sentinel.observe(info, 401)
        self.assertFalse(self.sentinel.blocked(info.source))
        report = self.sentinel.snapshot()
        self.assertFalse(report["active_blocks"])
        self.assertTrue(
            any(item["reason"] == "authentication_failures" for item in report["alerts"])
        )

    def test_manual_block_expires_and_can_be_removed(self) -> None:
        self.sentinel.block("203.0.113.9", seconds=30)
        self.assertTrue(self.sentinel.blocked("203.0.113.9"))
        self.clock.advance(31)
        self.assertFalse(self.sentinel.blocked("203.0.113.9"))
        self.sentinel.block("203.0.113.9", seconds=60)
        self.assertTrue(self.sentinel.unblock("203.0.113.9"))
        self.assertFalse(self.sentinel.blocked("203.0.113.9"))
        self.assertFalse(self.sentinel.unblock("203.0.113.9"))

    def test_block_state_and_profiles_survive_reload(self) -> None:
        self.sentinel.observe(request_info(path="/wp-login.php"), 404)
        self.sentinel.block("203.0.113.10", seconds=600)
        reloaded = immune.Sentinel(self.state, clock=self.clock)
        self.assertTrue(reloaded.blocked("203.0.113.10"))
        self.assertTrue(
            any(item["source"] == "203.0.113.10" for item in reloaded.snapshot()["offenders"])
        )

    def test_blocks_written_by_another_process_are_visible_and_removable(self) -> None:
        first = immune.Sentinel(self.state)
        second = immune.Sentinel(self.state)
        second.block("203.0.113.77", seconds=600)
        self.assertTrue(first.blocked("203.0.113.77"))
        second.unblock("203.0.113.77")
        self.assertFalse(first.blocked("203.0.113.77"))

    def test_shared_block_changes_are_visible_on_the_same_clock_tick(self) -> None:
        first = immune.Sentinel(self.state)
        second = immune.Sentinel(self.state)
        with mock.patch(
            "offgrid.immune.time.time_ns", return_value=1_700_000_000_000_000_000
        ):
            second.block("203.0.113.78", seconds=600)
            self.assertTrue(first.blocked("203.0.113.78"))
            second.unblock("203.0.113.78")
            self.assertFalse(first.blocked("203.0.113.78"))

    def test_credentials_and_query_values_are_redacted(self) -> None:
        referer_secret = "top" + "secret"
        query_secret = "super" + "secret"
        auth_secret = "very" + "secret"
        headers = Message()
        headers["Host"] = "user:hostpass@127.0.0.1:8099"
        headers["Origin"] = "http://user:originpass@127.0.0.1:8099"
        headers["Referer"] = "http://user:refererpass@example.test/help?" + "q=" + referer_secret
        headers["Authorization"] = "Bearer " + auth_secret
        headers["Cookie"] = "sid=" + auth_secret
        headers["User-Agent"] = "test-agent"

        class Handler:
            client_address = ("203.0.113.11", 1234)
            command = "GET"
            path = "/api/status?" + "q=" + query_secret + "#fragment"
            headers = None

        handler = Handler()
        handler.headers = headers
        info = immune.RequestInfo.from_handler(handler, "studio")
        self.assertEqual(info.path, "/api/status")
        self.assertNotIn(query_secret, info.path)
        self.assertNotIn(referer_secret, info.referer)
        encoded = json.dumps(info.event(1.0, 200, [], "info", "observed"))
        self.assertNotIn(auth_secret, encoded)
        self.assertNotIn("Authorization", encoded)
        self.assertNotIn("hostpass", encoded)
        self.assertNotIn("originpass", encoded)
        self.assertNotIn("refererpass", encoded)
        self.assertEqual(info.host, "127.0.0.1:8099")
        self.assertEqual(info.origin, "http://127.0.0.1:8099")
        self.assertTrue(info.referer.startswith("http://example.test/help"))

    def test_gate_refuses_a_blocked_source_before_dispatch(self) -> None:
        class Handler:
            client_address = ("203.0.113.12", 1234)
            command = "GET"
            path = "/"
            headers = {"Host": "127.0.0.1:8099"}
            wfile = io.BytesIO()
            close_connection = False
            status = 0

            def send_response(self, code, message=None):
                self.status = code

            def send_header(self, key, value):
                return None

            def end_headers(self):
                return None

        handler = Handler()
        self.sentinel.block("203.0.113.12", seconds=60)
        self.assertFalse(self.sentinel.gate(handler, "studio"))
        self.assertEqual(handler.status, 429)
        self.assertIn(b"blocked", handler.wfile.getvalue())

    def test_gate_block_message_is_plain_with_the_wait_time(self) -> None:
        class Handler:
            client_address = ("203.0.113.14", 1234)
            command = "GET"
            path = "/"
            headers = {"Host": "127.0.0.1:8099"}
            wfile = io.BytesIO()
            close_connection = False
            status = 0
            sent_headers = {}

            def send_response(self, code, message=None):
                self.status = code

            def send_header(self, key, value):
                self.sent_headers[key] = value

            def end_headers(self):
                return None

        handler = Handler()
        self.sentinel.block("203.0.113.14", seconds=900)
        self.assertFalse(self.sentinel.gate(handler, "studio"))
        self.assertEqual(handler.status, 429)
        self.assertEqual(handler.sent_headers.get("Retry-After"), "900")
        body = handler.wfile.getvalue().decode("utf-8")
        self.assertIn("too many requests or failed sign-ins", body)
        self.assertIn("blocked for 15 minutes", body)
        self.assertNotIn("immune system", body.lower())

    def test_gate_resets_the_per_request_recording_flag(self) -> None:
        class Handler:
            client_address = ("203.0.113.13", 1234)
            command = "GET"
            path = "/"
            headers = {"Host": "127.0.0.1:8099"}
            _immune_recorded = True

        handler = Handler()
        self.assertTrue(self.sentinel.gate(handler, "studio"))
        self.assertFalse(handler._immune_recorded)

    def test_studio_server_feeds_the_sentinel_automatically(self) -> None:
        runner = types.SimpleNamespace(
            workspace=types.SimpleNamespace(root=self.root)
        )
        server = StudioServer(
            "127.0.0.1", 0, runner, api_key=secrets.token_hex(16)
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(server.url + "v1/models", timeout=5)
            self.assertEqual(caught.exception.code, 401)
        finally:
            server.stop()
            thread.join(timeout=5)
        event_path = self.state / immune.EVENT_FILE
        self.assertTrue(event_path.is_file())
        records = [json.loads(line) for line in event_path.read_text().splitlines()]
        self.assertTrue(
            any(
                item.get("service") == "studio" and item.get("status") == 401
                for item in records
            )
        )

    def test_protected_handler_records_and_blocks(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                return None

        immune.protect(Handler)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        httpd.daemon_threads = True
        httpd.immune = self.sentinel
        httpd.immune_service = "test"
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/"
        try:
            for _ in range(2):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(base, timeout=5)
                self.assertEqual(caught.exception.code, 401)
            self.sentinel.block("127.0.0.1", seconds=60)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(base, timeout=5)
            self.assertEqual(caught.exception.code, 429)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
        self.assertGreaterEqual(self.sentinel.snapshot()["events_recorded"], 3)


if __name__ == "__main__":
    unittest.main()
