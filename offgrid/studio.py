"""OffGrid Studio: the team in one local browser app.

The app is a customized copy of llama.cpp's MIT server web UI.  Everything it
shows is served by this module: the static chat interface, a small team panel,
and an OpenAI-compatible endpoint that turns one chat message into one full
OffGrid run (planner, coder, reviewer, tester, lead).

It is deliberately plain ``http.server``.  OffGrid has no runtime dependencies,
and the model server is still whatever llama.cpp, Ollama or LM Studio the user
already runs on localhost.  The browser app is just a new front door to that
same team.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import io
import ipaddress
import json
import math
import queue
import secrets
import threading
import zlib
import time
import urllib.parse
import uuid
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .agents import ROSTER, load_custom_agents
from .config import Config
from .home import HomeSetup, HomeSetupError
from .orchestrator import RunResult, Team
from .phone import DEFAULT_PORT as PHONE_DEFAULT_PORT
from .phone import PhoneError, PhoneGateway
from .private import mode_of
from .providers import ProviderError, open_provider
from .session import SessionLog
from .ui import UI
from .workspace import Workspace

WEB_DIR = Path(__file__).resolve().parent / "web"
MODEL_ID = "offgrid"
STUDIO_COOKIE = "offgrid_studio"
STUDIO_IDLE_SECONDS = 30 * 60
STUDIO_SESSION_SECONDS = 8 * 60 * 60
STUDIO_MAX_SESSIONS = 8
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 60
MAX_BODY = 1_000_000
MIN_GZIP_BYTES = 256
CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".ico": "image/x-icon",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}


class StudioError(Exception):
    """The Studio could not start a run."""


def load_access_key_file(path: Any) -> str:
    """Read an access key from a private regular file.

    POSIX group/other permission bits are refused rather than silently
    accepting a key that another local user can read.  Windows ACLs are left to
    the operating system because mode bits there do not describe access.
    """

    target = Path(str(path or "")).expanduser()
    if target.is_symlink():
        raise StudioError("access key file must not be a symlink")
    if not target.is_file():
        raise StudioError("access key file was not found")
    mode = mode_of(target)
    if mode is not None and mode & 0o077:
        raise StudioError(
            f"access key file is not private; run chmod 600 {target}"
        )
    try:
        key = target.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as exc:
        raise StudioError(f"access key file could not be read: {exc}") from None
    if not key:
        raise StudioError("access key file is empty")
    return key


class StudioSessionStore:
    """Process-local Studio login sessions with idle and absolute expiry."""

    def __init__(
        self,
        idle_seconds: float = STUDIO_IDLE_SECONDS,
        ttl_seconds: float = STUDIO_SESSION_SECONDS,
        max_sessions: int = STUDIO_MAX_SESSIONS,
        clock: Any = None,
    ) -> None:
        self.idle_seconds = max(1.0, float(idle_seconds))
        self.ttl_seconds = max(self.idle_seconds, float(ttl_seconds))
        self.max_sessions = max(1, int(max_sessions))
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, float]] = {}

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def _now(self) -> float:
        return float(self._clock())

    def _prune_locked(self, now: float) -> bool:
        expired = [
            key
            for key, item in self._sessions.items()
            if item["expires"] <= now
            or now - item["last_seen"] >= self.idle_seconds
        ]
        for key in expired:
            self._sessions.pop(key, None)
        return bool(expired)

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        digest = self._digest(token)
        now = self._now()
        with self._lock:
            self._prune_locked(now)
            if len(self._sessions) >= self.max_sessions:
                oldest = min(
                    self._sessions,
                    key=lambda key: self._sessions[key]["last_seen"],
                )
                self._sessions.pop(oldest, None)
            self._sessions[digest] = {
                "created": now,
                "last_seen": now,
                "expires": now + self.ttl_seconds,
            }
        return token

    def validate(self, token: str, *, touch: bool = True) -> bool:
        digest = self._digest(token)
        now = self._now()
        with self._lock:
            self._prune_locked(now)
            item = self._sessions.get(digest)
            if not item:
                return False
            if touch:
                item["last_seen"] = now
            return True

    def revoke(self, token: str) -> None:
        digest = self._digest(token)
        with self._lock:
            self._sessions.pop(digest, None)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def count(self) -> int:
        with self._lock:
            self._prune_locked(self._now())
            return len(self._sessions)

    def remaining(self, token: str) -> float:
        digest = self._digest(token)
        now = self._now()
        with self._lock:
            self._prune_locked(now)
            item = self._sessions.get(digest)
            if not item:
                return 0.0
            return max(
                0.0,
                min(
                    item["expires"] - now,
                    self.idle_seconds - (now - item["last_seen"]),
                ),
            )


class LoginRateLimiter:
    """Limit failed access-key attempts per client address."""

    def __init__(
        self,
        max_failures: int = LOGIN_MAX_FAILURES,
        window_seconds: float = LOGIN_WINDOW_SECONDS,
        clock: Any = None,
    ) -> None:
        self.max_failures = max(1, int(max_failures))
        self.window_seconds = max(1.0, float(window_seconds))
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._failures: Dict[str, List[float]] = {}

    def _prune_locked(self, peer: str, now: float) -> None:
        cutoff = now - self.window_seconds
        failures = [item for item in self._failures.get(peer, []) if item > cutoff]
        if failures:
            self._failures[peer] = failures
        else:
            self._failures.pop(peer, None)

    def retry_after(self, peer: str) -> int:
        now = float(self._clock())
        with self._lock:
            self._prune_locked(peer, now)
            failures = self._failures.get(peer, [])
            if len(failures) < self.max_failures:
                return 0
            return max(1, math.ceil(failures[0] + self.window_seconds - now))

    def fail(self, peer: str) -> None:
        now = float(self._clock())
        with self._lock:
            self._prune_locked(peer, now)
            self._failures.setdefault(peer, []).append(now)

    def success(self, peer: str) -> None:
        with self._lock:
            self._failures.pop(peer, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


class _StaticAssetCache:
    """Keep static Studio files in memory and revalidate them by file metadata.

    The browser bundle is several megabytes and is requested repeatedly while
    developing.  Reading it from disk for every request is unnecessary; the
    cache is per Studio process, never written to disk, and a changed mtime or
    size reloads the entry.  The ETag is derived from the bytes themselves so a
    revalidation cannot claim an old body is current.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: Dict[str, Tuple[int, int, bytes, str]] = {}

    def get(self, path: Path) -> Tuple[bytes, str]:
        stat = path.stat()
        key = str(path)
        with self._lock:
            entry = self._entries.get(key)
            if entry and entry[0] == stat.st_mtime_ns and entry[1] == stat.st_size:
                return entry[2], entry[3]
        body = path.read_bytes()
        # Re-stat after the read: if the file changed in the meantime, a later
        # request will see different metadata and refresh the cache again.
        stat = path.stat()
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        with self._lock:
            self._entries[key] = (stat.st_mtime_ns, stat.st_size, body, etag)
        return body, etag


# --------------------------------------------------------------------------
# running the team
# --------------------------------------------------------------------------
class StudioRunner:
    """A serialized Team behind the browser app.

    One Team keeps the running conversation history and memory.  The lock is
    important: two browser requests must never edit the same workspace at once.
    """

    def __init__(self, config: Config, workspace: Workspace) -> None:
        self.config = config
        self.workspace = workspace
        self._lock = threading.Lock()
        self._team: Optional[Team] = None
        self._home_setup: Optional[HomeSetup] = None
        self._phone_gateway: Optional[PhoneGateway] = None
        self._phone_lock = threading.Lock()
        self._session = SessionLog(workspace.root, config.session_dir)
        self.custom_agents, self.warnings = load_custom_agents(
            Path(workspace.root)
            / getattr(config, "agents_file", ".offgrid/agents.json")
        )
        self.ui = UI(config)

    def _build_team(self) -> Team:
        provider = open_provider(self.config)
        ok, message = provider.health()
        if not ok:
            raise StudioError(message)
        if self.config.fleet:
            from .fleet import Fleet, FleetProvider

            provider = FleetProvider(provider, Fleet(self.config).load(), self.config)
        team = Team(
            provider,
            self.workspace,
            self.config,
            self.ui,
            memory=self._memory(),
            library=self._library(),
            council=self._council(),
        )
        team.session_source = self._session.session_id
        return team

    def _memory(self) -> Any:
        if not self.config.memory:
            return None
        from .memory import MemoryStore
        from .semantics import load_lexicon

        lexicon = load_lexicon(Path(self.workspace.root) / self.config.lexicon_file)
        return MemoryStore(
            Path(self.workspace.root) / self.config.memory_dir / "memory.db",
            lexicon=lexicon,
        )

    def _library(self) -> Any:
        from .library import Library
        from .semantics import load_lexicon

        lexicon = load_lexicon(Path(self.workspace.root) / self.config.lexicon_file)
        return Library(Path(self.workspace.root) / self.config.library_dir, lexicon=lexicon)

    def _council(self) -> Any:
        from .council import Council

        return Council(self.config)

    def run(self, task: str) -> Dict[str, Any]:
        task = (task or "").strip()
        if not task:
            raise StudioError("empty message")
        with self._lock:
            if self._team is None:
                self._team = self._build_team()
            result = self._team.run(task, verify_override=self.config.verify_command)
            self._session.record_run(result)
            return _reply(result)

    def _home(self) -> HomeSetup:
        if self._home_setup is None:
            self._home_setup = HomeSetup(self.config, self.workspace.root)
        return self._home_setup

    def home_status(self) -> Dict[str, Any]:
        return self._home().status()

    def home_scan(self, url: Any, token: Any) -> Dict[str, Any]:
        return self._home().scan(url, token)

    def home_preview(
        self,
        url: Any,
        token: Any,
        name: Any,
        entities: Any,
        allow_control: bool = False,
    ) -> Dict[str, Any]:
        return self._home().preview(
            url, token, name, entities, allow_control=allow_control
        )

    def home_undo(self) -> Dict[str, Any]:
        return self._home().undo()

    def home_recipe_enable(
        self,
        recipe_id: Any,
        expected_home: Any = None,
        expected_entity: Any = None,
    ) -> Dict[str, Any]:
        return self._home().enable_recipe(
            recipe_id, expected_home, expected_entity
        )

    def home_recipe_remove(
        self,
        recipe_id: Any,
        expected_home: Any = None,
        expected_entity: Any = None,
    ) -> Dict[str, Any]:
        return self._home().remove_recipe(
            recipe_id, expected_home, expected_entity
        )

    def home_connect(
        self,
        url: Any,
        token: Any,
        name: Any,
        entities: Any,
        allow_control: bool = False,
    ) -> Dict[str, Any]:
        return self._home().connect(
            url, token, name, entities, allow_control=allow_control
        )

    # -- local phone access ---------------------------------------------
    def _phone(self) -> PhoneGateway:
        with self._phone_lock:
            if self._phone_gateway is None:
                port = int(getattr(self.config, "phone_port", 0) or PHONE_DEFAULT_PORT)
                self._phone_gateway = PhoneGateway(
                    self.workspace.root, self.config, port=port
                )
            return self._phone_gateway

    def phone_status(self) -> Dict[str, Any]:
        with self._phone_lock:
            gateway = self._phone_gateway
        if gateway is None:
            return {
                "available": True,
                "running": False,
                "address": "",
                "port": 0,
                "url": "",
                "paired": 0,
                "pairing": None,
                "expires_in": 0,
            }
        return gateway.summary()

    def phone_pair(self) -> Dict[str, Any]:
        return self._phone().pair()

    def phone_stop(self) -> Dict[str, Any]:
        with self._phone_lock:
            gateway = self._phone_gateway
            self._phone_gateway = None
        if gateway is not None:
            gateway.stop(revoke=True)
        return {"ok": True, "running": False, "paired": 0}

    def phone_shutdown(self) -> None:
        with self._phone_lock:
            gateway = self._phone_gateway
            self._phone_gateway = None
        if gateway is not None:
            # Keep paired sessions across a Studio restart; "Stop phone access"
            # is the explicit revoke action.
            gateway.stop(revoke=False)

    def info(self) -> Dict[str, Any]:
        agents: List[Dict[str, Any]] = []
        for spec in ROSTER.values():
            agents.append(
                {
                    "key": spec.key,
                    "name": spec.name,
                    "title": spec.title,
                    "tools": list(spec.tools),
                    "custom": False,
                }
            )
        for spec in self.custom_agents.values():
            agents.append(
                {
                    "key": spec.key,
                    "name": spec.name,
                    "title": spec.title,
                    "tools": list(spec.tools),
                    "custom": True,
                }
            )
        deferred = bool(getattr(self.config, "model_deferred", False))
        warnings = list(self.warnings)
        if deferred:
            warnings.append(
                "No model is configured yet. Start Ollama, LM Studio, or "
                "llama-server, then restart OffGrid, or use the setup page to "
                "connect it or download a model."
            )
        return {
            "app": "OffGrid Studio",
            "workspace": str(self.workspace.root),
            "endpoint": "" if deferred else self.config.resolved_endpoint(),
            "model": "no model selected" if deferred else (self.config.model or "auto"),
            "deferred": deferred,
            "agents": agents,
            "custom_agents": len(self.custom_agents),
            "warnings": warnings,
        }

    def busy(self) -> bool:
        return self._lock.locked()


def _reply(result: RunResult) -> Dict[str, Any]:
    """Turn a full run into the one message the chat surface should show."""
    summary = (result.summary or "").strip() or "The team finished without a summary."
    lines = [summary]
    if result.changed:
        lines.extend(["", "**Changed:** " + ", ".join(result.changed[:12])])
    if result.verify_command:
        if result.verify_ok is True:
            lines.extend(["", "**Verified:** `" + result.verify_command + "`"])
        elif result.verify_ok is False:
            lines.extend(
                ["", "**Verification failed:** `" + result.verify_command + "`"]
            )
        else:
            lines.extend(
                ["", "**Not verified:** `" + result.verify_command + "`"]
            )
    if result.runs:
        detail = ", ".join(
            f"{run.agent} ({run.turns} turn{'s' if run.turns != 1 else ''})"
            for run in result.runs[:8]
        )
        lines.extend(["", "**Agents:** " + detail])
    stats = result.stats
    prompt_tokens = int(getattr(stats, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(stats, "completion_tokens", 0) or 0)
    return {
        "content": "\n".join(lines),
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
        "meta": {
            "changed": list(result.changed),
            "verify": {
                "command": result.verify_command,
                "ok": result.verify_ok,
            },
            "agents": [
                {
                    "agent": run.agent,
                    "turns": run.turns,
                    "tool_calls": run.tool_calls,
                }
                for run in result.runs
            ],
        },
    }


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def _json_bytes(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _accepts_gzip(value: str) -> bool:
    """Return true only for an explicitly acceptable gzip coding."""
    wildcard = False
    for part in (value or "").split(","):
        fields = part.strip().split(";")
        token = fields[0].strip().lower()
        if token not in ("gzip", "*"):
            continue
        quality = 1.0
        for field in fields[1:]:
            key, _, raw = field.strip().partition("=")
            if key.strip().lower() == "q":
                try:
                    quality = float(raw)
                except ValueError:
                    quality = 0.0
        if token == "gzip":
            return quality > 0
        wildcard = quality > 0
    return wildcard


def _last_user_message(messages: Any) -> str:
    if not isinstance(messages, list):
        return ""
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
            return "".join(parts).strip()
    return ""


class _StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OffGrid"
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:  # keep the console quiet
        return

    def do_GET(self) -> None:
        self.server.studio.handle_get(self)  # type: ignore[attr-defined]

    def do_POST(self) -> None:
        self.server.studio.handle_post(self)  # type: ignore[attr-defined]

    def do_OPTIONS(self) -> None:
        studio = self.server.studio  # type: ignore[attr-defined]
        if not studio._require_host(self):
            return
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_response(self, code: int, message: Optional[str] = None) -> None:
        """Attach the common security headers to every response."""

        super().send_response(code, message)
        StudioServer._security_headers(self)  # type: ignore[name-defined]


class StudioServer:
    """Threaded local server; bind to loopback unless an access key is set."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8099,
        runner: Optional[StudioRunner] = None,
        api_key: str = "",
        session_idle_seconds: float = STUDIO_IDLE_SECONDS,
        session_ttl_seconds: float = STUDIO_SESSION_SECONDS,
        login_max_attempts: int = LOGIN_MAX_FAILURES,
        login_window_seconds: float = LOGIN_WINDOW_SECONDS,
    ) -> None:
        self.host = str(host or "").strip()
        self.runner = runner
        self.api_key = (api_key or "").strip()
        # The browser gets a separate random session token instead of the
        # master key.  Loopback cookies are shared by every port on the same
        # host, so keeping the access key out of them limits what another local
        # web service can learn if the user visits it with the Studio cookie
        # present.
        self.sessions = StudioSessionStore(
            idle_seconds=session_idle_seconds,
            ttl_seconds=session_ttl_seconds,
        )
        self.login_limiter = LoginRateLimiter(
            max_failures=login_max_attempts,
            window_seconds=login_window_seconds,
        )
        self.verbose = False
        self._assets = _StaticAssetCache()
        self.httpd = ThreadingHTTPServer((host, port), _StudioHandler)
        self.httpd.daemon_threads = True
        self.httpd.studio = self  # type: ignore[attr-defined]

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    @property
    def url(self) -> str:
        host = self.host
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        if ":" in host:
            if host.startswith("[") and host.endswith("]"):
                host = host[1:-1]
            # RFC 6874 puts the IPv6 zone separator in the URI authority as
            # %25, while the bind address and Host parser use the raw zone.
            host = f"[{host.replace('%', '%25', 1)}]"
        return f"http://{host}:{self.port}/"

    def serve_forever(self) -> None:
        self.httpd.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.sessions.clear()
        self.login_limiter.clear()
        if self.runner is not None and hasattr(self.runner, "phone_shutdown"):
            try:
                self.runner.phone_shutdown()
            except Exception:
                pass

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _security_headers(handler: BaseHTTPRequestHandler) -> None:
        """Deny framing and cross-origin resource reads for every response.

        Studio is a local control surface.  A page on another origin must not
        be able to clickjack a button or read a JSON response through a
        browser, even when the local HTTP server is unauthenticated.
        """

        handler.send_header("X-Frame-Options", "DENY")
        handler.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        handler.send_header("Cross-Origin-Resource-Policy", "same-origin")

    @staticmethod
    def _send(
        handler: BaseHTTPRequestHandler,
        code: int,
        content_type: str,
        body: bytes,
        cache: str = "no-store",
        extra: Optional[Dict[str, str]] = None,
        compress: bool = False,
    ) -> None:
        encoded = False
        if (
            compress
            and len(body) >= MIN_GZIP_BYTES
            and _accepts_gzip(handler.headers.get("Accept-Encoding", ""))
        ):
            candidate = gzip.compress(body, compresslevel=6)
            if len(candidate) < len(body):
                body = candidate
                encoded = True
        handler.send_response(code)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", cache)
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        if compress:
            handler.send_header("Vary", "Accept-Encoding")
            if encoded:
                handler.send_header("Content-Encoding", "gzip")
        for key, value in (extra or {}).items():
            handler.send_header(key, value)
        handler.end_headers()
        if body:
            try:
                handler.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                handler.close_connection = True

    @staticmethod
    def _send_not_modified(
        handler: BaseHTTPRequestHandler,
        cache: str,
        etag: str,
    ) -> None:
        handler.send_response(304)
        handler.send_header("ETag", etag)
        handler.send_header("Cache-Control", cache)
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.end_headers()

    def _send_json(
        self,
        handler: BaseHTTPRequestHandler,
        code: int,
        payload: Dict[str, Any],
        extra: Optional[Dict[str, str]] = None,
    ) -> None:
        self._send(
            handler,
            code,
            "application/json; charset=utf-8",
            _json_bytes(payload),
            extra=extra,
            compress=True,
        )

    def _send_error(
        self, handler: BaseHTTPRequestHandler, code: int, message: str
    ) -> None:
        self._send_json(
            handler,
            code,
            {"error": {"message": message, "type": "offgrid_error", "code": code}},
        )

    @staticmethod
    def _secret_matches(supplied: Any, expected: str) -> bool:
        """Compare credentials without an early-exit timing side channel."""

        return hmac.compare_digest(
            str(supplied or "").encode("utf-8"),
            str(expected or "").encode("utf-8"),
        )

    @staticmethod
    def _parse_ip_literal(
        hostname: str, *, uri_zone: bool = False
    ) -> Optional[Any]:
        """Parse an IPv4/IPv6 literal, accepting RFC 6874 zones for IPv6.

        A raw bind or peer address keeps its zone separator literal.  Only an
        RFC 6874 URI authority percent-encodes it as ``%25``; ``uri_zone``
        selects that form.  Decode it only after proving that the address
        before it is IPv6; a value such as ``127.0.0.1%00`` must remain invalid
        rather than becoming a loopback address.
        """

        candidate = hostname
        if uri_zone and ":" in candidate and "%25" in candidate:
            address, _, encoded_zone = candidate.partition("%25")
            try:
                base = ipaddress.ip_address(address)
            except ValueError:
                return None
            if base.version != 6:
                return None
            zone = urllib.parse.unquote(encoded_zone)
            if not zone or any(ord(ch) < 32 or ord(ch) == 127 for ch in zone):
                return None
            candidate = f"{address}%{zone}"
        try:
            return ipaddress.ip_address(candidate)
        except ValueError:
            return None

    @staticmethod
    def _host_name(value: Any) -> str:
        """Return a normalized hostname from a Host header, or ``""``.

        A Host header has no legitimate path, query, fragment, userinfo, comma
        or whitespace.  Rejecting those forms also keeps the comparison below
        from being bypassed by a malformed authority.
        """

        raw = str(value or "").strip()
        if (
            not raw
            or "@" in raw
            or any(ch in raw for ch in "/\\?#,")
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)
        ):
            return ""
        try:
            parsed = urllib.parse.urlsplit("//" + raw)
            # Force parsing of the port too: a malformed authority must not be
            # treated as a valid local host.
            _ = parsed.port
        except ValueError:
            return ""
        if (
            parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            return ""
        hostname = (parsed.hostname or "").strip().lower().rstrip(".")
        if not hostname:
            return ""
        ip = StudioServer._parse_ip_literal(hostname, uri_zone=True)
        if ip is None:
            # A colon means this was an IPv6 literal attempt.  Returning its
            # malformed spelling could match a raw bind host such as %25.
            return "" if ":" in hostname else hostname
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        return str(ip)

    @staticmethod
    def _is_loopback_host(hostname: str) -> bool:
        if hostname == "localhost":
            return True
        ip = StudioServer._parse_ip_literal(hostname)
        if ip is None:
            return False
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        return bool(ip.is_loopback)

    def _peer_allowed(self, handler: BaseHTTPRequestHandler) -> bool:
        """Allow non-loopback peers only when an access key protects Studio."""
        if self.api_key:
            return True
        address = getattr(handler, "client_address", None)
        if not isinstance(address, (tuple, list)) or not address:
            return False
        return self._is_loopback_host(str(address[0]))

    def _host_allowed(self, handler: BaseHTTPRequestHandler) -> bool:
        """Reject DNS-rebinding Host headers.

        The browser same-origin check alone cannot tell an attacker-controlled
        name that resolves to 127.0.0.1 from the Studio page itself.  Accept
        only loopback names, the address Studio was bound to, or (for a server
        deliberately exposed with an access key) arbitrary hosts protected by
        that key.
        """

        hostname = self._host_name(handler.headers.get("Host", ""))
        if not hostname:
            return False
        # A keyed Studio may be reached through a LAN hostname or alias; the
        # key and session cookie are the boundary, not the spelling of Host.
        if self.api_key:
            return True
        bound = str(self.host or "").strip().lower().rstrip(".")
        if not bound:
            return self._is_loopback_host(hostname)
        bound_ip = StudioServer._parse_ip_literal(bound)
        if bound_ip is None:
            return hostname == bound or self._is_loopback_host(hostname)
        mapped = getattr(bound_ip, "ipv4_mapped", None)
        if mapped is not None:
            bound_ip = mapped
        return hostname == str(bound_ip) or self._is_loopback_host(hostname)

    def _require_host(self, handler: BaseHTTPRequestHandler) -> bool:
        if not self._peer_allowed(handler):
            handler.close_connection = True
            self._send_error(
                handler, 403, "remote Studio access requires an access key"
            )
            return False
        if self._host_allowed(handler):
            return True
        # The request body, if any, was not consumed.  Do not let it become
        # the next request line on a keep-alive connection.
        handler.close_connection = True
        self._send_error(handler, 403, "unexpected Host header")
        return False

    @staticmethod
    def _cookie_token(handler: BaseHTTPRequestHandler) -> str:
        cookie = SimpleCookie()
        try:
            cookie.load(handler.headers.get("Cookie", ""))
        except Exception:
            return ""
        morsel = cookie.get(STUDIO_COOKIE)
        return str(morsel.value or "") if morsel else ""

    def _authorized(
        self, handler: BaseHTTPRequestHandler, *, touch: bool = True
    ) -> bool:
        if not self.api_key:
            return True
        auth = handler.headers.get("Authorization", "")
        if self._secret_matches(auth, f"Bearer {self.api_key}"):
            return True
        token = self._cookie_token(handler)
        return bool(token and self.sessions.validate(token, touch=touch))

    def _require_auth(
        self, handler: BaseHTTPRequestHandler, *, touch: bool = True
    ) -> bool:
        if self._authorized(handler, touch=touch):
            return True
        handler.close_connection = True
        self._send_error(
            handler,
            401,
            "missing, expired, or invalid OffGrid Studio access key",
        )
        return False

    @staticmethod
    def _safe_local_path(path: Any) -> str:
        """Only redirect back into Studio; never to another origin."""

        target = str(path or "/")
        if not target.startswith("/") or target.startswith("//"):
            return "/"
        if "\\" in target or any(ord(ch) < 32 or ord(ch) == 127 for ch in target):
            return "/"
        return target

    @staticmethod
    def _session_cookie(value: str, max_age: int) -> str:
        cookie = SimpleCookie()
        cookie[STUDIO_COOKIE] = value
        cookie[STUDIO_COOKIE]["path"] = "/"
        cookie[STUDIO_COOKIE]["httponly"] = True
        cookie[STUDIO_COOKIE]["samesite"] = "Strict"
        cookie[STUDIO_COOKIE]["max-age"] = str(max(0, int(max_age)))
        if max_age <= 0:
            cookie[STUDIO_COOKIE]["expires"] = "Thu, 01 Jan 1970 00:00:00 GMT"
        return cookie.output(header="").strip()

    def _redirect(self, handler: BaseHTTPRequestHandler, location: str) -> None:
        handler.send_response(302)
        handler.send_header("Location", location)
        handler.send_header("Content-Length", "0")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.end_headers()

    def _redirect_login(self, handler: BaseHTTPRequestHandler, path: str) -> None:
        target = self._safe_local_path(path)
        location = "/login"
        if target != "/":
            location += "?next=" + urllib.parse.quote(target, safe="")
        self._redirect(handler, location)

    def _serve_login(self, handler: BaseHTTPRequestHandler) -> None:
        if not self.api_key:
            self._redirect(handler, "/")
            return
        candidate = WEB_DIR / "login.html"
        try:
            body, _etag = self._assets.get(candidate)
        except OSError:
            self._send_error(handler, 500, "the Studio login page is missing")
            return
        self._send(
            handler,
            200,
            "text/html; charset=utf-8",
            body,
            cache="no-store",
        )

    def _session_info(self, handler: BaseHTTPRequestHandler) -> Dict[str, Any]:
        token = self._cookie_token(handler)
        authenticated = self._authorized(handler, touch=False)
        expires_in = 0.0
        if token and authenticated:
            expires_in = self.sessions.remaining(token)
        return {
            "required": bool(self.api_key),
            "authenticated": bool(authenticated),
            "expires_in": int(expires_in),
            "idle_seconds": int(self.sessions.idle_seconds),
        }

    def _peer_key(self, handler: BaseHTTPRequestHandler) -> str:
        address = getattr(handler, "client_address", None)
        if isinstance(address, (tuple, list)) and address:
            return str(address[0])
        return "unknown"

    def _handle_login(self, handler: BaseHTTPRequestHandler) -> None:
        if not self.api_key:
            self._send_error(handler, 400, "this Studio does not require an access key")
            return
        peer = self._peer_key(handler)
        retry_after = self.login_limiter.retry_after(peer)
        if retry_after:
            # The body has not been consumed.  Closing avoids treating it as a
            # second request on a keep-alive connection.
            handler.close_connection = True
            self._send_json(
                handler,
                429,
                {
                    "error": {
                        "message": "too many access-key attempts; try again shortly",
                        "type": "offgrid_error",
                        "code": 429,
                    }
                },
                extra={"Retry-After": str(retry_after)},
            )
            return
        body = self._read_json(handler)
        if body is None:
            return
        supplied = str(body.get("key") or "")
        if not self._secret_matches(supplied, self.api_key):
            self.login_limiter.fail(peer)
            self._send_error(handler, 401, "access key was not accepted")
            return
        self.login_limiter.success(peer)
        token = self.sessions.create()
        self._send_json(
            handler,
            200,
            {
                "ok": True,
                "authenticated": True,
                "required": True,
                "expires_in": int(self.sessions.ttl_seconds),
            },
            extra={
                "Set-Cookie": self._session_cookie(
                    token, int(self.sessions.ttl_seconds)
                )
            },
        )

    def _handle_logout(self, handler: BaseHTTPRequestHandler) -> None:
        token = self._cookie_token(handler)
        if token:
            self.sessions.revoke(token)
        # Logout may be called with an expired cookie.  Close the connection so
        # an unread request body cannot be mistaken for the next request.
        handler.close_connection = True
        self._send_json(
            handler,
            200,
            {"ok": True, "authenticated": False},
            extra={"Set-Cookie": self._session_cookie("", 0)},
        )

    def _serve_static(self, handler: BaseHTTPRequestHandler, path: str) -> None:
        relative = path.lstrip("/") or "index.html"
        candidate = (WEB_DIR / relative).resolve()
        try:
            candidate.relative_to(WEB_DIR)
        except ValueError:
            self._send_error(handler, 404, "not found")
            return
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.is_file():
            # SvelteKit routes such as /c/<id> are client-side.  Anything with
            # a file extension is a missing asset, not a route.
            if "." not in Path(relative).name:
                candidate = WEB_DIR / "index.html"
            else:
                self._send_error(handler, 404, "not found")
                return
        try:
            body, etag = self._assets.get(candidate)
        except OSError:
            self._send_error(handler, 404, "not found")
            return
        content_type = CONTENT_TYPES.get(
            candidate.suffix.lower(), "application/octet-stream"
        )
        cache = (
            "no-cache"
            if candidate.suffix.lower() in (".html", ".js", ".mjs", ".css")
            else "public, max-age=3600"
        )
        if handler.headers.get("If-None-Match") == etag:
            self._send_not_modified(handler, cache, etag)
            return
        self._send(
            handler,
            200,
            content_type,
            body,
            cache=cache,
            extra={"ETag": etag},
        )

    # -- GET -------------------------------------------------------------
    def handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        if not self._require_host(handler):
            return
        if not self._same_origin(handler):
            return
        parsed = urllib.parse.urlparse(handler.path)
        path = urllib.parse.unquote(parsed.path or "/")
        if path in ("/v1/offgrid/session", "/v1/offgrid/auth"):
            self._send_json(handler, 200, self._session_info(handler))
            return
        if path == "/login":
            self._serve_login(handler)
            return
        if path == "/health":
            self._send_json(handler, 200, {"status": "ok", "app": "OffGrid Studio"})
            return
        if self.api_key and path != "/offgrid.svg":
            api_request = path.startswith("/v1/") or path.startswith("/models/")
            if not self._authorized(handler, touch=not api_request):
                if api_request:
                    self._require_auth(handler, touch=False)
                    return
                if "." in Path(path).name:
                    self._send_error(handler, 401, "login required")
                    return
                self._redirect_login(handler, path)
                return
        if path == "/v1/offgrid/phone":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "phone_status"):
                self._send_error(handler, 503, "phone access is not available in this Studio")
                return
            self._send_json(handler, 200, self.runner.phone_status())
            return
        if path == "/v1/offgrid/home":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "home_status"):
                self._send_error(handler, 503, "home setup is not available in this Studio")
                return
            try:
                self._send_json(handler, 200, self.runner.home_status())
            except HomeSetupError as exc:
                self._send_error(handler, 400, str(exc))
            return
        if path in ("/props", "/slots", "/tools", "/v1/models", "/v1/offgrid/info"):
            # The app polls /v1/offgrid/info in the background.  That is not
            # user activity, so it must not keep an idle session alive.
            if not self._require_auth(
                handler, touch=path != "/v1/offgrid/info"
            ):
                return
            if path == "/props":
                self._send_props(handler)
            elif path == "/slots":
                self._send_json(
                    handler,
                    200,
                    [
                        {
                            "id": 0,
                            "is_processing": bool(self.runner and self.runner.busy()),
                            "n_ctx": 8192,
                        }
                    ],
                )
            elif path == "/tools":
                self._send_json(handler, 200, {"tools": []})
            elif path == "/v1/models":
                self._send_json(
                    handler,
                    200,
                    {
                        "object": "list",
                        "data": [
                            {
                                "id": MODEL_ID,
                                "object": "model",
                                "created": 0,
                                "owned_by": "offgrid",
                                "name": "OffGrid",
                                "status": {"value": "loaded"},
                            }
                        ],
                    },
                )
            else:
                self._send_json(handler, 200, self.runner.info() if self.runner else {})
            return
        if path.startswith("/v1/") or path.startswith("/models/"):
            self._send_error(handler, 404, "not found")
            return
        self._serve_static(handler, path)

    def _send_props(self, handler: BaseHTTPRequestHandler) -> None:
        config = getattr(self.runner, "config", None)
        max_tokens = int(getattr(config, "max_tokens", 2048) or 2048)
        temperature = float(getattr(config, "temperature", 0.2) or 0.2)
        payload = {
            "model_path": "offgrid",
            "model_alias": "offgrid",
            "model_name": "offgrid",
            "default_generation_settings": {
                "n_ctx": 8192,
                "params": {
                    "n_predict": max_tokens,
                    "temperature": temperature,
                    "top_k": 40,
                    "top_p": 0.95,
                },
            },
            "total_slots": 1,
            "chat_template": "",
            "build_info": "OffGrid Studio",
            "is_sleeping": False,
            "modalities": {"vision": False, "audio": False},
        }
        self._send_json(handler, 200, payload)

    # -- POST ------------------------------------------------------------
    def _same_origin(self, handler: BaseHTTPRequestHandler) -> bool:
        """A browser POST must come from the page Studio itself served.

        Without this, any web page could POST a simple request to loopback and
        start a team run.  The JSON content-type check below is the second lock;
        a cross-origin simple request cannot set that header without a preflight.
        """
        origin = handler.headers.get("Origin")
        if not origin:
            return True
        try:
            parsed = urllib.parse.urlsplit(origin)
        except ValueError:
            parsed = None
        if parsed is not None:
            origin_host = parsed.netloc.lower()
            if (
                parsed.scheme.lower() in ("http", "https")
                and origin_host
                and origin_host == handler.headers.get("Host", "").lower()
            ):
                return True
        handler.close_connection = True
        self._send_error(handler, 403, "cross-origin requests are not allowed")
        return False

    def handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        if not self._require_host(handler):
            return
        if not self._same_origin(handler):
            return
        parsed = urllib.parse.urlparse(handler.path)
        path = urllib.parse.unquote(parsed.path or "/")
        if path in ("/login", "/v1/offgrid/session", "/v1/offgrid/login"):
            self._handle_login(handler)
            return
        if path in (
            "/v1/offgrid/logout",
            "/v1/offgrid/session/logout",
            "/logout",
        ):
            self._handle_logout(handler)
            return
        if path in ("/models/load", "/models/unload"):
            if not self._require_auth(handler):
                return
            self._send_error(
                handler, 400, "OffGrid chooses its model at startup; restart Studio to change it"
            )
            return
        if path in ("/v1/offgrid/phone/pair", "/v1/offgrid/phone/stop"):
            if not self._require_auth(handler):
                return
            try:
                body_length = int(handler.headers.get("Content-Length") or 0)
            except ValueError:
                body_length = -1
            if body_length < 0:
                handler.close_connection = True
                self._send_error(handler, 400, "invalid Content-Length")
                return
            if body_length and self._read_json(handler) is None:
                return
            if self.runner is None or not hasattr(self.runner, "phone_pair"):
                self._send_error(handler, 503, "phone access is not available in this Studio")
                return
            try:
                if path.endswith("/pair"):
                    result = self.runner.phone_pair()
                else:
                    result = self.runner.phone_stop()
            except PhoneError as exc:
                self._send_error(handler, exc.status or 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                action = "start" if path.endswith("/pair") else "stop"
                self._send_error(handler, 500, f"phone access could not {action}: {exc}")
                return
            self._send_json(handler, 200, result)
            return
        if path in (
            "/v1/offgrid/home/scan",
            "/v1/offgrid/home/connect",
            "/v1/offgrid/home/preview",
            "/v1/offgrid/home/undo",
            "/v1/offgrid/home/recipes/enable",
            "/v1/offgrid/home/recipes/remove",
            "/v1/offgrid/home/recipes/disable",
        ):
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "home_scan"):
                self._send_error(handler, 503, "home setup is not available in this Studio")
                return
            try:
                if path.endswith("/scan"):
                    result = self.runner.home_scan(body.get("url"), body.get("token"))
                elif path.endswith("/preview"):
                    result = self.runner.home_preview(
                        body.get("url"),
                        body.get("token"),
                        body.get("name"),
                        body.get("entities"),
                        allow_control=bool(body.get("allow_control")),
                    )
                elif path.endswith("/undo"):
                    result = self.runner.home_undo()
                elif path.endswith("/recipes/enable"):
                    result = self.runner.home_recipe_enable(
                        body.get("id"), body.get("home"), body.get("entity")
                    )
                elif path.endswith("/recipes/remove") or path.endswith(
                    "/recipes/disable"
                ):
                    result = self.runner.home_recipe_remove(
                        body.get("id"), body.get("home"), body.get("entity")
                    )
                else:
                    result = self.runner.home_connect(
                        body.get("url"),
                        body.get("token"),
                        body.get("name"),
                        body.get("entities"),
                        allow_control=bool(body.get("allow_control")),
                    )
            except HomeSetupError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"home setup stopped: {exc}")
                return
            self._send_json(handler, 200, result)
            return
        if path != "/v1/chat/completions":
            self._send_error(handler, 404, "not found")
            return
        if not self._require_auth(handler):
            return
        body = self._read_json(handler)
        if body is None:
            return
        task = _last_user_message(body.get("messages"))
        if not task:
            self._send_error(handler, 400, "messages must contain a non-empty user message")
            return
        request_id = "chatcmpl-" + uuid.uuid4().hex
        created = int(time.time())
        if bool(body.get("stream")):
            self._stream(handler, task, request_id, created)
            return
        try:
            reply = self.runner.run(task) if self.runner else None
        except (StudioError, ProviderError) as exc:
            self._send_error(handler, 502, str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - the browser needs a readable error
            self._send_error(handler, 500, f"the team stopped: {exc}")
            return
        if not isinstance(reply, dict):
            self._send_error(handler, 502, "the team returned no result")
            return
        self._send_json(
            handler,
            200,
            {
                "id": request_id,
                "object": "chat.completion",
                "created": created,
                "model": MODEL_ID,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": str(reply.get("content") or ""),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": reply.get("usage") or {},
            },
        )

    def _reject_body(
        self, handler: BaseHTTPRequestHandler, code: int, message: str
    ) -> None:
        # A rejected request body must not be left for the next keep-alive
        # request, where it could be interpreted as a request line.
        handler.close_connection = True
        self._send_error(handler, code, message)

    def _read_json(self, handler: BaseHTTPRequestHandler) -> Optional[Dict[str, Any]]:
        content_type = handler.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self._reject_body(handler, 415, "Content-Type must be application/json")
            return None
        if handler.headers.get("Transfer-Encoding"):
            self._reject_body(handler, 400, "Transfer-Encoding is not supported")
            return None
        try:
            length = int(handler.headers.get("Content-Length") or 0)
        except ValueError:
            self._reject_body(handler, 400, "invalid Content-Length")
            return None
        if length <= 0:
            self._reject_body(handler, 400, "empty request body")
            return None
        if length > MAX_BODY:
            self._reject_body(handler, 413, "request body is too large")
            return None
        encoding = handler.headers.get("Content-Encoding", "").strip().lower()
        if encoding not in ("", "identity", "gzip"):
            self._reject_body(handler, 415, "Content-Encoding must be gzip")
            return None
        raw = handler.rfile.read(length)
        if encoding == "gzip":
            try:
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                    raw = stream.read(MAX_BODY + 1)
            except (OSError, EOFError, zlib.error):
                self._reject_body(handler, 400, "request body is not valid gzip")
                return None
            if len(raw) > MAX_BODY:
                self._reject_body(handler, 413, "request body is too large")
                return None
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._reject_body(handler, 400, "request body must be JSON")
            return None
        if not isinstance(body, dict):
            self._reject_body(handler, 400, "request body must be a JSON object")
            return None
        return body

    def _stream(
        self,
        handler: BaseHTTPRequestHandler,
        task: str,
        request_id: str,
        created: int,
    ) -> None:
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        handler.close_connection = True
        self._sse(
            handler,
            {
                "id": request_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": MODEL_ID,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant"},
                        "finish_reason": None,
                    }
                ],
            },
        )
        results: "queue.Queue[Tuple[str, Any]]" = queue.Queue()

        def work() -> None:
            try:
                results.put(("ok", self.runner.run(task) if self.runner else None))
            except BaseException as exc:  # noqa: BLE001 - reported to the browser
                results.put(("error", exc))

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        outcome = ""
        value: Any = None
        while True:
            try:
                outcome, value = results.get(timeout=10.0)
                break
            except queue.Empty:
                if not self._write(handler, b": keepalive\n\n"):
                    return
        if outcome == "error":
            content = f"\n\n**OffGrid could not run this task:** {value}"
            usage: Dict[str, Any] = {}
        else:
            reply = value if isinstance(value, dict) else {}
            content = str(reply.get("content") or "")
            usage = reply.get("usage") or {}
        for start in range(0, len(content), 800):
            piece = content[start : start + 800]
            if not self._sse(
                handler,
                {
                    "id": request_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": MODEL_ID,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"content": piece},
                            "finish_reason": None,
                        }
                    ],
                },
            ):
                return
        if not self._sse(
            handler,
            {
                "id": request_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": MODEL_ID,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": usage,
            },
        ):
            return
        self._write(handler, b"data: [DONE]\n\n")

    @staticmethod
    def _write(handler: BaseHTTPRequestHandler, data: bytes) -> bool:
        try:
            handler.wfile.write(data)
            handler.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, OSError):
            return False

    def _sse(self, handler: BaseHTTPRequestHandler, payload: Dict[str, Any]) -> bool:
        return self._write(
            handler,
            b"data: " + json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n\n",
        )
