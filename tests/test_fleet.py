"""Peers on the LAN donate compute; the report says where the calls really ran."""

import http.client
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from offgrid.config import Config
from offgrid.fleet import (
    MAX_BODY,
    Fleet,
    FleetError,
    FleetProvider,
    FleetServer,
    Peer,
    _get,
    is_lan_url,
)
from offgrid.fleet_check import any_peer_awake
from offgrid.lan_http import LanAddress, _make_connection_class
from offgrid.models import Message
from offgrid.providers import LocalProvider
from tests.fake_llm import serve, text
from tests.http_wire import exchange, request_bytes


def get_json(url, timeout=15):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def post_json(url, payload, token=None, timeout=20):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class LanAddressTests(unittest.TestCase):
    def test_private_and_named_hosts_are_peers(self):
        self.assertTrue(is_lan_url("http://192.168.1.20:8776"))
        self.assertTrue(is_lan_url("http://10.0.0.5:8776"))
        self.assertTrue(is_lan_url("http://127.0.0.1:8776"))
        self.assertTrue(is_lan_url("http://desk.local:8776"))

    def test_public_addresses_are_refused(self):
        self.assertFalse(is_lan_url("http://8.8.8.8:8776"))
        self.assertFalse(is_lan_url("https://example.com"))
        self.assertFalse(is_lan_url("not a url"))
        self.assertFalse(is_lan_url("file://localhost/etc/passwd"))
        self.assertFalse(is_lan_url("http://169.254.169.254/latest/meta-data"))
        self.assertFalse(
            is_lan_url("http://[::ffff:169.254.169.254]/latest/meta-data")
        )
        self.assertFalse(is_lan_url("http://0.0.0.0:8776"))
        self.assertFalse(is_lan_url("http://255.255.255.255:8776"))
        self.assertFalse(is_lan_url("http://224.0.0.1:8776"))

    def test_dns_rebinding_cannot_switch_a_peer_connection(self):
        seen_hosts = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                seen_hosts.append(self.headers.get("Host"))
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                return

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        lookups = []

        def fake_getaddrinfo(host, port, *args, **kwargs):
            lookups.append((host, port))
            if len(lookups) > 1:
                raise AssertionError("the connection resolved the host again")
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    socket.IPPROTO_TCP,
                    "",
                    ("127.0.0.1", port),
                )
            ]

        url = f"http://desk.local:{server.server_port}/fleet/info"
        with mock.patch("socket.getaddrinfo", side_effect=fake_getaddrinfo):
            result = _get(url, timeout=2)
        self.assertTrue(result["ok"])
        self.assertEqual(lookups, [("desk.local", server.server_port)])
        self.assertEqual(seen_hosts, [f"desk.local:{server.server_port}"])

    def test_pinned_ipv6_loopback_peer_connection(self):
        class IPv6HTTPServer(HTTPServer):
            address_family = socket.AF_INET6

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                return

        try:
            server = IPv6HTTPServer(("::1", 0), Handler)
        except OSError:
            self.skipTest("IPv6 loopback is not available")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        result = _get(f"http://[::1]:{server.server_port}/fleet/info", timeout=2)
        self.assertTrue(result["ok"])

    def test_pinned_https_keeps_the_original_server_hostname(self):
        captured = {}

        class FakeSocket:
            def close(self):
                return None

        class FakeContext:
            def wrap_socket(self, sock, server_hostname=None):
                captured["socket"] = sock
                captured["server_hostname"] = server_hostname
                return sock

        addresses = (
            LanAddress(
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                ("127.0.0.1", 443),
            ),
        )
        connection_class = _make_connection_class(
            http.client.HTTPSConnection, addresses, True
        )
        connection = connection_class("desk.local:443", timeout=2)
        connection._context = FakeContext()
        fake_socket = FakeSocket()
        with mock.patch(
            "offgrid.lan_http._connect_pinned", return_value=fake_socket
        ):
            connection.connect()
        self.assertEqual(captured["server_hostname"], "desk.local")
        self.assertIs(captured["socket"], fake_socket)


class PeerTests(unittest.TestCase):
    def test_a_public_peer_is_rejected_outright(self):
        with self.assertRaises(FleetError):
            Peer(name="cloud", url="https://example.com")

    def test_stronger_machines_rank_first(self):
        weak = Peer(name="phone", url="http://192.168.1.5:8776", tier="minimal", ram_gb=4)
        strong = Peer(name="desk", url="http://192.168.1.6:8776", tier="workstation", ram_gb=64, vram_gb=24)
        self.assertGreater(strong.score, weak.score)

    def test_a_peer_round_trips_through_json(self):
        peer = Peer(name="desk", url="http://192.168.1.6:8776", token="t", tier="capable")
        again = Peer.from_dict(peer.as_dict())
        self.assertEqual(again.name, "desk")
        self.assertEqual(again.token, "t")
        self.assertEqual(again.tier, "capable")


class FleetRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), color=False, verbose=0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_peers_persist_between_runs(self):
        fleet = Fleet(self.config).load()
        fleet.add("desk", "http://192.168.1.6:8776", token="shared")
        again = Fleet(self.config).load()
        self.assertEqual([peer.name for peer in again.peers], ["desk"])

    def test_removing_a_peer(self):
        fleet = Fleet(self.config).load()
        fleet.add("desk", "http://192.168.1.6:8776")
        self.assertTrue(fleet.remove("desk"))
        self.assertFalse(fleet.remove("desk"))
        self.assertEqual(Fleet(self.config).load().peers, [])

    def test_the_registry_file_is_private(self):
        if os.name != "posix":
            self.skipTest("posix permissions")
        fleet = Fleet(self.config).load()
        fleet.add("desk", "http://192.168.1.6:8776", token="shared")
        self.assertEqual(os.stat(self.config.workspace + "/" + self.config.fleet_file).st_mode & 0o777, 0o600)

    def test_empty_fleet_says_so_instead_of_pretending(self):
        self.assertIn("no peers configured", Fleet(self.config).describe()[0])


class FleetServerTests(unittest.TestCase):
    """`offgrid fleet serve`: donate this machine's model to the LAN, behind a token."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.model = serve([], default=text("answered by the peer"))
        self.config = Config(
            endpoint=self.model.url,
            model="peer-model",
            workspace=str(self.root),
            command_policy="auto",
            color=False,
            verbose=0,
        )
        self.provider = LocalProvider(self.config)
        self.server = FleetServer(self.config, self.provider, token="secret", port=0, name="desk")
        self.port = self.server.start(host="127.0.0.1")
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.stop()
        self.model.stop()
        self.tmp.cleanup()

    def test_info_is_visible_without_a_token_and_leaks_nothing(self):
        info = get_json(self.base + "/fleet/info")
        self.assertEqual(info["offgrid"], 1)
        self.assertEqual(info["name"], "desk")
        self.assertEqual(info["model"], "peer-model")
        self.assertNotIn("secret", json.dumps(info))

    def test_inference_requires_the_shared_token(self):
        status, body = post_json(
            self.base + "/fleet/v1/chat/completions",
            {"messages": [{"role": "user", "content": "hi"}]},
        )
        self.assertEqual(status, 401)
        self.assertIn("token", body["error"])

    def test_an_authorised_peer_gets_the_local_model(self):
        status, body = post_json(
            self.base + "/fleet/v1/chat/completions",
            {"messages": [{"role": "user", "content": "hi"}]},
            token="secret",
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["choices"][0]["message"]["content"], "answered by the peer")
        self.assertEqual(self.server.served, 1)
        self.assertEqual(self.model.requests[-1]["model"], "peer-model")

    def test_unknown_paths_are_404(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            get_json(self.base + "/nope")
        self.assertEqual(caught.exception.code, 404)

    def _pipelined_post(self, path, token=None, headers=None):
        post_headers = {"Content-Type": "application/json", **(headers or {})}
        if token:
            post_headers["Authorization"] = f"Bearer {token}"
        first = request_bytes(
            self.port,
            path,
            method="POST",
            body=b'{"messages": [{"role": "user", "content": "hi"}]}',
            headers=post_headers,
        )
        second = request_bytes(self.port, "/fleet/info")
        return exchange(self.port, first + second, timeout=15.0)

    def test_unknown_post_path_closes_without_parsing_the_body(self):
        status, _, body, closed = self._pipelined_post("/fleet/not-a-route")
        self.assertEqual(status, 404)
        self.assertIn(b"not found", body)
        self.assertTrue(closed)

    def test_unauthorised_post_closes_without_reading_the_body(self):
        status, _, body, closed = self._pipelined_post(
            "/fleet/v1/chat/completions"
        )
        self.assertEqual(status, 401)
        self.assertIn(b"token", body)
        self.assertTrue(closed)

    def test_bad_content_length_closes_before_the_body_is_parsed(self):
        status, _, body, closed = self._pipelined_post(
            "/fleet/v1/chat/completions",
            token="secret",
            headers={"Content-Length": "not-a-number"},
        )
        self.assertEqual(status, 400)
        self.assertIn(b"bad body length", body)
        self.assertTrue(closed)

    def test_oversized_body_closes_before_reading_it(self):
        status, _, body, closed = self._pipelined_post(
            "/fleet/v1/chat/completions",
            token="secret",
            headers={"Content-Length": str(MAX_BODY + 1)},
        )
        self.assertEqual(status, 400)
        self.assertIn(b"bad body length", body)
        self.assertTrue(closed)


class FleetProviderTests(unittest.TestCase):
    """Requests route to the strongest peer and fall back home when it vanishes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        self.peer_model = serve([], default=text("answered by the peer"))
        self.peer_config = Config(
            endpoint=self.peer_model.url,
            model="peer-model",
            workspace=str(self.root / "peer"),
            color=False,
            verbose=0,
        )
        (self.root / "peer").mkdir(parents=True, exist_ok=True)
        self.server = FleetServer(
            self.peer_config, LocalProvider(self.peer_config), token="shared", port=0, name="desk"
        )
        self.peer_port = self.server.start(host="127.0.0.1")

        self.local_model = serve([], default=text("answered here"))
        self.config = Config(
            endpoint=self.local_model.url,
            model="local-model",
            workspace=str(self.root),
            color=False,
            verbose=0,
            fleet=True,
            fleet_timeout=10,
        )
        self.fleet = Fleet(self.config).load()
        self.fleet.add("desk", f"http://127.0.0.1:{self.peer_port}", token="shared")
        self.provider = FleetProvider(LocalProvider(self.config), self.fleet, self.config)

    def tearDown(self):
        self.server.stop()
        self.peer_model.stop()
        self.local_model.stop()
        self.tmp.cleanup()

    def test_a_call_runs_on_the_peer_when_it_answers(self):
        completion = self.provider.chat([Message("user", "hello")])
        self.assertEqual(completion.text, "answered by the peer")
        self.assertEqual(self.provider.remote_calls, 1)
        self.assertEqual(self.local_model.requests, [])
        self.assertIn("desk", self.provider.summary())
        self.assertIn("1 on desk", self.provider.summary())

    def test_a_dead_peer_falls_back_to_this_machine_and_says_so(self):
        self.server.stop()
        completion = self.provider.chat([Message("user", "hello")])
        self.assertEqual(completion.text, "answered here")
        self.assertEqual(self.provider.remote_calls, 0)
        self.assertIn("no peer answered", self.provider.summary())
        self.assertEqual(self.provider.routes, {"local": 1})
        self.assertEqual(self.provider.last_peer_failure, "desk")

    def test_health_still_reports_the_local_model(self):
        ok, message = self.provider.health()
        self.assertTrue(ok)
        self.assertIn("local-model", message)

    def test_health_uses_an_awake_peer_when_the_local_model_is_off(self):
        local = LocalProvider(
            Config(
                endpoint="http://127.0.0.1:1/v1",
                model="local-model",
                workspace=str(self.root),
                color=False,
                verbose=0,
            )
        )
        provider = FleetProvider(local, self.fleet, self.config)
        # Answer the peer ping directly: health() allows the peer one second,
        # which is too tight for a loaded CI runner to also fetch /models.
        with mock.patch(
            "offgrid.fleet._get",
            return_value={
                "offgrid": 1,
                "name": "desk",
                "tier": "capable",
                "models": ["peer-model"],
            },
        ):
            ok, message = provider.health()
        self.assertTrue(ok)
        self.assertIn("desk", message)
        self.assertIn("not loaded", message)

    def test_any_awake_returns_a_peer_or_none(self):
        self.assertEqual(self.fleet.any_awake(timeout=5).name, "desk")
        sleeping_root = self.root / "sleeping"
        sleeping_root.mkdir()
        sleeping = Fleet(
            Config(workspace=str(sleeping_root), color=False, verbose=0)
        ).load()
        sleeping.add("asleep", "http://127.0.0.1:1")
        started = time.monotonic()
        self.assertIsNone(sleeping.any_awake(timeout=0.2))
        self.assertLess(time.monotonic() - started, 3)

    def test_the_fast_watcher_check_answers_the_same_question(self):
        self.assertTrue(any_peer_awake(Path(self.config.workspace), timeout=5))
        sleeping_root = self.root / "fast-sleeping"
        sleeping_root.mkdir()
        sleeping = Fleet(
            Config(workspace=str(sleeping_root), color=False, verbose=0)
        ).load()
        sleeping.add("asleep", "http://127.0.0.1:1")
        self.assertFalse(any_peer_awake(sleeping_root, timeout=0.2))

    def test_any_awake_ignores_a_peer_without_a_model(self):
        with mock.patch(
            "offgrid.fleet._get",
            return_value={
                "offgrid": 1,
                "name": "desk",
                "tier": "capable",
                "models": [],
            },
        ):
            self.assertIsNone(self.fleet.any_awake(timeout=0.2))

    def test_a_malformed_peer_answer_is_skipped_after_the_first_try(self):
        with mock.patch("offgrid.fleet._post", return_value=[]) as post:
            first = self.provider.chat([Message("user", "one")])
            second = self.provider.chat([Message("user", "two")])

        self.assertEqual(first.text, "answered here")
        self.assertEqual(second.text, "answered here")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self.provider.routes, {"local": 2})
        self.assertEqual(self.provider.failures, 1)
        self.assertEqual(self.provider.last_peer_failure, "desk")

    def test_a_peer_with_no_choices_is_skipped_after_the_first_try(self):
        with mock.patch(
            "offgrid.fleet._post", return_value={"choices": []}
        ) as post:
            first = self.provider.chat([Message("user", "one")])
            second = self.provider.chat([Message("user", "two")])

        self.assertEqual(first.text, "answered here")
        self.assertEqual(second.text, "answered here")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self.provider.failures, 1)

    def test_a_failed_peer_is_skipped_until_the_cooldown_ends(self):
        self.server.stop()
        with mock.patch("offgrid.fleet._get", wraps=_get) as ping:
            self.provider.chat([Message("user", "one")])
            self.provider.chat([Message("user", "two")])
            self.assertEqual(ping.call_count, 1)
            self.assertEqual(self.provider.last_route, "local")

            for url in self.fleet._retry_after:
                self.fleet._retry_after[url] = 0.0
            self.provider.chat([Message("user", "three")])
            self.assertEqual(ping.call_count, 2)

    def test_a_peer_that_fails_a_chat_is_skipped_until_the_cooldown_ends(self):
        with mock.patch(
            "offgrid.fleet._post", side_effect=FleetError("peer is busy")
        ) as post:
            first = self.provider.chat([Message("user", "one")])
            second = self.provider.chat([Message("user", "two")])

        self.assertEqual(first.text, "answered here")
        self.assertEqual(second.text, "answered here")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self.provider.failures, 1)
        self.assertEqual(self.provider.last_peer_failure, "desk")


if __name__ == "__main__":
    unittest.main()
