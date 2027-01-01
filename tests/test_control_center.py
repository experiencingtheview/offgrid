"""Tests for the laptop Command Center HTTP backend."""

from __future__ import annotations

import copy
import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

from offgrid.control_center import (
    ControlCenterApp,
    ControlCenterServer,
    RequestError,
    make_server,
)
from offgrid.embedded_runtime import EmbeddedRuntimeError
from offgrid.learning_content import all_topics
from offgrid.learning_game import LearningError
from offgrid.models import Completion, Message
from offgrid.system_profile import SystemProfileError


class FakeProvider:
    def __init__(self, reply: Optional[Any] = None) -> None:
        self.calls: List[Any] = []
        self.reply = reply if reply is not None else Completion(text="local test reply")

    def chat(self, messages: Any, **kwargs: Any) -> Any:
        self.calls.append(list(messages))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class FakeRuntime:
    def __init__(self) -> None:
        self.calls: Dict[str, int] = {
            "status": 0,
            "provision": 0,
            "start": 0,
            "ensure_running": 0,
            "stop": 0,
            "provider": 0,
        }
        self.provider_calls: List[int] = []
        self.fail_start = False
        self.fail_chat = False
        self.fail_provision = False
        self.model_key = ""
        self.allow_download_value: Any = None
        self.fake_provider = FakeProvider()
        self.data: Dict[str, Any] = {
            "state": "not_provisioned",
            "runtime_found": False,
            "model_found": False,
            "model": "",
            "model_key": "",
            "model_file": "",
            "model_label": "",
            "models": [
                {
                    "key": "0.5b",
                    "label": "Small local model",
                    "gb": 0.4,
                    "fits_limits": True,
                    "limit_reasons": [],
                },
                {
                    "key": "3b",
                    "label": "Balanced local model",
                    "gb": 2.0,
                    "fits_limits": True,
                    "limit_reasons": [],
                },
            ],
            "endpoint": "",
            "owned": False,
            "on_demand": True,
            "limits": {},
            "message": "Missing local model. Nothing is downloaded by itself.",
            "needs_provision": True,
        }

    def status(self) -> Dict[str, Any]:
        self.calls["status"] += 1
        return copy.deepcopy(self.data)

    def provision(self, model_key: str, allow_download: bool = False, progress: Any = None) -> Dict[str, Any]:
        self.calls["provision"] += 1
        self.model_key = model_key
        self.allow_download_value = allow_download
        if self.fail_provision:
            raise EmbeddedRuntimeError("the local model could not be downloaded: test failure")
        if not allow_download:
            raise EmbeddedRuntimeError(
                "downloading the local model needs explicit permission"
            )
        if model_key not in ("0.5b", "3b"):
            raise EmbeddedRuntimeError("unknown local model 'x'; choose one of: 0.5b, 3b")
        self.data.update(
            {
                "state": "stopped",
                "runtime_found": True,
                "model_found": True,
                "model": f"{model_key}.gguf",
                "model_key": model_key,
                "model_file": f"{model_key}.gguf",
                "model_label": model_key,
                "needs_provision": False,
                "message": "the local model is ready and will start only when needed",
            }
        )
        return self.status()

    def ensure_running(self) -> Dict[str, Any]:
        self.calls["ensure_running"] += 1
        if self.fail_start:
            raise EmbeddedRuntimeError(
                "the independent local model is not installed yet; nothing was started"
            )
        if not self.data.get("model_found"):
            raise EmbeddedRuntimeError(
                "the independent local model is not installed yet; nothing was started"
            )
        self.data.update(
            {
                "state": "running",
                "endpoint": "http://127.0.0.1:8089/v1",
                "owned": True,
                "message": "the local model is running on this computer",
            }
        )
        return self.status()

    def start(self, wait_seconds: float = 1.0) -> Dict[str, Any]:
        self.calls["start"] += 1
        return self.ensure_running()

    def stop(self) -> Dict[str, Any]:
        self.calls["stop"] += 1
        self.data.update({"state": "stopped", "endpoint": "", "owned": False})
        return self.status()

    def provider(self) -> Any:
        self.calls["provider"] += 1
        self.provider_calls.append(1)
        if self.fail_chat:
            raise EmbeddedRuntimeError("the local model provider could not be created")
        return self.fake_provider


class BrokenLearning:
    def __init__(self) -> None:
        self.saved = False

    def profile(self) -> Dict[str, Any]:
        return {}

    def onboarding_questions(self) -> List[Dict[str, Any]]:
        return []

    def save_profile(self, answers: Dict[str, Any]) -> Dict[str, Any]:
        self.saved = True
        raise LearningError("the learning profile could not be saved")

    def plan(self, limit: int = 20) -> List[Dict[str, Any]]:
        return []

    def progress(self) -> Dict[str, Any]:
        return {"xp": 0, "level": 1}

    def active_lesson(self) -> None:
        return None

    def due_reviews(self, now: Any = None) -> List[Dict[str, Any]]:
        return []


def _post(app: ControlCenterApp, path: str, body: Dict[str, Any]) -> Any:
    return app.handle_post(path, body)


def _get(app: ControlCenterApp, path: str) -> Any:
    return app.handle_get(path)


def _onboarding_payload(app: ControlCenterApp, **overrides: Any) -> Dict[str, Any]:
    status, data = _get(app, "/api/onboarding")
    if status != 200:
        raise AssertionError((status, data))
    measured = data["measured"]
    ram = float(measured.get("ram_gb") or 0.5)
    disk = float(measured.get("disk_free_gb") or 0.5)
    ram_limit = max(0.1, min(0.5, ram * 0.5))
    disk_limit = max(0.1, min(0.5, disk * 0.5))
    model_limit = max(0.01, min(0.1, disk_limit))
    payload: Dict[str, Any] = {
        "limits": {
            "ram_limit_gb": ram_limit,
            "disk_limit_gb": disk_limit,
            "cpu_threads": 1,
            "vram_limit_gb": 0,
            "allow_gpu": False,
            "model_gb_max": model_limit,
            "on_demand_model": True,
        },
        "preferences": {
            "goals": ["coding", "homesteading"],
            "topics": ["coding-first-steps"],
            "custom_topics": ["Beekeeping basics"],
            "order_mode": "user",
            "order": ["survival-priorities", "coding-first-steps"],
            "order_ids": ["survival-priorities", "coding-first-steps"],
            "experience": "some",
            "session_minutes": 15,
            "style": "hands-on",
            "local_context": "small rural workshop with solar power",
        },
        "confirm": True,
    }
    payload["learning"] = copy.deepcopy(payload["preferences"])
    payload.update(overrides)
    return payload


def _complete_onboarding(app: ControlCenterApp, **overrides: Any) -> Dict[str, Any]:
    status, data = _post(app, "/api/onboarding", _onboarding_payload(app, **overrides))
    if status != 200:
        raise AssertionError((status, data))
    return data


def _correct_response(checkpoint: Dict[str, Any]) -> Any:
    step_type = checkpoint.get("type")
    if step_type in ("multiple_choice", "scenario_choice", "true_false"):
        return checkpoint.get("answer")
    if step_type == "order":
        return list(checkpoint.get("answer") or [])
    if step_type == "match":
        return [[pair.get("left"), pair.get("right")] for pair in (checkpoint.get("pairs") or [])]
    if step_type in ("sort", "build"):
        return list(checkpoint.get("answer") or [])
    if step_type in ("fill_blank", "code", "plan"):
        accept = [str(item) for item in (checkpoint.get("accept") or []) if str(item)]
        if accept:
            if step_type == "fill_blank":
                return accept[0]
            return "Safe plan with " + " ".join(accept) + " and checked details"
        return str(checkpoint.get("answer") or "safe answer")
    if step_type == "reflection":
        return "I will use this skill safely and check the result first."
    return "safe answer"


class TempAppCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-control-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runtime = FakeRuntime()
        self.app = self._make_app()

    def _make_app(self, **kwargs: Any) -> ControlCenterApp:
        return ControlCenterApp(self.root, runtime=kwargs.pop("runtime", self.runtime), **kwargs)


class ServerBasicsTests(unittest.TestCase):
    def test_loopback_only_host_and_port_validation(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="offgrid-control-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for bad in ("0.0.0.0", "192.168.1.20", "example.com", "", "::ffff:8.8.8.8"):
            with self.assertRaises(ValueError):
                ControlCenterServer(root, host=bad, port=0, runtime=FakeRuntime())
        for bad_port in (-1, 65536, "abc", True):
            with self.assertRaises(ValueError):
                ControlCenterServer(root, host="127.0.0.1", port=bad_port, runtime=FakeRuntime())
        server = make_server(root, host="127.0.0.1", port=0, runtime=FakeRuntime())
        try:
            self.assertIsInstance(server, ControlCenterServer)
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertGreater(server.server_address[1], 0)
            self.assertTrue(server.url.startswith("http://127.0.0.1:"))
            self.assertIs(server.app.runtime.__class__, FakeRuntime)
        finally:
            server.server_close()

    def test_localhost_alias_binds_loopback(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="offgrid-control-")
        self.addCleanup(tmp.cleanup)
        server = make_server(Path(tmp.name), host="localhost", port=0, runtime=FakeRuntime())
        try:
            self.assertEqual(server.host, "127.0.0.1")
            self.assertEqual(server.server_address[0], "127.0.0.1")
        finally:
            server.server_close()


class HttpProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-control-http-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runtime = FakeRuntime()
        self.app = ControlCenterApp(self.root, runtime=self.runtime)
        self.server = make_server(self.root, host="127.0.0.1", port=0, app=self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)

    def _stop(self) -> None:
        try:
            self.server.shutdown()
        finally:
            self.server.server_close()
            self.thread.join(timeout=3)

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        headers: Optional[Dict[str, str]] = None,
        raw_body: Optional[bytes] = None,
        timeout: float = 8.0,
    ) -> Any:
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=timeout)
        try:
            request_headers = dict(headers or {})
            payload: Optional[bytes]
            if raw_body is not None:
                payload = raw_body
            elif body is not None:
                payload = json.dumps(body).encode("utf-8")
                request_headers.setdefault("Content-Type", "application/json")
            else:
                payload = None
            connection.request(method, path, body=payload, headers=request_headers)
            response = connection.getresponse()
            data = response.read()
            return response.status, dict(response.getheaders()), data
        finally:
            connection.close()

    def json_call(self, method: str, path: str, body: Any = None, **kwargs: Any) -> Any:
        status, headers, data = self.call(method, path, body=body, **kwargs)
        parsed = None
        if data:
            try:
                parsed = json.loads(data.decode("utf-8"))
            except ValueError:
                parsed = None
        return status, headers, parsed

    def test_health_and_security_headers(self) -> None:
        status, headers, data = self.json_call("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["app"], "OffGrid Command Center")
        lowered = {key.lower(): value for key, value in headers.items()}
        self.assertEqual(lowered["x-content-type-options"], "nosniff")
        self.assertEqual(lowered["x-frame-options"], "DENY")
        self.assertEqual(lowered["referrer-policy"], "no-referrer")
        self.assertEqual(lowered["cache-control"], "no-store")
        self.assertIn("default-src 'self'", lowered["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", lowered["content-security-policy"])
        self.assertNotIn("access-control-allow-origin", lowered)

    def test_static_assets_and_unknown_paths(self) -> None:
        status, headers, body = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn(b"<title>OffGrid Command Center</title>", body)
        self.assertIn(b"./control.js", body)
        status, headers, body = self.call("GET", "/control.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers.get("Content-Type", ""))
        status, headers, body = self.call("GET", "/control.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers.get("Content-Type", ""))
        self.assertIn(b"/api/onboarding", body)
        asset_root = Path(__file__).resolve().parents[1] / "offgrid" / "web" / "assets" / "characters"
        for relative in (
            "scout/scout-master-fixed-eyes.webp",
            "scout/scout-teacher.webp",
            "pete/pistol-pete-portrait.webp",
        ):
            status, headers, body = self.call("GET", "/assets/characters/" + relative)
            self.assertEqual(status, 200, relative)
            self.assertEqual(headers.get("Content-Type"), "image/webp")
            self.assertEqual(body, (asset_root / relative).read_bytes())
        status, headers, body = self.call("HEAD", "/assets/characters/scout/scout-master-fixed-eyes.webp")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "image/webp")
        self.assertEqual(body, b"")
        self.assertGreater(int(headers.get("Content-Length", "0")), 1000)
        for path in (
            "/api/unknown",
            "/unknown.txt",
            "/../README.md",
            "/..%2foffgrid%2fcli.py",
            "/.hidden",
            "/assets/../README.md",
            "/assets/%2e%2e/README.md",
            "/assets/characters/../control/control.js",
            "/assets/characters/missing.webp",
        ):
            status, headers, data = self.json_call("GET", path)
            self.assertEqual(status, 404, path)
            self.assertFalse(data["ok"])
            self.assertIn("error", data)
            self.assertEqual(data["code"], 404)

    def test_static_head_has_no_body(self) -> None:
        status, headers, data = self.call("HEAD", "/")
        self.assertEqual(status, 200)
        self.assertEqual(data, b"")
        self.assertGreater(int(headers.get("Content-Length", "0")), 100)

    def test_early_rejections_deliver_json_with_unread_body(self) -> None:
        status, headers, body = self.call(
            "POST",
            "/api/model/start",
            raw_body=b'{"note":"wrong type"}',
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertIn(b'"ok":false', body)
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        status, headers, body = self.call(
            "POST",
            "/api/model/start",
            raw_body=b'{"note":"' + b"x" * 2048 + b'"}',
            headers={
                "Origin": "http://evil.example",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 403)
        self.assertIn(b'"ok":false', body)
        self.assertEqual(self.runtime.calls["ensure_running"], 0)

    def test_post_cross_origin_and_fetch_site_rejected(self) -> None:
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            body={},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertFalse(data["ok"])
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            body={},
            headers={"Origin": f"http://127.0.0.1:{self.server.port + 1}"},
        )
        self.assertEqual(status, 403)
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            body={},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            body={},
            headers={"Origin": f"http://127.0.0.1:{self.server.port}"},
        )
        # FakeRuntime has no installed model, so the request reaches the app and
        # returns its clean 503 rather than a CSRF error.
        self.assertEqual(status, 503)
        self.assertEqual(self.runtime.calls["ensure_running"], 1)

    def test_forged_host_and_origin_are_rejected_before_state_changes(self) -> None:
        _complete_onboarding(self.app)
        status, headers, before = self.json_call("GET", "/api/system")
        self.assertEqual(status, 200)
        forged_host = f"evil.example:{self.server.port}"
        status, headers, data = self.json_call(
            "GET", "/api/onboarding", headers={"Host": forged_host}
        )
        self.assertEqual(status, 403)
        self.assertFalse(data["ok"])
        self.assertNotIn("measured", data)
        status, headers, data = self.json_call("GET", "/health", headers={"Host": forged_host})
        self.assertEqual(status, 403)
        status, headers, data = self.json_call("GET", "/", headers={"Host": forged_host})
        self.assertEqual(status, 403)
        for bad_host in (
            f"0.0.0.0:{self.server.port}",
            f"192.168.1.20:{self.server.port}",
            f"127.0.0.1:{self.server.port + 1}",
            f"localhost:{self.server.port + 1}",
            "evil.example",
        ):
            status, headers, data = self.json_call("GET", "/api/onboarding", headers={"Host": bad_host})
            self.assertEqual(status, 403, bad_host)
        stop_calls = self.runtime.calls["stop"]
        status, headers, data = self.json_call(
            "POST",
            "/api/model/stop",
            body={},
            headers={"Host": forged_host, "Origin": f"http://{forged_host}"},
        )
        self.assertEqual(status, 403)
        self.assertFalse(data["ok"])
        self.assertEqual(self.runtime.calls["stop"], stop_calls)
        status, headers, data = self.json_call(
            "POST",
            "/api/system",
            body={"preferences": {"style": "puzzle"}},
            headers={"Host": forged_host, "Origin": f"http://{forged_host}"},
        )
        self.assertEqual(status, 403)
        status, headers, after = self.json_call("GET", "/api/system")
        self.assertEqual(after["preferences"]["style"], before["preferences"]["style"])

    def test_missing_host_header_is_rejected(self) -> None:
        sock = socket.create_connection(("127.0.0.1", self.server.port), timeout=5)
        try:
            sock.settimeout(5)
            sock.sendall(b"GET /api/onboarding HTTP/1.0\r\n\r\n")
            chunks: List[bytes] = []
            while True:
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    break
                if not chunk:
                    break
                chunks.append(chunk)
            raw = b"".join(chunks)
        finally:
            sock.close()
        self.assertTrue(raw.startswith(b"HTTP/1."), raw[:80])
        self.assertIn(b" 403 ", raw.split(b"\r\n", 1)[0])
        self.assertIn(b"Host", raw)
        self.assertNotIn(b"measured", raw)

    def test_loopback_hosts_and_matching_origins_are_accepted(self) -> None:
        port = self.server.port
        cases = [
            (f"localhost:{port}", f"http://localhost:{port}"),
            (f"127.0.0.1:{port}", f"http://127.0.0.1:{port}"),
            (f"[::1]:{port}", f"http://[::1]:{port}"),
        ]
        for host, origin in cases:
            status, headers, data = self.json_call(
                "POST",
                "/api/model/stop",
                body={},
                headers={"Host": host, "Origin": origin},
            )
            self.assertEqual(status, 200, (host, origin, data))
        status, headers, data = self.json_call(
            "GET", "/health", headers={"Host": "localhost"}
        )
        self.assertEqual(status, 200)

    def test_post_content_type_json_shape_and_size(self) -> None:
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            raw_body=b"{}",
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)
        self.assertFalse(data["ok"])
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            raw_body=b"{",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            raw_body=b"[]",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            raw_body=b"",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)
        status, headers, data = self.json_call(
            "POST",
            "/api/model/start",
            raw_body=b"{}",
            headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"},
        )
        self.assertEqual(status, 400)
        # Raw socket so an oversized Content-Length is rejected before body read.
        sock = socket.create_connection(("127.0.0.1", self.server.port), timeout=5)
        try:
            request = (
                "POST /api/model/start HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.server.port}\r\n"
                "Content-Type: application/json\r\n"
                "Content-Length: 1000001\r\n"
                "\r\n"
            )
            sock.sendall(request.encode("ascii"))
            raw = sock.recv(4096)
        finally:
            sock.close()
        self.assertTrue(raw.startswith(b"HTTP/1.1 413"), raw[:80])
        self.assertEqual(self.runtime.calls["ensure_running"], 0)

    def test_non_finite_and_oversized_numbers_are_rejected(self) -> None:
        for raw in (b'{"value": NaN}', b'{"value": Infinity}', b'{"value": -Infinity}'):
            status, headers, data = self.json_call(
                "POST",
                "/api/model/start",
                raw_body=raw,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 400, raw)
            self.assertFalse(data["ok"])
        for raw in (
            b'{"path": "notes/x.md", "offset": 1e999}',
            b'{"path": "notes/x.md", "offset": 1.5}',
            b'{"path": "notes/x.md", "offset": 999999999999999999999999999999999999}',
        ):
            status, headers, data = self.json_call(
                "POST",
                "/api/library/read",
                raw_body=raw,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 400, raw)
            self.assertFalse(data["ok"])
        self.assertEqual(self.runtime.calls["ensure_running"], 0)

    def test_methods_options_and_api_404(self) -> None:
        status, headers, data = self.json_call("POST", "/api/unknown", body={})
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        status, headers, data = self.json_call("PUT", "/api/model/start", body={})
        self.assertEqual(status, 405)
        self.assertFalse(data["ok"])
        self.assertIn("Allow", headers)
        status, headers, data = self.json_call("DELETE", "/api/model", body={})
        self.assertEqual(status, 405)
        status, headers, data = self.call("OPTIONS", "/api/model")
        self.assertEqual(status, 204)
        self.assertEqual(data, b"")
        lowered = {key.lower(): value for key, value in headers.items()}
        self.assertNotIn("access-control-allow-origin", lowered)

    def test_unexpected_error_returns_safe_500_without_secret(self) -> None:
        def boom() -> Dict[str, Any]:
            raise RuntimeError("boom Bearer SECRET_TOKEN_123 Traceback")

        original = self.app.learning.progress
        self.app.learning.progress = boom  # type: ignore[method-assign]
        try:
            status, headers, data = self.json_call("GET", "/api/learning")
        finally:
            self.app.learning.progress = original  # type: ignore[method-assign]
        self.assertEqual(status, 500)
        self.assertFalse(data["ok"])
        self.assertEqual(data["code"], 500)
        raw = json.dumps(data)
        self.assertNotIn("SECRET_TOKEN_123", raw)
        self.assertNotIn("Traceback", raw)
        self.assertNotIn("boom", raw)


class OnboardingAndSystemTests(TempAppCase):
    def test_first_run_overview_and_no_model_side_effects(self) -> None:
        status, onboarding = _get(self.app, "/api/onboarding")
        self.assertEqual(status, 200)
        self.assertTrue(onboarding["first_run"])
        self.assertIn("measured", onboarding)
        self.assertTrue(onboarding["questions"])
        self.assertTrue(onboarding["learning_questions"])
        self.assertEqual(
            [topic["id"] for topic in onboarding["topics"]],
            [topic["id"] for topic in all_topics()],
        )
        self.assertGreaterEqual(len(onboarding["domains"]), 20)
        self.assertEqual({row["key"] for row in onboarding["models"]}, {"0.5b", "3b"})
        status, overview = _get(self.app, "/api/overview")
        self.assertEqual(status, 200)
        self.assertTrue(overview["first_run"])
        self.assertIn("system", overview)
        self.assertIn("learning", overview)
        self.assertIn("security_summary", overview)
        self.assertIn("sections", overview)
        self.assertIn("runtime", overview)
        status, system = _get(self.app, "/api/system")
        self.assertEqual(status, 200)
        self.assertTrue(system["first_run"])
        status, model = _get(self.app, "/api/model")
        self.assertEqual(status, 200)
        self.assertEqual(model["state"], "not_provisioned")
        self.assertEqual(model["catalog"], model["models"])
        self.assertEqual(model["ok"], True)
        for key in ("provision", "start", "ensure_running", "stop", "provider"):
            self.assertEqual(self.runtime.calls[key], 0, key)
        self.assertEqual(self.runtime.fake_provider.calls, [])
        self.assertEqual(self.runtime.provider_calls, [])
        self.assertFalse((self.root / ".offgrid" / "command-center" / "profile.json").exists())

    def test_onboarding_validation_rejects_bad_input_without_partial_state(self) -> None:
        base = _onboarding_payload(self.app)
        no_confirm = copy.deepcopy(base)
        no_confirm.pop("confirm")
        status, data = _post(self.app, "/api/onboarding", no_confirm)
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        self.assertTrue(_get(self.app, "/api/onboarding")[1]["first_run"])

        bad_limits = copy.deepcopy(base)
        bad_limits["limits"]["ram_limit_gb"] = 0
        status, data = _post(self.app, "/api/onboarding", bad_limits)
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

        unknown_limit = copy.deepcopy(base)
        unknown_limit["limits"]["watts"] = 5
        status, data = _post(self.app, "/api/onboarding", unknown_limit)
        self.assertEqual(status, 400)

        too_much_ram = copy.deepcopy(base)
        measured_ram = float(_get(self.app, "/api/onboarding")[1]["measured"].get("ram_gb") or 0)
        if measured_ram > 0:
            too_much_ram["limits"]["ram_limit_gb"] = measured_ram + 100
            status, data = _post(self.app, "/api/onboarding", too_much_ram)
            self.assertEqual(status, 400)

        bad_goal = copy.deepcopy(base)
        bad_goal["preferences"]["goals"] = ["not-a-goal"]
        status, data = _post(self.app, "/api/onboarding", bad_goal)
        self.assertEqual(status, 400)

        bad_style = copy.deepcopy(base)
        bad_style["learning"]["style"] = "telepathy"
        status, data = _post(self.app, "/api/onboarding", bad_style)
        self.assertEqual(status, 400)

        unknown_top = copy.deepcopy(base)
        unknown_top["extra"] = True
        status, data = _post(self.app, "/api/onboarding", unknown_top)
        self.assertEqual(status, 400)
        self.assertTrue(_get(self.app, "/api/onboarding")[1]["first_run"])
        self.assertFalse((self.root / ".offgrid" / "command-center" / "profile.json").exists())

    def test_onboarding_saves_limits_and_learning_profile_then_first_run_false(self) -> None:
        result = _complete_onboarding(self.app)
        self.assertTrue(result["ok"])
        self.assertFalse(result["first_run"])
        profile = result["profile"]
        self.assertTrue(profile["completed"])
        self.assertGreater(profile["limits"]["ram_limit_gb"], 0)
        self.assertTrue(profile["limits"]["on_demand_model"])
        self.assertEqual(profile["preferences"]["goals"], ["coding", "homesteading"])
        self.assertEqual(profile["preferences"]["experience"], "some")
        self.assertEqual(profile["preferences"]["style"], "hands-on")
        self.assertEqual(profile["preferences"]["order_mode"], "user")
        self.assertIn("survival-priorities", profile["preferences"]["order"])
        learning_profile = result["learning_profile"]
        self.assertEqual(learning_profile["experience"], "some")
        self.assertEqual(learning_profile["style"], "hands-on")
        self.assertEqual(
            learning_profile["ordered_topic_ids"],
            ["survival-priorities", "coding-first-steps"],
        )
        self.assertTrue(any(topic["title"] == "Beekeeping basics" for topic in learning_profile["custom_topics"]))
        status, onboarding = _get(self.app, "/api/onboarding")
        self.assertEqual(status, 200)
        self.assertFalse(onboarding["first_run"])
        self.assertIn("Beekeeping basics", onboarding["profile"]["preferences"]["custom_topics"])
        status, overview = _get(self.app, "/api/overview")
        self.assertFalse(overview["first_run"])
        self.assertGreaterEqual(overview["learning"]["xp"], 0)
        self.assertEqual(overview["profile"]["preferences"]["experience"], "some")
        self.assertEqual(overview["learning"]["plan"][0]["topic_id"], "survival-priorities")
        self.assertTrue(any(row["title"] == "Beekeeping basics" for row in overview["learning"]["plan"]))
        for key in ("provision", "start", "ensure_running", "stop", "provider"):
            self.assertEqual(self.runtime.calls[key], 0, key)

    def test_onboarding_accepts_default_not_sure_goal_in_both_setup_paths(self) -> None:
        payload = _onboarding_payload(self.app)
        payload["preferences"]["goals"] = ["not_sure"]
        payload["learning"]["goals"] = ["not_sure"]
        status, data = _post(self.app, "/api/onboarding", payload)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["learning_profile"]["goals"], ["not_sure"])
        self.assertEqual(data["profile"]["preferences"]["goals"], ["not_sure"])
        status, onboarding = _get(self.app, "/api/onboarding")
        self.assertEqual(onboarding["profile"]["preferences"]["goals"], ["not_sure"])
        status, data = _post(
            self.app, "/api/system", {"preferences": {"goals": ["not_sure"]}}
        )
        self.assertEqual(status, 200, data)
        status, learning = _get(self.app, "/api/learning")
        self.assertEqual(learning["profile"]["goals"], ["not_sure"])
        status, onboarding = _get(self.app, "/api/onboarding")
        self.assertEqual(onboarding["profile"]["preferences"]["goals"], ["not_sure"])
        options = _get(self.app, "/api/learning")[1]["quick_start_options"]
        self.assertIn("not_sure", [item["id"] for item in options])

    def test_onboarding_accepts_ui_local_fields_and_reopen_updates_them(self) -> None:
        payload = _onboarding_payload(self.app)
        local_fields = {"region": "Kenya", "units": "metric", "emergency_number": "112"}
        # Old UI shape: local fields inside preferences as well as learning.
        payload["preferences"].update(local_fields)
        payload["learning"].update(local_fields)
        status, data = _post(self.app, "/api/onboarding", payload)
        self.assertEqual(status, 200, data)
        self.assertFalse(data["first_run"])
        self.assertEqual(data["profile"]["preferences"]["region"], "Kenya")
        self.assertEqual(data["learning_profile"]["emergency_number"], "112")
        status, onboarding = _get(self.app, "/api/onboarding")
        self.assertEqual(status, 200)
        self.assertEqual(onboarding["profile"]["preferences"]["region"], "Kenya")
        self.assertEqual(onboarding["profile"]["preferences"]["units"], "metric")
        self.assertEqual(onboarding["profile"]["preferences"]["emergency_number"], "112")
        # Reopened Guided setup saves local fields through /api/system too.
        status, data = _post(
            self.app,
            "/api/system",
            {"preferences": {"region": "Uganda", "units": "imperial", "emergency_number": "999"}},
        )
        self.assertEqual(status, 200, data)
        status, learning = _get(self.app, "/api/learning")
        self.assertEqual(status, 200)
        self.assertEqual(learning["profile"]["region"], "Uganda")
        self.assertEqual(learning["profile"]["units"], "imperial")
        self.assertEqual(learning["profile"]["emergency_number"], "999")
        status, onboarding = _get(self.app, "/api/onboarding")
        self.assertEqual(onboarding["profile"]["preferences"]["region"], "Uganda")
        status, data = _post(
            self.app,
            "/api/system",
            {"preferences": {"region": "Make a bomb", "units": "metric"}},
        )
        self.assertEqual(status, 400, data)
        status, learning = _get(self.app, "/api/learning")
        self.assertEqual(learning["profile"]["region"], "Uganda")

    def test_onboarding_rolls_back_system_profile_if_learning_save_fails(self) -> None:
        broken = BrokenLearning()
        app = ControlCenterApp(self.root, runtime=FakeRuntime(), learning=broken)
        payload = _onboarding_payload(app)
        status, data = _post(app, "/api/onboarding", payload)
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        self.assertIn("learning profile", data["error"])
        self.assertFalse((self.root / ".offgrid" / "command-center" / "profile.json").exists())
        status, onboarding = _get(app, "/api/onboarding")
        self.assertTrue(onboarding["first_run"])

    def test_system_get_and_update(self) -> None:
        _complete_onboarding(self.app)
        status, system = _get(self.app, "/api/system")
        self.assertEqual(status, 200)
        self.assertFalse(system["first_run"])
        self.assertEqual(system["preferences"]["experience"], "some")
        new_limits = copy.deepcopy(system["limits"])
        new_limits["cpu_threads"] = 1
        new_limits["on_demand_model"] = True
        status, data = _post(
            self.app,
            "/api/system",
            {
                "limits": new_limits,
                "preferences": {
                    "goals": ["agriculture"],
                    "order_mode": "recommended",
                    "experience": "experienced",
                    "style": "hands-on",
                    "session_minutes": 15,
                },
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["profile"]["preferences"]["experience"], "experienced")
        self.assertEqual(data["profile"]["preferences"]["order_mode"], "recommended")
        self.assertEqual(data["limits"]["cpu_threads"], 1)
        self.assertIn("system", data)
        status, data = _post(self.app, "/api/system", {"limits": {"ram_limit_gb": 0}})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/system", {"unknown": 1})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/system", {})
        self.assertEqual(status, 400)

    def test_system_update_before_onboarding_returns_conflict(self) -> None:
        status, system = _get(self.app, "/api/system")
        limits = copy.deepcopy(system["limits"])
        status, data = _post(self.app, "/api/system", {"limits": limits})
        self.assertEqual(status, 409)
        self.assertFalse(data["ok"])
        self.assertIn("first-run", data["error"].lower())


class PreferenceSyncTests(TempAppCase):
    def setUp(self) -> None:
        super().setUp()
        _complete_onboarding(self.app)

    def test_learning_profile_and_custom_topic_sync_to_system_and_overview(self) -> None:
        status, data = _post(self.app, "/api/learning/profile", {"goals": ["electrical"]})
        self.assertEqual(status, 200, data)
        status, system = _get(self.app, "/api/system")
        self.assertEqual(status, 200)
        self.assertEqual(system["preferences"]["goals"], ["electrical"])
        status, overview = _get(self.app, "/api/overview")
        self.assertEqual(overview["profile"]["preferences"]["goals"], ["electrical"])
        self.assertEqual(overview["system"]["preferences"]["goals"], ["electrical"])
        on_disk = json.loads(
            (self.root / ".offgrid" / "command-center" / "profile.json").read_text(encoding="utf-8")
        )
        self.assertEqual(on_disk["preferences"]["goals"], ["electrical"])

        status, topic = _post(
            self.app,
            "/api/learning/topics",
            {"title": "Welding safety", "description": "shop basics", "domain": "mechanical"},
        )
        self.assertEqual(status, 200, topic)
        for path in ("/api/system", "/api/overview", "/api/onboarding"):
            status, payload = _get(self.app, path)
            self.assertEqual(status, 200, path)
            custom = payload["profile"]["preferences"]["custom_topics"]
            self.assertIn("Welding safety", custom, path)
        on_disk = json.loads(
            (self.root / ".offgrid" / "command-center" / "profile.json").read_text(encoding="utf-8")
        )
        self.assertIn("Welding safety", on_disk["preferences"]["custom_topics"])

    def test_learning_order_syncs_to_system(self) -> None:
        status, data = _post(
            self.app, "/api/learning/order", {"order": ["water-purification", "survival-priorities"]}
        )
        self.assertEqual(status, 200, data)
        status, system = _get(self.app, "/api/system")
        self.assertEqual(system["preferences"]["order_mode"], "user")
        self.assertEqual(
            system["preferences"]["order"], ["water-purification", "survival-priorities"]
        )
        on_disk = json.loads(
            (self.root / ".offgrid" / "command-center" / "profile.json").read_text(encoding="utf-8")
        )
        self.assertEqual(on_disk["preferences"]["order"], "user")

    def test_system_preferences_update_syncs_to_learning(self) -> None:
        status, data = _post(
            self.app,
            "/api/system",
            {
                "preferences": {
                    "goals": ["agriculture"],
                    "topics": ["water-purification"],
                    "experience": "beginner",
                    "style": "story",
                    "session_minutes": 25,
                    "local_context": "urban balcony",
                }
            },
        )
        self.assertEqual(status, 200, data)
        status, learning = _get(self.app, "/api/learning")
        profile = learning["profile"]
        self.assertEqual(profile["goals"], ["agriculture"])
        self.assertIn("water-purification", profile["topics"])
        self.assertEqual(profile["experience"], "beginner")
        self.assertEqual(profile["style"], "story")
        self.assertEqual(profile["session_minutes"], 25)
        self.assertEqual(profile["local_context"], "urban balcony")
        status, system = _get(self.app, "/api/system")
        self.assertEqual(system["preferences"]["goals"], ["agriculture"])
        self.assertEqual(system["preferences"]["style"], "story")
        self.assertEqual(system["preferences"]["session_minutes"], 25)

    def test_sync_failure_rolls_back_learning_profile_change(self) -> None:
        before = self.app.learning.profile()
        with mock.patch.object(
            self.app.profiles, "update", side_effect=SystemProfileError("sync failed")
        ):
            status, data = _post(self.app, "/api/learning/profile", {"goals": ["electrical"]})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        after = self.app.learning.profile()
        self.assertEqual(after["goals"], before["goals"])
        status, system = _get(self.app, "/api/system")
        self.assertNotEqual(system["preferences"]["goals"], ["electrical"])


class ModelRouteTests(TempAppCase):
    def test_provision_requires_explicit_permission(self) -> None:
        status, data = _post(self.app, "/api/model/provision", {"model_key": "0.5b"})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        status, data = _post(
            self.app, "/api/model/provision", {"model_key": "0.5b", "allow_download": "yes"}
        )
        self.assertEqual(status, 400)
        status, data = _post(
            self.app, "/api/model/provision", {"model_key": "0.5b", "allow_download": False}
        )
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/model/provision", {})
        self.assertEqual(status, 400)
        self.assertEqual(self.runtime.calls["provision"], 0)
        status, data = _post(
            self.app, "/api/model/provision", {"model_key": "0.5b", "allow_download": True}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(self.runtime.calls["provision"], 1)
        self.assertEqual(self.runtime.model_key, "0.5b")
        self.assertIs(self.runtime.allow_download_value, True)
        self.assertEqual(data["state"], "stopped")
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        status, data = _post(
            self.app, "/api/model/provision", {"model_key": "9b", "allow_download": True}
        )
        self.assertEqual(status, 400)
        self.runtime.fail_provision = True
        status, data = _post(
            self.app, "/api/model/provision", {"model_key": "3b", "allow_download": True}
        )
        self.assertEqual(status, 503)
        self.assertFalse(data["ok"])

    def test_start_stop_chat_and_errors(self) -> None:
        # Missing model is a clean 503 with no download attempt.
        status, data = _post(self.app, "/api/model/start", {})
        self.assertEqual(status, 503)
        self.assertFalse(data["ok"])
        self.assertEqual(self.runtime.calls["provision"], 0)
        _post(self.app, "/api/model/provision", {"model_key": "0.5b", "allow_download": True})
        status, data = _post(self.app, "/api/model/start", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["state"], "running")
        # One failed ensure while unprovisioned, then one successful start.
        self.assertEqual(self.runtime.calls["ensure_running"], 2)
        status, data = _post(self.app, "/api/model/stop", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["state"], "stopped")
        self.assertEqual(self.runtime.calls["stop"], 1)
        status, data = _post(self.app, "/api/model/start", {"unexpected": 1})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/model/chat", {"prompt": "hello local model"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "local test reply")
        self.assertIn("runtime", data)
        self.assertEqual(self.runtime.calls["ensure_running"], 3)
        self.assertEqual(self.runtime.calls["provider"], 1)
        self.assertEqual(len(self.runtime.fake_provider.calls), 1)
        sent = self.runtime.fake_provider.calls[0]
        self.assertTrue(all(isinstance(item, Message) for item in sent))
        self.assertEqual(sent[-1].content, "hello local model")
        status, data = _post(
            self.app,
            "/api/model/chat",
            {"messages": [{"role": "user", "content": "follow up"}]},
        )
        self.assertEqual(status, 200)
        status, data = _post(self.app, "/api/model/chat", {})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/model/chat", {"prompt": ""})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/model/chat", {"prompt": "x", "tools": []})
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/model/chat",
            {"messages": [{"role": "hacker", "content": "hi"}]},
        )
        self.assertEqual(status, 400)
        self.runtime.fail_start = True
        status, data = _post(self.app, "/api/model/chat", {"prompt": "second"})
        self.assertEqual(status, 503)
        self.assertFalse(data["ok"])

    def test_provider_factory_injection_and_provider_error(self) -> None:
        provider = FakeProvider(reply=Completion(text="from factory"))
        app = ControlCenterApp(
            self.root,
            runtime=self.runtime,
            provider_factory=lambda runtime: provider,
        )
        _post(app, "/api/model/provision", {"model_key": "0.5b", "allow_download": True})
        status, data = _post(app, "/api/model/chat", {"prompt": "hi"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "from factory")
        self.assertEqual(len(provider.calls), 1)
        provider.reply = RuntimeError("provider failure with Bearer SECRET_ABC")
        status, data = _post(app, "/api/model/chat", {"prompt": "hi again"})
        self.assertEqual(status, 503)
        self.assertNotIn("SECRET_ABC", json.dumps(data))

    def test_provider_factory_works_with_static_test_runtime(self) -> None:
        class StaticRuntime:
            def __init__(self) -> None:
                self.calls: List[str] = []

            def status(self) -> Dict[str, Any]:
                self.calls.append("status")
                return {"state": "not_provisioned", "models": []}

            def stop(self) -> Dict[str, Any]:
                self.calls.append("stop")
                return {"state": "stopped", "models": []}

        static = StaticRuntime()
        provider = FakeProvider(reply=Completion(text="static runtime reply"))
        app = ControlCenterApp(
            self.root,
            runtime=static,
            provider_factory=lambda: provider,
        )
        status, data = _post(app, "/api/model/chat", {"prompt": "hello"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "static runtime reply")
        self.assertEqual(static.calls, ["status"])
        self.assertEqual(len(provider.calls), 1)


class LearningRouteTests(TempAppCase):
    def setUp(self) -> None:
        super().setUp()
        _complete_onboarding(self.app)

    def test_learning_profile_topics_order_and_plan(self) -> None:
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200)
        self.assertEqual(data["plan"][0]["topic_id"], "survival-priorities")
        self.assertTrue(data["plan"][0]["due"] in (True, False))
        self.assertIn("due_reviews", data["progress"])
        self.assertTrue(data["onboarding_questions"])
        self.assertTrue(data["domains"])
        self.assertTrue(data["topics"])
        status, data = _post(
            self.app,
            "/api/learning/topics",
            {"title": "Solar water pumping", "description": "pump water from a well", "domain": "energy"},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        topic_id = data["topic"]["id"]
        status, data = _post(self.app, "/api/learning/order", {"order": [topic_id, "survival-priorities"]})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["profile"]["order_mode"], "user")
        self.assertEqual(data["profile"]["ordered_topic_ids"][0], topic_id)
        self.assertEqual(data["plan"][0]["topic_id"], topic_id)
        status, data = _post(self.app, "/api/learning/order", {"order": ["missing-topic"]})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/order", {"order": "not-a-list"})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/topics", {"title": ""})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/profile", {"goals": ["electrical"], "style": "puzzle"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["profile"]["goals"], ["electrical"])
        self.assertEqual(data["profile"]["style"], "puzzle")
        status, data = _post(self.app, "/api/learning/profile", {"unknown": 1})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/profile", {"experience": "wizard"})
        self.assertEqual(status, 400)
        status, data = _get(self.app, "/api/learning/progress")
        self.assertEqual(status, 200)
        self.assertEqual(data["progress"]["xp"], 0)
        self.assertIn("due_reviews", data["progress"])
        status, data = _get(self.app, "/api/learning/export")
        self.assertEqual(status, 200)
        self.assertIn("profile", data)
        self.assertIn("progress", data)
        self.assertEqual(self.runtime.calls["ensure_running"], 0)

    def test_offline_lesson_flow_retry_completion_export_reset_delete(self) -> None:
        status, active_data = _get(self.app, "/api/learning")
        status, data = _post(self.app, "/api/learning/start", {"topic_id": "coding-first-steps", "use_ai": False})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["source_kind"], "offline-fallback")
        self.assertTrue(data["steps"])
        self.assertIn("progress", data)
        lesson_id = data["lesson_id"]
        checkpoints = list(data["steps"]) + [data["final_challenge"]]
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        self.assertEqual(self.runtime.calls["provider"], 0)
        # First checkpoint: wrong answer, then correct answer, then duplicate.
        first = checkpoints[0]
        status, result = _post(
            self.app,
            "/api/learning/answer",
            {"lesson_id": lesson_id, "step_index": 0, "response": "___definitely_wrong___"},
        )
        self.assertEqual(status, 200, result)
        self.assertTrue(result["ok"])
        self.assertFalse(result["correct"])
        self.assertTrue(result["hint"])
        status, result = _post(
            self.app,
            "/api/learning/answer",
            {"lesson_id": lesson_id, "step_index": 0, "response": _correct_response(first)},
        )
        self.assertEqual(status, 200, result)
        self.assertTrue(result["correct"])
        self.assertEqual(result["next_step"], 1)
        status, duplicate = _post(
            self.app,
            "/api/learning/answer",
            {"lesson_id": lesson_id, "step_index": 0, "response": _correct_response(first)},
        )
        self.assertEqual(status, 200)
        self.assertTrue(duplicate["duplicate"])
        for index in range(1, len(checkpoints)):
            checkpoint = checkpoints[index]
            status, result = _post(
                self.app,
                "/api/learning/answer",
                {"step_index": index, "response": _correct_response(checkpoint)},
            )
            self.assertEqual(status, 200, (index, result))
            self.assertTrue(result["correct"], (index, result))
            self.assertIsNotNone(result.get("progress"))
            if index == len(checkpoints) - 1:
                self.assertTrue(result["completed"])
        self.assertGreater(result["progress"]["xp"], 0)
        self.assertGreater(result["progress"]["streak_days"], 0)
        self.assertGreater(result["progress"]["topics"]["coding-first-steps"]["mastery"], 0)
        self.assertTrue(result["progress"]["topics"]["coding-first-steps"]["next_review"])
        status, exported = _get(self.app, "/api/learning/export")
        self.assertEqual(status, 200)
        self.assertEqual(len(exported["history"]), 1)
        self.assertEqual(exported["history"][0]["topic_id"], "coding-first-steps")
        # Reset keeps profile and custom topics.
        status, data = _post(self.app, "/api/learning/reset", {})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/reset", {"confirm": True})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["progress"]["xp"], 0)
        self.assertEqual(data["progress"]["completed_lessons"], 0)
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(data["progress"]["xp"], 0)
        self.assertTrue(any(t["title"] == "Beekeeping basics" for t in data["profile"]["custom_topics"]))
        # An answer without an active lesson is a clean 409.
        status, data = _post(self.app, "/api/learning/answer", {"step_index": 0, "response": "x"})
        self.assertEqual(status, 409)
        self.assertFalse(data["ok"])
        # Delete removes everything after explicit confirm.
        status, data = _post(self.app, "/api/learning/delete", {})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/delete", {"confirm": True})
        self.assertEqual(status, 200, data)
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(data["progress"]["xp"], 0)
        self.assertEqual(data["profile"].get("custom_topics") or [], [])
        self.assertFalse(any(t["title"] == "Beekeeping basics" for t in data["topics"]))

    def test_ai_start_falls_back_then_uses_provider(self) -> None:
        self.runtime.fail_start = True
        status, data = _post(
            self.app, "/api/learning/start", {"topic_id": "water-purification", "use_ai": True}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertIn("ai_note", data)
        self.assertIn("offline", data["generation_note"].lower())
        self.assertEqual(self.runtime.calls["ensure_running"], 1)
        self.assertEqual(self.runtime.calls["provider"], 0)
        # Model ready but returns non-JSON: LearningGame falls back safely after asking it.
        self.runtime.fail_start = False
        self.runtime.data["model_found"] = True
        self.runtime.data["runtime_found"] = True
        status, data = _post(
            self.app, "/api/learning/start", {"topic_id": "water-purification", "use_ai": True}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(self.runtime.calls["ensure_running"], 2)
        self.assertGreaterEqual(len(self.runtime.fake_provider.calls), 1)
        self.assertIn(data["source_kind"], ("ai-local", "offline-fallback"))
        # Invalid topic and invalid use_ai.
        status, data = _post(self.app, "/api/learning/start", {"topic_id": "no-such-topic"})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/start", {"use_ai": "yes"})
        self.assertEqual(status, 400)

    def test_answer_validation_and_unknown_lesson(self) -> None:
        status, data = _post(self.app, "/api/learning/start", {})
        self.assertEqual(status, 200, data)
        lesson_id = data["lesson_id"]
        status, data = _post(
            self.app, "/api/learning/answer", {"lesson_id": lesson_id, "step_index": 0}
        )
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/learning/answer",
            {"lesson_id": lesson_id, "step_index": 99, "response": "x"},
        )
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/learning/answer",
            {"lesson_id": "lesson-not-active", "step_index": 0, "response": "x"},
        )
        self.assertEqual(status, 409)
        status, data = _post(
            self.app,
            "/api/learning/answer",
            {"lesson_id": lesson_id, "step_index": True, "response": "x"},
        )
        self.assertEqual(status, 400)


class SecurityAndDroneRouteTests(TempAppCase):
    def test_security_review_events_redaction_and_ack(self) -> None:
        status, data = _get(self.app, "/api/security")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("review", data)
        self.assertIn("status", data)
        self.assertIsInstance(data["checklist"], list)
        self.assertEqual(data["events"], [])
        self.assertIn("summary", data)
        status, data = _post(
            self.app,
            "/api/security/events",
            {
                "kind": "note",
                "title": "Found a token Bearer SECRET_TOKEN_ABC",
                "detail": "password=hunter2 and api_key=abcdef123456",
                "severity": "high",
            },
        )
        self.assertEqual(status, 200, data)
        event = data["event"]
        self.assertTrue(event["id"])
        self.assertNotIn("SECRET_TOKEN_ABC", json.dumps(data))
        self.assertNotIn("hunter2", json.dumps(data))
        status, data = _post(
            self.app,
            "/api/security/events",
            {"kind": "bogus", "title": "x", "severity": "info"},
        )
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/security/events", {"title": ""})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/security/ack", {"id": event["id"]})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["changed"], 1)
        status, data = _post(self.app, "/api/security/ack", {"id": "missing-event"})
        self.assertEqual(status, 404)
        status, data = _post(self.app, "/api/security/ack", {})
        self.assertEqual(status, 200)
        status, data = _get(self.app, "/api/security")
        self.assertEqual(len(data["events"]), 1)
        self.assertTrue(data["events"][0]["acknowledged"])
        self.assertNotIn("SECRET_TOKEN_ABC", json.dumps(data))

    def test_drone_registry_plan_preflight_and_simulation(self) -> None:
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": "Garden scout", "kind": "simulator", "notes": "practice only"},
        )
        self.assertEqual(status, 200, data)
        drone_id = data["drone"]["id"]
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": "Unsafe link", "kind": "quadcopter", "endpoint": "http://8.8.8.8:8080"},
        )
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/drones/add", {"name": ""})
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": "Duplicate", "kind": "simulator", "endpoint": "ftp://192.168.1.2"},
        )
        self.assertEqual(status, 400)
        status, data = _get(self.app, "/api/drones")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["drones"]), 1)
        self.assertIn(drone_id, data["telemetry"])
        self.assertEqual(data["telemetry"][drone_id]["source"], "simulator")
        status, data = _post(self.app, "/api/drones/telemetry", {"id": drone_id})
        self.assertEqual(status, 200)
        self.assertEqual(data["telemetry"]["battery_percent"], 82.0)
        status, data = _post(self.app, "/api/drones/telemetry", {"id": "missing"})
        self.assertEqual(status, 404)
        waypoints = [
            {"lat": 37.7749, "lon": -122.4194},
            {"lat": 37.77491, "lon": -122.41941},
        ]
        mission_body = {
            "drone_id": drone_id,
            "waypoints": waypoints,
            "altitude_m": 30,
            "speed_mps": 5,
            "purpose": "inspection",
            "payload": "camera",
        }
        status, data = _post(self.app, "/api/drones/plan", mission_body)
        self.assertEqual(status, 200, data)
        mission = data["mission"]
        mission_id = mission["id"]
        self.assertGreater(mission["distance_m"], 0)
        self.assertGreater(mission["battery_estimate_percent"], 0)
        self.assertTrue(mission["safety"])
        for bad_payload in ("explosive", "weapon", "poison"):
            bad = dict(mission_body, payload=bad_payload)
            status, data = _post(self.app, "/api/drones/plan", bad)
            self.assertEqual(status, 400, bad_payload)
        bad = dict(mission_body, purpose="attack a target")
        status, data = _post(self.app, "/api/drones/plan", bad)
        self.assertEqual(status, 400)
        bad = dict(mission_body, altitude_m=500)
        status, data = _post(self.app, "/api/drones/plan", bad)
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/drones/preflight", {"mission_id": mission_id})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["preflight"]["ok"])
        self.assertTrue(data["preflight_ok"])
        self.assertEqual(data["mission"]["id"], mission_id)
        # Low battery fails preflight without crashing.
        self.app.drones.set_simulated_telemetry(drone_id, battery_percent=5)
        status, data = _post(self.app, "/api/drones/preflight", {"mission_id": mission_id})
        self.assertEqual(status, 200)
        self.assertFalse(data["preflight"]["ok"])
        self.assertFalse(data["preflight_ok"])
        status, data = _post(self.app, "/api/drones/execute", {"mission_id": mission_id, "confirm": False})
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertEqual(data["mode"], "blocked")
        self.app.drones.set_simulated_telemetry(drone_id, battery_percent=90)
        status, data = _post(self.app, "/api/drones/execute", {"mission_id": mission_id, "confirm": False})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "simulator")
        self.assertTrue(data["outcome"]["simulated"])
        self.assertTrue(data["outcome"]["returned_home"])
        status, data = _post(self.app, "/api/drones/execute", {"mission_id": mission_id, "confirm": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "simulator")
        status, data = _post(self.app, "/api/drones/execute", {"mission_id": mission_id, "confirm": "yes"})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/drones/execute", {"mission_id": "missing"})
        self.assertEqual(status, 404)
        status, data = _post(self.app, "/api/drones/preflight", {"mission_id": "missing"})
        self.assertEqual(status, 404)
        status, data = _get(self.app, "/api/drones")
        self.assertGreaterEqual(len(data["missions"]), 1)
        self.assertGreaterEqual(len(data["log"]), 1)
        status, data = _post(self.app, "/api/drones/update", {"id": drone_id, "notes": "updated"})
        self.assertEqual(status, 200)
        self.assertEqual(data["drone"]["notes"], "updated")
        status, data = _post(self.app, "/api/drones/update", {"id": drone_id, "watts": 3})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/drones/remove", {"id": drone_id})
        self.assertEqual(status, 200)
        self.assertTrue(data["removed"])
        status, data = _post(self.app, "/api/drones/remove", {"id": drone_id})
        self.assertEqual(status, 404)


class LibraryCodingHubRouteTests(TempAppCase):
    def test_library_notes_search_read_and_safety(self) -> None:
        status, data = _get(self.app, "/api/library")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("entries", data)
        self.assertIn("stats", data)
        status, data = _post(
            self.app,
            "/api/library/save",
            {"title": "Water filter notes", "text": "Use clean cloth and boil water."},
        )
        self.assertEqual(status, 200, data)
        path = data["path"]
        self.assertTrue(path.endswith("notes/water-filter-notes.md"))
        status, data = _post(self.app, "/api/library/save", {"title": "Water filter notes", "text": "again"})
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/library/save",
            {"title": "Water filter notes", "text": "replacement text", "overwrite": True},
        )
        self.assertEqual(status, 200, data)
        status, data = _post(self.app, "/api/library/search", {"query": "water", "limit": 10})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["results"])
        joined = "\n".join(str(item) for item in data["results"])
        self.assertIn("water-filter-notes", joined)
        status, data = _post(self.app, "/api/library/read", {"path": path, "offset": 1, "limit": 50})
        self.assertEqual(status, 200, data)
        self.assertIn("replacement text", data["content"])
        self.assertEqual(data["text"], data["content"])
        status, data = _post(self.app, "/api/library/read", {"path": "../../secret.txt"})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/library/search", {"query": ""})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/library/save", {"title": "", "text": "x"})
        self.assertEqual(status, 400)

    def test_coding_workspace_create_read_write_and_run(self) -> None:
        status, data = _get(self.app, "/api/coding")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("templates", data)
        status, data = _post(self.app, "/api/coding/create", {"name": "garden-app", "template": "python"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["path"], "projects/garden-app")
        self.assertIn("projects/garden-app/main.py", data["files"])
        status, data = _post(self.app, "/api/coding/read", {"path": "projects/garden-app/main.py"})
        self.assertEqual(status, 200, data)
        self.assertIn("Hello from garden-app", data["content"])
        status, data = _post(self.app, "/api/coding/read", {"path": "../secret.txt"})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/coding/read", {"path": ".env"})
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/coding/write",
            {"path": "projects/garden-app/notes.txt", "content": "hello"},
        )
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/coding/write",
            {"path": "projects/garden-app/notes.txt", "content": "hello", "confirm": True},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue((self.root / "projects" / "garden-app" / "notes.txt").is_file())
        status, data = _post(self.app, "/api/coding/write", {"path": "../escape.txt", "content": "x", "confirm": True})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/coding/run", {"task": "explain the starter", "use_ai": False})
        self.assertEqual(status, 503)
        self.assertFalse(data["ok"])
        self.assertIn("local model", data["error"].lower())
        self.runtime.fail_start = True
        status, data = _post(self.app, "/api/coding/run", {"task": "explain the starter", "use_ai": True})
        self.assertEqual(status, 503)
        self.assertFalse(data["ok"])
        self.runtime.fail_start = False
        self.runtime.data.update({"model_found": True, "runtime_found": True})
        self.runtime.fake_provider.reply = Completion(text="Here is a safe coding suggestion.")
        status, data = _post(self.app, "/api/coding/run", {"task": "explain the starter", "use_ai": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertIn("Here is a safe coding suggestion.", data["content"])
        self.assertEqual(self.runtime.calls["ensure_running"], 2)
        self.assertGreaterEqual(len(self.runtime.fake_provider.calls), 1)
        status, data = _post(self.app, "/api/coding/run", {"task": ""})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/coding/create", {"name": "bad name!", "template": "blank"})
        self.assertEqual(status, 400)

    def test_coding_runner_factory_injection(self) -> None:
        class Runner:
            def __init__(self) -> None:
                self.tasks: List[str] = []

            def run(self, task: str) -> Dict[str, Any]:
                self.tasks.append(task)
                return {"content": "factory runner result", "meta": {"changed": []}}

        runner = Runner()
        app = ControlCenterApp(
            self.root,
            runtime=self.runtime,
            runner_factory=lambda: runner,
        )
        self.runtime.data.update({"model_found": True, "runtime_found": True})
        status, data = _post(app, "/api/coding/run", {"task": "add a test", "use_ai": True})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "factory runner result")
        self.assertEqual(runner.tasks, ["add a test"])

    def test_hub_overview_pair_revoke_and_wake_errors(self) -> None:
        status, data = _get(self.app, "/api/hub")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertIn("devices", data)
        self.assertIn("fleet", data)
        self.assertIn("guard", data)
        self.assertIn("wall", data)
        self.assertEqual(data["devices"], [])
        status, data = _post(self.app, "/api/hub/pair", {"label": "Zach phone"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        pairing = data.get("pairing") if isinstance(data.get("pairing"), dict) else {}
        pair_code = str(data.get("code") or pairing.get("code") or "")
        self.assertTrue(pair_code)
        status, data = _post(self.app, "/api/hub/revoke", {"id": "missing-device"})
        self.assertEqual(status, 404)
        status, data = _post(self.app, "/api/hub/revoke", {})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/hub/revoke-all", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["revoked"], 0)
        status, data = _post(self.app, "/api/hub/revoke-all", {"extra": 1})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/hub/fleet-wake", {"name": ""})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/hub/fleet-wake", {"name": "missing-peer"})
        self.assertIn(status, (400, 503))
        self.assertFalse(data["ok"])
        status, data = _get(self.app, "/api/hub")
        self.assertEqual(data["devices"], [])
        self.assertNotIn(pair_code, json.dumps(data))


class ChatHistoryAndFollowupRouteTests(TempAppCase):
    def _ready_chat(self) -> None:
        status, data = _post(
            self.app, "/api/model/provision", {"model_key": "0.5b", "allow_download": True}
        )
        self.assertEqual(status, 200, data)

    def test_chat_history_saves_redacts_and_clears(self) -> None:
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["messages"], [])
        self.assertIn("threads", data)
        self.assertTrue(data["active_id"])
        self._ready_chat()
        # Model tests that do not opt in stay out of the saved Home chat history.
        status, data = _post(self.app, "/api/model/chat", {"prompt": "system model test"})
        self.assertEqual(status, 200, data)
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(data["messages"], [])
        status, data = _post(
            self.app, "/api/model/chat", {"prompt": "bad flag", "save_history": "yes"}
        )
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app,
            "/api/model/chat",
            {"prompt": "hello sk-testsecret1234567890abcdef", "save_history": True},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "local test reply")
        self.assertIn("correct_games", data["personality"])
        self.assertIn("wrong_games", data["personality"])
        status, data = _post(
            self.app,
            "/api/model/chat",
            {"messages": [{"role": "user", "content": "follow up"}], "save_history": True},
        )
        self.assertEqual(status, 200)
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        messages = data["messages"]
        self.assertEqual([item["role"] for item in messages], ["user", "assistant", "user", "assistant"])
        self.assertNotIn("sk-testsecret", json.dumps(messages))
        self.assertIn("[redacted]", messages[0]["content"])
        self.assertEqual(messages[-1]["content"], "local test reply")
        self.assertTrue(all(item["at"] for item in messages))
        # Failed chat replies are not saved.
        self.runtime.fail_start = True
        status, data = _post(
            self.app, "/api/model/chat", {"prompt": "will fail", "save_history": True}
        )
        self.assertEqual(status, 503)
        self.assertFalse(data["ok"])
        self.runtime.fail_start = False
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(len(data["messages"]), 4)
        status, data = _post(self.app, "/api/chat/clear", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["cleared"], 4)
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(data["messages"], [])
        # A reply that started before the clear must not restore old history.
        self.app._append_chat_history("late question", "late reply", expected_generation=0)
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(data["messages"], [])
        status, data = _post(self.app, "/api/chat/clear", {"confirm": True})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    def test_learning_export_and_delete_cover_saved_chat(self) -> None:
        self._ready_chat()
        status, data = _post(
            self.app,
            "/api/model/chat",
            {"messages": [{"role": "user", "content": "save this chat"}], "save_history": True},
        )
        self.assertEqual(status, 200, data)
        status, data = _get(self.app, "/api/learning/export")
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["chat_history"]), 2)
        self.assertEqual(data["chat_history"][0]["content"], "save this chat")
        status, data = _post(self.app, "/api/learning/delete", {"confirm": True})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["chat_history_cleared"], 2)
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["messages"], [])

    def test_chat_history_is_bounded_and_tolerates_bad_files(self) -> None:
        path = self.app.root / ".offgrid" / "command-center" / "chat_history.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = [{"role": "system", "content": "hidden", "at": "x"}]
        raw.extend(
            {
                "role": "user" if index % 2 == 0 else "assistant",
                "content": f"m{index}",
                "at": "2026-01-01T00:00:00Z",
            }
            for index in range(25)
        )
        path.write_text(json.dumps(raw), encoding="utf-8")
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        messages = data["messages"]
        self.assertEqual(len(messages), 20)
        self.assertEqual(messages[0]["content"], "m5")
        self.assertEqual(messages[-1]["content"], "m24")
        self.assertTrue(all(item["role"] in ("user", "assistant") for item in messages))
        self.assertNotIn("hidden", json.dumps(messages))
        path.write_text("{broken json", encoding="utf-8")
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["messages"], [])
        for index in range(11):
            self.app._append_chat_history(f"question {index}", f"reply {index}")
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(len(data["messages"]), 20)
        self.assertEqual(data["messages"][0]["content"], "question 1")
        self.assertEqual(data["messages"][-1]["content"], "reply 10")

    def test_unsafe_chat_history_path_blocks_clear_and_delete(self) -> None:
        path = self.app.root / ".offgrid" / "command-center" / "chat_history.json"
        path.mkdir(parents=True, exist_ok=True)
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["messages"], [])
        status, data = _post(self.app, "/api/chat/clear", {})
        self.assertEqual(status, 400, data)
        before = self.app.learning.export_data()
        status, data = _post(self.app, "/api/learning/delete", {"confirm": True})
        self.assertEqual(status, 400, data)
        self.assertEqual(self.app.learning.export_data()["profile"], before["profile"])
        # Chat still answers when saved history cannot be written.
        self._ready_chat()
        status, data = _post(
            self.app, "/api/model/chat", {"prompt": "still works", "save_history": True}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "local test reply")

    def test_learning_payload_exposes_recommendation_and_tolerates_errors(self) -> None:
        self.app.learning.next_game = lambda: {
            "topic_id": "coding-first-steps",
            "title": "Your first safe program",
            "template_id": "quick-match",
        }
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["recommendation"]["topic_id"], "coding-first-steps")
        self.assertEqual(data["recommendation"]["template_id"], "quick-match")

        def broken() -> Any:
            raise RuntimeError("recommendation failed")

        self.app.learning.next_game = broken
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["recommendation"], {})
        self.app.learning.next_game = None
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["recommendation"], {})

    def test_real_learning_recommendation_and_practice_route(self) -> None:
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200, data)
        recommendation = data["recommendation"]
        self.assertIsInstance(recommendation, dict)
        self.assertTrue(recommendation["topic_id"])
        self.assertTrue(recommendation["template_id"])
        self.assertTrue(recommendation["reason"])
        status, data = _post(self.app, "/api/learning/practice", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertTrue(data["practice"])
        self.assertTrue(data["lesson_id"])
        self.assertTrue(data["game_template"])
        self.assertGreaterEqual(len(data["steps"]), 2)
        types = {step["type"] for step in data["steps"]}
        self.assertTrue(types & {"match", "sort", "build"})
        self.assertIsInstance(data["progress"], dict)

    def test_learning_practice_route_contract_and_validation(self) -> None:
        calls: List[int] = []

        def fake_practice(limit: int = 4) -> Dict[str, Any]:
            calls.append(limit)
            return {
                "lesson_id": "lesson-practice",
                "title": "Weak spot game drill",
                "game_template": "review-remix",
                "practice": True,
                "steps": [{"type": "match", "prompt": "Match", "pairs": []}],
                "final_challenge": {"type": "teach_back"},
                "progress": {"xp": 0},
            }

        self.app.learning.start_practice_session = fake_practice
        status, data = _post(self.app, "/api/learning/practice", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(calls, [4])
        self.assertTrue(data["practice"])
        self.assertEqual(data["lesson_id"], "lesson-practice")
        status, data = _post(self.app, "/api/learning/practice", {"limit": 6})
        self.assertEqual(status, 200, data)
        self.assertEqual(calls[-1], 6)
        for bad in (
            {"limit": 1},
            {"limit": 7},
            {"limit": True},
            {"limit": "4"},
            {"limit": 4.0},
            {"unknown": 1},
        ):
            with self.subTest(body=bad):
                status, data = _post(self.app, "/api/learning/practice", bad)
                self.assertEqual(status, 400, data)
                self.assertFalse(data["ok"])

        def failing(limit: int = 4) -> Dict[str, Any]:
            raise LearningError("no topic is ready yet")

        self.app.learning.start_practice_session = failing
        status, data = _post(self.app, "/api/learning/practice", {})
        self.assertEqual(status, 400, data)
        self.assertIn("no topic is ready yet", data["error"])
        self.app.learning.start_practice_session = None
        status, data = _post(self.app, "/api/learning/practice", {})
        self.assertEqual(status, 503, data)
        self.assertFalse(data["ok"])


class ChatAndGameTemplateRouteTests(TempAppCase):
    def test_learning_and_chat_use_adaptive_game_personality(self) -> None:
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200, data)
        self.assertGreaterEqual(len(data["game_templates"]), 5)
        self.assertTrue(data["personality"]["voice"])
        self.assertTrue(data["personality"]["prompt"])
        status, data = _post(
            self.app,
            "/api/learning/profile",
            {"style": "story", "experience": "beginner", "goals": ["grow food"]},
        )
        self.assertEqual(status, 200, data)
        _post(self.app, "/api/model/provision", {"model_key": "0.5b", "allow_download": True})
        status, data = _post(
            self.app,
            "/api/model/chat",
            {"messages": [{"role": "user", "content": "What should I learn next?"}]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "local test reply")
        self.assertEqual(data["personality"]["style"], "story")
        self.assertEqual(data["personality"]["experience"], "beginner")
        sent = self.runtime.fake_provider.calls[-1]
        self.assertEqual(sent[0].role, "system")
        self.assertIn("story", sent[0].content.lower())
        self.assertIn("beginner", sent[0].content.lower())
        self.assertIn("Game history", sent[0].content)
        self.assertEqual(sent[-1].role, "user")
        self.assertEqual(sent[-1].content, "What should I learn next?")

    def test_start_accepts_template_alias_and_grades_match_game(self) -> None:
        status, data = _post(
            self.app,
            "/api/learning/start",
            {"topic_id": "coding-first-steps", "use_ai": False, "template": "story-quest"},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["game_template"], "story-quest")
        self.assertEqual(data["game_title"], "Story quest")
        self.assertIn("match", data["game_types"])
        self.assertIn("sort", data["game_types"])
        checkpoints = list(data["steps"]) + [data["final_challenge"]]
        match_index = next(index for index, step in enumerate(checkpoints) if step["type"] == "match")
        status, result = _post(
            self.app,
            "/api/learning/answer",
            {
                "lesson_id": data["lesson_id"],
                "step_index": match_index,
                "response": _correct_response(checkpoints[match_index]),
            },
        )
        self.assertEqual(status, 200, result)
        self.assertTrue(result["correct"], result)
        self.assertEqual(result["progress"]["game_stats"]["match"]["correct"], 1)
        status, learning = _get(self.app, "/api/learning")
        self.assertEqual(status, 200)
        self.assertIn("match", learning["personality"]["preferred_games"])
        status, data = _post(
            self.app,
            "/api/learning/start",
            {"topic_id": "coding-first-steps", "use_ai": False, "template": "missing-template"},
        )
        self.assertEqual(status, 400)

    def test_learning_quick_start_sources_and_profile_fields(self) -> None:
        status, data = _post(
            self.app,
            "/api/learning/profile",
            {
                "goals": ["not_sure"],
                "region": "Kenya",
                "units": "metric",
                "emergency_number": "112",
            },
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["profile"]["region"], "Kenya")
        self.assertEqual(data["profile"]["emergency_number"], "112")
        status, data = _post(self.app, "/api/learning/profile", {"emergency_number": "call now"})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/profile", {"units": "stones"})
        self.assertEqual(status, 400)

        status, data = _post(self.app, "/api/learning/quick-start", {"goal": "not_sure"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["lesson_id"])
        self.assertEqual(data["estimated_minutes"], 5)
        self.assertTrue(data["quick_start"])
        self.assertEqual(data["source_kind"], "offline-quick-start")
        self.assertEqual(data["game_template"], "quick-start")
        self.assertIn("scenario_choice", data["game_types"])
        self.assertNotIn("match", data["game_types"])
        types = [step["type"] for step in data["steps"]]
        for expected in ("spot_mistake", "manual_lookup", "branching_scenario", "teach_back"):
            self.assertIn(expected, types)
        self.assertTrue(data["worked_example"]["thinking"])
        self.assertGreaterEqual(len(data["glossary"]), 2)
        self.assertIn("112", data["local_note"])
        self.assertTrue(data["sources"])
        for source in data["sources"]:
            self.assertTrue(source["publisher"])
            self.assertTrue(source["url"].startswith("https://"))
            self.assertTrue(source["license"])
            self.assertTrue(source["checked_at"])
            self.assertTrue(source["review_at"])
        self.assertEqual(data["field_task"]["sources"], data["sources"])
        status, data = _post(self.app, "/api/learning/quick-start", {"goal": "coding"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["topic_id"], "coding-first-steps")
        status, data = _post(self.app, "/api/learning/quick-start", {"unknown": 1})
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/learning/quick-start", {"goal": "no-such-goal"})
        self.assertEqual(status, 400)
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["quick_start_options"]), 5)
        self.assertEqual(data["quick_start_options"][0]["minutes"], 5)


if __name__ == "__main__":
    unittest.main()
