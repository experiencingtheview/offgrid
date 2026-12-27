"""Loopback local-model endpoint tests for the Command Center."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from offgrid.command_backup import create_backup, restore_backup
from offgrid.control_local_model import clear_local_endpoint_status_cache
from offgrid.http_servers import OffGridHTTPServer
from offgrid.local_endpoint import (
    LocalEndpointError,
    LoopbackEndpointProvider,
    check_loopback_endpoint,
    normalize_loopback_endpoint,
    resolve_loopback_endpoint,
    validate_loopback_model,
)
from offgrid.openai_compat import run_cancellable, stream_chat_completion
from offgrid.providers import ProviderError
from tests.test_control_followups import FakeRuntime, FollowupCase, _get, _post

ENVELOPE = {
    "choices": [
        {
            "message": {"role": "assistant", "content": "loopback answer"},
            "finish_reason": "stop",
        }
    ],
    "model": "muse-glimmer-1.5",
    "usage": {"prompt_tokens": 4, "completion_tokens": 2},
}


class LoopbackValidationTests(unittest.TestCase):
    def test_valid_loopback_urls_are_normalized(self) -> None:
        cases = {
            "http://127.0.0.1:11434/v1": "http://127.0.0.1:11434/v1",
            "http://127.0.0.1:11434/v1/": "http://127.0.0.1:11434/v1",
            "http://localhost:11434": "http://localhost:11434/v1",
            "http://[::1]:11434/v1": "http://[::1]:11434/v1",
            "HTTPS://127.0.0.1:11434/v1": "https://127.0.0.1:11434/v1",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_loopback_endpoint(raw), expected)

    def test_non_loopback_and_unsafe_urls_are_refused(self) -> None:
        values = (
            "",
            "   ",
            None,
            42,
            "http://192.168.1.50:11434/v1",
            "http://10.0.0.2:11434/v1",
            "http://0.0.0.0:11434/v1",
            "http://host.docker.internal:11434/v1",
            "https://example.com/v1",
            "ftp://127.0.0.1:11434/v1",
            "http://user:pass@127.0.0.1:11434/v1",
            "http://127.0.0.1:11434/v1?token=secret",
            "http://127.0.0.1:11434/v1#fragment",
            "http://127.0.0.1:11434/api",
            "http://127.0.0.1:0/v1",
            "http://127.0.0.1:99999/v1",
            "http://127.0.0.1:11434/v1\\..\\evil",
            "http://127.0.0.1:11434/v1 with space",
        )
        for value in values:
            with self.subTest(value=value):
                with self.assertRaises(LocalEndpointError):
                    normalize_loopback_endpoint(value)

    def test_model_name_validation(self) -> None:
        self.assertEqual(validate_loopback_model("  muse-glimmer-1.5  "), "muse-glimmer-1.5")
        self.assertEqual(validate_loopback_model("library/model:latest"), "library/model:latest")
        for value in ("", "   ", "muse glimmer", "bad\x00name", 7, "x" * 161):
            with self.subTest(value=value):
                with self.assertRaises(LocalEndpointError):
                    validate_loopback_model(value)

    def test_resolution_requires_every_address_to_be_loopback(self) -> None:
        good = resolve_loopback_endpoint("http://127.0.0.1:11434/v1")
        self.assertEqual(good.port, 11434)
        self.assertTrue(good.addresses)
        for entry in good.addresses:
            self.assertTrue(ipaddress.ip_address(entry.sockaddr[0]).is_loopback)

        public_only = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.5", 11434))
        ]
        mixed = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 11434)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", 11434)),
        ]
        with mock.patch(
            "offgrid.local_endpoint.socket.getaddrinfo", return_value=public_only
        ):
            with self.assertRaises(LocalEndpointError):
                resolve_loopback_endpoint("http://localhost:11434/v1")
        with mock.patch(
            "offgrid.local_endpoint.socket.getaddrinfo", return_value=mixed
        ):
            with self.assertRaises(LocalEndpointError):
                resolve_loopback_endpoint("http://localhost:11434/v1")

        loopback_only = [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("::1", 11434, 0, 0),
            )
        ]
        with mock.patch(
            "offgrid.local_endpoint.socket.getaddrinfo", return_value=loopback_only
        ):
            target = resolve_loopback_endpoint("http://localhost:11434/v1")
        self.assertEqual(len(target.addresses), 1)
        self.assertEqual(target.addresses[0].sockaddr[0], "::1")


class LoopbackServerTests(unittest.TestCase):
    def setUp(self) -> None:
        records = []
        get_records = []
        test_case = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A003
                return

            def do_GET(self) -> None:
                get_records.append(
                    {
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                    }
                )
                if self.path != "/v1/models":
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                entries = getattr(self.server, "model_entries", None)
                if entries is None:
                    entries = [
                        {"id": "muse-glimmer-1.5:latest"},
                        {"id": "other-model"},
                    ]
                payload = json.dumps(
                    {"object": "list", "data": entries}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                body = json.loads(raw.decode("utf-8")) if raw else {}
                records.append(
                    {
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": body,
                    }
                )
                if body.get("model") == "slow":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    first = {
                        "model": "slow",
                        "choices": [{"delta": {"content": "first"}, "finish_reason": None}],
                    }
                    try:
                        self.wfile.write(f"data: {json.dumps(first)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        self.server.stream_started.set()
                        for _ in range(80):
                            time.sleep(0.05)
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                        self.server.disconnect_seen.set()
                    return
                if body.get("model") == "fail":
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error":"boom"}')
                    return
                if body.get("model") == "redirect":
                    target = getattr(
                        self.server, "redirect_target", "http://example.com/redirected"
                    )
                    self.send_response(302)
                    self.send_header("Location", str(target))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if body.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for chunk in ("Hello", " world"):
                        event = {
                            "model": body.get("model"),
                            "choices": [{"delta": {"content": chunk}, "finish_reason": None}],
                        }
                        self.wfile.write(f"data: {json.dumps(event)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    done = {
                        "model": body.get("model"),
                        "choices": [{"delta": {}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                    }
                    self.wfile.write(f"data: {json.dumps(done)}\n\n".encode("utf-8"))
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return
                payload = json.dumps(
                    {
                        "choices": [
                            {
                                "message": {"role": "assistant", "content": "Hello world"},
                                "finish_reason": "stop",
                            }
                        ],
                        "model": body.get("model"),
                        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.records = records
        self.get_records = get_records
        self.disconnect_seen = threading.Event()
        self.stream_started = threading.Event()
        self.server = OffGridHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.disconnect_seen = self.disconnect_seen
        self.server.stream_started = self.stream_started
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        test_case.assertTrue(self.base.startswith("http://127.0.0.1:"))

    def test_chat_uses_loopback_path_without_authorization_header(self) -> None:
        provider = LoopbackEndpointProvider(self.base, "muse-glimmer-1.5", request_timeout=5)
        completion = provider.chat(
            [mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})]
        )
        self.assertEqual(completion.text, "Hello world")
        self.assertEqual(provider.last_source["kind"], "local_endpoint")
        self.assertEqual(provider.last_source["name"], "muse-glimmer-1.5")
        self.assertEqual(provider.last_result["mode"], "local_endpoint")
        self.assertFalse(provider.last_result["fallback"])
        self.assertIn("do not cover it", provider.last_result["note"])
        self.assertEqual(len(self.records), 1)
        record = self.records[0]
        self.assertEqual(record["path"], "/v1/chat/completions")
        self.assertNotIn("authorization", record["headers"])
        self.assertEqual(record["body"]["model"], "muse-glimmer-1.5")
        self.assertEqual(record["body"]["messages"][0]["content"], "hi")
        self.assertFalse(record["body"]["stream"])

    def test_chat_streams_sse_chunks(self) -> None:
        provider = LoopbackEndpointProvider(self.base, "muse-glimmer-1.5", request_timeout=5)
        chunks = []
        completion = provider.chat(
            [mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})],
            stream_callback=chunks.append,
        )
        self.assertEqual(chunks, ["Hello", " world"])
        self.assertEqual(completion.text, "Hello world")
        self.assertTrue(self.records[0]["body"]["stream"])

    def test_cancel_disconnects_slow_streaming_server(self) -> None:
        provider = LoopbackEndpointProvider(self.base, "slow", request_timeout=5)
        cancel_event = threading.Event()
        chunk_seen = threading.Event()
        chunks = []
        errors = []

        def stream_callback(chunk: str) -> None:
            chunks.append(chunk)
            chunk_seen.set()

        def run() -> None:
            try:
                provider.chat(
                    [mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})],
                    cancel_event=cancel_event,
                    stream_callback=stream_callback,
                )
            except BaseException as exc:  # noqa: BLE001 - passed to the test thread
                errors.append(exc)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        self.assertTrue(self.stream_started.wait(3), "slow stream did not start")
        self.assertTrue(chunk_seen.wait(3), "client did not receive the first chunk")
        cancel_event.set()
        worker.join(3)
        self.assertFalse(worker.is_alive(), "chat did not stop after cancel")
        self.assertEqual(chunks, ["first"])
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ProviderError)
        self.assertIn("cancelled", str(errors[0]).lower())
        self.assertTrue(
            self.disconnect_seen.wait(3),
            "loopback server did not see the client disconnect",
        )

    def test_http_error_is_reported_without_fallback(self) -> None:
        provider = LoopbackEndpointProvider(self.base, "fail", request_timeout=5)
        with self.assertRaises(ProviderError) as caught:
            provider.chat([mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})])
        self.assertIn("HTTP 500", str(caught.exception))
        self.assertEqual(len(self.records), 1)

    def test_redirect_is_refused_without_following(self) -> None:
        redirect_hits = []

        class RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A003
                return

            def do_POST(self) -> None:
                redirect_hits.append(self.path)
                self.send_response(200)
                self.end_headers()

        target_server = OffGridHTTPServer(("127.0.0.1", 0), RedirectHandler)
        target_server.daemon_threads = True
        target_thread = threading.Thread(target=target_server.serve_forever, daemon=True)
        target_thread.start()
        self.addCleanup(target_server.server_close)
        self.addCleanup(target_server.shutdown)
        target_port = target_server.server_address[1]
        self.server.redirect_target = (
            f"http://127.0.0.1:{target_port}/v1/chat/completions"
        )
        provider = LoopbackEndpointProvider(self.base, "redirect", request_timeout=5)
        with self.assertRaises(ProviderError) as caught:
            provider.chat([mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})])
        self.assertIn("HTTP 302", str(caught.exception))
        self.assertEqual(len(self.records), 1)
        self.assertEqual(self.records[0]["body"]["model"], "redirect")
        self.assertEqual(redirect_hits, [])

    def test_proxy_environment_variables_are_ignored(self) -> None:
        provider = LoopbackEndpointProvider(self.base, "muse-glimmer-1.5", request_timeout=5)
        proxy_env = {
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
            "http_proxy": "http://127.0.0.1:9",
            "https_proxy": "http://127.0.0.1:9",
            "all_proxy": "http://127.0.0.1:9",
            "NO_PROXY": "",
            "no_proxy": "",
        }
        with mock.patch.dict(os.environ, proxy_env, clear=False):
            completion = provider.chat(
                [mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})]
            )
        self.assertEqual(completion.text, "Hello world")
        self.assertEqual(len(self.records), 1)

    def test_check_endpoint_lists_models_without_api_key(self) -> None:
        info = check_loopback_endpoint(self.base, "muse-glimmer-1.5", timeout=5)
        self.assertTrue(info["ok"])
        self.assertTrue(info["reachable"])
        self.assertTrue(info["model_checked"])
        self.assertTrue(info["model_found"])
        self.assertEqual(info["model_count"], 2)
        self.assertIn("muse-glimmer-1.5:latest", info["models"])
        self.assertIn("lists muse-glimmer-1.5", info["message"])
        self.assertEqual(len(self.get_records), 1)
        self.assertEqual(self.get_records[0]["path"], "/v1/models")
        self.assertNotIn("authorization", self.get_records[0]["headers"])

        other = check_loopback_endpoint(self.base, "other-model", timeout=5)
        self.assertTrue(other["model_found"])
        missing = check_loopback_endpoint(self.base, "missing-model", timeout=5)
        self.assertTrue(missing["reachable"])
        self.assertFalse(missing["model_found"])
        self.assertIn("does not list missing-model", missing["message"])
        self.assertEqual(missing["suggestions"], [])
        self.assertTrue(missing["checked_at"])
        close = check_loopback_endpoint(self.base, "muse-glimmer-1.4", timeout=5)
        self.assertTrue(close["reachable"])
        self.assertFalse(close["model_found"])
        self.assertIn("muse-glimmer-1.5:latest", close["suggestions"])
        tag = check_loopback_endpoint(self.base, "muse-glimmer-1.5:q4", timeout=5)
        self.assertFalse(tag["model_found"])
        self.assertIn("muse-glimmer-1.5:latest", tag["suggestions"])
        no_model = check_loopback_endpoint(self.base, "", timeout=5)
        self.assertTrue(no_model["reachable"])
        self.assertFalse(no_model["model_checked"])
        self.assertIsNone(no_model["model_found"])
        from offgrid.local_endpoint import _model_suggestions
        self.assertEqual(_model_suggestions(["llama3:8b"], "llama3:70b"), [])
        self.assertEqual(
            _model_suggestions(["llama3:8b", "llama3.1:70b"], "llama3:70b"),
            ["llama3.1:70b"],
        )
        self.assertIn(
            "muse-glimmer-1.5:latest",
            _model_suggestions(["muse-glimmer-1.5:latest"], "muse-glimmer-1.5:q4"),
        )

    def test_check_endpoint_bounds_listed_model_count(self) -> None:
        entries = [{"id": "good-model"}, {"id": 17}, {"id": "  "}]
        entries.extend({"id": f"filler-{index}"} for index in range(300))
        self.server.model_entries = entries
        info = check_loopback_endpoint(self.base, "good-model", timeout=5)
        self.assertTrue(info["ok"])
        self.assertTrue(info["model_found"])
        self.assertLessEqual(info["model_count"], 200)
        self.assertIn("good-model", info["models"])
        self.assertNotIn("filler-299", info["models"])

    def test_check_endpoint_filters_unsafe_and_oversized_model_names(self) -> None:
        self.server.model_entries = [
            {"id": "good-model"},
            {"id": "x" * 500},
            {"id": "bad\x1b[31mmodel"},
            {"id": "two words"},
            {"id": "new\nline"},
            {"id": "good-model"},
        ]
        info = check_loopback_endpoint(self.base, "", timeout=5)
        self.assertTrue(info["ok"])
        self.assertTrue(info["reachable"])
        self.assertEqual(info["models"], ["good-model"])
        self.assertEqual(info["model_count"], 1)
        missing = check_loopback_endpoint(self.base, "bad-model", timeout=5)
        self.assertFalse(missing["model_found"])
        self.assertNotIn("x" * 500, missing["suggestions"])
        self.assertNotIn("bad\x1b[31mmodel", missing["suggestions"])

    def test_check_endpoint_reports_unreachable_and_rejects_non_loopback(self) -> None:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
        probe.close()
        info = check_loopback_endpoint(
            f"http://127.0.0.1:{free_port}/v1", "muse-glimmer-1.5", timeout=1
        )
        self.assertFalse(info["reachable"])
        self.assertFalse(info["model_found"])
        self.assertTrue(str(info["error"]))
        with self.assertRaises(LocalEndpointError):
            check_loopback_endpoint("http://192.168.1.50:11434/v1", "muse-glimmer-1.5")
        with self.assertRaises(LocalEndpointError):
            check_loopback_endpoint(self.base, "bad model")

    def test_localhost_is_resolved_once_and_pinned(self) -> None:
        port = self.server.server_address[1]
        resolved = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("127.0.0.1", port),
            )
        ]
        with mock.patch(
            "offgrid.local_endpoint.socket.getaddrinfo",
            side_effect=[resolved, AssertionError("unexpected second DNS lookup")],
        ) as lookup:
            provider = LoopbackEndpointProvider(
                f"http://localhost:{port}/v1", "muse-glimmer-1.5", request_timeout=5
            )
            completion = provider.chat(
                [mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})]
            )
        self.assertEqual(completion.text, "Hello world")
        lookup.assert_called_once()

    def test_cancelled_request_is_not_sent(self) -> None:
        provider = LoopbackEndpointProvider(self.base, "muse-glimmer-1.5", request_timeout=5)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(ProviderError) as caught:
            provider.chat(
                [mock.Mock(to_api=lambda: {"role": "user", "content": "hi"})],
                cancel_event=cancel,
            )
        self.assertIn("cancelled", str(caught.exception).lower())
        self.assertEqual(self.records, [])


class ControlCenterLocalEndpointTests(FollowupCase):
    def _enable(self, **overrides: object) -> dict:
        body = {
            "local_endpoint_enabled": True,
            "local_endpoint_url": "http://127.0.0.1:11434/v1/",
            "local_endpoint_model": "muse-glimmer-1.5",
        }
        body.update(overrides)
        status, data = _post(self.app, "/api/model/peer-settings", body)
        self.assertEqual(status, 200, data)
        return data

    def test_defaults_are_off_and_empty(self) -> None:
        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        status, data = _get(self.app, "/api/model/peers")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["local_endpoint_enabled"])
        self.assertEqual(data["local_endpoint_url"], "")
        self.assertEqual(data["local_endpoint_model"], "")
        self.assertEqual(data["active_route"], "embedded")
        self.assertFalse(data["local_endpoint"]["active"])
        self.assertFalse(settings_path.exists())
        limits = " ".join(data["local_endpoint"]["limits"]).lower()
        self.assertIn("loopback only", limits)
        self.assertIn("no api key", limits)
        self.assertIn("does not start, stop, download or guard", limits)
        self.assertIn("do not cover it", limits)

    def test_save_validate_and_status(self) -> None:
        data = self._enable()
        self.assertTrue(data["local_endpoint_enabled"])
        self.assertEqual(data["local_endpoint_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(data["local_endpoint_model"], "muse-glimmer-1.5")
        self.assertEqual(data["active_route"], "local_endpoint")
        self.assertEqual(data["local_endpoint_error"], "")
        description = data["description"].lower()
        self.assertIn("priority", description)
        self.assertIn("do not cover it", description)
        saved_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
        self.assertTrue(saved["local_endpoint_enabled"])
        self.assertEqual(saved["local_endpoint_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(saved["local_endpoint_model"], "muse-glimmer-1.5")

        status, data = _post(self.app, "/api/model/peer-settings", {"local_endpoint_enabled": False})
        self.assertEqual(status, 200, data)
        self.assertFalse(data["local_endpoint_enabled"])
        self.assertEqual(data["active_route"], "embedded")
        self.assertEqual(data["local_endpoint_url"], "http://127.0.0.1:11434/v1")

    def test_invalid_settings_are_refused(self) -> None:
        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        invalid = (
            {},
            {"unknown": 1},
            {"local_endpoint_enabled": "yes"},
            {"local_endpoint_enabled": True},
            {"local_endpoint_url": 5},
            {"local_endpoint_model": 5},
            {"local_endpoint_enabled": True, "local_endpoint_url": "http://127.0.0.1:11434/v1"},
            {"local_endpoint_enabled": True, "local_endpoint_model": "muse-glimmer-1.5"},
            {
                "local_endpoint_model": "muse-glimmer-1.5",
                "local_endpoint_url": "http://192.168.1.50:11434/v1",
            },
            {
                "local_endpoint_model": "muse-glimmer-1.5",
                "local_endpoint_url": "http://0.0.0.0:11434/v1",
            },
            {
                "local_endpoint_model": "muse-glimmer-1.5",
                "local_endpoint_url": "https://example.com/v1",
            },
            {
                "local_endpoint_model": "muse-glimmer-1.5",
                "local_endpoint_url": "http://user:pass@127.0.0.1:11434/v1",
            },
            {
                "local_endpoint_model": "muse-glimmer-1.5",
                "local_endpoint_url": "http://127.0.0.1:11434/v1?x=1",
            },
            {
                "local_endpoint_model": "muse-glimmer-1.5",
                "local_endpoint_url": "http://127.0.0.1:11434/api",
            },
            {
                "local_endpoint_url": "http://127.0.0.1:11434/v1",
                "local_endpoint_model": "bad model",
            },
            {
                "local_endpoint_url": "http://127.0.0.1:11434/v1",
                "local_endpoint_model": "bad\x00name",
            },
        )
        for body in invalid:
            with self.subTest(body=body):
                status, data = _post(self.app, "/api/model/peer-settings", body)
                self.assertEqual(status, 400, data)
        self.assertFalse(settings_path.exists())

    def test_chat_uses_loopback_provider_without_embedded_runtime(self) -> None:
        self._enable()
        with mock.patch.object(
            LoopbackEndpointProvider, "_request", return_value=ENVELOPE
        ) as request:
            status, data = _post(self.app, "/api/model/chat", {"prompt": "hello"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "loopback answer")
        self.assertEqual(data["source"]["kind"], "local_endpoint")
        self.assertEqual(data["source"]["name"], "muse-glimmer-1.5")
        self.assertEqual(data["source"]["endpoint_safe"], "http://127.0.0.1:11434/v1")
        self.assertIn("do not cover it", data["routing"]["note"])
        self.assertEqual(data["routing"]["mode"], "local_endpoint")
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.runtime.calls["provider"], 0)
        self.assertEqual(self.provider.calls, [])
        request.assert_called_once()
        payload = request.call_args.args[0]
        self.assertEqual(payload["model"], "muse-glimmer-1.5")

    def test_loopback_mode_takes_priority_over_peer_and_embedded(self) -> None:
        status, data = _post(
            self.app,
            "/api/model/peer-settings",
            {"allow_peer": True, "mode": "auto", "peer_name": "workshop"},
        )
        self.assertEqual(status, 200, data)
        data = self._enable()
        self.assertEqual(data["active_route"], "local_endpoint")
        self.assertTrue(data["allow_peer"])
        self.assertEqual(data["mode"], "auto")
        with mock.patch.object(
            LoopbackEndpointProvider, "_request", return_value=ENVELOPE
        ), mock.patch(
            "offgrid.peer_model.ModelRouter._http_peer_chat",
            side_effect=AssertionError("LAN peer must not be used in loopback mode"),
        ) as peer_chat:
            status, data = _post(self.app, "/api/model/chat", {"prompt": "hello"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["source"]["kind"], "local_endpoint")
        peer_chat.assert_not_called()
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.runtime.calls["provider"], 0)
        self.assertEqual(self.provider.calls, [])

    def test_endpoint_failure_does_not_fall_back(self) -> None:
        self._enable()
        with mock.patch.object(
            LoopbackEndpointProvider,
            "_request",
            side_effect=ProviderError("cannot reach the loopback model endpoint (refused)"),
        ), mock.patch(
            "offgrid.peer_model.ModelRouter._http_peer_chat",
            side_effect=AssertionError("LAN peer must not be used"),
        ):
            status, data = _post(self.app, "/api/model/chat", {"prompt": "hello"})
        self.assertEqual(status, 503, data)
        self.assertIn("cannot reach the loopback model endpoint", data["error"])
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.runtime.calls["provider"], 0)
        self.assertEqual(self.provider.calls, [])

    def test_streamed_chat_uses_loopback_provider(self) -> None:
        self._enable()

        def fake_stream(provider, payload, cancel_event, stream_callback):
            stream_callback("stream ")
            stream_callback("answer")
            return {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "stream answer"},
                        "finish_reason": "stop",
                    }
                ],
                "model": "muse-glimmer-1.5",
            }

        with mock.patch.object(
            LoopbackEndpointProvider, "_request_streaming", autospec=True, side_effect=fake_stream
        ):
            status, data = _post(
                self.app,
                "/api/model/chat/stream",
                {"prompt": "hello", "request_id": "local-stream-1"},
            )
            self.assertEqual(status, 200, data)
            deadline = time.time() + 3
            snapshot = data
            while time.time() < deadline:
                status, snapshot = _get(
                    self.app, "/api/model/chat/stream?request_id=local-stream-1"
                )
                self.assertEqual(status, 200, snapshot)
                if snapshot.get("done"):
                    break
                time.sleep(0.02)
        self.assertTrue(snapshot.get("done"), snapshot)
        self.assertEqual(snapshot.get("status"), "done")
        self.assertEqual(snapshot.get("content"), "stream answer")
        self.assertEqual(snapshot["source"]["kind"], "local_endpoint")
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.runtime.calls["provider"], 0)

    def test_invalid_saved_endpoint_fails_closed(self) -> None:
        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps(
                {
                    "local_endpoint_enabled": True,
                    "local_endpoint_url": "http://192.168.1.50:11434/v1",
                    "local_endpoint_model": "muse-glimmer-1.5",
                }
            ),
            encoding="utf-8",
        )
        status, data = _get(self.app, "/api/model/peers")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["local_endpoint_enabled"])
        self.assertEqual(data["active_route"], "local_endpoint")
        self.assertIn("loopback endpoint host", data["local_endpoint_error"])
        status, data = _post(self.app, "/api/model/chat", {"prompt": "hello"})
        self.assertEqual(status, 503, data)
        self.assertIn("loopback local-model endpoint", data["error"])
        for route, body in (
            ("/api/coding/workbench/hint", {"task": "why?"}),
            ("/api/coding/workbench/propose", {"task": "change it"}),
            ("/api/coding/run", {"task": "why?", "use_ai": True}),
        ):
            with self.subTest(route=route):
                status, data = _post(self.app, route, body)
                self.assertEqual(status, 503, data)
                self.assertIn("loopback local-model endpoint", data["error"])
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.runtime.calls["provider"], 0)
        self.assertEqual(self.provider.calls, [])

    def test_localhost_resolution_failure_is_reported_on_save_and_status(self) -> None:
        public = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("10.0.0.5", 11434),
            )
        ]
        with mock.patch(
            "offgrid.local_endpoint.socket.getaddrinfo", return_value=public
        ):
            status, data = _post(
                self.app,
                "/api/model/peer-settings",
                {
                    "local_endpoint_enabled": True,
                    "local_endpoint_url": "http://localhost:11434/v1",
                    "local_endpoint_model": "muse-glimmer-1.5",
                },
            )
        self.assertEqual(status, 400, data)
        self.assertIn("non-loopback", data["error"])

        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps(
                {
                    "local_endpoint_enabled": True,
                    "local_endpoint_url": "http://localhost:11434/v1",
                    "local_endpoint_model": "muse-glimmer-1.5",
                }
            ),
            encoding="utf-8",
        )
        clear_local_endpoint_status_cache()
        with mock.patch(
            "offgrid.local_endpoint.socket.getaddrinfo", return_value=public
        ):
            status, data = _get(self.app, "/api/model/peers")
        self.assertEqual(status, 200, data)
        self.assertIn("non-loopback", data["local_endpoint_error"])
        self.assertIn("needs attention", data["description"].lower())
        # A second status read uses the short cache and does not resolve again.
        with mock.patch(
            "offgrid.local_endpoint.socket.getaddrinfo", return_value=[]
        ) as resolver:
            status, cached = _get(self.app, "/api/model/peers")
        self.assertEqual(status, 200, cached)
        self.assertIn("non-loopback", cached["local_endpoint_error"])
        resolver.assert_not_called()
        clear_local_endpoint_status_cache()

    def test_config_error_cache_is_bounded_and_drops_expired_entries(self) -> None:
        from offgrid import control_local_model as local_model

        clear_local_endpoint_status_cache()
        self.addCleanup(clear_local_endpoint_status_cache)
        for index in range(local_model._CONFIG_ERROR_CACHE_LIMIT + 10):
            error = local_model.local_endpoint_config_error(
                {
                    "local_endpoint_enabled": True,
                    "local_endpoint_url": f"http://localhost:{70000 + index}/v1",
                    "local_endpoint_model": "",
                }
            )
            self.assertTrue(error)
        self.assertLessEqual(
            len(local_model._config_error_cache),
            local_model._CONFIG_ERROR_CACHE_LIMIT,
        )
        stale_key = ("http://localhost:1/v1", "")
        local_model._config_error_cache[stale_key] = (0.0, "expired")
        local_model.local_endpoint_config_error(
            {
                "local_endpoint_enabled": True,
                "local_endpoint_url": "http://localhost:70100/v1",
                "local_endpoint_model": "",
            }
        )
        self.assertNotIn(stale_key, local_model._config_error_cache)

    def test_endpoint_failures_and_source_changes_are_logged_redacted(self) -> None:
        status, data = _post(
            self.app,
            "/api/model/local-endpoint/check",
            {"local_endpoint_url": "http://192.168.1.50:11434/v1"},
        )
        self.assertEqual(status, 400, data)
        events = self.app._activity_log().recent(10)
        self.assertEqual(events[0]["kind"], "endpoint")
        self.assertEqual(events[0]["title"], "Loopback endpoint check failed")
        self.assertIn("loopback endpoint host", events[0]["detail"])

        failure = {
            "ok": True,
            "reachable": False,
            "endpoint_safe": "http://127.0.0.1:11434/v1",
            "model": "muse-glimmer-1.5",
            "model_checked": True,
            "model_found": False,
            "models": [],
            "model_count": 0,
            "suggestions": [],
            "message": "The loopback endpoint could not be checked.",
            "error": 'cannot reach the loopback endpoint; api_key = "supersecretvalue123"',
            "checked_at": "2026-12-21T12:00:00Z",
        }
        with mock.patch(
            "offgrid.control_local_model.check_loopback_endpoint", return_value=failure
        ):
            status, data = _post(
                self.app,
                "/api/model/local-endpoint/check",
                {
                    "local_endpoint_url": "http://127.0.0.1:11434/v1",
                    "local_endpoint_model": "muse-glimmer-1.5",
                },
            )
        self.assertEqual(status, 200, data)
        events = self.app._activity_log().recent(10)
        self.assertEqual(events[0]["kind"], "endpoint")
        self.assertEqual(events[0]["title"], "Loopback endpoint check failed")
        self.assertIn("cannot reach", events[0]["detail"])
        self.assertNotIn("supersecretvalue123", json.dumps(events))
        log_path = (
            self.root / ".offgrid" / "command-center" / "activity-log.json"
        )
        raw_log = log_path.read_text(encoding="utf-8")
        self.assertNotIn("supersecretvalue123", raw_log)
        self.assertIn("[redacted]", raw_log)

        data = self._enable()
        self.assertEqual(data["active_route"], "local_endpoint")
        events = self.app._activity_log().recent(10)
        self.assertEqual(events[0]["kind"], "endpoint")
        self.assertEqual(events[0]["title"], "Loopback endpoint enabled")
        self.assertIn("changed from embedded to loopback endpoint", events[0]["detail"])
        self.assertIn("muse-glimmer-1.5", events[0]["detail"])

        status, data = _post(
            self.app,
            "/api/model/peer-settings",
            {"local_endpoint_model": "muse-glimmer-1.6"},
        )
        self.assertEqual(status, 200, data)
        events = self.app._activity_log().recent(10)
        self.assertEqual(events[0]["title"], "Loopback endpoint settings changed")
        self.assertIn("stays loopback endpoint", events[0]["detail"])
        self.assertIn("muse-glimmer-1.6", events[0]["detail"])

        status, data = _post(
            self.app, "/api/model/peer-settings", {"local_endpoint_enabled": False}
        )
        self.assertEqual(status, 200, data)
        events = self.app._activity_log().recent(10)
        self.assertEqual(events[0]["title"], "Loopback endpoint disabled")
        self.assertIn("from loopback endpoint to embedded", events[0]["detail"])
        status, overview = _get(self.app, "/api/overview")
        self.assertEqual(status, 200, overview)
        endpoint_events = [
            item for item in overview["activity"] if item.get("kind") == "endpoint"
        ]
        self.assertTrue(endpoint_events)

        status, data = _post(
            self.app,
            "/api/model/peer-settings",
            {"allow_peer": True, "mode": "auto"},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["active_route"], "peer_router")
        events = self.app._activity_log().recent(10)
        self.assertEqual(events[0]["kind"], "endpoint")
        self.assertEqual(events[0]["title"], "Chat route changed")
        self.assertIn("changed from embedded to peer_router", events[0]["detail"])
        self.assertNotIn(
            "Loopback endpoint", events[0]["title"] + " " + events[0]["detail"]
        )

    def test_endpoint_check_route_validates_and_does_not_load_model(self) -> None:
        payload = {
            "ok": True,
            "reachable": True,
            "endpoint_safe": "http://127.0.0.1:11434/v1",
            "model": "muse-glimmer-1.5",
            "model_checked": True,
            "model_found": True,
            "models": ["muse-glimmer-1.5:latest"],
            "model_count": 1,
            "message": "The loopback endpoint answered and lists muse-glimmer-1.5.",
            "error": "",
        }
        with mock.patch(
            "offgrid.control_local_model.check_loopback_endpoint", return_value=payload
        ) as checker:
            status, data = _post(
                self.app,
                "/api/model/local-endpoint/check",
                {
                    "local_endpoint_url": "http://127.0.0.1:11434/v1",
                    "local_endpoint_model": "muse-glimmer-1.5",
                },
            )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["reachable"])
        self.assertTrue(data["model_found"])
        checker.assert_called_once_with(
            "http://127.0.0.1:11434/v1", "muse-glimmer-1.5", timeout=5.0
        )
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.runtime.calls["provider"], 0)
        self.assertEqual(self.provider.calls, [])
        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        self.assertFalse(settings_path.exists())

        invalid = (
            {},
            {"local_endpoint_url": ""},
            {"local_endpoint_url": 5},
            {"local_endpoint_url": "http://127.0.0.1:11434/v1", "extra": 1},
            {"local_endpoint_url": "http://127.0.0.1:11434/v1", "local_endpoint_model": 5},
            {"local_endpoint_url": "http://192.168.1.50:11434/v1"},
            {"local_endpoint_url": "http://127.0.0.1:11434/v1", "local_endpoint_model": "bad model"},
        )
        for body in invalid:
            with self.subTest(body=body):
                status, data = _post(self.app, "/api/model/local-endpoint/check", body)
                self.assertEqual(status, 400, data)
                self.assertTrue(data.get("error"))
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.provider.calls, [])

    def test_invalid_saved_endpoint_can_be_disabled(self) -> None:
        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps(
                {
                    "local_endpoint_enabled": True,
                    "local_endpoint_url": "http://192.168.1.50:11434/v1",
                    "local_endpoint_model": "muse-glimmer-1.5",
                }
            ),
            encoding="utf-8",
        )
        saved = json.dumps(
            {
                "local_endpoint_enabled": True,
                "local_endpoint_url": "http://192.168.1.50:11434/v1",
                "local_endpoint_model": "muse-glimmer-1.5",
            }
        )
        for body in (
            {"local_endpoint_enabled": False},
            {
                "local_endpoint_enabled": False,
                "local_endpoint_url": "http://192.168.1.50:11434/v1",
                "local_endpoint_model": "muse-glimmer-1.5",
            },
        ):
            with self.subTest(body=body):
                settings_path.write_text(saved, encoding="utf-8")
                status, data = _post(self.app, "/api/model/peer-settings", body)
                self.assertEqual(status, 200, data)
                self.assertFalse(data["local_endpoint_enabled"])
                self.assertEqual(data["active_route"], "embedded")

    def test_loopback_settings_backup_and_restore(self) -> None:
        self._enable()
        backup_path = Path(self.tmp.name) / "loopback-backup.ogcb"
        passphrase = "correct horse battery staple"
        create_backup(self.root, backup_path, passphrase)
        restored_root = Path(self.tmp.name) / "restored-workspace"
        restore_backup(backup_path, restored_root, passphrase)
        restored_file = (
            restored_root / ".offgrid" / "command-center" / "peer-settings.json"
        )
        self.assertTrue(restored_file.is_file())
        restored = json.loads(restored_file.read_text(encoding="utf-8"))
        self.assertTrue(restored["local_endpoint_enabled"])
        self.assertEqual(restored["local_endpoint_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(restored["local_endpoint_model"], "muse-glimmer-1.5")
        restored_app = self._make_app(
            root=restored_root,
            runtime=FakeRuntime(Path(self.tmp.name) / "restored-app"),
        )
        status, data = _get(restored_app, "/api/model/peers")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["local_endpoint_enabled"])
        self.assertEqual(data["active_route"], "local_endpoint")
        self.assertEqual(data["local_endpoint_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(data["local_endpoint_model"], "muse-glimmer-1.5")
        self.assertEqual(data["local_endpoint_error"], "")


class StreamingTransportTests(unittest.TestCase):
    def test_cancel_closes_streaming_response(self) -> None:
        read_started = threading.Event()
        released = threading.Event()
        exited = threading.Event()

        class SlowResponse:
            closed = False

            def __enter__(self) -> "SlowResponse":
                return self

            def __exit__(self, *exc_info: object) -> None:
                self.closed = True
                exited.set()

            def close(self) -> None:
                self.closed = True
                released.set()

            def getheader(self, name: str) -> str:
                return "text/event-stream"

            def readline(self) -> bytes:
                read_started.set()
                released.wait(3)
                return b""

        response = SlowResponse()
        cancel = threading.Event()

        def cancel_after_read() -> None:
            read_started.wait(2)
            cancel.set()

        watcher = threading.Thread(target=cancel_after_read, daemon=True)
        watcher.start()
        with self.assertRaises(ProviderError) as caught:
            stream_chat_completion(
                lambda: response,
                url="http://127.0.0.1:11434/v1/chat/completions",
                model="muse-glimmer-1.5",
                cancel_event=cancel,
                stream_callback=lambda chunk: None,
                max_response=1024,
                thread_name="test-stream",
            )
        self.assertIn("cancelled", str(caught.exception).lower())
        self.assertTrue(read_started.is_set())
        self.assertTrue(response.closed)
        self.assertTrue(exited.wait(1))

    def test_done_closes_streaming_response(self) -> None:
        released = threading.Event()
        exited = threading.Event()

        class DoneThenHoldResponse:
            closed = False
            lines = 0

            def __enter__(self) -> "DoneThenHoldResponse":
                return self

            def __exit__(self, *exc_info: object) -> None:
                self.closed = True
                exited.set()

            def close(self) -> None:
                self.closed = True
                released.set()

            def getheader(self, name: str) -> str:
                return "text/event-stream"

            def readline(self) -> bytes:
                self.lines += 1
                if self.lines == 1:
                    return b'data: {"choices":[{"delta":{"content":"hi"}}]}\n'
                if self.lines == 2:
                    return b"data: [DONE]\n"
                released.wait(3)
                return b""

        response = DoneThenHoldResponse()
        chunks = []
        result = stream_chat_completion(
            lambda: response,
            url="http://127.0.0.1:11434/v1/chat/completions",
            model="muse-glimmer-1.5",
            cancel_event=None,
            stream_callback=chunks.append,
            max_response=1024,
            thread_name="test-done",
        )
        self.assertEqual(chunks, ["hi"])
        self.assertEqual(result["choices"][0]["message"]["content"], "hi")
        self.assertTrue(response.closed)
        self.assertTrue(exited.wait(1))

    def test_provider_error_subclass_is_not_remapped(self) -> None:
        class CustomProviderError(ProviderError):
            pass

        def work() -> None:
            raise CustomProviderError("custom failure")

        with self.assertRaises(CustomProviderError):
            run_cancellable(
                work,
                threading.Event(),
                thread_name="test-error",
                error_mapper=lambda exc: ProviderError("mapped failure"),
            )


class LoopbackEndpointWebTests(unittest.TestCase):
    def test_page_exposes_loopback_endpoint_with_clear_external_limits(self) -> None:
        root = Path(__file__).resolve().parents[1]
        control_dir = root / "offgrid" / "web" / "control"
        index = (control_dir / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(
            r'<script src="\./([^"]+\.js)" defer></script>', index
        )
        script = "\n".join(
            (control_dir / name).read_text(encoding="utf-8") for name in scripts
        )
        for marker in (
            'id="peer-local-override"',
            'id="local-endpoint-form"',
            'id="local-endpoint-enabled"',
            'id="local-endpoint-url"',
            'id="local-endpoint-model"',
            'id="local-endpoint-status"',
            'id="local-endpoint-error"',
            'id="local-endpoint-check"',
            'id="local-endpoint-check-note"',
            'id="local-endpoint-use"',
            'id="local-endpoint-models-toggle"',
            'id="local-endpoint-models"',
            'id="control-route-value"',
            'id="control-route-note"',
            'id="local-endpoint-setup-unix"',
            'id="local-endpoint-setup-windows"',
            'id="local-endpoint-setup-pull"',
            'id="local-endpoint-copy-unix"',
            'id="local-endpoint-copy-windows"',
            'id="local-endpoint-copy-pull"',
            'id="local-endpoint-copy-note"',
            'id="chat-route-note"',
            "Loopback local-model endpoint (Ollama)",
            "Ollama setup steps",
            "muse-glimmer-1.5",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, index)
        for phrase in (
            "OLLAMA_HOST=127.0.0.1:11434 ollama serve",
            "ollama pull muse-glimmer-1.5",
            "$env:OLLAMA_HOST=\"127.0.0.1:11434\"; ollama serve",
            "Check endpoint",
            "Use this endpoint",
            "Show models",
            "Chat route",
            "Copy Linux/macOS server command",
            "Copy Windows server command",
            "Copy pull command",
            "second terminal",
        ):
            with self.subTest(ui_phrase=phrase):
                self.assertIn(phrase, index)
        flat = " ".join(index.split()).lower()
        for phrase in (
            "takes priority over the embedded model and the local-network machine",
            "does not fall back if it is down",
            "heavy-job power pause still applies",
            "no account, api key, cloud fallback or telemetry",
            "does not start, stop, download or guard this external server",
            "model proof and the live resource guard do not cover it",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, flat)
        self.assertIn("kind === \"local_endpoint\"", script)
        self.assertIn("external loopback endpoint model", script)
        self.assertIn("not covered by embedded guard or proof", script)
        self.assertIn("/api/model/local-endpoint/check", script)
        self.assertIn("updateChatRouteNote", script)
        self.assertIn("Loopback endpoint: ", script)
        self.assertIn("server command copied.", script)
        self.assertIn("Pull command copied.", script)
        self.assertIn("needs attention", script)
        self.assertIn("local_endpoint_error", script)
        self.assertIn("Model: loopback endpoint", script)
        self.assertIn("Last checked: ", script)
        self.assertIn("Show models", script)
        self.assertIn("Hide models", script)
        self.assertIn("useLocalEndpoint", script)
        self.assertIn("Close matches: ", script)
        self.assertIn("updateControlRouteCard", script)
        self.assertIn("Loopback endpoint (external)", script)
        self.assertNotIn("http://", script)
        self.assertIn("local_endpoint_enabled: true", script)
        self.assertIn("local_endpoint_url: url", script)
        self.assertIn("local_endpoint_model: model", script)


if __name__ == "__main__":
    unittest.main()
