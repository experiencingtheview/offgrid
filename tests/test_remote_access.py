"""Tests for the outbound remote-access tunnel, tiny alerts and data budgets."""

from __future__ import annotations

import base64
import calendar
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from offgrid import cli as cli_module
from offgrid.field_convoy import Convoy
from offgrid.http_servers import OffGridHTTPServer
from offgrid.providers import local_http_opener
from offgrid.remote_access import (
    BudgetExceeded,
    DataBudget,
    HARD_MAX_DAILY_BYTES,
    MAX_ALERT_BYTES,
    MAX_ALERT_TEXT,
    MAX_AUTH_DISCARD_BYTES,
    MAX_PENDING_REQUESTS,
    MAX_RESPONSE_BYTES,
    PLAN_LIMITS,
    POLL_COST_BYTES,
    POST_OVERHEAD_BYTES,
    PolicyError,
    RemoteAccess,
    RemoteAccessError,
    TunnelClient,
    TunnelError,
    TunnelRelay,
    validate_relay_url,
)

HUB_TOKEN = "hub-token-00000001"
PHONE_TOKEN = "phone-token-000001"
CHANNEL = "home-hub"
REPO_ROOT = Path(__file__).resolve().parents[1]


class _TargetServer:
    """Small local hub target the tunnel worker forwards requests to."""

    def __init__(self) -> None:
        self.calls: List[Tuple[str, str, bytes, Dict[str, str]]] = []
        outer = self
        self._httpd = OffGridHTTPServer(("127.0.0.1", 0), self._handler())
        self._httpd.daemon_threads = True
        host, port = self._httpd.server_address[:2]
        self.url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def _handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, code: int, body: Any, ctype: str = "application/json") -> None:
                if isinstance(body, (dict, list)):
                    raw = json.dumps(body).encode("utf-8")
                elif isinstance(body, str):
                    raw = body.encode("utf-8")
                else:
                    raw = bytes(body)
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    self.close_connection = True

            def _body(self) -> bytes:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                return self.rfile.read(length) if length else b""

            def do_GET(self) -> None:  # noqa: N802
                outer.calls.append(("GET", self.path, b"", dict(self.headers.items())))
                if self.path == "/ok":
                    self._send(200, "ok", "text/plain")
                elif self.path == "/status":
                    self._send(
                        200,
                        {
                            "method": "GET",
                            "path": self.path,
                            "accept": self.headers.get("Accept") or "",
                        },
                    )
                elif self.path == "/big":
                    self._send(200, b"x" * (MAX_RESPONSE_BYTES + 10), "application/octet-stream")
                elif self.path == "/alert":
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                raw = self._body()
                outer.calls.append(("POST", self.path, raw, dict(self.headers.items())))
                if self.path == "/alert":
                    self._send(200, {"ok": True})
                elif self.path == "/echo":
                    self._send(200, raw, "text/plain")
                else:
                    self._send(404, {"error": "not found"})

        return Handler

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


def _raw_call(
    method: str,
    url: str,
    payload: Optional[Any] = None,
    token: str = "",
) -> Tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with local_http_opener().open(request, timeout=10.0) as response:
            raw = response.read()
            status = int(getattr(response, "status", 200) or 200)
    except urllib.error.HTTPError as exc:
        status = int(exc.code or 0)
        try:
            raw = exc.read()
        finally:
            exc.close()
    try:
        return status, json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeError):
        return status, {"raw": raw}


class RemoteAccessTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self._stoppers: List[Any] = []

    def tearDown(self) -> None:
        for action in reversed(self._stoppers):
            try:
                action()
            except Exception:  # noqa: BLE001 - keep cleanup best effort
                pass

    def start_relay(self, **kwargs: Any) -> TunnelRelay:
        relay = TunnelRelay(HUB_TOKEN, PHONE_TOKEN, **kwargs)
        relay.start()
        self._stoppers.append(relay.stop)
        return relay

    def start_target(self) -> _TargetServer:
        target = _TargetServer()
        self._stoppers.append(target.stop)
        return target

    def access(self, **kwargs: Any) -> RemoteAccess:
        access = RemoteAccess(self.root)
        self._stoppers.append(access.stop_tunnel)
        access.configure(**kwargs)
        return access

    def wired(
        self, *, start_tunnel: bool = True, poll_wait: float = 0.05, **kwargs: Any
    ) -> Tuple[RemoteAccess, TunnelRelay, _TargetServer]:
        target = self.start_target()
        relay = self.start_relay()
        kwargs.setdefault("allowed_paths", ["/status", "/ok", "/echo", "/big"])
        access = self.access(
            relay_url=relay.url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
            local_base_url=target.url,
            **kwargs,
        )
        if start_tunnel:
            access.start_tunnel(poll_wait=poll_wait)
        return access, relay, target


class ConfigurationTests(RemoteAccessTestCase):
    def test_relay_url_requires_https_off_loopback(self) -> None:
        with self.assertRaises(RemoteAccessError):
            validate_relay_url("http://relay.example.com")
        with self.assertRaises(RemoteAccessError):
            validate_relay_url("http://192.168.1.50:8776")
        self.assertEqual(validate_relay_url("https://relay.example.com/"), "https://relay.example.com")
        self.assertEqual(validate_relay_url("http://127.0.0.1:9000"), "http://127.0.0.1:9000")
        self.assertEqual(validate_relay_url(""), "")

    def test_configure_saves_private_state_and_snapshot_hides_tokens(self) -> None:
        access = self.access(relay_url="https://relay.example.com", channel=CHANNEL)
        info = access.setup_info()
        self.assertEqual(info["relay_url"], "https://relay.example.com")
        self.assertEqual(info["channel"], CHANNEL)
        self.assertGreaterEqual(len(info["hub_token"]), 16)
        self.assertGreaterEqual(len(info["client_token"]), 16)
        self.assertNotEqual(info["hub_token"], info["client_token"])
        snap = access.snapshot()
        self.assertTrue(snap["relay_configured"])
        self.assertEqual(snap["tunnel"]["mode"], "outbound poll")
        self.assertEqual(snap["tunnel"]["inbound_ports"], 0)
        self.assertEqual(snap["alerts"]["wire_limit_bytes"], MAX_ALERT_BYTES)
        self.assertEqual(snap["alerts"]["default_kind"], "text")
        self.assertFalse(snap["alerts"]["video_in_alert_queue"])
        self.assertTrue(snap["video"]["explicit_only"])
        self.assertFalse(snap["video"]["automatic"])
        self.assertFalse(snap["video"]["in_alert_queue"])
        self.assertIn("/phone/api/status", snap["allowed_paths"])
        blob = json.dumps(snap)
        self.assertNotIn(info["hub_token"], blob)
        self.assertNotIn(info["client_token"], blob)
        state_text = (self.root / ".offgrid/remote-access/state.json").read_text(encoding="utf-8")
        self.assertIn(info["hub_token"], state_text)

    def test_configure_validates_channel_and_private_addresses(self) -> None:
        access = RemoteAccess(self.root)
        with self.assertRaises(RemoteAccessError):
            access.configure(channel="Bad Channel!")
        with self.assertRaises(RemoteAccessError):
            access.configure(lan_endpoint="http://8.8.8.8/alert")
        with self.assertRaises(RemoteAccessError):
            access.configure(local_base_url="http://example.com")
        for bad_paths in (
            ["/"],
            ["*"],
            ["relative/path"],
            ["//evil.example/x"],
            ["/phone/pair"],
            ["/phone/field-pair"],
            ["/phone/api/field-pair"],
            ["/phone/api/secure"],
        ):
            with self.assertRaises(RemoteAccessError):
                access.configure(allowed_paths=bad_paths)
        access.configure(
            channel=CHANNEL,
            lan_endpoint="http://192.168.1.20:8787/alert",
            allowed_paths=["/status", "/phone/api/status"],
        )
        self.assertEqual(
            access.setup_info()["lan_endpoint"], "http://192.168.1.20:8787/alert"
        )
        self.assertEqual(access.snapshot()["allowed_paths"], ["/status", "/phone/api/status"])


class TunnelForwardingTests(RemoteAccessTestCase):
    def test_outbound_tunnel_forwards_requests_and_returns_replies(self) -> None:
        access, relay, target = self.wired()
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN)
        result = client.request("GET", "/status", headers={"Accept": "application/json", "X-Secret": "no"})
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["headers"].get("content-type"), "application/json")
        body = json.loads(result["body"].decode("utf-8"))
        self.assertEqual(body["method"], "GET")
        self.assertEqual(body["path"], "/status")
        self.assertEqual(body["accept"], "application/json")
        posted = client.request("POST", "/echo", body=b"hello tunnel", headers={"Content-Type": "text/plain"})
        self.assertEqual(posted["status"], 200)
        self.assertEqual(posted["body"], b"hello tunnel")
        self.assertEqual(target.calls[0][0], "GET")
        self.assertEqual(target.calls[1][0], "POST")
        self.assertEqual(target.calls[1][2], b"hello tunnel")
        # Only the two safe headers are forwarded; unknown headers are dropped.
        sent_headers = {key.lower() for key in target.calls[0][3]}
        self.assertNotIn("x-secret", sent_headers)
        snap = access.snapshot()
        self.assertEqual(snap["tunnel"]["state"], "up")
        self.assertGreater(snap["budget"]["day_used_bytes"], 0)

    def test_hub_refuses_bad_methods_paths_and_large_answers(self) -> None:
        access, relay, target = self.wired()
        target.calls.clear()

        def ask(request: Dict[str, Any], timeout: float = 3.0) -> Dict[str, Any]:
            result: Dict[str, Any] = {}
            holder: List[Any] = []

            def run() -> None:
                holder.append(relay.submit_request(CHANNEL, request, timeout=timeout))

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            thread.join(timeout=timeout + 2.0)
            self.assertTrue(holder and holder[0] is not None, "no reply from hub")
            result = holder[0]
            result["body"] = base64.b64decode(result["body_b64"])
            return result

        bad_method = ask({"method": "DELETE", "path": "/status", "body_b64": "", "headers": {}})
        self.assertEqual(bad_method["status"], 400)
        self.assertIn(b"GET and POST", bad_method["body"])
        bad_path = ask({"method": "GET", "path": "//evil.example/x", "body_b64": "", "headers": {}})
        self.assertEqual(bad_path["status"], 400)
        dot_path = ask({"method": "GET", "path": "/a/../secret", "body_b64": "", "headers": {}})
        self.assertEqual(dot_path["status"], 400)
        query_path = ask({"method": "GET", "path": "/status?x=1", "body_b64": "", "headers": {}})
        self.assertEqual(query_path["status"], 400)
        self.assertEqual(target.calls, [])
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN)
        big = client.request("GET", "/big")
        self.assertEqual(big["status"], 502)
        self.assertIn(b"too large", big["body"])
        with self.assertRaises(RemoteAccessError):
            client.request("GET", "//evil.example/x")
        with self.assertRaises(RemoteAccessError):
            client.request("DELETE", "/status")

    def test_path_allowlist_blocks_unlisted_and_pairing_paths(self) -> None:
        target = self.start_target()
        relay = self.start_relay()
        access = self.access(
            relay_url=relay.url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
            local_base_url=target.url,
            allowed_paths=["/status"],
        )
        access.start_tunnel(poll_wait=0.05)
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN)
        blocked = client.request("GET", "/echo")
        self.assertEqual(blocked["status"], 403)
        self.assertIn(b"not allowed", blocked["body"])
        pairing = client.request("GET", "/phone/pair")
        self.assertEqual(pairing["status"], 403)
        field_pairing = client.request("POST", "/phone/api/field-pair", body=b"{}")
        self.assertEqual(field_pairing["status"], 403)
        self.assertEqual(target.calls, [], "unlisted paths must not reach the local hub")
        allowed = client.request("GET", "/status")
        self.assertEqual(allowed["status"], 200)
        self.assertEqual(len(target.calls), 1)
        self.assertEqual(access.snapshot()["allowed_paths"], ["/status"])
        # A fresh workspace allows only the safe phone snapshots and alerts.
        defaults = RemoteAccess(self.root / "defaults").snapshot()["allowed_paths"]
        self.assertIn("/phone/api/status", defaults)
        self.assertIn("/phone/api/remote", defaults)
        self.assertFalse(any("pair" in path or "secure" in path for path in defaults))

    def test_idle_poll_is_charged_and_pauses_when_budget_is_spent(self) -> None:
        relay = self.start_relay()
        access = self.access(
            relay_url=relay.url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
        )
        access.budget.configure(daily_bytes=POLL_COST_BYTES, monthly_bytes=POLL_COST_BYTES * 10)
        self.assertFalse(access.handle_poll_once(wait=0.0))
        snap = access.snapshot()
        self.assertEqual(snap["budget"]["day_used_bytes"], POLL_COST_BYTES)
        self.assertEqual(snap["tunnel"]["state"], "up")
        self.assertEqual(relay.poll_calls, 1)
        with self.assertRaises(BudgetExceeded):
            access.handle_poll_once(wait=0.0)
        snap = access.snapshot()
        self.assertEqual(snap["tunnel"]["state"], "paused_budget")
        self.assertIn("daily data budget", snap["tunnel"]["last_error"])
        self.assertEqual(snap["budget"]["blocked_count"], 1)
        self.assertEqual(snap["budget"]["day_used_bytes"], POLL_COST_BYTES)
        self.assertEqual(relay.poll_calls, 1, "an unaffordable poll must not be sent")
        # The background worker stops polling when the budget cannot cover a poll.
        worker_access = RemoteAccess(self.root / "worker")
        self._stoppers.append(worker_access.stop_tunnel)
        worker_access.configure(
            relay_url=relay.url,
            channel="worker-hub",
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
            daily_bytes=10,
            monthly_bytes=1000,
        )
        thread = worker_access.start_tunnel(poll_wait=0.01)
        thread.join(timeout=3.0)
        self.assertFalse(thread.is_alive())
        worker_snap = worker_access.snapshot()
        self.assertEqual(worker_snap["tunnel"]["state"], "paused_budget")
        self.assertEqual(worker_snap["budget"]["day_used_bytes"], 0)
        self.assertEqual(worker_snap["budget"]["blocked_count"], 1)
        self.assertEqual(relay.poll_calls, 1)

    def test_hub_reports_missing_local_base_and_missing_tunnel(self) -> None:
        relay = self.start_relay()
        access = self.access(
            relay_url=relay.url, channel=CHANNEL, hub_token=HUB_TOKEN, client_token=PHONE_TOKEN
        )
        access.start_tunnel(poll_wait=0.05)
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN)
        reply = client.request("GET", "/status")
        self.assertEqual(reply["status"], 503)
        self.assertIn(b"local hub address", reply["body"])
        bare = RemoteAccess(self.root / "bare")
        with self.assertRaises(TunnelError):
            bare.handle_poll_once(wait=0.1)
        self.assertEqual(bare.snapshot()["tunnel"]["state"], "down")

    def test_relay_returns_504_or_client_error_when_tunnel_is_down(self) -> None:
        relay = self.start_relay(request_timeout=0.15)
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN, timeout=4.0)
        with self.assertRaises(TunnelError) as caught:
            client.request("GET", "/status")
        self.assertIn("did not answer", str(caught.exception))
        # Stop the relay and check the hub worker reports the tunnel as down.
        target = self.start_target()
        access = self.access(
            relay_url=relay.url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
            local_base_url=target.url,
        )
        relay.stop()
        with self.assertRaises(TunnelError):
            access.handle_poll_once(wait=0.05)
        snap = access.snapshot()
        self.assertEqual(snap["tunnel"]["state"], "down")
        self.assertIn("did not answer", snap["tunnel"]["last_error"])
        with self.assertRaises(TunnelError):
            client.request("GET", "/status")
        stop = threading.Event()
        errors: List[str] = []

        def on_error(message: str) -> None:
            errors.append(message)
            stop.set()

        access.run_tunnel(stop, poll_wait=0.05, on_error=on_error)
        self.assertEqual(len(errors), 1)
        self.assertEqual(access.snapshot()["tunnel"]["state"], "stopped")

    def test_relay_rejects_wrong_tokens_bad_channels_and_big_bodies(self) -> None:
        relay = self.start_relay()
        base = relay.url
        status, _ = _raw_call("POST", f"{base}/v1/tunnel/{CHANNEL}/alert", {"kind": "alert"})
        self.assertEqual(status, 401)
        status, _ = _raw_call(
            "POST", f"{base}/v1/tunnel/{CHANNEL}/alert", {"kind": "alert"}, token=PHONE_TOKEN
        )
        self.assertEqual(status, 401)
        status, _ = _raw_call(
            "POST", f"{base}/v1/tunnel/{CHANNEL}/request", {"method": "GET", "path": "/"}, token=HUB_TOKEN
        )
        self.assertEqual(status, 401)
        status, _ = _raw_call("GET", f"{base}/v1/tunnel/Home_Hub/alerts", token=PHONE_TOKEN)
        self.assertEqual(status, 404)
        big = {"kind": "alert", "level": "critical", "title": "x" * 700, "text": "", "at": ""}
        status, _ = _raw_call(
            "POST", f"{base}/v1/tunnel/{CHANNEL}/alert", big, token=HUB_TOKEN
        )
        self.assertEqual(status, 413)
        status, body = _raw_call(
            "POST",
            f"{base}/v1/tunnel/{CHANNEL}/alert",
            {"kind": "video", "level": "notice", "title": "x", "text": "", "at": ""},
            token=HUB_TOKEN,
        )
        self.assertEqual(status, 400)
        self.assertIn("tiny text alerts", body["error"])
        status, body = _raw_call(
            "POST",
            f"{base}/v1/tunnel/{CHANNEL}/video",
            {"explicit": False, "name": "x", "data_b64": base64.b64encode(b"vid").decode()},
            token=HUB_TOKEN,
        )
        self.assertEqual(status, 400)
        self.assertIn("ask for it explicitly", body["error"])
        status, _ = _raw_call(
            "POST",
            f"{base}/v1/tunnel/{CHANNEL}/video",
            {"explicit": True, "name": "x", "data_b64": base64.b64encode(b"vid").decode()},
            token=PHONE_TOKEN,
        )
        self.assertEqual(status, 401)
        status, _ = _raw_call("GET", f"{base}/v1/tunnel/{CHANNEL}/alerts", token=HUB_TOKEN)
        self.assertEqual(status, 401)

    def test_relay_channel_cap_refuses_new_channels(self) -> None:
        relay = self.start_relay(max_channels=1)
        status, _ = _raw_call(
            "POST", f"{relay.url}/v1/tunnel/{CHANNEL}/poll", {"wait": 0}, token=HUB_TOKEN
        )
        self.assertEqual(status, 200)
        status, body = _raw_call(
            "POST", f"{relay.url}/v1/tunnel/second-hub/poll", {"wait": 0}, token=HUB_TOKEN
        )
        self.assertEqual(status, 429)
        self.assertIn("full", body["error"])


class AlertTests(RemoteAccessTestCase):
    def test_alert_is_tiny_text_by_default_and_trims(self) -> None:
        access, relay, _target = self.wired(start_tunnel=False)
        result = access.send_alert("Generator low", "x" * 1000, level="warning")
        self.assertEqual(result["path"], "tunnel")
        self.assertTrue(result["truncated"])
        self.assertFalse(result["queued"])
        self.assertLessEqual(result["bytes"], MAX_ALERT_BYTES)
        self.assertEqual(result["charged_bytes"], result["bytes"] + POST_OVERHEAD_BYTES)
        snap = access.snapshot()
        self.assertEqual(snap["budget"]["day_used_bytes"], result["charged_bytes"])
        self.assertEqual(snap["budget"]["charged_count"], 1)
        stored = relay.peek(CHANNEL)["alerts"]
        self.assertEqual(len(stored), 1)
        alert = stored[0]
        self.assertEqual(alert["kind"], "alert")
        self.assertEqual(alert["level"], "warning")
        self.assertEqual(alert["title"], "Generator low")
        self.assertLessEqual(len(alert["text"]), MAX_ALERT_TEXT)
        self.assertNotIn("video", json.dumps(alert).lower())
        self.assertLessEqual(len(json.dumps(alert, separators=(",", ":"), sort_keys=True).encode("utf-8")), MAX_ALERT_BYTES)
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN)
        pulled = client.pull_alerts()
        self.assertEqual(len(pulled), 1)
        self.assertEqual(pulled[0]["title"], "Generator low")
        self.assertEqual(client.pull_alerts(), [])
        # Long unicode title and text still fit the hard wire limit.
        big = access.send_alert("A" * 100, "é" * 300, level="critical")
        self.assertTrue(big["truncated"])
        self.assertLessEqual(big["bytes"], MAX_ALERT_BYTES)
        frame = relay.peek(CHANNEL)["alerts"][0]
        self.assertLessEqual(len(frame["title"]), 60)
        self.assertLessEqual(len(frame["text"]), MAX_ALERT_TEXT)
        # Unknown levels and empty alerts are refused.
        with self.assertRaises(RemoteAccessError):
            access.send_alert("Title", "Text", level="emergency")
        with self.assertRaises(RemoteAccessError):
            access.send_alert("", "   ")

    def test_alert_prefers_local_network_and_uses_no_tunnel_budget(self) -> None:
        target = self.start_target()
        relay = self.start_relay()
        access = self.access(
            relay_url=relay.url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
            lan_endpoint=target.url + "/alert",
        )
        result = access.send_alert("Porch light", "Left on since noon", level="notice")
        self.assertEqual(result["path"], "lan")
        self.assertFalse(result["queued"])
        self.assertEqual(result["charged_bytes"], 0)
        snap = access.snapshot()
        self.assertEqual(snap["budget"]["day_used_bytes"], 0)
        self.assertEqual(relay.peek(CHANNEL)["alerts"], [])
        self.assertEqual(len(target.calls), 1)
        self.assertEqual(target.calls[0][0], "POST")
        self.assertEqual(target.calls[0][1], "/alert")
        sent = json.loads(target.calls[0][2].decode("utf-8"))
        self.assertEqual(sent["kind"], "alert")
        self.assertEqual(sent["title"], "Porch light")
        # When the LAN endpoint fails, the tunnel is used next.
        target.stop()
        self._stoppers.remove(target.stop)
        result = access.send_alert("Porch light", "Still on", level="notice")
        self.assertEqual(result["path"], "tunnel")
        self.assertEqual(len(relay.peek(CHANNEL)["alerts"]), 1)

    def test_tunnel_down_falls_back_to_meshtastic_convoy_queue(self) -> None:
        convoy = Convoy(self.root)
        convoy.create("Camp Convoy")
        convoy.set_share("alerts", True)
        relay = self.start_relay()
        dead_url = relay.url
        relay.stop()
        self._stoppers.remove(relay.stop)
        access = self.access(
            relay_url=dead_url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
        )
        result = access.send_alert("Fire", "Leave by the north road", level="critical")
        self.assertEqual(result["path"], "mesh")
        self.assertTrue(result["queued"])
        self.assertIn("Meshtastic", result["message"])
        self.assertIn("did not answer", result["tunnel_problem"])
        self.assertEqual(result["charged_bytes"], result["bytes"] + POST_OVERHEAD_BYTES)
        radio_file = self.root / ".offgrid/field/convoy-radio/radio.jsonl"
        self.assertTrue(radio_file.is_file())
        lines = [line for line in radio_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        envelope = json.loads(lines[0])
        self.assertEqual(envelope["kind"], "alert")
        status = Convoy(self.root).status()
        self.assertTrue(status["in_convoy"])
        self.assertTrue(status["share_alerts"])
        self.assertEqual(access.pending_alerts(), [])

    def test_mesh_fallback_needs_opt_in_and_otherwise_queues_locally(self) -> None:
        convoy = Convoy(self.root)
        convoy.create("Camp Convoy")  # alerts sharing is off by default
        relay = self.start_relay()
        dead_url = relay.url
        relay.stop()
        self._stoppers.remove(relay.stop)
        access = self.access(
            relay_url=dead_url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
        )
        result = access.send_alert("Water low", "Tank under 20 percent", level="warning")
        self.assertEqual(result["path"], "queued")
        self.assertTrue(result["queued"])
        self.assertIn("alerts sharing on", result["mesh_problem"])
        self.assertEqual(result["charged_bytes"], result["bytes"] + POST_OVERHEAD_BYTES)
        pending = access.pending_alerts()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["frame"]["title"], "Water low")
        self.assertEqual(access.snapshot()["alerts"]["pending_local"], 1)
        self.assertFalse((self.root / ".offgrid/field/convoy-radio/radio.jsonl").exists())
        # A LAN endpoint can flush the local outbox later without WAN data.
        target = self.start_target()
        access.configure(lan_endpoint=target.url + "/alert")
        flushed = access.flush_pending_alerts()
        self.assertEqual(flushed["sent_lan"], 1)
        self.assertEqual(flushed["remaining"], 0)
        self.assertEqual(access.pending_alerts(), [])
        self.assertEqual(len(target.calls), 1)
        sent = json.loads(target.calls[0][2].decode("utf-8"))
        self.assertEqual(sent["title"], "Water low")

    def test_hard_daily_budget_pauses_tunnel_before_sending(self) -> None:
        access, relay, _target = self.wired(start_tunnel=False)
        first = access.send_alert("Short note", "Tiny", level="notice")
        self.assertEqual(first["path"], "tunnel")
        used = access.snapshot()["budget"]["day_used_bytes"]
        self.assertEqual(used, first["charged_bytes"])
        access.budget.configure(daily_bytes=used)
        second = access.send_alert("Second note", "Should not use the tunnel", level="notice")
        self.assertEqual(second["path"], "queued")
        self.assertTrue(second["queued"])
        self.assertEqual(second["charged_bytes"], 0)
        self.assertIn("daily data budget", second["tunnel_problem"])
        self.assertEqual(len(relay.peek(CHANNEL)["alerts"]), 1)
        snap = access.snapshot()["budget"]
        self.assertEqual(snap["day_used_bytes"], used)
        self.assertEqual(snap["blocked_count"], 1)
        self.assertIn("daily data budget", snap["last_blocked"])
        self.assertFalse(access.budget.can_afford(1))
        with self.assertRaises(BudgetExceeded):
            access.budget.charge(1)
        self.assertEqual(access.snapshot()["budget"]["blocked_count"], 2)
        self.assertEqual(len(access.pending_alerts()), 1)

    def test_flush_keeps_alerts_added_while_it_is_sending(self) -> None:
        relay = self.start_relay()
        dead_url = relay.url
        relay.stop()
        self._stoppers.remove(relay.stop)
        access = self.access(
            relay_url=dead_url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
        )
        self.assertEqual(access.send_alert("First", "One")["path"], "queued")
        self.assertEqual(access.send_alert("Second", "Two")["path"], "queued")
        late: List[Dict[str, Any]] = []
        events: List[str] = []

        def fake_lan(state: Any, frame: Any) -> bool:
            if not events:
                events.append("inject")
                # Another alert arrives while the first LAN send is in flight.
                late.append(access.send_alert("Late", "Arrived during flush"))
                return True
            if len(events) == 1:
                events.append("late-failed")
                return False
            return True

        access._try_lan = fake_lan  # type: ignore[method-assign]
        try:
            flushed = access.flush_pending_alerts()
        finally:
            del access._try_lan
        self.assertEqual(flushed["sent_lan"], 2)
        self.assertEqual(flushed["sent_tunnel"], 0)
        self.assertEqual(flushed["remaining"], 1)
        self.assertEqual(late[0]["path"], "queued")
        pending = access.pending_alerts()
        self.assertEqual([row["frame"]["title"] for row in pending], ["Late"])


class BudgetTests(RemoteAccessTestCase):
    def test_budget_limits_validate_and_presets_differ(self) -> None:
        budget = DataBudget(self.root)
        unlimited = budget.configure(plan="unlimited")
        metered = budget.configure(plan="metered")
        self.assertLess(metered["daily_limit_bytes"], unlimited["daily_limit_bytes"])
        self.assertLess(metered["monthly_limit_bytes"], unlimited["monthly_limit_bytes"])
        self.assertEqual(metered["daily_limit_bytes"], PLAN_LIMITS["metered"]["daily_bytes"])
        for bad in ({"daily_bytes": 0}, {"daily_bytes": -5}, {"monthly_bytes": True}):
            with self.assertRaises(RemoteAccessError):
                budget.configure(**bad)
        with self.assertRaises(RemoteAccessError):
            budget.configure(daily_bytes=HARD_MAX_DAILY_BYTES + 1)
        with self.assertRaises(RemoteAccessError):
            budget.configure(daily_bytes=2000, monthly_bytes=1000)
        with self.assertRaises(RemoteAccessError):
            budget.configure(plan="cheap")

    def test_monthly_budget_and_window_rollover_with_fake_clock(self) -> None:
        now = [calendar.timegm((2026, 12, 30, 12, 0, 0))]
        budget = DataBudget(self.root, clock=lambda: now[0])
        snap = budget.configure(plan="metered", daily_bytes=100, monthly_bytes=150)
        self.assertEqual((snap["daily_limit_bytes"], snap["monthly_limit_bytes"]), (100, 150))
        charged = budget.charge(100, kind="alert")
        self.assertEqual(charged["day_used_bytes"], 100)
        self.assertEqual(charged["month_used_bytes"], 100)
        with self.assertRaises(BudgetExceeded):
            budget.charge(1)
        self.assertEqual(budget.snapshot()["blocked_count"], 1)
        now[0] += 24 * 60 * 60  # next UTC day, same month
        snap = budget.snapshot()
        self.assertEqual(snap["day_used_bytes"], 0)
        self.assertEqual(snap["month_used_bytes"], 100)
        self.assertEqual(snap["day_remaining_bytes"], 100)
        self.assertEqual(snap["month_remaining_bytes"], 50)
        budget.charge(50)
        with self.assertRaises(BudgetExceeded) as caught:
            budget.charge(1)
        self.assertIn("monthly data budget", str(caught.exception))
        self.assertEqual(budget.snapshot()["blocked_count"], 2)
        now[0] += 35 * 24 * 60 * 60  # a new UTC month
        snap = budget.snapshot()
        self.assertEqual(snap["day_used_bytes"], 0)
        self.assertEqual(snap["month_used_bytes"], 0)
        budget.charge(1)
        final = budget.snapshot()
        self.assertEqual(final["day_used_bytes"], 1)
        self.assertEqual(final["month_used_bytes"], 1)
        self.assertEqual(final["total_used_bytes"], 151)

    def test_tunnel_request_budget_refuses_before_forwarding(self) -> None:
        access, _relay, target = self.wired(start_tunnel=False)
        request_cost = len("GET") + len("/ok") + 96
        reply_cost = len("ok") + POST_OVERHEAD_BYTES
        limit = request_cost + reply_cost + request_cost - 1
        access.budget.configure(daily_bytes=limit, monthly_bytes=limit)
        state = access._load_state()
        request = {"method": "GET", "path": "/ok", "body_b64": "", "headers": {}}
        first = access._forward_request(state, request)
        self.assertEqual(first["status"], 200)
        self.assertEqual(first["body"], b"ok")
        self.assertEqual(len(target.calls), 1)
        self.assertEqual(
            access.snapshot()["budget"]["day_used_bytes"], request_cost + reply_cost
        )
        second = access._forward_request(state, request)
        self.assertEqual(second["status"], 429)
        self.assertIn(b"budget", second["body"])
        self.assertEqual(len(target.calls), 1, "over-budget request must not reach the local hub")
        snap = access.snapshot()["budget"]
        self.assertEqual(snap["blocked_count"], 1)
        self.assertLessEqual(snap["day_used_bytes"], limit)


class VideoTests(RemoteAccessTestCase):
    def test_video_requires_an_explicit_request_and_is_never_queued(self) -> None:
        access, relay, _target = self.wired(start_tunnel=False)
        with self.assertRaises(PolicyError):
            access.send_video(b"video-bytes")
        with self.assertRaises(PolicyError):
            access.send_video(b"video-bytes", explicit=1)  # type: ignore[arg-type]
        self.assertEqual(relay.peek(CHANNEL)["video_count"], 0)
        self.assertEqual(relay.peek(CHANNEL)["alerts"], [])
        self.assertEqual(access.pending_alerts(), [])
        self.assertEqual(access.snapshot()["budget"]["charged_count"], 0)
        result = access.send_video(b"video-bytes", name="porch.mp4", explicit=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["path"], "tunnel")
        self.assertFalse(result["queued"])
        self.assertEqual(result["bytes"], len(b"video-bytes"))
        used = access.snapshot()["budget"]["day_used_bytes"]
        self.assertEqual(used, result["charged_bytes"])
        self.assertGreater(used, len(b"video-bytes"))
        self.assertEqual(relay.peek(CHANNEL)["video_count"], 1)
        self.assertEqual(relay.peek(CHANNEL)["alerts"], [])
        # A second chunk is refused until the waiting one is pulled.
        with self.assertRaises(TunnelError) as caught:
            access.send_video(b"second-video", explicit=True)
        self.assertIn("already waiting", str(caught.exception))
        self.assertEqual(relay.peek(CHANNEL)["video_count"], 1)
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN)
        pulled = client.pull_video()
        self.assertIsNotNone(pulled)
        assert pulled is not None
        self.assertEqual(pulled["name"], "porch.mp4")
        self.assertEqual(pulled["data"], b"video-bytes")
        self.assertIsNone(client.pull_video())
        self.assertEqual(access.snapshot()["alerts"]["pending_local"], 0)

    def test_video_limits_budget_and_missing_tunnel_refuse_without_queueing(self) -> None:
        access, relay, _target = self.wired(start_tunnel=False)
        access.budget.configure(plan="metered")
        self.assertEqual(
            access.snapshot()["video"]["chunk_limit_bytes"],
            PLAN_LIMITS["metered"]["video_chunk_bytes"],
        )
        with self.assertRaises(PolicyError):
            access.send_video(b"x" * (PLAN_LIMITS["metered"]["video_chunk_bytes"] + 1), explicit=True)
        self.assertEqual(relay.peek(CHANNEL)["video_count"], 0)
        access.budget.configure(daily_bytes=10, monthly_bytes=10)
        with self.assertRaises(BudgetExceeded):
            access.send_video(b"tiny", explicit=True)
        self.assertEqual(relay.peek(CHANNEL)["video_count"], 0)
        self.assertEqual(access.pending_alerts(), [])
        self.assertEqual(access.snapshot()["budget"]["blocked_count"], 1)
        self.assertFalse(access.snapshot()["video"]["in_alert_queue"])
        bare = RemoteAccess(self.root / "nowhere")
        with self.assertRaises(TunnelError):
            bare.send_video(b"chunk", explicit=True)
        self.assertEqual(bare.pending_alerts(), [])
        self.assertFalse(bare.snapshot()["video"]["in_alert_queue"])


class RemoteCliTests(RemoteAccessTestCase):
    def run_cli(self, *argv: str) -> Tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli_module.main(list(argv))
        return code, out.getvalue()

    def test_help_lists_the_remote_command(self) -> None:
        self.assertIn("offgrid remote", cli_module.HELP)

    def test_cli_setup_status_alert_video_and_flush(self) -> None:
        target = self.start_target()
        code, text = self.run_cli(
            "remote", "setup", "--workspace", str(self.root), "--channel", CHANNEL, "--json"
        )
        self.assertEqual(code, 0)
        initial = json.loads(text)
        info = initial["setup"]
        self.assertGreaterEqual(len(info["hub_token"]), 16)
        self.assertGreaterEqual(len(info["client_token"]), 16)
        relay = TunnelRelay(info["hub_token"], info["client_token"])
        relay.start()
        self._stoppers.append(relay.stop)
        code, text = self.run_cli(
            "remote", "setup",
            "--workspace", str(self.root),
            "--relay-url", relay.url,
            "--local-base-url", target.url,
            "--allowed-path", "/status",
            "--plan", "metered",
            "--daily-bytes", str(PLAN_LIMITS["metered"]["daily_bytes"]),
            "--monthly-bytes", str(PLAN_LIMITS["metered"]["monthly_bytes"]),
            "--json",
        )
        self.assertEqual(code, 0)
        configured = json.loads(text)
        self.assertEqual(configured["snapshot"]["allowed_paths"], ["/status"])
        self.assertEqual(configured["snapshot"]["channel"], CHANNEL)
        self.assertEqual(configured["setup"]["hub_token"], info["hub_token"])
        code, text = self.run_cli("remote", "status", "--workspace", str(self.root), "--json")
        self.assertEqual(code, 0)
        self.assertNotIn(info["hub_token"], text)
        self.assertNotIn(info["client_token"], text)
        self.assertTrue(json.loads(text)["relay_configured"])
        code, text = self.run_cli("remote", "status", "--workspace", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("Remote access: set up", text)
        self.assertIn("inbound ports", text)
        code, text = self.run_cli(
            "remote", "alert", "Generator low", "--text", "Check fuel",
            "--workspace", str(self.root), "--json",
        )
        self.assertEqual(code, 0)
        alert = json.loads(text)
        self.assertEqual(alert["path"], "tunnel")
        stored_alerts = relay.peek(CHANNEL)["alerts"]
        self.assertEqual(len(stored_alerts), 1)
        self.assertEqual(stored_alerts[0]["title"], "Generator low")
        self.assertEqual(stored_alerts[0]["text"], "Check fuel")
        code, text = self.run_cli("remote", "flush", "--workspace", str(self.root), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["remaining"], 0)
        video_file = self.root / "porch.mp4"
        video_file.write_bytes(b"video-bytes")
        code, text = self.run_cli(
            "remote", "video", str(video_file), "--workspace", str(self.root), "--json"
        )
        self.assertEqual(code, 1)
        self.assertIn("explicitly", text)
        self.assertEqual(relay.peek(CHANNEL)["video_count"], 0)
        code, text = self.run_cli(
            "remote", "video", str(video_file), "--explicit", "--name", "porch.mp4",
            "--workspace", str(self.root), "--json",
        )
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(text)["ok"])
        second_file = self.root / "gate.mp4"
        second_file.write_bytes(b"second-video")
        code, text = self.run_cli(
            "remote", "video", str(second_file), "--explicit",
            "--workspace", str(self.root), "--json",
        )
        self.assertEqual(code, 1)
        self.assertIn("already waiting", text)
        client = TunnelClient(relay.url, CHANNEL, info["client_token"])
        pulled = client.pull_video()
        self.assertIsNotNone(pulled)
        assert pulled is not None
        self.assertEqual(pulled["data"], b"video-bytes")

    def test_cli_alert_falls_back_to_mesh_and_rejects_bad_options(self) -> None:
        convoy = Convoy(self.root)
        convoy.create("Camp Convoy")
        convoy.set_share("alerts", True)
        relay = self.start_relay()
        dead_url = relay.url
        relay.stop()
        self._stoppers.remove(relay.stop)
        code, text = self.run_cli(
            "remote", "setup", "--workspace", str(self.root), "--relay-url", dead_url,
            "--channel", CHANNEL, "--json",
        )
        self.assertEqual(code, 0, text)
        code, text = self.run_cli(
            "remote", "alert", "Fire", "--text", "Leave now", "--level", "critical",
            "--workspace", str(self.root), "--json",
        )
        self.assertEqual(code, 0, text)
        alert = json.loads(text)
        self.assertEqual(alert["path"], "mesh")
        self.assertTrue(alert["queued"])
        radio_file = self.root / ".offgrid/field/convoy-radio/radio.jsonl"
        self.assertTrue(radio_file.is_file())
        code, text = self.run_cli(
            "remote", "setup", "--workspace", str(self.root), "--relay-url", "http://relay.example.com",
            "--json",
        )
        self.assertEqual(code, 1)
        self.assertIn("https", text.lower())
        code, text = self.run_cli(
            "remote", "setup", "--workspace", str(self.root), "--allowed-path", "/phone/pair",
            "--json",
        )
        self.assertEqual(code, 1)
        self.assertIn("Pairing", text)
        code, text = self.run_cli(
            "remote", "video", str(self.root / "missing.mp4"), "--explicit",
            "--workspace", str(self.root), "--json",
        )
        self.assertEqual(code, 1)
        self.assertIn("not found", text)


def _child_env() -> Dict[str, str]:
    env = dict(os.environ)
    current = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + current if current else "")
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _stop_process(process: "subprocess.Popen[str]") -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate()
    except OSError:
        return
    try:
        process.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            pass


def _phone_request(
    port: int,
    path: str,
    method: str = "GET",
    payload: Optional[Any] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method
    )
    try:
        with local_http_opener().open(request, timeout=10.0) as response:
            return (
                int(getattr(response, "status", 200) or 200),
                dict(response.headers.items()),
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read()
        finally:
            exc.close()
        return int(exc.code or 0), dict(exc.headers.items()), raw


def _start_phone_gateway(case: RemoteAccessTestCase) -> Any:
    from offgrid.phone import PhoneGateway

    gateway = PhoneGateway(
        case.root, None, port=0, bind_host="127.0.0.1", address="127.0.0.1"
    )
    gateway.pair()  # starts the local phone hub server on 127.0.0.1
    case._stoppers.append(lambda: gateway.stop(revoke=True))
    return gateway


class TunnelEndToEndTests(RemoteAccessTestCase):
    def test_cli_serve_tunnel_worker_reaches_allowlisted_phone_remote_route(self) -> None:
        gateway = _start_phone_gateway(self)
        relay = self.start_relay(request_timeout=15.0)
        RemoteAccess(self.root).configure(
            relay_url=relay.url,
            channel=CHANNEL,
            hub_token=HUB_TOKEN,
            client_token=PHONE_TOKEN,
            local_base_url=f"http://127.0.0.1:{gateway.port}",
            allowed_paths=["/phone/api/remote"],
        )
        process = subprocess.Popen(
            [
                sys.executable,
                "-u",
                "-m",
                "offgrid",
                "remote",
                "serve-tunnel",
                "--workspace",
                str(self.root),
                "--poll-wait",
                "0.25",
            ],
            cwd=str(REPO_ROOT),
            env=_child_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._stoppers.append(lambda: _stop_process(process))
        deadline = time.monotonic() + 30.0
        while relay.poll_calls < 1 and time.monotonic() < deadline:
            if process.poll() is not None:
                break
            time.sleep(0.05)
        self.assertGreaterEqual(
            relay.poll_calls, 1, "the CLI tunnel worker never polled the relay"
        )
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN, timeout=10.0)
        # An unlisted path is refused before it reaches the local phone hub.
        refused = client.request("GET", "/phone/api/home")
        self.assertEqual(refused["status"], 403)
        # The allowlisted remote-status path goes through the real phone hub.
        status = client.request("GET", "/phone/api/remote")
        self.assertEqual(status["status"], 200, status["body"])
        snapshot = json.loads(status["body"].decode("utf-8"))
        self.assertTrue(snapshot["relay_configured"])
        self.assertEqual(snapshot["channel"], CHANNEL)
        self.assertTrue(snapshot["video"]["explicit_only"])
        self.assertFalse(snapshot["alerts"]["video_in_alert_queue"])
        self.assertEqual(snapshot["allowed_paths"], ["/phone/api/remote"])
        self.assertNotIn(HUB_TOKEN, status["body"].decode("utf-8"))
        self.assertNotIn(PHONE_TOKEN, status["body"].decode("utf-8"))
        # The phone client sends a tiny alert to the hub through the tunnel; the
        # hub pushes it back to the relay's alert queue for the phone to pull.
        sent = client.request(
            "POST",
            "/phone/api/remote/alert",
            body=json.dumps(
                {"title": "Gate open", "text": "Since noon", "level": "warning"}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(sent["status"], 200, sent["body"])
        result = json.loads(sent["body"].decode("utf-8"))
        self.assertEqual(result["path"], "tunnel")
        self.assertFalse(result["queued"])
        alerts = client.pull_alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["title"], "Gate open")
        self.assertEqual(alerts[0]["level"], "warning")
        self.assertEqual(alerts[0]["text"], "Since noon")
        # The worker's polls and the alert were charged to the hard budget.
        budget = RemoteAccess(self.root).snapshot()["budget"]
        self.assertGreater(budget["day_used_bytes"], 0)
        self.assertGreater(budget["charged_count"], 0)
        _stop_process(process)
        output = ""
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                output += stream.read()
                stream.close()
        self.assertIn("Serving the outbound tunnel", output)


class PhoneRemoteRouteTests(RemoteAccessTestCase):
    def test_phone_remote_route_shows_status_and_sends_tiny_alert(self) -> None:
        gateway = _start_phone_gateway(self)
        port = gateway.port
        status, _headers, body = _phone_request(port, "/phone/api/remote")
        self.assertEqual(status, 200, body)
        snap = json.loads(body.decode("utf-8"))
        self.assertFalse(snap["relay_configured"])
        self.assertIn("/phone/api/remote", snap["allowed_paths"])
        self.assertTrue(snap["video"]["explicit_only"])
        self.assertNotIn(b"hub_token", body)
        self.assertNotIn(b"client_token", body)
        # The home snapshot still needs a paired phone cookie.
        status, _headers, _body = _phone_request(port, "/phone/api/home")
        self.assertEqual(status, 401)
        status, _headers, body = _phone_request(
            port,
            "/phone/api/remote/alert",
            "POST",
            {"title": "Water low", "text": "Tank under 20 percent", "level": "warning"},
        )
        self.assertEqual(status, 200, body)
        result = json.loads(body.decode("utf-8"))
        self.assertEqual(result["path"], "queued")
        self.assertTrue(result["queued"])
        self.assertGreater(result["bytes"], 0)
        self.assertLessEqual(result["bytes"], MAX_ALERT_BYTES)
        status, _headers, body = _phone_request(port, "/phone/api/remote")
        snap = json.loads(body.decode("utf-8"))
        self.assertEqual(snap["alerts"]["pending_local"], 1)
        status, _headers, body = _phone_request(
            port, "/phone/api/remote/alert", "POST", {"title": "Bad", "level": "emergency"}
        )
        self.assertEqual(status, 400, body)
        status, _headers, body = _phone_request(
            port, "/phone/api/remote/alert", "POST", {"title": "   ", "text": ""}
        )
        self.assertEqual(status, 400, body)
        # The Phone page exposes the remote status section and alert form.
        status, _headers, page = _phone_request(port, "/phone/")
        self.assertEqual(status, 200)
        self.assertIn(b"remote-section", page)
        self.assertIn(b"remote-alert-form", page)
        status, _headers, script = _phone_request(port, "/phone/phone.js")
        self.assertEqual(status, 200)
        self.assertIn(b"/phone/api/remote/alert", script)


class BudgetLockTests(RemoteAccessTestCase):
    def test_budget_lock_file_is_shared_by_separate_processes(self) -> None:
        budget = DataBudget(self.root)
        budget.configure(daily_bytes=4, monthly_bytes=4)
        script = (
            "import sys\n"
            "from pathlib import Path\n"
            "from offgrid.remote_access import BudgetExceeded, DataBudget\n"
            "budget = DataBudget(Path(sys.argv[1]))\n"
            "charged = blocked = 0\n"
            "for _ in range(5):\n"
            "    try:\n"
            "        budget.charge(1, kind='cross-process')\n"
            "        charged += 1\n"
            "    except BudgetExceeded:\n"
            "        blocked += 1\n"
            "print(charged, blocked)\n"
        )
        env = _child_env()
        children = [
            subprocess.Popen(
                [sys.executable, "-c", script, str(self.root)],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(2)
        ]
        outputs: List[str] = []
        try:
            for child in children:
                out, err = child.communicate(timeout=75)
                self.assertEqual(child.returncode, 0, err)
                outputs.append(out.strip())
        finally:
            for child in children:
                _stop_process(child)
        charged = blocked = 0
        for line in outputs:
            parts = line.split()
            self.assertEqual(len(parts), 2, line)
            charged += int(parts[0])
            blocked += int(parts[1])
        self.assertEqual(charged, 4, outputs)
        self.assertEqual(blocked, 6, outputs)
        snap = budget.snapshot()
        self.assertEqual(snap["day_used_bytes"], 4)
        self.assertEqual(snap["blocked_count"], 6)
        self.assertEqual(snap["total_used_bytes"], 4)
        self.assertTrue((self.root / ".offgrid/remote-access/budget.lock").is_file())


class RelayHardeningTests(RemoteAccessTestCase):
    def test_short_or_odd_tokens_and_hosts_are_refused(self) -> None:
        with self.assertRaises(RemoteAccessError):
            TunnelRelay("short-token", PHONE_TOKEN)
        with self.assertRaises(RemoteAccessError):
            TunnelRelay(HUB_TOKEN, "short-token")
        relay = self.start_relay()
        with self.assertRaises(RemoteAccessError):
            TunnelClient(relay.url, CHANNEL, "short-token")
        for bad in (
            "https://bad host.example",
            "https://relay_example.com",
            "https://-bad.example.com",
            "https://relay.example.com/path",
            "https://user:pass@relay.example.com",
        ):
            with self.assertRaises(RemoteAccessError):
                validate_relay_url(bad)
        self.assertEqual(validate_relay_url("https://relay.example.com"), "https://relay.example.com")
        self.assertEqual(validate_relay_url("http://[::1]:8776"), "http://[::1]:8776")

    def test_odd_auth_header_is_refused_cleanly_and_large_unauth_bodies_are_dropped(self) -> None:
        relay = self.start_relay()
        status, _ = _raw_call(
            "POST", f"{relay.url}/v1/tunnel/{CHANNEL}/alert", {"kind": "alert"}, token="\u00e9" * 20
        )
        self.assertEqual(status, 401)
        with socket.create_connection(("127.0.0.1", relay.port), timeout=5.0) as sock:
            sock.sendall(
                (
                    f"POST /v1/tunnel/{CHANNEL}/alert HTTP/1.1\r\n"
                    "Host: 127.0.0.1\r\n"
                    f"Content-Length: {MAX_AUTH_DISCARD_BYTES + 1}\r\n"
                    "\r\n"
                ).encode("ascii")
            )
            response = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response += chunk
        self.assertIn(b"401", response.split(b"\r\n", 1)[0])
        # A late reply for a timed-out request is accepted quietly, not an error.
        status, body = _raw_call(
            "POST",
            f"{relay.url}/v1/tunnel/{CHANNEL}/reply",
            {"id": "missing-request", "status": 200, "headers": {}, "body_b64": ""},
            token=HUB_TOKEN,
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        self.assertTrue(body["late"])
        self.assertFalse(body["accepted"])
        # The relay keeps serving after the refusal.
        status, _ = _raw_call(
            "POST", f"{relay.url}/v1/tunnel/{CHANNEL}/poll", {"wait": 0}, token=HUB_TOKEN
        )
        self.assertEqual(status, 200)

    def test_timed_out_requests_leave_the_queue_and_the_pending_cap_holds(self) -> None:
        relay = self.start_relay(request_timeout=0.05)
        request = {"method": "GET", "path": "/status", "body_b64": "", "headers": {}}
        for _ in range(3):
            self.assertIsNone(relay.submit_request(CHANNEL, request, timeout=0.02))
        self.assertEqual(relay.peek(CHANNEL)["pending_requests"], 0)
        self.assertIsNone(relay.poll(CHANNEL, 0.0))
        results: List[Any] = []
        threads: List[threading.Thread] = []

        def submit() -> None:
            results.append(relay.submit_request(CHANNEL, request, timeout=5.0))

        for _ in range(MAX_PENDING_REQUESTS):
            thread = threading.Thread(target=submit, daemon=True)
            thread.start()
            threads.append(thread)
        deadline = time.monotonic() + 5.0
        while (
            relay.peek(CHANNEL)["pending_requests"] < MAX_PENDING_REQUESTS
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        self.assertEqual(relay.peek(CHANNEL)["pending_requests"], MAX_PENDING_REQUESTS)
        started = time.monotonic()
        self.assertIsNone(relay.submit_request(CHANNEL, request, timeout=5.0))
        self.assertLess(time.monotonic() - started, 1.0)
        relay.stop()
        self._stoppers.remove(relay.stop)
        for thread in threads:
            thread.join(timeout=3.0)
        self.assertEqual(len(results), MAX_PENDING_REQUESTS)

    def test_relay_and_client_keep_alerts_tiny_and_clean(self) -> None:
        relay = self.start_relay()
        status, body = _raw_call(
            "POST",
            f"{relay.url}/v1/tunnel/{CHANNEL}/alert",
            {
                "kind": "alert",
                "level": "<script>",
                "title": "  Gate  open ",
                "text": "Since noon",
                "extra": "x" * 40,
            },
            token=HUB_TOKEN,
        )
        self.assertEqual(status, 200, body)
        stored = relay.peek(CHANNEL)["alerts"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["level"], "notice")
        self.assertEqual(stored[0]["title"], "Gate open")
        self.assertEqual(set(stored[0]), {"kind", "level", "title", "text", "at"})
        status, _ = _raw_call(
            "POST",
            f"{relay.url}/v1/tunnel/{CHANNEL}/alert",
            {"kind": "alert", "title": " ", "text": ""},
            token=HUB_TOKEN,
        )
        self.assertEqual(status, 400)
        client = TunnelClient(relay.url, CHANNEL, PHONE_TOKEN)
        hostile = {
            "alerts": [
                {"kind": "video", "level": "critical", "title": "Secret", "text": "clip"},
                {
                    "kind": "alert",
                    "level": "emergency",
                    "title": " A " * 100,
                    "text": " B " * 300,
                    "at": "now",
                    "evil": 1,
                },
                "junk",
            ]
        }
        with mock.patch("offgrid.remote_access._http_json", return_value=hostile):
            rows = client.pull_alerts()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["level"], "notice")
        self.assertLessEqual(len(row["title"]), 60)
        self.assertLessEqual(len(row["text"]), 160)
        self.assertEqual(set(row), {"kind", "level", "title", "text", "at"})
        with mock.patch(
            "offgrid.remote_access._http_json",
            return_value={"status": 999, "headers": {}, "body_b64": ""},
        ):
            with self.assertRaises(TunnelError):
                client.request("GET", "/status")


if __name__ == "__main__":
    unittest.main()
