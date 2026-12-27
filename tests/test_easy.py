import ast
import errno
import http.client
import io
import json
import os
import tarfile
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest.mock import patch

from offgrid.config import Config
from offgrid.easy import (
    PINNED_LLAMA,
    PINNED_LLAMA_SHA256,
    EasyController,
    EasyError,
    InstallLock,
    EasyServer,
    _model_size_bytes,
    _open_browser,
)
from offgrid.fullbundle import MODELS, extract
from offgrid.http_servers import OffGridHTTPServer
from tests.http_wire import exchange, request_bytes


class FakeController:
    def __init__(self):
        self.install_calls = 0
        self.open_calls = 0
        self.model_calls = []
        self.connect_calls = []
        self.defer_calls = 0
        self.install_models = []
        self._status = {
            "ready": False,
            "stage": "needs-model",
            "message": "No local AI found yet.",
            "error": "",
            "source": "",
            "server_url": "",
            "studio_url": "",
            "workspace": "/tmp/offgrid",
            "app_folder": "/tmp/offgrid",
            "model": "Qwen2.5-Coder 0.5B",
            "model_key": "0.5b",
            "model_size": "about 0.4 GB",
            "deferred": False,
            "models": [
                {
                    "key": "0.5b",
                    "label": "Qwen2.5-Coder 0.5B",
                    "size": "about 0.4 GB",
                    "note": "fastest download",
                    "selected": True,
                },
                {
                    "key": "3b",
                    "label": "Qwen2.5-Coder 3B",
                    "size": "about 2 GB",
                    "note": "better at code changes",
                    "selected": False,
                },
            ],
            "progress": {"done": 0, "total": 0, "percent": 0, "label": ""},
        }

    def status(self):
        return dict(self._status)

    def choose_model(self, model_key=None):
        self.model_calls.append(model_key)
        self._status["model_key"] = model_key
        return self.status()

    def start_install(self, model_key=None):
        self.install_calls += 1
        self.install_models.append(model_key)
        self._status["stage"] = "preparing"
        return self.status()

    def connect_endpoint(self, endpoint):
        self.connect_calls.append(endpoint)
        self._status["stage"] = "preparing"
        return self.status()

    def defer_model(self):
        self.defer_calls += 1
        self._status.update(
            {
                "ready": False,
                "stage": "deferred",
                "deferred": True,
                "studio_url": "http://127.0.0.1:8099/",
            }
        )
        return self.status()

    def check(self):
        return self.status()

    def open_studio(self):
        self.open_calls += 1
        return "http://127.0.0.1:8099/"


_RAW_HTTP_SERVER_NAMES = frozenset(
    {"HTTPServer", "ThreadingHTTPServer", "WSGIServer"}
)
_WSGI_FACTORY_NAMES = frozenset({"make_server"})
_RAW_HTTP_SERVER_MODULES = frozenset({"http.server", "wsgiref.simple_server"})
_HTTP_SERVER_ADAPTER = "offgrid/http_servers.py"


def _dotted_name(node: ast.AST) -> str:
    parts = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if not isinstance(current, ast.Name):
        return ""
    parts.append(current.id)
    return ".".join(reversed(parts))


def _module_aliases(module: ast.AST) -> dict:
    aliases = {}
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    top = alias.name.split(".", 1)[0]
                    aliases.setdefault(top, top)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            for alias in node.names:
                if alias.name == "*":
                    continue
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return aliases


def _resolved_name(node: ast.AST, aliases: dict) -> str:
    dotted = _dotted_name(node)
    if not dotted:
        return ""
    head, dot, rest = dotted.partition(".")
    target = aliases.get(head, head)
    return target + (dot + rest if dot else "")


def _raw_server_names(module_name: str) -> frozenset:
    if module_name == "wsgiref.simple_server":
        return _RAW_HTTP_SERVER_NAMES | _WSGI_FACTORY_NAMES
    if module_name == "http.server":
        return _RAW_HTTP_SERVER_NAMES
    return frozenset()


def find_raw_http_servers(repo: Path) -> list:
    """Return sorted ``path:line`` entries for raw HTTP server classes.

    A raw ``http.server`` server (or ``wsgiref``'s ``WSGIServer`` or
    ``make_server``) calls ``socket.getfqdn`` when it binds, which can stall
    macOS 15+ jobs for about 35 seconds. Every Python local server must use
    ``OffGridHTTPServer``. Only ``offgrid/http_servers.py`` may import and
    subclass ``ThreadingHTTPServer`` to build that adapter.
    """
    offenders = set()
    for tree in ("tests", "scripts", "offgrid"):
        root = repo / tree
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            relative = path.relative_to(repo).as_posix()
            adapter = relative == _HTTP_SERVER_ADAPTER
            try:
                source = path.read_text(encoding="utf-8")
            except UnicodeDecodeError as error:
                offenders.add(f"{relative}: could not read: {error}")
                continue
            # Most files cannot reference a server class. Parsing only the
            # files that mention one keeps this guard fast on large trees.
            if not any(
                token in source
                for token in (
                    "HTTPServer",
                    "WSGIServer",
                    "make_server",
                    "http.server",
                    "wsgiref",
                )
            ):
                continue
            try:
                module = ast.parse(source, filename=relative)
            except SyntaxError as error:
                offenders.add(f"{relative}: could not parse: {error}")
                continue
            aliases = _module_aliases(module)
            for node in ast.walk(module):
                if isinstance(node, ast.ImportFrom):
                    if node.module not in _RAW_HTTP_SERVER_MODULES:
                        continue
                    for alias in node.names:
                        if alias.name not in _raw_server_names(node.module):
                            continue
                        if (
                            adapter
                            and node.module == "http.server"
                            and alias.name == "ThreadingHTTPServer"
                        ):
                            continue
                        offenders.add(
                            f"{relative}:{node.lineno}: imports raw server {alias.name}"
                        )
                elif isinstance(node, ast.Attribute):
                    if node.attr in _RAW_HTTP_SERVER_NAMES or (
                        node.attr in _WSGI_FACTORY_NAMES
                        and _resolved_name(node.value, aliases) == "wsgiref.simple_server"
                    ):
                        offenders.add(
                            f"{relative}:{node.lineno}: uses raw server {node.attr}"
                        )
                elif isinstance(node, ast.Name):
                    if node.id in _RAW_HTTP_SERVER_NAMES:
                        if adapter and node.id == "ThreadingHTTPServer":
                            continue
                        offenders.add(
                            f"{relative}:{node.lineno}: uses raw server {node.id}"
                        )
                    elif (
                        node.id in _WSGI_FACTORY_NAMES
                        and aliases.get(node.id) == "wsgiref.simple_server.make_server"
                    ):
                        offenders.add(
                            f"{relative}:{node.lineno}: uses raw server {node.id}"
                        )
                elif isinstance(node, ast.Call):
                    if (
                        isinstance(node.func, ast.Name)
                        and node.func.id == "getattr"
                        and len(node.args) >= 2
                        and isinstance(node.args[1], ast.Constant)
                        and isinstance(node.args[1].value, str)
                    ):
                        module_name = _resolved_name(node.args[0], aliases)
                        attribute = node.args[1].value
                        if (
                            module_name in _RAW_HTTP_SERVER_MODULES
                            and attribute in _raw_server_names(module_name)
                        ):
                            offenders.add(
                                f"{relative}:{node.lineno}: uses raw server {attribute}"
                            )
    return sorted(offenders)


class OffGridHTTPServerTests(unittest.TestCase):
    def test_bind_skips_reverse_dns_lookup(self):
        with patch("socket.getfqdn", side_effect=AssertionError("reverse DNS lookup")):
            server = OffGridHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        try:
            host, port = server.server_address[:2]
            self.assertEqual(server.server_name, str(host))
            self.assertEqual(server.server_port, int(port))
        finally:
            server.server_close()

    def test_fleet_server_bind_skips_reverse_dns_lookup_and_closes(self):
        from offgrid.fleet import _FleetHTTPServer

        with patch("socket.getfqdn", side_effect=AssertionError("reverse DNS lookup")):
            server = _FleetHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        try:
            host, port = server.server_address[:2]
            self.assertEqual(server.server_name, str(host))
            self.assertEqual(server.server_port, int(port))
        finally:
            server.server_close()

    def test_app_scripts_and_tests_use_offgrid_http_server(self):
        repo = Path(__file__).resolve().parents[1]
        self.assertEqual(find_raw_http_servers(repo), [])

    def test_raw_server_guard_reports_aliases_attributes_and_wsgiref(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            tests_dir = repo / "tests"
            tests_dir.mkdir()
            (tests_dir / "alias_import.py").write_text(
                "from http.server import ThreadingHTTPServer as H\n",
                encoding="utf-8",
            )
            (tests_dir / "attribute.py").write_text(
                "import http.server as hs\n\nclass Server(hs.HTTPServer):\n    pass\n",
                encoding="utf-8",
            )
            (tests_dir / "wsgi.py").write_text(
                "from wsgiref.simple_server import WSGIServer\n",
                encoding="utf-8",
            )
            (tests_dir / "bare.py").write_text(
                "from wsgiref.simple_server import WSGIServer\n\n"
                "server = WSGIServer\n",
                encoding="utf-8",
            )
            (tests_dir / "wsgi_factory.py").write_text(
                "from wsgiref.simple_server import make_server\n\n"
                "server = make_server('127.0.0.1', 0, None)\n",
                encoding="utf-8",
            )
            (tests_dir / "wsgi_attribute.py").write_text(
                "import wsgiref.simple_server as wsgi\n\n"
                "server = wsgi.make_server('127.0.0.1', 0, None)\n",
                encoding="utf-8",
            )
            (tests_dir / "wsgi_from_import.py").write_text(
                "from wsgiref import simple_server\n\n"
                "server = simple_server.make_server('127.0.0.1', 0, None)\n",
                encoding="utf-8",
            )
            (tests_dir / "dynamic.py").write_text(
                "import http.server\n\n"
                "server = getattr(http.server, 'ThreadingHTTPServer')\n",
                encoding="utf-8",
            )
            (tests_dir / "allowed_factory.py").write_text(
                "from offgrid.control_center import make_server\n\n"
                "server = make_server(None)\n",
                encoding="utf-8",
            )
            offenders = find_raw_http_servers(repo)
        self.assertEqual(
            offenders,
            [
                "tests/alias_import.py:1: imports raw server ThreadingHTTPServer",
                "tests/attribute.py:3: uses raw server HTTPServer",
                "tests/bare.py:1: imports raw server WSGIServer",
                "tests/bare.py:3: uses raw server WSGIServer",
                "tests/dynamic.py:3: uses raw server ThreadingHTTPServer",
                "tests/wsgi.py:1: imports raw server WSGIServer",
                "tests/wsgi_attribute.py:3: uses raw server make_server",
                "tests/wsgi_factory.py:1: imports raw server make_server",
                "tests/wsgi_factory.py:3: uses raw server make_server",
                "tests/wsgi_from_import.py:3: uses raw server make_server",
            ],
        )

    def test_raw_server_guard_allows_adapter_and_offgrid_servers(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "offgrid").mkdir()
            (repo / "tests").mkdir()
            adapter = repo / "offgrid" / "http_servers.py"
            adapter.write_text(
                "from http.server import ThreadingHTTPServer\n\n"
                "class OffGridHTTPServer(ThreadingHTTPServer):\n"
                "    pass\n",
                encoding="utf-8",
            )
            (repo / "offgrid" / "local.py").write_text(
                "from .http_servers import OffGridHTTPServer\n\n"
                "class LocalServer(OffGridHTTPServer):\n"
                "    pass\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_ok.py").write_text(
                "from offgrid.http_servers import OffGridHTTPServer\n"
                "names = 'HTTPServer ThreadingHTTPServer WSGIServer'\n"
                "# HTTPServer in a comment is fine\n"
                "server = OffGridHTTPServer\n",
                encoding="utf-8",
            )
            self.assertEqual(find_raw_http_servers(repo), [])

            # The adapter exception is narrow: it may not use HTTPServer.
            adapter.write_text(
                "from http.server import HTTPServer\n", encoding="utf-8"
            )
            self.assertEqual(
                find_raw_http_servers(repo),
                ["offgrid/http_servers.py:1: imports raw server HTTPServer"],
            )


class EasyServerTests(unittest.TestCase):
    def setUp(self):
        self.controller = FakeController()
        self.server = EasyServer(self.controller)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.stop()
        self.thread.join(timeout=5)

    def request(self, path, *, method="GET", data=None, headers=None):
        request = urllib.request.Request(
            self.server.url.rstrip("/") + path,
            method=method,
            data=data,
            headers=headers or {},
        )
        return urllib.request.urlopen(request, timeout=5)

    def test_bind_does_not_look_up_the_host_name(self):
        # macOS 15+ can stall socket.getfqdn for about 35 seconds.
        with patch("socket.getfqdn", side_effect=AssertionError("reverse DNS lookup")):
            server = EasyServer(self.controller)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertRegex(server.url, r"^http://127\.0\.0\.1:\d+/$")
        finally:
            server.stop()
            thread.join(timeout=5)

    def test_setup_page_and_assets_are_served(self):
        with self.request("/") as response:
            body = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn("OffGrid setup", body)
            self.assertIn("Skip model for now", body)
            self.assertIn("Qwen2.5-Coder 0.5B", body)
            self.assertIn('id="model-options"', body)
            self.assertIn('id="endpoint"', body)
            self.assertIn("Use this server", body)
            self.assertIn("Setup diagnostics", body)
            self.assertIn("Copy diagnostics", body)
            self.assertIn('id="diagnostics-report"', body)
            self.assertNotIn("http://", body.split("<body", 1)[-1])
            csp = response.headers.get("Content-Security-Policy", "")
            self.assertIn("default-src 'none'", csp)
            self.assertIn("script-src 'self'", csp)
            self.assertIn("connect-src 'self'", csp)
        with self.request("/setup.css") as response:
            self.assertEqual(response.headers.get_content_type(), "text/css")
        with self.request("/setup.js") as response:
            self.assertEqual(response.headers.get_content_type(), "text/javascript")
            script = response.read().decode("utf-8")
            self.assertIn("navigator.clipboard", script)
            self.assertIn("execCommand", script)

    def test_status_is_local_and_not_cached(self):
        with self.request("/api/status") as response:
            payload = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertEqual(payload["stage"], "needs-model")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/api/status", headers={"Host": "rebind.example"})
        self.assertEqual(caught.exception.code, 403)

    def test_status_carries_the_copyable_preflight_report(self):
        self.controller._status["preflight"] = {
            "ok": False,
            "blocked": True,
            "summary": "1 problem must be fixed.",
            "checks": [{"key": "disk", "status": "fail"}],
            "report": "OffGrid first-run diagnostics\nResult: BLOCKED\n",
        }
        with self.request("/api/status") as response:
            payload = json.loads(response.read())
        self.assertFalse(payload["preflight"]["ok"])
        self.assertIn("OffGrid first-run diagnostics", payload["preflight"]["report"])

    def test_install_and_open_use_the_controller(self):
        with self.request("/api/install", method="POST") as response:
            self.assertEqual(response.status, 202)
            self.assertEqual(self.controller.install_calls, 1)
            self.assertEqual(self.controller.install_models, [None])
        with self.request("/api/open", method="POST") as response:
            payload = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertEqual(payload["studio_url"], "http://127.0.0.1:8099/")
            self.assertEqual(self.controller.open_calls, 1)

    def test_install_and_model_routes_pass_the_choice_through(self):
        body = json.dumps({"model": "3b"}).encode("utf-8")
        with self.request(
            "/api/model",
            method="POST",
            data=body,
            headers={"Content-Type": "application/json"},
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(self.controller.model_calls, ["3b"])
        with self.request(
            "/api/install",
            method="POST",
            data=body,
            headers={"Content-Type": "application/json"},
        ) as response:
            self.assertEqual(response.status, 202)
        self.assertEqual(self.controller.install_models, ["3b"])

    def test_defer_and_connect_routes_use_the_controller(self):
        with self.request("/api/defer", method="POST") as response:
            payload = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertTrue(payload["deferred"])
            self.assertEqual(self.controller.defer_calls, 1)
        body = json.dumps({"endpoint": "127.0.0.1:11434/v1"}).encode("utf-8")
        with self.request(
            "/api/connect",
            method="POST",
            data=body,
            headers={"Content-Type": "application/json"},
        ) as response:
            self.assertEqual(response.status, 200)
        self.assertEqual(self.controller.connect_calls, ["127.0.0.1:11434/v1"])

    def test_malformed_json_and_chunked_bodies_do_not_start_install(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                "/api/install",
                method="POST",
                data=b"{not json",
                headers={"Content-Type": "application/json"},
            )
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(self.controller.install_calls, 0)

        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        connection.putrequest("POST", "/api/install")
        connection.putheader("Host", f"127.0.0.1:{self.server.port}")
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Transfer-Encoding", "chunked")
        connection.endheaders()
        response = connection.getresponse()
        body = response.read()
        self.assertEqual(response.status, 400, body)
        self.assertEqual(self.controller.install_calls, 0)
        connection.close()

    def test_cross_origin_post_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                "/api/install",
                method="POST",
                headers={"Origin": "https://example.invalid"},
            )
        self.assertEqual(caught.exception.code, 403)
        self.assertEqual(self.controller.install_calls, 0)

    def test_rebinding_host_post_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                "/api/install",
                method="POST",
                headers={"Host": "attacker.example", "Origin": "http://attacker.example"},
            )
        self.assertEqual(caught.exception.code, 403)
        self.assertEqual(self.controller.install_calls, 0)

    def test_invalid_path_bytes_are_plain_400s(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/setup%00.js")
        self.assertEqual(caught.exception.code, 400)

    def test_malformed_absolute_url_path_is_a_clean_400_and_closes(self):
        for method in ("GET", "POST"):
            first = request_bytes(
                self.server.port,
                "http://[::1",
                method=method,
                body=b"{}" if method == "POST" else b"",
                headers={"Content-Type": "application/json"}
                if method == "POST"
                else None,
            )
            second = request_bytes(self.server.port, "/health")
            status, _, body, closed = exchange(
                self.server.port, first + second
            )
            self.assertEqual(status, 400, body)
            self.assertIn(b"invalid request path", body)
            self.assertTrue(closed, f"{method} connection stayed open")

    def test_missing_paths_are_plain_404s(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/../offgrid/easy.py")
        self.assertEqual(caught.exception.code, 404)

    def test_engine_archive_with_a_dot_root_entry_extracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "engine.tar.gz"
            with tarfile.open(archive, "w:gz") as tf:
                tf.addfile(tarfile.TarInfo("./"))
                payload = b"binary"
                info = tarfile.TarInfo("engine/llama-server")
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
            extract(archive, root / "out")
            self.assertEqual((root / "out" / "engine" / "llama-server").read_bytes(), b"binary")

    def test_every_engine_and_model_has_a_pinned_checksum(self):
        self.assertEqual(set(PINNED_LLAMA), set(PINNED_LLAMA_SHA256))
        for digest in PINNED_LLAMA_SHA256.values():
            self.assertEqual(len(digest), 64)
            self.assertEqual(digest.lower(), digest)
        for spec in MODELS.values():
            digest = str(spec.get("sha256") or "")
            self.assertEqual(len(digest), 64, spec.get("file"))
            self.assertEqual(digest.lower(), digest)

    def test_setup_files_exist(self):
        web = Path(__file__).resolve().parent.parent / "offgrid" / "web"
        for name in ("setup.html", "setup.css", "setup.js"):
            self.assertTrue((web / name).is_file(), name)
        page = (web / "setup.html").read_text(encoding="utf-8")
        self.assertIn("Skip model for now", page)
        self.assertIn("Use this server", page)
        self.assertIn("Check again", page)
        self.assertIn("Copy diagnostics", page)
        self.assertNotIn("http://", page.split("<body", 1)[-1])


class TermuxEngineTests(unittest.TestCase):
    def setUp(self):
        self.termux_env = {
            "TERMUX_VERSION": "0.118.0",
            "PREFIX": "/data/data/com.termux/files/usr",
        }

    def test_termux_uses_its_llama_server_without_downloading_the_desktop_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            server = root / "bin" / "llama-server"
            server.parent.mkdir()
            server.write_text("#!/bin/sh\n", encoding="utf-8")
            controller = EasyController(Config(), root / "work")
            with patch.dict(os.environ, self.termux_env, clear=False):
                with patch("offgrid.easy.shutil.which", return_value=str(server)):
                    with patch.object(
                        controller, "_runtime_fingerprint_ok", return_value=False
                    ):
                        self.assertEqual(controller._llama_binary(), server.resolve())
                        self.assertEqual(controller._ensure_runtime(), server.resolve())
            self.assertFalse((root / "runtime" / "llama").exists())

    def test_termux_without_the_package_explains_the_install_instead_of_downloading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = EasyController(Config(), root / "work")
            with patch.dict(os.environ, self.termux_env, clear=False):
                with patch("offgrid.easy.shutil.which", return_value=None):
                    with self.assertRaises(EasyError) as caught:
                        controller._ensure_runtime()
            message = str(caught.exception)
            self.assertIn("pkg install python llama-cpp", message)
            self.assertIn("desktop Linux engine", message)
            self.assertFalse((root / "runtime" / "llama").exists())

    def test_a_system_llama_server_is_not_used_outside_termux(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            server = root / "llama-server"
            server.write_text("#!/bin/sh\n", encoding="utf-8")
            controller = EasyController(Config(), root / "work")
            with patch.dict(
                os.environ, {"TERMUX_VERSION": "", "PREFIX": ""}, clear=False
            ):
                with patch("offgrid.easy.shutil.which", return_value=str(server)):
                    with patch.object(
                        controller, "_runtime_fingerprint_ok", return_value=False
                    ):
                        self.assertIsNone(controller._llama_binary())

    def test_termux_install_lock_uses_private_home_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = EasyController(Config(), root / "work")
            with patch.dict(os.environ, self.termux_env, clear=False):
                with patch("offgrid.easy.Path.home", return_value=root / "home"):
                    lock = controller._install_file_lock
            self.assertEqual(
                lock.path, root / "home" / ".offgrid" / ".offgrid-install.lock"
            )

    @unittest.skipIf(os.name == "nt", "flock fallback is POSIX-only")
    def test_install_lock_falls_back_to_lockf_without_flock(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = InstallLock(Path(tmp) / "install.lock")
            with patch(
                "offgrid.easy.fcntl.flock",
                side_effect=OSError(errno.ENOSYS, "flock is not implemented"),
            ):
                with patch("offgrid.easy.fcntl.lockf") as lockf:
                    self.assertTrue(lock.acquire())
                    lock.release()
            self.assertEqual(lockf.call_count, 2)

    def test_termux_open_url_helper_is_preferred(self):
        with patch.dict(os.environ, self.termux_env, clear=False):
            with patch(
                "offgrid.easy.shutil.which",
                return_value="/data/data/com.termux/files/usr/bin/termux-open-url",
            ):
                with patch("offgrid.easy.subprocess.Popen") as popen:
                    with patch("offgrid.easy.webbrowser.open") as browser:
                        _open_browser("http://127.0.0.1:8099/")
        popen.assert_called_once()
        self.assertEqual(
            popen.call_args.args[0],
            [
                "/data/data/com.termux/files/usr/bin/termux-open-url",
                "http://127.0.0.1:8099/",
            ],
        )
        browser.assert_not_called()


class RuntimeReplaceTests(unittest.TestCase):
    def _controller(self, root):
        app = root / "app"
        app.mkdir(parents=True, exist_ok=True)
        controller = EasyController(Config(), root / "work")
        controller.app_root = app
        return controller

    def _install(self, controller, *, content=b"new engine", health=(True,)):
        calls = {"count": 0}

        def fake_download(url, destination, expected, label):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"archive")

        def fake_extract(archive, destination):
            destination.mkdir(parents=True, exist_ok=True)
            (destination / "llama-server").write_bytes(content)

        def fake_health(binary):
            index = calls["count"]
            calls["count"] += 1
            if len(health) == 1:
                return health[0]
            return health[index] if index < len(health) else health[-1]

        with patch.dict(
            os.environ, {"TERMUX_VERSION": "", "PREFIX": ""}, clear=False
        ), patch("offgrid.easy.platform_key", return_value=("linux", "x64")), patch.object(
            controller, "_download", side_effect=fake_download
        ), patch("offgrid.easy.extract", side_effect=fake_extract), patch.object(
            controller, "_runtime_health_ok", side_effect=fake_health
        ):
            return controller._ensure_runtime()

    def _old_runtime(self, controller, content=b"old engine"):
        runtime = controller.runtime_dir
        runtime.mkdir(parents=True, exist_ok=True)
        (runtime / "llama-server").write_bytes(content)
        return runtime

    def test_verified_engine_replaces_old_tree_and_removes_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            runtime = self._old_runtime(controller)
            found = self._install(controller)
            self.assertEqual(found, runtime / "llama-server")
            self.assertEqual((runtime / "llama-server").read_bytes(), b"new engine")
            with patch("offgrid.easy.platform_key", return_value=("linux", "x64")):
                self.assertTrue(controller._runtime_fingerprint_ok(found))
            self.assertFalse(runtime.with_name("llama.old").exists())
            self.assertFalse(any(controller.downloads_dir.glob("*")))

    def test_staging_startup_failure_keeps_old_engine_and_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            runtime = self._old_runtime(controller)
            with self.assertRaisesRegex(EasyError, "startup check"):
                self._install(controller, health=(False,))
            self.assertEqual((runtime / "llama-server").read_bytes(), b"old engine")
            self.assertFalse((runtime.parent / "llama-tmp").exists())
            self.assertFalse(runtime.with_name("llama.old").exists())
            self.assertTrue(any(controller.downloads_dir.glob("*")))

    def test_final_startup_failure_restores_old_engine_and_keeps_failed_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            runtime = self._old_runtime(controller)
            with self.assertRaisesRegex(EasyError, "previous engine was restored"):
                self._install(controller, health=(True, False))
            self.assertEqual((runtime / "llama-server").read_bytes(), b"old engine")
            failed = runtime.with_name("llama.failed")
            self.assertEqual((failed / "llama-server").read_bytes(), b"new engine")
            self.assertFalse(runtime.with_name("llama.old").exists())
            self.assertTrue(any(controller.downloads_dir.glob("*")))

    def test_cleanup_failure_keeps_backup_and_archive_for_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            runtime = self._old_runtime(controller)
            real_remove = controller._remove_runtime_tree

            def fail_backup(path):
                if Path(path).name == "llama.old":
                    return False
                return real_remove(path)

            with patch.object(controller, "_remove_runtime_tree", side_effect=fail_backup):
                found = self._install(controller)
            self.assertTrue(controller._runtime_cleanup_pending)
            self.assertEqual((runtime / "llama-server").read_bytes(), b"new engine")
            self.assertTrue(runtime.with_name("llama.old").is_dir())
            self.assertTrue(any(controller.downloads_dir.glob("*")))
            with patch("offgrid.easy.platform_key", return_value=("linux", "x64")), patch.object(
                controller, "_runtime_health_ok", return_value=True
            ):
                self.assertTrue(controller._cleanup_pending_runtime_backup())
            self.assertFalse(controller._runtime_cleanup_pending)
            self.assertFalse(runtime.with_name("llama.old").exists())
            self.assertFalse(any(controller.downloads_dir.glob("*")))
            self.assertEqual(found, runtime / "llama-server")

    def test_interrupted_swap_backup_is_restored_before_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = self._controller(Path(tmp))
            runtime = controller.runtime_dir
            backup = runtime.with_name("llama.old")
            backup.mkdir(parents=True)
            (backup / "llama-server").write_bytes(b"recovered engine")
            found = self._install(controller)
            self.assertEqual((found).read_bytes(), b"new engine")
            self.assertFalse(backup.exists())


class DiskBackedModelTests(unittest.TestCase):
    def test_split_gguf_sizes_are_added_together(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "model-00001-of-00002.gguf"
            second = root / "model-00002-of-00002.gguf"
            first.write_bytes(b"a" * 10)
            second.write_bytes(b"b" * 15)
            self.assertEqual(_model_size_bytes(first), 25)

    @patch("offgrid.easy.hardware.ram_gb", return_value=16.0)
    @patch("offgrid.easy._probe", return_value=(False, ""))
    def test_model_larger_than_ram_needs_explicit_opt_in(self, _probe, _ram):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "huge.gguf"
            with model.open("wb") as handle:
                handle.truncate(20 * 1024 ** 3)
            binary = root / "llama-server"
            binary.write_bytes(b"")
            controller = EasyController(Config(), root / "work")
            with self.assertRaises(EasyError) as caught:
                controller._start_model_server(model, binary)
        message = str(caught.exception)
        self.assertIn("--allow-disk-model", message)
        self.assertIn("16 GB", message)
        self.assertTrue(controller._disk_backed)
        self.assertEqual(controller.status()["model_context"], 2048)


if __name__ == "__main__":
    unittest.main()
