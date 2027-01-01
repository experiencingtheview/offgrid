"""HTTP server and request handler for the OffGrid Command Center.

The backend service lives in control_center.py.  This module owns the
loopback-only HTTP server, static asset serving, request security checks,
and the route allow-lists.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .control_route_policy import ALLOWED_GET_PATHS, ALLOWED_POST_PATHS
from .http_servers import OffGridHTTPServer
from .security_center import redact_secrets

WEB_DIR = Path(__file__).resolve().parent / "web" / "control"
WEB_ASSETS_DIR = (Path(__file__).resolve().parent / "web" / "assets").resolve()
MAX_BODY = 1_000_000
MAX_PROMPT_CHARS = 8_000
MAX_MESSAGES = 30
MAX_TEXT_CHARS = 8_000
CHAT_HISTORY_FILENAME = "chat_history.json"
CHAT_HISTORY_VERSION = 2
MAX_CHAT_HISTORY_MESSAGES = 20
MAX_CHAT_HISTORY_CHARS = 4_000
MAX_CHAT_THREADS = 30
MAX_CHAT_THREAD_TITLE = 80
BACKUP_META_FILENAME = "backup_meta.json"
WEB_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}
API_PREFIX = "/api/"


def _safe_message(value: Any, limit: int = 400) -> str:
    text = str(value or "").strip()
    text = redact_secrets(text, limit)
    text = "".join(ch if (ord(ch) >= 32 or ch in "\n\t") else " " for ch in text)
    return text[:limit] or "request failed"


def _reject_json_constant(_value: str) -> Any:
    raise ValueError("non-standard JSON number")


def _loopback_host(host: Any) -> str:
    raw = str(host if host is not None else "").strip()
    if not raw:
        raise ValueError("host must be a loopback address")
    if raw.lower() == "localhost":
        return "127.0.0.1"
    candidate = raw
    if candidate.startswith("[") and candidate.endswith("]"):
        candidate = candidate[1:-1]
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        raise ValueError("host must be a loopback address such as 127.0.0.1") from None
    if not address.is_loopback:
        raise ValueError("the Command Center only binds to a loopback address")
    if address.version == 6:
        return address.compressed
    return address.compressed


# ----------------------------------------------------------------------
# HTTP server and handler
# ----------------------------------------------------------------------


class _ControlHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OffGridCommandCenter/1.0"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    @property
    def app(self) -> ControlCenterApp:
        return self.server.app  # type: ignore[attr-defined]

    # -- response writing ----------------------------------------------
    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
        )

    def _send_bytes(
        self,
        code: int,
        content_type: str,
        body: bytes,
        *,
        cache: str = "no-store",
        extra: Optional[Mapping[str, str]] = None,
    ) -> None:
        self.send_response(int(code))
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self._security_headers()
        for key, value in (extra or {}).items():
            self.send_header(key, str(value))
        self.end_headers()
        if body and self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                self.close_connection = True

    def _send_json(
        self, code: int, payload: Mapping[str, Any], extra: Optional[Mapping[str, str]] = None
    ) -> None:
        try:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError):
            code = 500
            body = b'{"ok":false,"error":"internal response error","code":500}'
        self._send_bytes(
            code,
            "application/json; charset=utf-8",
            body,
            cache="no-store",
            extra=extra,
        )

    def _send_error(
        self, code: int, message: Any, extra: Optional[Mapping[str, str]] = None
    ) -> None:
        self._send_json(
            code,
            {"ok": False, "error": _safe_message(message), "code": int(code)},
            extra=extra,
        )

    # -- methods --------------------------------------------------------
    def _normalized_host_header(self) -> Optional[str]:
        """Return a safe loopback Host value, or None when it is not allowed."""

        values = self.headers.get_all("Host") if self.headers is not None else None
        if not values or len(values) != 1:
            return None
        raw = str(values[0] or "").strip().lower()
        if not raw or any(char in raw for char in " \t\r\n/\\@?#,;"):
            return None
        try:
            server_port = int(getattr(self.server, "port", self.server.server_address[1]))
        except Exception:  # noqa: BLE001
            return None
        if raw.startswith("["):
            end = raw.find("]")
            if end <= 1:
                return None
            host = raw[1:end]
            rest = raw[end + 1 :]
            if rest:
                if not rest.startswith(":") or not rest[1:].isdigit():
                    return None
                port = int(rest[1:])
                if port < 1 or port > 65535 or port != server_port:
                    return None
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                return None
            if address.version != 6 or not address.is_loopback:
                return None
            return raw
        if raw.count(":") > 1:
            return None
        host, separator, port_text = raw.partition(":")
        if not host:
            return None
        if separator:
            if not port_text.isdigit():
                return None
            port = int(port_text)
            if port < 1 or port > 65535 or port != server_port:
                return None
        if host == "localhost":
            return raw
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return None
        if address.version != 4 or not address.is_loopback:
            return None
        return raw

    def _host_allowed(self) -> bool:
        if self._normalized_host_header() is None:
            self.close_connection = True
            if str(getattr(self, "command", "")).upper() in ("POST", "PUT", "PATCH", "DELETE"):
                self._drain_unread_body()
            self._send_error(403, "the Host header must use a loopback address")
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        try:
            if not self._host_allowed():
                return
            split = urllib.parse.urlsplit(self.path)
            path = split.path or "/"
            if path == "/health" or path.startswith(API_PREFIX):
                code, payload = self.app.handle_get(path, split.query)
                self._send_json(code, payload)
                return
            self._serve_static(path)
        except Exception:  # noqa: BLE001 - never leak a stack trace
            self._send_error(500, "The local Command Center could not complete this request.")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        try:
            if not self._host_allowed():
                return
            split = urllib.parse.urlsplit(self.path)
            path = split.path or "/"
            if not path.startswith(API_PREFIX):
                self.close_connection = True
                self._drain_unread_body()
                self._send_error(404, "not found")
                return
            if path not in ALLOWED_POST_PATHS:
                self.close_connection = True
                self._drain_unread_body()
                self._send_error(404, "not found")
                return
            if not self._same_origin():
                return
            body = self._read_json()
            if body is None:
                return
            code, payload = self.app.handle_post(path, body)
            self._send_json(code, payload)
        except Exception:  # noqa: BLE001 - never leak a stack trace
            self._send_error(500, "The local Command Center could not complete this request.")

    def do_OPTIONS(self) -> None:  # noqa: N802
        try:
            if not self._host_allowed():
                return
            self._send_bytes(
                204,
                "",
                b"",
                cache="no-store",
                extra={"Allow": "GET, HEAD, POST, OPTIONS"},
            )
        except Exception:  # noqa: BLE001
            self._send_error(500, "The local Command Center could not complete this request.")

    def do_PUT(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def _method_not_allowed(self) -> None:
        if not self._host_allowed():
            return
        self.close_connection = True
        self._drain_unread_body()
        self._send_error(405, "method not allowed", {"Allow": "GET, HEAD, POST, OPTIONS"})

    # -- static files ---------------------------------------------------
    def _serve_static(self, path: str) -> None:
        raw = urllib.parse.unquote(path or "/")
        if "\x00" in raw or "\\" in raw:
            self._send_error(404, "not found")
            return
        if raw in ("/", "/index.html"):
            relative = "index.html"
            base = WEB_DIR
        elif raw.startswith("/assets/"):
            # Shared character art and other canonical assets live in
            # offgrid/web/assets and are served read-only to the Command Center.
            relative = raw[len("/assets/"):]
            parts = relative.split("/")
            if not relative or any(part in ("", ".", "..") or part.startswith(".") for part in parts):
                self._send_error(404, "not found")
                return
            base = WEB_ASSETS_DIR
        else:
            relative = raw.lstrip("/")
            parts = relative.split("/")
            if not relative or any(part in ("", ".", "..") or part.startswith(".") for part in parts):
                self._send_error(404, "not found")
                return
            base = WEB_DIR
        suffix = Path(relative).suffix.lower()
        if suffix not in WEB_CONTENT_TYPES:
            self._send_error(404, "not found")
            return
        try:
            base_resolved = base.resolve()
            candidate = (base_resolved / relative).resolve()
            candidate.relative_to(base_resolved)
        except (OSError, ValueError, RuntimeError):
            self._send_error(404, "not found")
            return
        if not candidate.is_file():
            self._send_error(404, "not found")
            return
        try:
            body = candidate.read_bytes()
        except OSError:
            self._send_error(404, "not found")
            return
        self._send_bytes(
            200,
            WEB_CONTENT_TYPES[suffix],
            body,
            cache="no-cache",
        )

    # -- request security and JSON parsing -----------------------------
    def _drain_unread_body(self, limit: int = MAX_BODY) -> None:
        """Read a small unread body so an early error response is delivered cleanly."""
        headers = getattr(self, "headers", None)
        if headers is None or headers.get("Transfer-Encoding"):
            return
        raw_length = headers.get("Content-Length")
        if raw_length is None:
            return
        try:
            length = int(str(raw_length).strip())
        except (TypeError, ValueError):
            return
        if length <= 0 or length > limit:
            return
        try:
            self.rfile.read(length)
        except (OSError, ValueError):
            pass

    def _reject_cross_origin(self, message: str) -> bool:
        self.close_connection = True
        self._drain_unread_body()
        self._send_error(403, message)
        return False

    def _same_origin(self) -> bool:
        if not self._host_allowed():
            return False
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if fetch_site == "cross-site":
            return self._reject_cross_origin("cross-site requests are not allowed")
        origins = self.headers.get_all("Origin") if self.headers is not None else None
        if origins:
            if len(origins) != 1:
                return self._reject_cross_origin("cross-origin requests are not allowed")
            origin = str(origins[0] or "").strip()
            try:
                parsed = urllib.parse.urlsplit(origin)
            except ValueError:
                parsed = None
            host = self._normalized_host_header()
            if (
                parsed is None
                or host is None
                or parsed.scheme.lower() != "http"
                or not parsed.netloc
                or parsed.netloc.lower() != host
                or parsed.path not in ("", "/")
                or parsed.query
                or parsed.fragment
                or parsed.username is not None
                or parsed.password is not None
            ):
                return self._reject_cross_origin("cross-origin requests are not allowed")
        return True

    def _read_json(self) -> Optional[Dict[str, Any]]:
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self.close_connection = True
            self._drain_unread_body()
            self._send_error(415, "Content-Type must be application/json")
            return None
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            self._send_error(400, "Transfer-Encoding is not supported")
            return None
        encoding = (self.headers.get("Content-Encoding") or "").strip().lower()
        if encoding not in ("", "identity"):
            self.close_connection = True
            self._drain_unread_body()
            self._send_error(415, "Content-Encoding is not supported")
            return None
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self.close_connection = True
            self._send_error(400, "Content-Length is required")
            return None
        try:
            length = int(str(raw_length).strip())
        except (TypeError, ValueError):
            self.close_connection = True
            self._send_error(400, "invalid Content-Length")
            return None
        if length <= 0:
            self.close_connection = True
            self._send_error(400, "request body is required")
            return None
        if length > MAX_BODY:
            self.close_connection = True
            self._send_error(413, "request body is too large")
            return None
        try:
            raw = self.rfile.read(length)
        except OSError:
            self._send_error(400, "request body could not be read")
            return None
        if len(raw) != length:
            self._send_error(400, "request body was incomplete")
            return None
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            self._send_error(400, "request body must be UTF-8 JSON")
            return None
        try:
            body = json.loads(text, parse_constant=_reject_json_constant)
        except ValueError:
            self._send_error(400, "request body must be valid JSON")
            return None
        if not isinstance(body, dict):
            self._send_error(400, "request body must be a JSON object")
            return None
        return body


class ControlCenterServer(OffGridHTTPServer):
    """Loopback-only threaded HTTP server for the Command Center."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        root: Path,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        config: Optional[Config] = None,
        app: Optional[ControlCenterApp] = None,
        **app_kwargs: Any,
    ) -> None:
        self.root = Path(root).expanduser()
        self.host = _loopback_host(host)
        if ":" in self.host:
            self.address_family = socket.AF_INET6
        if isinstance(port, bool):
            raise ValueError("port must be a whole number")
        try:
            port_number = int(port)
        except (TypeError, ValueError):
            raise ValueError("port must be a whole number") from None
        if port_number < 0 or port_number > 65535:
            raise ValueError("port must be between 0 and 65535")
        if app is None:
            from .control_center import ControlCenterApp

            app = ControlCenterApp(self.root, config=config, **app_kwargs)
        self.app = app
        self.httpd = self
        super().__init__((self.host, port_number), _ControlHandler)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        host = self.host
        if ":" in host:
            host = f"[{host}]"
        return f"http://{host}:{self.port}/"

    def stop(self) -> None:
        try:
            self.shutdown()
        finally:
            self.server_close()

    def __enter__(self) -> "ControlCenterServer":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.stop()
        return False


def make_server(
    root: Path,
    host: str = "127.0.0.1",
    port: int = 0,
    config: Optional[Config] = None,
    **kwargs: Any,
) -> ControlCenterServer:
    """Create a ready-to-serve loopback Command Center server."""

    return ControlCenterServer(root, host=host, port=port, config=config, **kwargs)


__all__ = [
    "ALLOWED_GET_PATHS",
    "ALLOWED_POST_PATHS",
    "API_PREFIX",
    "ControlCenterServer",
    "MAX_BODY",
    "WEB_ASSETS_DIR",
    "WEB_CONTENT_TYPES",
    "WEB_DIR",
    "make_server",
]
