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

import copy
import gzip
import hashlib
import hmac
import io
import ipaddress
import json
import math
import os
import queue
import secrets
import select
import threading
import zlib
import time
import urllib.parse
import uuid
from dataclasses import replace
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .agents import ROSTER, load_custom_agents
from .config import Config
from .context_scale import plan_context, profile_for as context_profile_for
from .guide import (
    MAX_GUIDE_BYTES,
    GuideError,
    checklist_from_markdown,
    default_path,
    extract_guide,
    guide_fingerprint,
    guide_generation,
    guide_title,
    guides_directory,
    list_guides,
    read_guide_progress,
    read_transcript,
    write_guide,
    write_guide_progress,
)
from .home import HomeSetup, HomeSetupError
from .http_servers import OffGridHTTPServer
from .mechanic import Mechanic, MechanicError
from .mechanic_knowledge import (
    KnowledgeError,
    source_rows as mechanic_source_rows,
    train as train_mechanic_lessons,
)
from .model_names import (
    ModelNameError,
    ModelRegistry,
    config_for_model,
    load_registry,
    parse_wake_phrase,
)
from .models import Message
from .orchestrator import RunResult, Team
from .path_safety import is_link_like
from .guard_events import GuardEventError, GuardEventStore
from .hub_access import MAX_DEVICES as HUB_ACCESS_MAX_DEVICES
from .hub_access import HubAccessError, HubAccessStore
from .hub_history import HubHistoryError, HubHistoryStore
from .load_guard import (
    ChatCancelled,
    ChatLoadGuard,
    ChatTimeout,
    DuplicateRequestError,
    LoadGuardError,
    QueueFullError,
)
from .phone import DEFAULT_PORT as PHONE_DEFAULT_PORT
from .phone import PhoneError, PhoneGateway, qr_svg
from .remote_access import RemoteAccess, RemoteAccessError
from .throttle import ThermalBatteryThrottle
from .private import mode_of, write_private_text
from .providers import ProviderError, open_provider
from .session import SessionLog
from .studio_tls import (
    CERTIFICATE_WARNING_GUIDANCE,
    HTTPS_GUIDANCE,
    StudioTlsError,
    ensure_studio_certificate,
    wrap_socket as wrap_tls_socket,
)
from .tone import VOICE
from .training import (
    TrainingBusy,
    TrainingConfig,
    TrainingError,
    TrainingSuite,
    load_training_config,
    normalize_training_paths,
    save_training_config,
    training_paths,
)
from .ui import UI
from .wall_lock import WallLockError, WallLockStore
from .workspace import Workspace, WorkspaceError

WEB_DIR = Path(__file__).resolve().parent / "web"
MODEL_ID = "offgrid"
CHAT_ONLY_SYSTEM = (
    "You are OffGrid, the local AI behind this chat hub. You can answer "
    "questions and help with code, but you cannot read or change files, run "
    "commands, use tools, or control devices. If a task needs those actions, "
    "explain the steps and say that the full OffGrid team on a device must do "
    "them.\n\n"
    + VOICE
    + "\nIf a step could lose data, damage a device, or remove the person's "
    "ability to undo it, give the safe step first and explain the risk. Never "
    "tell the person to proceed until the data is safe and they can undo the "
    "step.\n\n"
    "When you do not know, say so and name what would settle it. Never invent "
    "facts, files, commands, or results."
)
MAX_CHAT_HISTORY = 24
STUDIO_COOKIE = "offgrid_studio"
STUDIO_IDLE_SECONDS = 30 * 60
STUDIO_SESSION_SECONDS = 8 * 60 * 60
STUDIO_MAX_SESSIONS = 8
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 60
MAX_BODY = 1_000_000
REJECT_DRAIN_WAIT = 0.1
PAIR_COOKIE_MAX_AGE = 400 * 24 * 60 * 60
CHAT_QUEUE_LIMIT = 8
CHAT_COOLDOWN_SECONDS = 5.0
CHAT_HEAVY_SECONDS = 20.0
CHAT_QUEUE_TIMEOUT_SECONDS = 120.0
MIN_GZIP_BYTES = 256


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    """Read a bounded numeric environment setting; ignore bad values."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return float(default)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(value) or value < minimum or value > maximum:
        return float(default)
    return float(value)


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    """Read a bounded integer environment setting; ignore bad values."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return int(default)
    try:
        value = int(str(raw).strip(), 10)
    except (TypeError, ValueError):
        return int(default)
    if value < minimum or value > maximum:
        return int(default)
    return int(value)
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
    ".webmanifest": "application/manifest+json",
    ".woff2": "font/woff2",
}

# Small install assets that must load before sign-in so a browser can read the
# app manifest and icons. They contain no workspace data, chat text or keys.
STUDIO_ICON_ASSETS = {"/icon-192.png": 192, "/icon-512.png": 512}
PUBLIC_STUDIO_ASSETS = frozenset(
    {"/offgrid.svg", "/offgrid.webmanifest", *STUDIO_ICON_ASSETS}
)


class StudioError(Exception):
    """The Studio could not start a run."""


class StudioThrottled(StudioError):
    """Heavy model work is paused for low battery or heat."""

    def __init__(self, decision: Dict[str, Any]) -> None:
        self.decision = dict(decision or {})
        plain = " ".join(
            str(line).strip()
            for line in (self.decision.get("plain") or [])
            if str(line).strip()
        )
        if not plain:
            plain = (
                "Heavy model work is paused to save power or reduce heat. "
                "Alerts and voice stay on."
            )
        self.retry_after = max(1, int(self.decision.get("retry_after_seconds") or 60))
        super().__init__(plain)


class StudioBusy(StudioError):
    """The full Studio team queue is full or the wait timed out."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: int = 1,
        backpressure: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.retry_after = max(1, int(retry_after or 1))
        self.backpressure = dict(backpressure or {})
        super().__init__(message)


MAX_ACCESS_KEY_BYTES = 64 * 1024
MAX_ACCESS_KEY_CHARS = 4096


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


def generate_access_key() -> str:
    """Return a new random Studio access key (256 bits, URL-safe text)."""
    return secrets.token_urlsafe(32)


def _access_key_target(path: Any) -> Path:
    if path is None or not str(path).strip():
        raise StudioError("access key file path is required")
    target = Path(str(path)).expanduser()
    if is_link_like(target):
        raise StudioError("access key file must not be a symlink")
    if is_link_like(target.parent):
        raise StudioError("access key folder must not be a symlink")
    return target


def _clean_new_access_key(key: Any) -> str:
    text = str(key or "").strip()
    if not text:
        raise StudioError("access key cannot be empty")
    if len(text) > MAX_ACCESS_KEY_CHARS:
        raise StudioError("access key is too long")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise StudioError("access key must be one line of visible text")
    return text


def write_access_key_file(path: Any, key: Any) -> Path:
    """Atomically write a new Studio access key with owner-only permissions.

    The temporary file is fully written and flushed before it replaces the
    destination.  A failed write leaves the previous key file intact, and a
    symlink at the destination is replaced instead of followed.
    """
    text = _clean_new_access_key(key)
    target = _access_key_target(path)
    if target.exists() and not target.is_file():
        raise StudioError("access key path is not a regular file")
    try:
        write_private_text(target, text + "\n")
    except OSError as exc:
        raise StudioError(f"access key file could not be saved: {exc}") from None
    mode = mode_of(target)
    if mode is not None and mode & 0o077:
        raise StudioError(f"access key file is not private; run chmod 600 {target}")
    return target


def _read_access_key_text(target: Path) -> Tuple[str, str]:
    """Read an existing key file without requiring it to already be private."""
    if is_link_like(target) or not target.is_file():
        raise StudioError("access key file was not found or is not a regular file")
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise StudioError(f"access key file could not be read: {exc}") from None
    if len(raw) > MAX_ACCESS_KEY_BYTES:
        raise StudioError("access key file is too large")
    try:
        text = raw.decode("utf-8")
    except UnicodeError:
        raise StudioError("access key file must be UTF-8 text") from None
    if "\x00" in text:
        raise StudioError("access key file contains invalid text")
    key = text.strip()
    if not key:
        raise StudioError("access key file is empty")
    if len(key) > MAX_ACCESS_KEY_CHARS:
        raise StudioError("access key file contains a key that is too long")
    return key, text


def rotate_access_key_file(
    path: Any,
    *,
    session_file: Any = None,
) -> Dict[str, Any]:
    """Replace an existing Studio access key file with a fresh random key.

    The new key is written atomically with owner-only permissions and verified
    by reloading it through :func:`load_access_key_file`.  On any failure the
    previous key bytes and POSIX mode are restored.  Key values are never
    returned in the report.  When ``session_file`` is given, an existing saved
    browser-session file is removed after the new key is in place; sessions
    are also invalidated by the key change when Studio restarts because their
    saved MAC uses the old key.  Paired hub devices are not changed.
    """
    target = _access_key_target(path)
    old_key, old_text = _read_access_key_text(target)
    old_mode = mode_of(target)

    session_path: Optional[Path] = None
    if session_file is not None and str(session_file).strip():
        session_path = Path(str(session_file)).expanduser()
        if is_link_like(session_path):
            raise StudioError("session file must not be a symlink")
        if is_link_like(session_path.parent):
            raise StudioError("session folder must not be a symlink")
        if session_path.exists() and not session_path.is_file():
            raise StudioError("session file path is not a regular file")
        try:
            same_file = os.path.normcase(
                os.path.abspath(str(session_path))
            ) == os.path.normcase(os.path.abspath(str(target)))
        except OSError:
            same_file = False
        if same_file:
            raise StudioError("session file must not be the access key file")

    new_key = ""
    for _ in range(5):
        candidate = generate_access_key()
        clean = str(candidate or "").strip()
        if clean and clean != old_key:
            new_key = clean
            break
    if not new_key:
        raise StudioError("could not generate a new Studio access key")

    try:
        write_access_key_file(target, new_key)
        loaded = load_access_key_file(target)
        if not hmac.compare_digest(loaded, new_key):
            raise StudioError("the new Studio access key could not be verified")
    except Exception as exc:  # noqa: BLE001 - restore the exact previous key
        restore_error = ""
        try:
            write_private_text(target, old_text)
            if old_mode is not None:
                os.chmod(target, old_mode)
        except Exception as restore_exc:  # noqa: BLE001
            restore_error = str(restore_exc) or restore_exc.__class__.__name__
        if restore_error:
            raise StudioError(
                "the Studio access key could not be rotated and the previous key "
                f"could not be restored: {restore_error}"
            ) from None
        detail = str(exc) or exc.__class__.__name__
        raise StudioError(
            "the Studio access key could not be rotated; the previous key was kept: "
            + detail[:200]
        ) from None
    sessions_found = False
    sessions_cleared = False
    warning = ""
    if session_path is not None:
        try:
            if session_path.exists():
                sessions_found = True
                session_path.unlink()
                sessions_cleared = True
        except OSError as exc:
            warning = (
                "the Studio access key was rotated, but the saved session file "
                f"could not be cleared: {exc}"
            )
    return {
        "ok": True,
        "changed": True,
        "key_file": str(target),
        "restart_required": True,
        "sessions_file": str(session_path) if session_path is not None else "",
        "sessions_found": sessions_found,
        "sessions_cleared": sessions_cleared,
        "warning": warning,
    }


class StudioSessionStore:
    """Studio login sessions with idle and absolute expiry.

    When a path is set, sessions survive a server restart, so the Termux hub
    can pause or restart Studio without asking the phone for the access key
    again.  The private file holds only SHA-256 digests, never the browser
    tokens.  It is authenticated with the access key, so a forged file or a
    changed key cannot create a session.  A restart gives each loaded session
    a fresh idle window; the absolute lifetime still ends the session.
    """

    def __init__(
        self,
        idle_seconds: float = STUDIO_IDLE_SECONDS,
        ttl_seconds: float = STUDIO_SESSION_SECONDS,
        max_sessions: int = STUDIO_MAX_SESSIONS,
        clock: Any = None,
        path: Optional[Path] = None,
        secret: str = "",
    ) -> None:
        self.idle_seconds = max(1.0, float(idle_seconds))
        self.ttl_seconds = max(self.idle_seconds, float(ttl_seconds))
        self.max_sessions = max(1, int(max_sessions))
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._secret = str(secret or "").encode("utf-8")
        self._sessions: Dict[str, Dict[str, float]] = {}
        self.path = Path(path) if path is not None else None
        if self.path is not None:
            with self._lock:
                self._load_locked()
                self._prune_locked(self._now())

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def _now(self) -> float:
        return float(self._clock())

    def _load_locked(self) -> None:
        if self.path is None or self.path.is_symlink() or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict) or raw.get("version") != 1:
            return
        sessions = raw.get("sessions")
        mac = raw.get("mac")
        if (
            not isinstance(sessions, dict)
            or not isinstance(mac, str)
            or len(mac) != 64
        ):
            return
        canonical = json.dumps(
            {"version": 1, "sessions": sessions},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        expected = hmac.new(self._secret, canonical, hashlib.sha256).hexdigest()
        try:
            supplied = mac.encode("ascii")
        except UnicodeEncodeError:
            return
        if not hmac.compare_digest(expected.encode("ascii"), supplied):
            return
        now = self._now()
        for digest, item in sessions.items():
            if len(self._sessions) >= self.max_sessions:
                break
            if not isinstance(digest, str) or not isinstance(item, dict):
                continue
            try:
                created = float(item.get("created") or now)
                expires = float(item.get("expires") or 0)
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(created) and math.isfinite(expires)):
                continue
            created = min(created, now)
            expires = min(expires, created + self.ttl_seconds)
            if expires <= now:
                continue
            self._sessions[digest] = {
                "created": created,
                "last_seen": now,
                "expires": expires,
            }

    def _save_locked(self) -> None:
        if self.path is None:
            return
        sessions = {
            digest: {
                "created": item["created"],
                "expires": item["expires"],
            }
            for digest, item in self._sessions.items()
        }
        canonical = json.dumps(
            {"version": 1, "sessions": sessions},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        payload = {
            "version": 1,
            "sessions": sessions,
            "mac": hmac.new(
                self._secret, canonical, hashlib.sha256
            ).hexdigest(),
        }
        try:
            write_private_text(
                self.path, json.dumps(payload, indent=2, sort_keys=True) + "\n"
            )
        except OSError:
            # A read-only workspace must not stop a local login.  The session
            # still works in memory until this process exits.
            pass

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
            self._save_locked()
        return token

    def validate(self, token: str, *, touch: bool = True) -> bool:
        digest = self._digest(token)
        now = self._now()
        with self._lock:
            changed = self._prune_locked(now)
            item = self._sessions.get(digest)
            if not item:
                if changed:
                    self._save_locked()
                return False
            if touch:
                item["last_seen"] = now
            if changed:
                self._save_locked()
            return True

    def revoke(self, token: str) -> None:
        digest = self._digest(token)
        with self._lock:
            if self._sessions.pop(digest, None) is not None:
                self._save_locked()

    def count(self) -> int:
        with self._lock:
            changed = self._prune_locked(self._now())
            if changed:
                self._save_locked()
            return len(self._sessions)

    def remaining(self, token: str) -> float:
        digest = self._digest(token)
        now = self._now()
        with self._lock:
            changed = self._prune_locked(now)
            if changed:
                self._save_locked()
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


def _probe_hardware(workspace_root: Path) -> Any:
    """Measure this device once for tier routing and context profiles."""
    try:
        from .hardware import probe

        return probe(str(workspace_root))
    except Exception:  # noqa: BLE001 - keep chat working without a probe
        return None


def _fleet_peers(registry: Any) -> List[Any]:
    """Return peer snapshots from a fleet registry, or an empty list."""
    raw = getattr(registry, "peers", None)
    if not isinstance(raw, (list, tuple)):
        return []
    return [item for item in raw if hasattr(item, "as_dict") or isinstance(item, dict)]


def _build_tier_stack(capability: Any, registry: Any) -> Optional[Dict[str, Any]]:
    if capability is None:
        return None
    try:
        from .tiers import build_stack

        return build_stack(capability, _fleet_peers(registry))
    except Exception:  # noqa: BLE001 - routing trouble must not stop chat
        return None


def _upgrade_model_choice(
    config: Config, workspace_root: Path, registry: Any
) -> Tuple[Config, Optional[Dict[str, Any]]]:
    """Use the promoted upgrade model as the default; explicit requests win.

    A named model in the workspace registry matches the upgrade model by key,
    label, installed file or served model name.  Otherwise the installed file
    name becomes the model name sent to the local server.  With no promoted
    upgrade (or no installed file name) the setup default stays.
    """
    try:
        from .model_upgrade import active_model

        active = active_model(workspace_root)
    except Exception:  # noqa: BLE001 - a bad upgrade state must not stop chat
        active = None
    if not isinstance(active, dict) or not active.get("model_key"):
        return config, None
    candidates = [
        active.get("model_key"),
        active.get("label"),
        active.get("file"),
        active.get("model"),
    ]
    wanted = {str(item).strip().casefold() for item in candidates if item}
    entry = None
    if registry is not None:
        for name in candidates:
            if not name:
                continue
            entry = registry.resolve(str(name))
            if entry is not None:
                break
        if entry is None:
            for item in getattr(registry, "entries", ()) or ():
                served = str(getattr(item, "model", "") or "").strip()
                if served and (
                    served.casefold() in wanted
                    or Path(served).name.casefold() in wanted
                ):
                    entry = item
                    break
    if entry is not None:
        chosen = config_for_model(config, entry)
        info = dict(active)
        info.update(
            {
                "source": "upgrade-state",
                "via": "named-model",
                "named_model": entry.name,
                "model": entry.model or entry.name,
                "endpoint": entry.endpoint,
            }
        )
        return chosen, info
    model_name = str(active.get("model") or "").strip()
    if model_name:
        info = dict(active)
        info.update({"source": "upgrade-state", "via": "config-model"})
        if config.model == model_name:
            return config, info
        return replace(config, model=model_name), info
    info = dict(active)
    info.update(
        {
            "source": "upgrade-state",
            "via": "setup-default",
            "note": "the active upgrade model has no installed file name; the setup model name stays",
        }
    )
    return config, info


def _provider_matches(provider: Any, config: Config) -> bool:
    cached = getattr(provider, "config", None)
    if not isinstance(cached, Config):
        return True
    if config.endpoint and str(cached.endpoint) != str(config.endpoint):
        return False
    if config.model and str(cached.model) != str(config.model):
        return False
    if config.endpoints and tuple(cached.endpoints or ()) != tuple(config.endpoints):
        return False
    return True


def _team_matches(team: Any, config: Config) -> bool:
    cfg = getattr(team, "cfg", None)
    if cfg is None:
        return True
    if config.endpoint and str(getattr(cfg, "endpoint", "")) != str(config.endpoint):
        return False
    if config.model and str(getattr(cfg, "model", "")) != str(config.model):
        return False
    if config.endpoints and tuple(getattr(cfg, "endpoints", ()) or ()) != tuple(
        config.endpoints
    ):
        return False
    return True


def _normalise_prior(messages: Any) -> List[Dict[str, str]]:
    prior: List[Dict[str, str]] = []
    for item in messages if isinstance(messages, (list, tuple)) else ():
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "user").strip().lower()
        if role not in ("user", "assistant", "system", "tool"):
            role = "user"
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        prior.append({"role": role, "content": content[:200000]})
    return prior


def _context_text(messages: Sequence[Dict[str, str]]) -> str:
    """Turn bounded context messages into one plain text block for a team."""
    labels = {
        "user": "User",
        "assistant": "Assistant",
        "system": "Note",
        "tool": "Tool",
    }
    parts: List[str] = []
    for item in messages:
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        role = str(item.get("role") or "user")
        parts.append(f"{labels.get(role, role)}: {content}")
    return "\n\n".join(parts)


def _short_error(exc: BaseException) -> str:
    text = " ".join(str(exc or "").split())
    if not text:
        text = type(exc).__name__
    return text[:160]


class _TierRoutingProvider:
    """Choose the tier layer for one chat turn and hand down on failure.

    The route is decided once per user question with ``tiers.route`` so
    alerts, voice and simple questions stay local and hard or long questions
    hand up to the next online LAN layer.  A failed peer call runs
    ``tiers.hand_down`` to the next lower online layer and finally the local
    device.  Every call after a hand-down stays on the lower layer for the
    rest of the turn.
    """

    def __init__(
        self,
        fleet_provider: Any,
        fleet: Any,
        stack: Dict[str, Any],
        question: str,
        *,
        prefer: str = "",
    ) -> None:
        from .tiers import route

        self.fleet_provider = fleet_provider
        self.local = getattr(fleet_provider, "local", fleet_provider)
        self.fleet = fleet
        self.stack = stack
        self.question = question
        self.decision = route(question, stack, prefer=prefer)
        self.attempts: List[Dict[str, str]] = []
        self.active = (
            str(self.decision.get("target") or "")
            if self.decision.get("route") == "lan"
            else "local"
        )
        self.native_tools = getattr(
            fleet_provider, "native_tools", getattr(self.local, "native_tools", None)
        )
        self.last_route = ""
        self.last_peer_failure = ""
        # Team steps can call the provider from parallel worker threads.  The
        # lock keeps one shared route decision consistent; a failed layer is
        # handed down once, and only while it is still the current target.
        self._lock = threading.RLock()

    @property
    def model(self) -> str:
        return str(getattr(self.local, "model", "") or "")

    @model.setter
    def model(self, value: str) -> None:
        # Team.escalate swaps the provider model for one run; forward it to
        # the local provider (and the fleet provider) instead of storing it on
        # this wrapper where the chat call would ignore it.
        for target in (self.local, self.fleet_provider):
            try:
                target.model = value
            except Exception:  # noqa: BLE001 - a read-only double keeps going
                pass

    def _layer_for(
        self, decision: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        current = self.decision if decision is None else decision
        if current.get("route") != "lan":
            return None
        target = str(current.get("target") or "")
        url = str(current.get("peer_url") or "").rstrip("/")
        for layer in (self.stack.get("layers") or ())[1:]:
            if str(layer.get("label") or "") == target:
                return layer
            if url and str(layer.get("peer_url") or "").rstrip("/") == url:
                return layer
        return None

    def _peer_for(self, layer: Dict[str, Any]) -> Any:
        label = str(layer.get("label") or "").casefold()
        url = str(layer.get("peer_url") or "").rstrip("/")
        for peer in _fleet_peers(self.fleet):
            if not hasattr(peer, "url"):
                continue
            name = str(getattr(peer, "name", "") or "").casefold()
            peer_url = str(getattr(peer, "url", "") or "").rstrip("/")
            if name == label or (url and peer_url == url):
                return peer
        return None

    def _hand_down(self, failed: str, reason: str) -> None:
        from .tiers import TierError, hand_down

        with self._lock:
            self.attempts.append({"layer": failed, "reason": reason})
            self.last_peer_failure = failed
            current = self.decision
            if (
                current.get("route") != "lan"
                or str(current.get("target") or "") != failed
            ):
                # Another call already handed this turn down further.
                return
            try:
                self.decision = hand_down(
                    self.question, self.stack, failed=failed, reason=reason
                )
            except TierError:
                layers = self.stack.get("layers") or [{}]
                self.decision = {
                    "route": "local",
                    "target": str(layers[0].get("label") or "this device"),
                    "tier": str(self.stack.get("local_tier") or ""),
                    "reason": reason + "; stayed on the local layer",
                    "handed_up": False,
                    "handed_down": True,
                    "handed_down_from": failed,
                    "phone_keeps": list(self.stack.get("phone_keeps") or []),
                    "cloud": False,
                }

    def _count_local(self) -> None:
        counter = getattr(self.fleet_provider, "_count", None)
        if callable(counter):
            try:
                counter("local")
            except Exception:  # noqa: BLE001 - counting must not break chat
                pass

    def chat(
        self,
        messages: Any,
        tools: Any = None,
        tool_names: Any = (),
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Any:
        # One pass per layer at most; hand_down always moves strictly lower,
        # so the loop ends at the local device.
        for _ in range(max(1, len(self.stack.get("layers") or ())) + 1):
            with self._lock:
                decision = dict(self.decision or {})
            if decision.get("route") != "lan":
                break
            layer = self._layer_for(decision)
            target = str(decision.get("target") or "the LAN layer")
            if layer is None:
                self._hand_down(target, "the layer is not in the stack")
                continue
            peer = self._peer_for(layer)
            label = str(layer.get("label") or target)
            if peer is None:
                self._hand_down(label, "the peer is not registered")
                continue
            try:
                completion = self.fleet_provider.chat_on_peer(
                    peer,
                    messages,
                    tools=tools,
                    tool_names=tool_names,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            except Exception as exc:  # noqa: BLE001 - any peer failure hands down
                self._hand_down(label, _short_error(exc))
                continue
            with self._lock:
                self.active = label
                self.last_route = label
            return completion
        with self._lock:
            self.active = "local"
            self.last_route = "local"
        completion = self.local.chat(
            messages,
            tools=tools,
            tool_names=tool_names,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        self._count_local()
        return completion

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "decision": dict(self.decision or {}),
                "attempts": [dict(item) for item in self.attempts],
                "active": self.active,
            }


# --------------------------------------------------------------------------
# running the team
# --------------------------------------------------------------------------
class StudioRunner:
    """A serialized Team behind the browser app.

    One Team keeps the running conversation history and memory.  The lock is
    important: two browser requests must never edit the same workspace at once.
    """

    def __init__(
        self,
        config: Config,
        workspace: Workspace,
        *,
        throttle: Optional[Any] = None,
    ) -> None:
        self.config = config
        self.workspace = workspace
        self._lock = threading.Lock()
        self._teams: Dict[str, Team] = {}
        self._histories: Dict[str, List[Message]] = {}
        self.models: ModelRegistry = load_registry(config, workspace.root)
        self._capability: Any = None
        self._capability_loaded = False
        self.context_profile = context_profile_for(
            context_chars=getattr(config, "context_chars", -1)
        )
        self.throttle = throttle if throttle is not None else ThermalBatteryThrottle()
        self.load_guard = ChatLoadGuard(
            max_queue=_env_int("OFFGRID_CHAT_QUEUE_LIMIT", CHAT_QUEUE_LIMIT, 0, 100),
            cooldown_seconds=_env_float(
                "OFFGRID_CHAT_COOLDOWN_SECONDS", CHAT_COOLDOWN_SECONDS, 0.0, 3600.0
            ),
            heavy_seconds=_env_float(
                "OFFGRID_CHAT_HEAVY_SECONDS", CHAT_HEAVY_SECONDS, 0.0, 3600.0
            ),
        )
        self.queue_timeout = _env_float(
            "OFFGRID_CHAT_QUEUE_TIMEOUT", CHAT_QUEUE_TIMEOUT_SECONDS, 1.0, 3600.0
        )
        self._home_setup: Optional[HomeSetup] = None
        self._mechanic_tool: Optional[Mechanic] = None
        self._phone_gateway: Optional[PhoneGateway] = None
        self._phone_lock = threading.Lock()
        self._training_lock = threading.Lock()
        self._guide_locks: Dict[str, threading.Lock] = {}
        self._guide_locks_lock = threading.Lock()
        self._session = SessionLog(workspace.root, config.session_dir)
        self.custom_agents, self.warnings = load_custom_agents(
            Path(workspace.root)
            / getattr(config, "agents_file", ".offgrid/agents.json")
        )
        self.ui = UI(config)

    def _build_team(self, config: Optional[Config] = None) -> Team:
        config = config or self.config
        provider = open_provider(config)
        if config.fleet:
            from .fleet import Fleet, FleetProvider

            provider = FleetProvider(provider, Fleet(config).load(), config)
        ok, message = provider.health()
        if not ok:
            raise StudioError(message)
        team = Team(
            provider,
            self.workspace,
            config,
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

    def _capability_for(self) -> Any:
        if not self._capability_loaded:
            self._capability = _probe_hardware(self.workspace.root)
            self._capability_loaded = True
            if self._capability is not None:
                self.context_profile = context_profile_for(
                    android=bool(getattr(self._capability, "android", False)),
                    ram_gb=getattr(self._capability, "ram_gb", 0.0),
                    context_chars=getattr(self.config, "context_chars", -1),
                )
        return self._capability

    def _selection(self, model: str) -> Tuple[str, Config, Optional[Dict[str, Any]]]:
        selected = str(model or "").strip()
        if selected and selected.casefold() != MODEL_ID:
            entry = self.models.resolve(selected)
            if entry is None:
                raise StudioError(f"no model named '{selected}' is configured")
            return (
                entry.name.casefold(),
                config_for_model(self.config, entry),
                None,
            )
        config, selection = _upgrade_model_choice(
            self.config, self.workspace.root, self.models
        )
        return "", config, selection

    def _throttle_decision(self) -> Dict[str, Any]:
        if self.throttle is None:
            return {
                "level": "ok",
                "plain": [],
                "max_tokens": None,
                "retry_after_seconds": 0,
            }
        try:
            return self.throttle.check()
        except Exception as exc:  # noqa: BLE001 - a broken probe must not stop work
            return {
                "level": "ok",
                "plain": [],
                "max_tokens": None,
                "retry_after_seconds": 0,
                "error": type(exc).__name__,
            }

    @staticmethod
    def _budget(
        config: Config, requested: Optional[int], decision: Dict[str, Any]
    ) -> Optional[int]:
        budget = config.max_tokens
        if requested is not None:
            value = max(1, int(requested))
            budget = min(budget, value) if budget else value
        if str(decision.get("level") or "ok") == "reduce":
            cap = decision.get("max_tokens")
            if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
                budget = min(budget, cap) if budget else cap
        return budget

    def run(
        self,
        task: str,
        model: str = "",
        max_tokens: Optional[int] = None,
        context_messages: Optional[List[Dict[str, Any]]] = None,
        *,
        guard_id: str = "",
    ) -> Dict[str, Any]:
        task = (task or "").strip()
        if not task:
            raise StudioError("empty message")
        key, config, selection = self._selection(model)
        # Battery and heat apply inside the full runner too, so direct callers
        # and queued work get the same pause and short-reply cap.
        decision = self._throttle_decision()
        if str(decision.get("level") or "ok") == "pause":
            raise StudioThrottled(decision)
        # When StudioServer shares this runner's guard, the HTTP handler has
        # already admitted the request under guard_id.  Use that owned slot
        # instead of enqueueing again behind ourselves.
        owns_guard = (
            bool(guard_id) and self.load_guard.active_request_id == guard_id
        )
        request_id = "" if owns_guard else "studio-run-" + uuid.uuid4().hex
        if not owns_guard:
            try:
                self.load_guard.enqueue(request_id)
            except QueueFullError as exc:
                pressure = self.load_guard.backpressure()
                retry_after = max(
                    1,
                    int(exc.retry_after or pressure.get("retry_after_seconds") or 1),
                )
                raise StudioBusy(
                    "The Studio team is busy and its queue is full. Try again shortly.",
                    retry_after=retry_after,
                    backpressure=pressure,
                ) from None
            except LoadGuardError as exc:
                raise StudioError(str(exc)) from None
        try:
            if not owns_guard:
                try:
                    self.load_guard.wait(request_id, timeout=self.queue_timeout)
                except ChatTimeout:
                    pressure = self.load_guard.backpressure()
                    retry_after = max(
                        10, min(120, int(pressure.get("retry_after_seconds") or 10))
                    )
                    raise StudioBusy(
                        "Timed out waiting for the current Studio task to finish. "
                        "Try again shortly.",
                        retry_after=retry_after,
                        backpressure=pressure,
                    ) from None
                except LoadGuardError as exc:
                    raise StudioBusy(
                        str(exc),
                        retry_after=1,
                        backpressure=self.load_guard.backpressure(),
                    ) from None
            # Check battery and heat again now that this run owns the slot.  A
            # burst can queue while the phone is cool, then a pause starts
            # before the queued work runs.
            decision = self._throttle_decision()
            if str(decision.get("level") or "ok") == "pause":
                raise StudioThrottled(decision)
            budget = self._budget(config, max_tokens, decision)
            return self._run_team(
                task, key, config, selection, budget, context_messages
            )
        finally:
            if not owns_guard:
                self.load_guard.finish(request_id)

    def _run_team(
        self,
        task: str,
        key: str,
        config: Config,
        selection: Optional[Dict[str, Any]],
        budget: Optional[int],
        context_messages: Optional[List[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        with self._lock:
            team = self._teams.get(key)
            if team is None or not _team_matches(team, config):
                team = self._build_team(config)
                self._teams[key] = team
            history = list(self._histories.get(key) or [])
            if context_messages is not None:
                prior = _normalise_prior(context_messages)
            else:
                prior = [
                    {"role": str(message.role), "content": str(message.content)}
                    for message in history
                ]
            # The device tier picks the context profile on the first real chat.
            self._capability_for()
            context = plan_context(prior, task, profile=self.context_profile)
            context_text = _context_text(context["messages"])
            original_provider = team.provider
            old_cap = getattr(team, "max_tokens_cap", None)
            routed: Optional[_TierRoutingProvider] = None
            stack: Optional[Dict[str, Any]] = None
            try:
                fleet_obj = getattr(original_provider, "fleet", None)
                if config.fleet and not key and fleet_obj is not None:
                    stack = _build_tier_stack(self._capability_for(), fleet_obj)
                    if stack is not None:
                        routed = _TierRoutingProvider(
                            original_provider, fleet_obj, stack, task
                        )
                        team.provider = routed
                team.max_tokens_cap = budget
                result = team.run(
                    task,
                    verify_override=config.verify_command,
                    context=context_text,
                )
            finally:
                team.provider = original_provider
                team.max_tokens_cap = old_cap
            keep = max(
                4,
                int(
                    getattr(config, "max_agent_history", MAX_CHAT_HISTORY)
                    or MAX_CHAT_HISTORY
                ),
            )
            stored = [
                Message(str(item["role"]), str(item["content"])) for item in prior
            ]
            summary = (getattr(result, "summary", "") or "").strip()
            stored.extend([Message("user", task), Message("assistant", summary)])
            if len(stored) > keep:
                del stored[: len(stored) - keep]
            self._histories[key] = stored
            self._session.record_run(result)
            reply = _reply(result)
            reply["context"] = context["stats"]
            tier_info: Optional[Dict[str, Any]] = None
            if routed is not None:
                tier_info = routed.status()
                tier_info["phone_keeps"] = list(
                    (stack or {}).get("phone_keeps") or []
                )
            reply["meta"]["tier"] = tier_info
            reply["meta"]["model_selection"] = selection
            return reply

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

    # -- mechanic ---------------------------------------------------------
    def _mechanic(self) -> Mechanic:
        if self._mechanic_tool is None:
            self._mechanic_tool = Mechanic(self.workspace.root)
        return self._mechanic_tool

    def mechanic_status(self) -> Dict[str, Any]:
        snapshot = self._mechanic().snapshot()
        snapshot["online_allowed"] = not (
            getattr(self.config, "offline", False)
            or getattr(self.config, "network", "allow") == "deny"
        )
        return snapshot

    def mechanic_add(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        item = self._mechanic().add(payload)
        return {"message": f"Saved {item['name']}.", "equipment": item}

    def mechanic_remove(self, ident: Any) -> Dict[str, Any]:
        item = self._mechanic().remove(str(ident or ""))
        return {"message": f"Removed {item['name']}.", "equipment": item}

    def mechanic_diagnose(self, ident: Any, symptom: Any) -> Dict[str, Any]:
        return self._mechanic().diagnose(str(ident or ""), symptom)

    def mechanic_recalls(self, ident: Any, consent: bool = False) -> Dict[str, Any]:
        allowed = not (
            getattr(self.config, "offline", False)
            or getattr(self.config, "network", "allow") == "deny"
        )
        return self._mechanic().check_recalls(
            str(ident or ""), consent=consent is True, allow_network=allowed
        )

    def mechanic_train(self, accept: bool = False) -> Dict[str, Any]:
        if not getattr(self.config, "memory", True):
            raise MechanicError("memory is disabled; enable memory before training")
        memory_dir = str(getattr(self.config, "memory_dir", ".offgrid") or ".offgrid")
        result = train_mechanic_lessons(
            Path(self.workspace.root) / memory_dir / "memory.db",
            accept=accept,
        )
        result["message"] = (
            f"Loaded {result['stored']} mechanic lesson(s); "
            + ("accepted." if accept else "review them in Training.")
        )
        return result

    # -- guides ----------------------------------------------------------
    def guide_status(self) -> Dict[str, Any]:
        return {"guides": list_guides(Path(self.workspace.root))}

    def guide_plan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload if isinstance(payload, dict) else {}
        file_arg = str(body.get("file") or "").strip()
        if not file_arg:
            raise StudioError("choose a saved transcript file")
        if len(file_arg) > 4096:
            raise StudioError("transcript path is too long")
        root = Path(self.workspace.root)
        try:
            path = self.workspace.resolve(file_arg)
        except (WorkspaceError, OSError, ValueError) as exc:
            raise StudioError(str(exc)) from None
        if not path.is_file():
            raise StudioError(f"transcript not found: {file_arg}")
        try:
            text = read_transcript(path)
        except GuideError as exc:
            raise StudioError(str(exc)) from None
        title = str(body.get("name") or "").strip()
        if not title:
            title = (
                Path(file_arg).stem.replace("_", " ").replace("-", " ").title()
            )
        title = title or "Build guide"
        if len(title) > 120:
            raise StudioError("guide name is too long; use 120 characters or less")
        try:
            guide = extract_guide(text, title=title, source=path.name)
            target = self.workspace.resolve(str(default_path(root, guide.title)))
            with self._guide_lock(target):
                target = write_guide(
                    guide, target, force=body.get("force") is True
                )
                result = guide.as_dict()
                try:
                    data = target.read_bytes()
                    generation = guide_generation(target)
                except OSError as exc:
                    raise StudioError(
                        f"guide was saved but could not be checked: {exc}"
                    ) from None
        except WorkspaceError as exc:
            raise StudioError(str(exc)) from None
        except GuideError as exc:
            message = str(exc).replace(
                "use --force to replace it",
                "tick Replace a saved guide to replace it",
            )
            raise StudioError(message) from None
        except OSError as exc:
            raise StudioError(str(exc)) from None
        checklist = checklist_from_markdown(
            data.decode("utf-8", errors="replace"), target.stem
        )
        # Use the checklist parsed from the saved Markdown, not the in-memory
        # guide.  The browser and the fingerprint must describe the same items.
        result.update(checklist)
        result["relative_path"] = target.relative_to(root).as_posix()
        result["bytes"] = len(data)
        result["sha256"] = guide_fingerprint(checklist)
        result["generation"] = generation
        return result

    def _guide_lock(self, path: Path) -> threading.Lock:
        key = str(Path(path).resolve())
        with self._guide_locks_lock:
            lock = self._guide_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._guide_locks[key] = lock
            return lock

    def _saved_guide(self, rel_path: Any) -> Tuple[Path, Path]:
        value = str(rel_path or "").strip()
        if not value:
            raise StudioError("choose a saved guide")
        if len(value) > 4096:
            raise StudioError("guide path is too long")
        root = Path(self.workspace.root)
        guides_dir = guides_directory(root)
        if guides_dir is None:
            raise StudioError("saved guides are not available")
        try:
            path = self.workspace.resolve(value)
        except (WorkspaceError, OSError, ValueError) as exc:
            raise StudioError(str(exc)) from None
        if path.suffix.lower() != ".md" or path.parent != guides_dir:
            raise StudioError("that file is not a saved build guide")
        return root, path

    def guide_open(self, rel_path: Any) -> Dict[str, Any]:
        root, path = self._saved_guide(rel_path)
        try:
            stat = path.stat()
            if stat.st_size > MAX_GUIDE_BYTES:
                raise StudioError("saved guide is too large to open")
            data = path.read_bytes()
            generation = guide_generation(path)
        except StudioError:
            raise
        except OSError as exc:
            raise StudioError(f"could not open saved guide: {exc}") from None
        markdown = data.decode("utf-8", errors="replace")
        checklist = checklist_from_markdown(markdown, path.stem)
        digest = guide_fingerprint(checklist)
        relative = path.relative_to(root).as_posix()
        checklist.update(
            {"relative_path": relative, "bytes": len(data), "sha256": digest}
        )
        return {
            "path": relative,
            "title": guide_title(markdown, path.stem),
            "markdown": markdown,
            "bytes": len(data),
            "sha256": digest,
            "generation": generation,
            "guide": checklist,
            "progress": read_guide_progress(path, digest, checklist),
        }

    def guide_progress(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = payload if isinstance(payload, dict) else {}
        root, path = self._saved_guide(body.get("path"))
        with self._guide_lock(path):
            result = self._guide_progress_locked(path, body)
        result["relative_path"] = path.relative_to(root).as_posix()
        return result

    def _guide_progress_locked(
        self, path: Path, body: Dict[str, Any]
    ) -> Dict[str, Any]:
        try:
            stat = path.stat()
            if stat.st_size > MAX_GUIDE_BYTES:
                raise StudioError("saved guide is too large to open")
            data = path.read_bytes()
            generation = guide_generation(path)
        except StudioError:
            raise
        except OSError as exc:
            raise StudioError(f"could not open saved guide: {exc}") from None
        markdown = data.decode("utf-8", errors="replace")
        checklist = checklist_from_markdown(markdown, path.stem)
        digest = guide_fingerprint(checklist)
        supplied_generation = str(body.get("generation") or "")
        if supplied_generation != generation:
            raise StudioError("the guide changed; reopen it before saving marks")
        supplied = str(body.get("sha256") or "").strip().lower()
        if supplied != digest:
            raise StudioError("the guide changed; reopen it before saving marks")
        base_marks = body.get("base_marks")
        if base_marks is None:
            raise StudioError("reopen the guide before saving marks")
        try:
            return write_guide_progress(
                path,
                digest,
                body.get("marks"),
                checklist,
                session=body.get("session") or "",
                revision=body.get("revision", 0),
                base_marks=base_marks,
                base_revision=body.get("base_revision", 0),
            )
        except GuideError as exc:
            raise StudioError(str(exc)) from None
        except OSError as exc:
            raise StudioError(f"could not save guide marks: {exc}") from None

    # -- training --------------------------------------------------------
    def _training_pending(self) -> List[Dict[str, Any]]:
        if not getattr(self.config, "memory", True):
            return []
        try:
            store = self._memory()
            if store is None:
                return []
            try:
                rows = [
                    item
                    for item in store.pending(limit=500)
                    if str(item.source or "").startswith("training:")
                ]
            finally:
                store.close()
        except Exception:  # noqa: BLE001 - a broken store must not hide setup/results
            return []
        try:
            source_map = {
                f"training:mechanic:{row['id']}": row
                for row in mechanic_source_rows()
            }
        except KnowledgeError:
            source_map = {}
        pending: List[Dict[str, Any]] = []
        for item in rows:
            source = str(item.source or "")
            details = source_map.get(source, {})
            pending.append(
                {
                    "id": item.id,
                    "kind": item.kind,
                    "text": item.text,
                    "source": source,
                    "confidence": item.confidence,
                    "created": item.created,
                    "url": details.get("url", ""),
                    "publisher": details.get("publisher", ""),
                    "title": details.get("title", ""),
                }
            )
        return pending

    def _training_snapshot(self, message: str = "") -> Dict[str, Any]:
        suite = TrainingSuite(self.workspace, self.config)
        status = suite.status()
        lock_status = status.get("lock") or {}
        last = suite.last_report()
        config_ready = bool(status.get("config_ready"))
        config_warnings = list(status.get("config_warnings") or [])
        config_notice = ""
        if not config_ready:
            config_notice = "Diagnostic training is not set up yet."
            config_warnings = [
                warning
                for warning in config_warnings
                if not str(warning).startswith("training is not set up yet:")
            ]
        payload: Dict[str, Any] = {
            "available": True,
            "config": status.get("config") or suite.training.as_dict(),
            "config_path": status.get("config_path") or "",
            "config_ready": config_ready,
            "config_notice": config_notice,
            "config_warnings": config_warnings,
            "last": last,
            "comparison": (
                last.get("comparison")
                if last and isinstance(last.get("comparison"), dict)
                else None
            ),
            "healthy_baseline": (
                last.get("healthy_baseline")
                if last and isinstance(last.get("healthy_baseline"), dict)
                else None
            ),
            "history": suite.history(limit=12),
            "pending": self._training_pending(),
            "memory": status.get("memory") or {},
            "running": bool(
                lock_status.get("running") or self._training_lock.locked()
            ),
            "lock": lock_status,
        }
        if message:
            payload["message"] = message
        return payload

    def training_status(self) -> Dict[str, Any]:
        return self._training_snapshot()

    @staticmethod
    def _training_bool(body: Dict[str, Any], key: str, default: bool) -> bool:
        if key not in body:
            return default
        value = body[key]
        if not isinstance(value, bool):
            raise StudioError(f"training {key} must be true or false")
        return value

    @staticmethod
    def _training_number(
        body: Dict[str, Any], key: str, cast: Any, default: Any
    ) -> Any:
        if key not in body:
            return default
        try:
            value = cast(body[key])
        except (TypeError, ValueError, OverflowError):
            raise StudioError(f"training {key} is not a valid number") from None
        if isinstance(value, float) and not math.isfinite(value):
            raise StudioError(f"training {key} is not a valid number")
        return value

    def training_setup(self, body: Dict[str, Any]) -> Dict[str, Any]:
        body = body if isinstance(body, dict) else {}
        paths = training_paths(self.workspace.root, self.config)
        current, _ = load_training_config(paths.config)
        raw_paths = body.get("software_paths", current.software_paths)
        if isinstance(raw_paths, str):
            raw_paths = [
                part.strip() for part in raw_paths.replace("\n", ",").split(",")
            ]
        if not isinstance(raw_paths, (list, tuple)):
            raise StudioError("training software_paths must be a list of paths")
        try:
            software_paths = normalize_training_paths(
                self.workspace.root,
                [str(item or "").strip() for item in raw_paths if str(item or "").strip()],
            )
        except TrainingError as exc:
            raise StudioError(str(exc)) from None
        test_command = body.get("test_command", current.test_command)
        if not isinstance(test_command, str):
            raise StudioError("training test_command must be text")
        if "\x00" in test_command:
            raise StudioError("training test_command contains a NUL byte")
        try:
            chosen = TrainingConfig(
                software_paths=software_paths,
                hardware=self._training_bool(body, "hardware", current.hardware),
                run_tests=self._training_bool(
                    body, "run_tests", current.run_tests
                ),
                test_command=test_command,
                model_summary=self._training_bool(
                    body, "model_summary", current.model_summary
                ),
                accept_diagnostics=self._training_bool(
                    body, "accept_diagnostics", current.accept_diagnostics
                ),
                interval=self._training_number(
                    body, "interval", float, current.interval
                ),
                max_files=self._training_number(
                    body, "max_files", int, current.max_files
                ),
                keep_reports=self._training_number(
                    body, "keep_reports", int, current.keep_reports
                ),
                test_timeout=self._training_number(
                    body, "test_timeout", int, current.test_timeout
                ),
            ).normalized()
            save_training_config(paths.config, chosen)
        except (OSError, TypeError, ValueError, TrainingError) as exc:
            raise StudioError(f"could not save training setup: {exc}") from None
        return self._training_snapshot("Training setup saved.")

    def training_run(self) -> Dict[str, Any]:
        if not self._training_lock.acquire(blocking=False):
            raise StudioError("training is already running")
        try:
            suite = TrainingSuite(self.workspace, self.config)
            report = suite.run_once(
                learn=True,
                accept_diagnostics=suite.training.accept_diagnostics,
            )
        except TrainingBusy:
            raise
        except (TrainingError, OSError, ValueError) as exc:
            raise StudioError(f"training could not run: {exc}") from None
        finally:
            self._training_lock.release()
        message = "Training cycle finished."
        if report.pruned_reports:
            message += (
                f" Removed {report.pruned_reports} old report(s) to honor "
                f"keep_reports={report.config.keep_reports}."
            )
        return self._training_snapshot(message)

    def training_lessons(self, action: Any, ids: Any) -> Dict[str, Any]:
        action = str(action or "").strip().lower()
        if action not in ("accept", "reject"):
            raise StudioError("training lesson action must be accept or reject")
        if not isinstance(ids, list):
            raise StudioError("training lesson ids must be a list")
        wanted: List[int] = []
        for value in ids:
            try:
                wanted.append(int(value))
            except (TypeError, ValueError):
                raise StudioError("training lesson ids must be numbers") from None
        if not wanted:
            raise StudioError("choose at least one training lesson")
        store = self._memory()
        if store is None:
            raise StudioError("training lessons need memory to be enabled")
        try:
            pending = {
                item.id
                for item in store.pending(limit=1000)
                if str(item.source or "").startswith("training:")
            }
            allowed = [ident for ident in dict.fromkeys(wanted) if ident in pending]
            if not allowed:
                raise StudioError("no pending training lesson matched those ids")
            changed = (
                store.accept(allowed) if action == "accept" else store.reject(allowed)
            )
        finally:
            store.close()
        return self._training_snapshot(
            f"{'Accepted' if action == 'accept' else 'Rejected'} "
            f"{changed} training lesson(s)."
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

    def remote_status(self) -> Dict[str, Any]:
        """Remote-access status for the hub UI.  Tokens never appear here."""

        return RemoteAccess(self.workspace.root).snapshot()

    def remote_alert(
        self, title: Any, text: Any = "", level: Any = "notice"
    ) -> Dict[str, Any]:
        """Send one tiny text alert through the hub's remote-access rules."""

        return RemoteAccess(self.workspace.root).send_alert(title, text, level)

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
        warnings = list(self.warnings) + list(self.models.warnings)
        if deferred:
            warnings.append(
                "No model is configured yet. Start Ollama, LM Studio, or "
                "llama-server, then restart OffGrid, or use the setup page to "
                "connect it or download a model."
            )
        config, selection = _upgrade_model_choice(
            self.config, self.workspace.root, self.models
        )
        payload = {
            "app": "OffGrid Studio",
            "workspace": str(self.workspace.root),
            "endpoint": "" if deferred else config.resolved_endpoint(),
            "model": "no model selected" if deferred else (config.model or "auto"),
            "models": [entry.as_dict() for entry in self.models.entries],
            "deferred": deferred,
            "agents": agents,
            "custom_agents": len(self.custom_agents),
            "warnings": warnings,
        }
        if selection is not None:
            payload["active_model"] = selection
        return payload

    def busy(self) -> bool:
        return (
            self._lock.locked()
            or self.load_guard.active_request_id is not None
            or bool(self.load_guard.queued_ids)
        )


def _peer_label(name: Any) -> str:
    """A short, plain peer name for the chat reply note."""
    text = " ".join(str(name or "").split())
    for token in ("_", "*", "`", "[", "]"):
        text = text.replace(token, " ")
    return " ".join(text.split())[:40] or "a peer"


class StudioChatRunner:
    """The hub and the AI only: direct model chat, with no agent tools.

    The phone hub uses this runner so it never starts the planner, coder,
    reviewer, tester, lead or any tool.  The Studio page is still the hub: it
    signs the user in, shows the conversation and calls the local model.  The
    desktop Studio keeps the full team.
    """

    def __init__(
        self,
        config: Config,
        workspace: Workspace,
        *,
        throttle: Optional[Any] = None,
    ) -> None:
        self.config = config
        self.workspace = workspace
        self.models: ModelRegistry = load_registry(config, workspace.root)
        self.warnings: List[str] = list(self.models.warnings)
        self._lock = threading.Lock()
        self._histories: Dict[str, List[Message]] = {}
        self._providers: Dict[str, Any] = {}
        self._fleet: Any = None
        self._fleet_lock = threading.Lock()
        self._memory_store: Any = None
        self._capability: Any = None
        self._capability_loaded = False
        self.throttle = throttle if throttle is not None else ThermalBatteryThrottle()
        self.context_profile = context_profile_for(
            context_chars=getattr(config, "context_chars", -1)
        )

    def _capability_for(self) -> Any:
        if not self._capability_loaded:
            self._capability = _probe_hardware(self.workspace.root)
            self._capability_loaded = True
            if self._capability is not None:
                self.context_profile = context_profile_for(
                    android=bool(getattr(self._capability, "android", False)),
                    ram_gb=getattr(self._capability, "ram_gb", 0.0),
                    context_chars=getattr(self.config, "context_chars", -1),
                )
        return self._capability

    def _memory_notes(self, query: str) -> List[str]:
        """Recall saved local notes only when a memory database already exists."""

        if not getattr(self.config, "memory", True):
            return []
        try:
            db_path = (
                Path(self.workspace.root)
                / str(getattr(self.config, "memory_dir", ".offgrid"))
                / "memory.db"
            )
            if not db_path.is_file():
                return []
            if self._memory_store is None:
                from .memory import MemoryStore

                self._memory_store = MemoryStore(db_path)
            rows = self._memory_store.recall(query, limit=4)
            return [str(row.text) for row in rows]
        except Exception:  # noqa: BLE001 - memory recall must not stop chat
            return []

    def context_status(self) -> Dict[str, Any]:
        return self.context_profile.as_dict()

    def close(self) -> None:
        """Close the optional local memory database opened for recall."""

        with self._lock:
            store = self._memory_store
            self._memory_store = None
        if store is not None:
            try:
                store.close()
            except Exception:  # noqa: BLE001 - cleanup must not mask shutdown
                pass

    def _fleet_registry(self) -> Any:
        with self._fleet_lock:
            if self._fleet is None:
                from .fleet import Fleet

                self._fleet = Fleet(self.config).load()
            elif hasattr(self._fleet, "refresh"):
                try:
                    self._fleet.refresh()
                except Exception:  # noqa: BLE001 - keep the last good registry
                    pass
            return self._fleet

    def _selection(self, model: str) -> Tuple[str, Config, Optional[Dict[str, Any]]]:
        selected = str(model or "").strip()
        if not selected or selected.casefold() == MODEL_ID:
            config, selection = _upgrade_model_choice(
                self.config, self.workspace.root, self.models
            )
            return "", config, selection
        entry = self.models.resolve(selected)
        if entry is None:
            raise StudioError(f"no model named '{selected}' is configured")
        return entry.name.casefold(), config_for_model(self.config, entry), None

    def _selected(self, model: str) -> Tuple[str, Config]:
        key, config, _selection = self._selection(model)
        return key, config

    def _tier_stack(self) -> Optional[Dict[str, Any]]:
        capability = self._capability_for()
        if capability is None:
            return None
        return _build_tier_stack(capability, self._fleet_registry())

    def _provider(self, key: str, config: Config) -> Any:
        provider = self._providers.get(key)
        if provider is not None and not _provider_matches(provider, config):
            # A promoted or rolled-back model changes the model name or
            # endpoint; rebuild instead of reusing the old provider.
            provider = None
        if provider is None:
            provider = open_provider(config)
            if config.fleet and not key:
                # Let the default model use the registered LAN peers. A named
                # model stays local because each peer serves its own model.
                from .fleet import FleetProvider

                provider = FleetProvider(provider, self._fleet_registry(), config)
            else:
                ok, message = provider.health()
                if not ok:
                    raise StudioError(message)
            self._providers[key] = provider
        return provider

    def run(
        self, task: str, model: str = "", max_tokens: Optional[int] = None
    ) -> Dict[str, Any]:
        task = (task or "").strip()
        if not task:
            raise StudioError("empty message")
        key, config, selection = self._selection(model)
        budget = config.max_tokens
        if max_tokens is not None:
            # A caller can ask for a shorter reply, never a longer one than
            # the hub's own limit (heat and queue safety on a phone).
            requested = max(1, int(max_tokens))
            budget = min(budget, requested) if budget else requested
        routed: Optional[_TierRoutingProvider] = None
        stack: Optional[Dict[str, Any]] = None
        with self._lock:
            provider = self._provider(key, config)
            history = self._histories.setdefault(key, [])
            context = plan_context(
                history,
                task,
                profile=self.context_profile,
                memory_notes=self._memory_notes(task),
            )
            messages = [
                Message("system", CHAT_ONLY_SYSTEM),
                *[
                    Message(str(item["role"]), str(item["content"]))
                    for item in context["messages"]
                ],
                Message("user", task),
            ]
            chat_provider: Any = provider
            if config.fleet and not key:
                stack = self._tier_stack()
                if stack is not None:
                    # The provider was built with this same registry; use the
                    # registry directly so a test double or wrapper cannot hide
                    # the peer list behind a mock attribute.
                    fleet_obj = self._fleet_registry()
                    routed = _TierRoutingProvider(provider, fleet_obj, stack, task)
                    chat_provider = routed
            completion = chat_provider.chat(
                messages,
                temperature=config.temperature,
                max_tokens=budget,
            )
            text = (completion.text or "").strip()
            if not text:
                text = "The AI returned no text. Check the model server and try again."
            history.extend(
                [Message("user", task), Message("assistant", text)]
            )
            keep = max(
                4,
                int(
                    getattr(config, "max_agent_history", MAX_CHAT_HISTORY)
                    or MAX_CHAT_HISTORY
                ),
            )
            if len(history) > keep:
                del history[: len(history) - keep]
        source = routed if routed is not None else provider
        route = getattr(source, "last_route", "")
        if isinstance(route, str) and route:
            if route == "local":
                where = "this phone"
                failed = getattr(source, "last_peer_failure", "")
                if isinstance(failed, str) and failed:
                    where += f"; {_peer_label(failed)} did not answer"
            else:
                where = f"{_peer_label(route)} (LAN peer)"
            # Say where the answer came from; history stays without this line.
            text += f"\n\n_Computed on {where}._"
        prompt_tokens = int(getattr(completion, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(completion, "completion_tokens", 0) or 0)
        tier_info: Optional[Dict[str, Any]] = None
        if routed is not None:
            tier_info = routed.status()
            tier_info["phone_keeps"] = list((stack or {}).get("phone_keeps") or [])
        return {
            "content": text,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            "context": context["stats"],
            "meta": {
                "changed": [],
                "verify": {"command": "", "ok": None},
                "agents": [{"agent": "ai", "turns": 1, "tool_calls": 0}],
                "tier": tier_info,
                "model_selection": selection,
            },
        }

    def info(self) -> Dict[str, Any]:
        deferred = bool(getattr(self.config, "model_deferred", False))
        warnings = list(self.warnings)
        warnings.insert(
            0,
            "Chat-only hub: the coding team, tools, file edits, commands, "
            "Home, Training and Phone access are off.",
        )
        if self.config.fleet:
            peers = list(self._fleet_registry().peers)
            if peers:
                names = ", ".join(sorted(peer.name for peer in peers[:3]))
                if len(peers) > 3:
                    names += f", and {len(peers) - 3} more"
                if deferred:
                    warnings.append(
                        "Fleet is on: the default model tries "
                        + names
                        + " first. No phone model is configured, so chat needs "
                        "one of these peers to answer."
                    )
                else:
                    warnings.append(
                        "Fleet is on: the default model tries "
                        + names
                        + " first; this phone's model is the fallback."
                    )
            elif deferred:
                warnings.append(
                    "Fleet is on, but no peer is registered and no phone model "
                    "is configured. Add a peer with offgrid fleet scan, or "
                    "configure a model."
                )
            else:
                warnings.append(
                    "Fleet is on, but no peer is registered. The phone's model "
                    "answers. Register one with offgrid fleet scan."
                )
        if deferred:
            warnings.append(
                "No model is configured yet. Start Ollama, LM Studio, or "
                "llama-server, then restart OffGrid, or use the setup page to "
                "connect it or download a model."
            )
        config, selection = _upgrade_model_choice(
            self.config, self.workspace.root, self.models
        )
        payload = {
            "app": "OffGrid Studio",
            "mode": "chat-only",
            "workspace": str(self.workspace.root),
            "endpoint": "" if deferred else config.resolved_endpoint(),
            "model": "no model selected" if deferred else (config.model or "auto"),
            "models": [entry.as_dict() for entry in self.models.entries],
            "deferred": deferred,
            "agents": [
                {
                    "key": "ai",
                    "name": "AI",
                    "title": "Local model, no tools",
                    "tools": [],
                    "custom": False,
                }
            ],
            "custom_agents": 0,
            "warnings": warnings,
        }
        if selection is not None:
            payload["active_model"] = selection
        return payload

    def fleet_status(self) -> Dict[str, Any]:
        """Return each registered peer's current state for the hub page.

        The hub's loaded registry is the source of truth, and it reloads the
        registry before reporting, so a newly scanned or moved peer appears
        without a hub restart.  The short timeout keeps the page usable when
        one peer is asleep.
        """
        if not self.config.fleet:
            return {"enabled": False, "peers": [], "any_awake": False}
        from .fleet import Fleet

        registry = self._fleet_registry()
        with self._fleet_lock:
            peers = [copy.copy(peer) for peer in registry.peers]
        fleet = Fleet(self.config, peers=peers)
        peers: List[Dict[str, Any]] = []
        any_awake = False
        for peer in fleet.peers:
            # Allow a busy LAN peer to answer the short status ping.
            reachable = fleet.ping(peer, timeout=3.0)
            awake = bool(reachable and peer.models)
            any_awake = any_awake or awake
            peers.append(
                {
                    "name": peer.name,
                    "awake": awake,
                    "reachable": reachable,
                    "models": list(peer.models),
                    "latency_ms": peer.latency_ms if reachable else 0,
                    "mac": str(getattr(peer, "mac", "") or ""),
                    "can_wake": bool(getattr(peer, "mac", "")),
                }
            )
        return {"enabled": True, "peers": peers, "any_awake": any_awake}

    def wake_peer(self, name: str) -> Dict[str, Any]:
        """Send a private-LAN Wake-on-LAN packet to a saved peer."""
        if not self.config.fleet:
            raise StudioError("fleet is off; start Studio with --fleet to wake peers")
        from .fleet import Fleet, FleetError
        from .wake_on_lan import WakeError

        try:
            return Fleet(self.config).load().wake_peer(name)
        except (FleetError, WakeError) as exc:
            raise StudioError(str(exc)) from None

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


def _history_content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return ""


def _first_user_message(messages: Any) -> str:
    """Return the first user message text, for a stable shared-chat id."""
    if not isinstance(messages, list):
        return ""
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        text = _history_content_text(message.get("content")).strip()
        if text:
            return text
    return ""


def _last_user_message(messages: Any) -> str:
    if not isinstance(messages, list):
        return ""
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        return _history_content_text(message.get("content")).strip()
    return ""


class _StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20
    server_version = "OffGrid"
    sys_version = ""

    def handle_one_request(self) -> None:
        # The handler is reused by HTTP/1.1 keep-alive connections.
        self._offgrid_body_read = False
        super().handle_one_request()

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
        runner: Optional[Any] = None,
        api_key: str = "",
        session_idle_seconds: float = STUDIO_IDLE_SECONDS,
        session_ttl_seconds: float = STUDIO_SESSION_SECONDS,
        login_max_attempts: int = LOGIN_MAX_FAILURES,
        login_window_seconds: float = LOGIN_WINDOW_SECONDS,
        session_file: Optional[Path] = None,
        https: bool = False,
        tls_address: str = "",
        throttle: Optional[Any] = None,
    ) -> None:
        self.host = str(host or "").strip()
        self.runner = runner
        self.api_key = (api_key or "").strip()
        workspace_root = getattr(getattr(runner, "workspace", None), "root", None)
        self.workspace_root = Path(workspace_root) if workspace_root else None
        # The browser gets a separate random session token instead of the
        # master key.  Loopback cookies are shared by every port on the same
        # host, so keeping the access key out of them limits what another local
        # web service can learn if the user visits it with the Studio cookie
        # present.  Persistence is opt-in: the Termux hub passes a private
        # session file, and a desktop Studio stays in memory.
        self.sessions = StudioSessionStore(
            idle_seconds=session_idle_seconds,
            ttl_seconds=session_ttl_seconds,
            path=session_file,
            secret=self.api_key,
        )
        self.login_limiter = LoginRateLimiter(
            max_failures=login_max_attempts,
            window_seconds=login_window_seconds,
        )
        self.verbose = False
        self._assets = _StaticAssetCache()
        self._public_icons: Dict[int, bytes] = {}
        # New hub features keep their own private state next to Studio's
        # workspace.  A read-only or unusual workspace must not stop Studio
        # from serving chat: a broken optional store becomes unavailable on
        # its own routes instead of taking down the whole server.
        self.hub_access: Optional[HubAccessStore] = None
        self.history: Optional[HubHistoryStore] = None
        self.wall: Optional[WallLockStore] = None
        if self.workspace_root is not None:
            try:
                self.hub_access = HubAccessStore(self.workspace_root)
            except Exception:  # noqa: BLE001 - optional store stays unavailable
                self.hub_access = None
            try:
                self.history = HubHistoryStore(self.workspace_root)
            except Exception:  # noqa: BLE001 - optional store stays unavailable
                self.history = None
            try:
                self.wall = WallLockStore(self.workspace_root)
            except Exception:  # noqa: BLE001 - optional store stays unavailable
                self.wall = None

        # Guard events are written by the Termux hub and read here.  The hub
        # exports OFFGRID_HUB_STATE_DIR to Studio so both sides use one file.
        self.guard_state_dir: Optional[Path] = None
        env_state = str(os.environ.get("OFFGRID_HUB_STATE_DIR") or "").strip()
        if env_state:
            self.guard_state_dir = Path(env_state)
        elif self.workspace_root is not None:
            self.guard_state_dir = self.workspace_root / ".offgrid"
        self.guard_events: Optional[GuardEventStore] = None
        if self.guard_state_dir is not None:
            try:
                self.guard_events = GuardEventStore(self.guard_state_dir)
            except Exception:  # noqa: BLE001 - guard status still works
                self.guard_events = None
        runner_guard = getattr(runner, "load_guard", None)
        if isinstance(runner_guard, ChatLoadGuard):
            # A StudioRunner owns a queue guard.  Use that one as the server's
            # guard so hub requests and direct callers share one queue limit
            # and /v1/offgrid/guard reports the same state.  The runner sees
            # its own active slot by guard_id and does not enqueue again.
            self.load_guard = runner_guard
        else:
            self.load_guard = ChatLoadGuard(
                max_queue=_env_int("OFFGRID_CHAT_QUEUE_LIMIT", CHAT_QUEUE_LIMIT, 0, 100),
                cooldown_seconds=_env_float(
                    "OFFGRID_CHAT_COOLDOWN_SECONDS", CHAT_COOLDOWN_SECONDS, 0.0, 3600.0
                ),
                heavy_seconds=_env_float(
                    "OFFGRID_CHAT_HEAVY_SECONDS", CHAT_HEAVY_SECONDS, 0.0, 3600.0
                ),
            )
        self.chat_queue_timeout = _env_float(
            "OFFGRID_CHAT_QUEUE_TIMEOUT", CHAT_QUEUE_TIMEOUT_SECONDS, 1.0, 3600.0
        )
        if throttle is None:
            # A StudioRunner or StudioChatRunner may already own a throttle;
            # the server and the runner must share one so their pause and
            # short-reply state agree.  Custom runners without one get a new
            # throttle here.
            throttle = getattr(runner, "throttle", None)
        self.throttle = (
            throttle if throttle is not None else ThermalBatteryThrottle()
        )
        if runner is not None and hasattr(runner, "throttle"):
            try:
                runner.throttle = self.throttle
            except Exception:  # noqa: BLE001 - keep a read-only custom runner
                pass

        self.uses_https = bool(https)
        self.tls = None
        tls_cert = None
        if self.uses_https:
            tls_root = self.workspace_root or Path.cwd()
            requested_address = str(tls_address or "").strip()
            if not requested_address:
                bound_host = self.host
                if bound_host.startswith("[") and bound_host.endswith("]"):
                    bound_host = bound_host[1:-1]
                if bound_host.lower() == "localhost":
                    requested_address = "127.0.0.1"
                elif bound_host and bound_host not in ("0.0.0.0", "::"):
                    requested_address = bound_host
            try:
                tls_cert = ensure_studio_certificate(tls_root, requested_address)
            except StudioTlsError as exc:
                raise OSError(f"Studio HTTPS could not start: {exc}") from exc

        self.httpd = OffGridHTTPServer((host, port), _StudioHandler)
        self.httpd.daemon_threads = True
        self.httpd.studio = self  # type: ignore[attr-defined]
        if tls_cert is not None:
            try:
                wrap_tls_socket(self.httpd, tls_cert)
            except StudioTlsError as exc:
                self.httpd.server_close()
                raise OSError(f"Studio HTTPS could not start: {exc}") from exc
            self.tls = tls_cert
        from . import immune

        immune.protect(_StudioHandler)
        immune.attach(self.httpd, workspace_root, "studio")

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    @property
    def url(self) -> str:
        host = self.host
        uses_https = bool(getattr(self, "uses_https", False))
        tls = getattr(self, "tls", None)
        scheme = "https" if uses_https else "http"
        if uses_https and tls is not None:
            if host in ("0.0.0.0", "::", "") or self._is_loopback_host(host.lower()):
                host = tls.address
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        if ":" in host:
            if host.startswith("[") and host.endswith("]"):
                host = host[1:-1]
            # RFC 6874 puts the IPv6 zone separator in the URI authority as
            # %25, while the bind address and Host parser use the raw zone.
            host = f"[{host.replace('%', '%25', 1)}]"
        return f"{scheme}://{host}:{self.port}/"

    def serve_forever(self) -> None:
        self.httpd.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        # Do not clear sessions here.  A hub battery pause or restart must keep
        # the phone signed in; the session file is updated on login and logout.
        self.login_limiter.clear()
        if self.runner is not None and hasattr(self.runner, "phone_shutdown"):
            try:
                self.runner.phone_shutdown()
            except Exception:
                pass
        if isinstance(self.runner, StudioChatRunner):
            self.runner.close()

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _security_headers(handler: BaseHTTPRequestHandler) -> None:
        """Deny framing and cross-origin resource reads for every response.

        Studio is a local control surface.  A page on another origin must not
        be able to clickjack a button or read a JSON response through a
        browser, even when the local HTTP server is unauthenticated.
        """

        handler.send_header("X-Frame-Options", "DENY")
        handler.send_header(
            "Content-Security-Policy",
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
        )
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
        self._drain_unread_body(handler)
        self._send_json(
            handler,
            code,
            {"error": {"message": message, "type": "offgrid_error", "code": code}},
        )

    @staticmethod
    def _drain_unread_body(handler: BaseHTTPRequestHandler) -> None:
        """Drain a bounded unread body before an error closes the socket.

        Closing a socket with unread request data can send TCP RST on Windows,
        which hides the error response from the client. Small bodies that have
        already arrived are discarded without blocking on a slow or incomplete
        request; chunked, invalid, or oversized bodies stay unread.
        """
        if getattr(handler, "_offgrid_body_read", False):
            return
        if handler.headers.get("Transfer-Encoding"):
            return
        raw_length = handler.headers.get("Content-Length")
        if raw_length is None:
            return
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return
        if length <= 0 or length > MAX_BODY:
            return
        connection = getattr(handler, "connection", None)
        rfile = getattr(handler, "rfile", None)
        if connection is None or rfile is None:
            return
        remaining = length
        deadline = time.monotonic() + REJECT_DRAIN_WAIT
        try:
            while remaining > 0:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    break
                readable, _, _ = select.select([connection], [], [], wait)
                if not readable:
                    break
                chunk = rfile.read1(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)
        except (OSError, ValueError):
            return
        if remaining == 0:
            setattr(handler, "_offgrid_body_read", True)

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
        if token and self.sessions.validate(token, touch=touch):
            return True
        if token and self.hub_access is not None:
            return bool(self.hub_access.validate_device_token(token, touch=touch))
        return False

    def _owner_authorized(
        self, handler: BaseHTTPRequestHandler, *, touch: bool = True
    ) -> bool:
        """Owner actions need the access-key login, not a paired device."""
        if not self.api_key:
            return True
        auth = handler.headers.get("Authorization", "")
        if self._secret_matches(auth, f"Bearer {self.api_key}"):
            return True
        token = self._cookie_token(handler)
        return bool(token and self.sessions.validate(token, touch=touch))

    def _require_owner(
        self, handler: BaseHTTPRequestHandler, *, touch: bool = True
    ) -> bool:
        if self._owner_authorized(handler, touch=touch):
            return True
        if self._authorized(handler, touch=touch):
            handler.close_connection = True
            self._send_error(
                handler,
                403,
                "this device-management action needs the owner access-key session",
            )
            return False
        handler.close_connection = True
        self._send_error(
            handler,
            401,
            "missing, expired, or invalid OffGrid Studio access key",
        )
        return False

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

    def _paired_device(
        self, token: str, *, touch: bool = False
    ) -> Optional[Dict[str, Any]]:
        if not token or self.hub_access is None:
            return None
        return self.hub_access.validate_device_token(token, touch=touch)

    def _token_remaining(self, token: str) -> Tuple[float, Optional[Dict[str, Any]]]:
        remaining = float(self.sessions.remaining(token) or 0.0)
        device = self._paired_device(token, touch=False)
        if device is not None:
            try:
                until_expiry = float(device.get("expires_at", 0.0)) - time.time()
            except (TypeError, ValueError):
                until_expiry = 0.0
            return max(0.0, until_expiry), device
        return max(0.0, remaining), None

    def _wall_payload(self) -> Dict[str, Any]:
        """Return wall-lock status plus the minimal safe idle view."""
        if self.wall is None:
            raise StudioError("wall lock is not available in this Studio")
        payload = self.wall.status()
        latest_title: Any = None
        latest_at: Any = None
        if self.history is not None:
            try:
                conversations = self.history.list_conversations()
                if conversations:
                    latest_title = conversations[0].get("title")
                    latest_at = conversations[0].get("updated")
            except HubHistoryError:
                pass
        payload["idle_view"] = self.wall.idle_view_status(latest_title, latest_at)
        return payload

    def _record_guard_event(
        self, kind: str, reason: str = "", detail: str = "", source: str = "studio"
    ) -> None:
        if self.guard_events is None:
            return
        try:
            self.guard_events.record(kind, reason=reason, detail=detail, source=source)
        except (GuardEventError, OSError, ValueError):
            pass

    def _guard_payload(self) -> Dict[str, Any]:
        summary: Dict[str, Any] = {}
        recent: List[Dict[str, Any]] = []
        last_line = "last event: none"
        if self.guard_events is not None:
            try:
                summary = self.guard_events.summary()
                recent = self.guard_events.recent(20)
                last_line = self.guard_events.format_last_line()
            except (GuardEventError, OSError, ValueError):
                pass
        paused_marker = bool(
            self.guard_state_dir is not None
            and (self.guard_state_dir / "battery-pause").is_file()
        )
        context_payload: Any = None
        profile = getattr(self.runner, "context_profile", None)
        if profile is not None and hasattr(profile, "as_dict"):
            context_payload = profile.as_dict()
        try:
            throttle_payload: Any = self.throttle.status()
        except Exception as exc:  # noqa: BLE001 - keep guard status available
            throttle_payload = {
                "enabled": False,
                "level": "ok",
                "plain": ["Throttle status is not available: " + type(exc).__name__],
            }
        return {
            "load": self.load_guard.status(),
            "backpressure": self.load_guard.backpressure(),
            "throttle": throttle_payload,
            "context": context_payload,
            "events": summary,
            "recent": recent,
            "last_event": last_line,
            "paused_marker": paused_marker,
            "tls": bool(self.uses_https),
        }

    def _throttle_decision(self) -> Dict[str, Any]:
        if self.throttle is None:
            return {
                "level": "ok",
                "plain": [],
                "max_tokens": None,
                "retry_after_seconds": 0,
            }
        try:
            return self.throttle.check()
        except Exception as exc:  # noqa: BLE001 - a broken probe must not stop chat
            self._record_guard_event(
                "unavailable", "throttle check failed", type(exc).__name__
            )
            return {
                "level": "ok",
                "plain": [],
                "max_tokens": None,
                "retry_after_seconds": 0,
                "error": type(exc).__name__,
            }

    @staticmethod
    def _apply_throttle_cap(
        decision: Dict[str, Any], requested: Optional[int]
    ) -> Optional[int]:
        if str(decision.get("level") or "ok") != "reduce":
            return requested
        cap = decision.get("max_tokens")
        if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
            return cap if requested is None else min(requested, cap)
        return requested

    def _send_throttle_pause(
        self, handler: BaseHTTPRequestHandler, decision: Dict[str, Any]
    ) -> None:
        plain = " ".join(
            str(line).strip()
            for line in (decision.get("plain") or [])
            if str(line).strip()
        )
        if not plain:
            plain = (
                "Heavy model work is paused to save power or reduce heat. "
                "Alerts and voice stay on."
            )
        retry_after = max(1, int(decision.get("retry_after_seconds") or 60))
        reasons = decision.get("reasons") or ["paused"]
        self._record_guard_event(
            "unavailable", "thermal/battery throttle", str(reasons[0])[:120]
        )
        self._send_json(
            handler,
            503,
            {
                "error": {
                    "message": plain,
                    "type": "offgrid_throttled",
                    "code": 503,
                },
                "throttle": {
                    "level": "pause",
                    "plain": plain,
                    "retry_after_seconds": retry_after,
                },
            },
            extra={
                "Retry-After": str(retry_after),
                "X-OffGrid-Throttle": "pause",
            },
        )

    @staticmethod
    def _history_messages_from(raw_messages: Any) -> List[Dict[str, Any]]:
        """Normalize OpenAI-style messages for the private hub history store."""
        if not isinstance(raw_messages, list):
            return []
        messages: List[Dict[str, Any]] = []
        for item in raw_messages:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip().lower()
            if role not in ("user", "assistant", "system", "tool"):
                continue
            content = _history_content_text(item.get("content"))
            if len(content) > 200_000:
                content = content[:200_000]
            messages.append({"role": role, "content": content})
        if len(messages) > 400:
            messages = messages[-400:]
        return messages

    @classmethod
    def _prior_messages(cls, raw_messages: Any) -> List[Dict[str, str]]:
        """Return the normalized conversation before the last user message.

        The hub sends the full message array each turn.  These earlier turns
        are what context scaling compacts for the full Studio team.
        """
        messages = cls._history_messages_from(raw_messages)
        for index in range(len(messages) - 1, -1, -1):
            if messages[index].get("role") == "user":
                return messages[:index]
        return []

    @staticmethod
    def _safe_chat_identifier(value: Any, max_length: int) -> str:
        """Return a safe ASCII id for a header or private state file, or ""."""
        if not isinstance(value, str):
            return ""
        candidate = value.strip()
        if not candidate or len(candidate) > max_length:
            return ""
        first = candidate[0]
        if not (first.isascii() and first.isalnum()):
            return ""
        for char in candidate[1:]:
            if not (
                char.isascii()
                and (char.isalnum() or char in "._:" or char == "-")
            ):
                return ""
        return candidate

    @classmethod
    def _request_id_from_chat_body(cls, body: Dict[str, Any]) -> Tuple[str, str]:
        """Return (request_id, error) for an optional client request id."""
        raw = body.get("request_id")
        if raw is None or raw == "":
            raw = body.get("client_request_id")
        if raw is None or raw == "":
            return "", ""
        if not isinstance(raw, str):
            return "", "request_id must be text"
        candidate = cls._safe_chat_identifier(raw, 128)
        if not candidate:
            return "", (
                "request_id must be 1 to 128 characters using only letters, "
                "numbers, '.', '_', ':' or '-'"
            )
        return candidate, ""

    def _conversation_id_for_chat(
        self,
        body: Dict[str, Any],
        raw_messages: Any,
        history_messages: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """Return an explicit id, a matching saved chat id, or a fresh id.

        Two different chats that start with the same first message must stay
        separate.  A follow-up request usually carries the earlier messages as
        its prefix, so it matches and updates the saved conversation instead of
        creating another copy.  First turns get a random id rather than a hash
        of the prompt.
        """
        explicit = self._safe_chat_identifier(
            body.get("conversation_id") or body.get("conversationId") or "", 64
        )
        if explicit:
            return explicit
        incoming = (
            history_messages
            if history_messages is not None
            else self._history_messages_from(raw_messages)
        )
        summaries: List[Dict[str, Any]] = []
        if self.history is not None:
            try:
                summaries = self.history.list_conversations()
            except Exception:  # noqa: BLE001 - chat must work with bad history
                summaries = []
            if incoming:
                for summary in summaries:
                    if not isinstance(summary, dict):
                        continue
                    try:
                        count = int(summary.get("message_count") or 0)
                    except (TypeError, ValueError):
                        continue
                    if count <= 0 or count > len(incoming):
                        continue
                    try:
                        conversation = self.history.get_conversation(
                            str(summary.get("id") or "")
                        )
                    except Exception:  # noqa: BLE001 - skip unreadable rows
                        continue
                    if not isinstance(conversation, dict):
                        continue
                    existing = self._history_messages_from(
                        conversation.get("messages")
                    )
                    if not existing or existing != incoming[: len(existing)]:
                        continue
                    ident = self._safe_chat_identifier(
                        conversation.get("id"), 64
                    )
                    if ident:
                        return ident
        existing_ids = {
            str(item.get("id") or "")
            for item in summaries
            if isinstance(item, dict)
        }
        for _ in range(8):
            candidate = "chat-" + uuid.uuid4().hex[:16]
            if candidate not in existing_ids:
                return candidate
        return "chat-" + uuid.uuid4().hex[:16]

    def _save_chat_history(
        self,
        conversation_id: str,
        messages: List[Dict[str, Any]],
        reply_content: Optional[str] = None,
    ) -> None:
        """Save a chat snapshot; history trouble must never break chat."""
        if self.history is None or not conversation_id:
            return
        try:
            final = [dict(message) for message in messages]
            if reply_content is not None:
                final.append(
                    {
                        "role": "assistant",
                        "content": str(reply_content)[:200_000],
                    }
                )
            self.history.upsert_conversation(
                {"id": conversation_id, "messages": final}
            )
        except Exception:  # noqa: BLE001 - keep chat working if state is bad
            pass

    def _release_guard_after_thread(
        self, guard_id: str, thread: threading.Thread
    ) -> None:
        """Keep the active slot until a cancelled worker really finishes."""
        if not guard_id:
            return
        if not thread.is_alive():
            self.load_guard.finish(guard_id)
            return

        def wait() -> None:
            try:
                thread.join()
            finally:
                self.load_guard.finish(guard_id)

        threading.Thread(
            target=wait, daemon=True, name="offgrid-chat-guard-release"
        ).start()

    def _sse_error(
        self,
        handler: BaseHTTPRequestHandler,
        request_id: str,
        code: int,
        message: str,
    ) -> None:
        self._sse(
            handler,
            {
                "id": request_id,
                "error": {
                    "message": message,
                    "type": "offgrid_error",
                    "code": code,
                },
            },
        )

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
    def _session_cookie(value: str, max_age: int, *, secure: bool = False) -> str:
        cookie = SimpleCookie()
        cookie[STUDIO_COOKIE] = value
        cookie[STUDIO_COOKIE]["path"] = "/"
        cookie[STUDIO_COOKIE]["httponly"] = True
        # Lax, not Strict: a home-screen shortcut or bookmark opens the page
        # from another app, and Strict would withhold the cookie from that
        # top-level navigation, so the signed-in user would see the form again.
        cookie[STUDIO_COOKIE]["samesite"] = "Lax"
        cookie[STUDIO_COOKIE]["max-age"] = str(max(0, int(max_age)))
        if secure:
            cookie[STUDIO_COOKIE]["secure"] = True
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
        if self._authorized(handler, touch=False):
            # A client that already holds a session should continue into
            # Studio instead of seeing the form again.  Home-screen shortcuts
            # and bookmarks can point at /login, so this keeps them useful
            # after the first sign-in.  Touch is saved for the target page.
            target = "/"
            try:
                query = urllib.parse.parse_qs(
                    urllib.parse.urlparse(handler.path).query
                )
            except ValueError:
                query = {}
            next_values = query.get("next") or []
            if next_values:
                target = self._safe_local_path(next_values[0])
            self._redirect(handler, target)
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
        device = None
        if token and authenticated:
            expires_in, device = self._token_remaining(token)
        info: Dict[str, Any] = {
            "required": bool(self.api_key),
            "authenticated": bool(authenticated),
            "expires_in": int(expires_in),
            "idle_seconds": int(self.sessions.idle_seconds),
        }
        if device is not None:
            info["paired"] = True
            info["device"] = {
                "id": str(device.get("id") or ""),
                "label": str(device.get("label") or ""),
            }
        elif self.api_key:
            info["paired"] = False
        return info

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
        pair_code = body.get("pair_code")
        if pair_code is None:
            pair_code = body.get("code")
        if pair_code is not None and str(pair_code).strip():
            if self.hub_access is None:
                self._send_error(handler, 503, "device pairing is not available in this Studio")
                return
            label = body.get("device_label") or body.get("label") or ""
            try:
                claimed = self.hub_access.claim_pairing_code(
                    str(pair_code), str(label), caller=peer
                )
            except HubAccessError as exc:
                self.login_limiter.fail(peer)
                status = int(getattr(exc, "status", 400) or 400)
                extra = {"Retry-After": "5"} if status == 429 else None
                self._send_json(
                    handler,
                    status,
                    {
                        "error": {
                            "message": str(exc),
                            "type": "offgrid_error",
                            "code": status,
                        }
                    },
                    extra=extra,
                )
                return
            self.login_limiter.success(peer)
            token = str(claimed["token"])
            ttl = float(claimed.get("expires_in") or self.sessions.ttl_seconds)
            max_age = int(min(max(ttl, 0.0), PAIR_COOKIE_MAX_AGE))
            self._send_json(
                handler,
                200,
                {
                    "ok": True,
                    "authenticated": True,
                    "required": True,
                    "paired": True,
                    "device": claimed.get("device") or {},
                    "expires_in": int(ttl),
                },
                extra={
                    "Set-Cookie": self._session_cookie(
                        token, max_age, secure=self.uses_https
                    )
                },
            )
            return
        # Access keys are commonly copied from a terminal, which can add a
        # trailing newline.  Ignore surrounding whitespace just like a person
        # would when pasting the key into the sign-in form.
        supplied = str(body.get("key") or "").strip()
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
                    token, int(self.sessions.ttl_seconds), secure=self.uses_https
                )
            },
        )

    def _handle_logout(self, handler: BaseHTTPRequestHandler) -> None:
        token = self._cookie_token(handler)
        if token:
            self.sessions.revoke(token)
            device = self._paired_device(token, touch=False)
            if device is not None and self.hub_access is not None:
                try:
                    self.hub_access.revoke_device(str(device.get("id") or ""))
                except Exception:  # noqa: BLE001 - logout still clears the cookie
                    pass
        # Logout may be called with an expired cookie.  Close the connection so
        # an unread request body cannot be mistaken for the next request.
        handler.close_connection = True
        self._send_json(
            handler,
            200,
            {"ok": True, "authenticated": False},
            extra={
                "Set-Cookie": self._session_cookie(
                    "", 0, secure=self.uses_https
                )
            },
        )

    def _serve_static(self, handler: BaseHTTPRequestHandler, path: str) -> None:
        relative = path.lstrip("/") or "index.html"
        try:
            candidate = (WEB_DIR / relative).resolve()
            candidate.relative_to(WEB_DIR)
        except (OSError, ValueError, RuntimeError):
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
        try:
            parsed = urllib.parse.urlparse(handler.path)
        except ValueError:
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        path = urllib.parse.unquote(parsed.path or "/")
        if not path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        if path in ("/v1/offgrid/session", "/v1/offgrid/auth"):
            info = self._session_info(handler)
            extra = None
            token = self._cookie_token(handler)
            if token and info.get("authenticated"):
                # Browsers cap a cookie at 400 days.  The hub session can live
                # longer, so renew the cookie with the session's remaining
                # lifetime each time the app asks who is signed in.
                remaining, _device = self._token_remaining(token)
                extra = {
                    "Set-Cookie": self._session_cookie(
                        token, int(remaining), secure=self.uses_https
                    )
                }
            self._send_json(handler, 200, info, extra=extra)
            return
        if path == "/login":
            self._serve_login(handler)
            return
        if path == "/health":
            self._send_json(handler, 200, {"status": "ok", "app": "OffGrid Studio"})
            return
        icon_size = STUDIO_ICON_ASSETS.get(path)
        if icon_size is not None:
            body = self._public_icons.get(icon_size)
            if body is None:
                from .app_icons import app_icon_png

                body = app_icon_png(icon_size)
                self._public_icons[icon_size] = body
            self._send(
                handler,
                200,
                "image/png",
                body,
                cache="public, max-age=86400",
            )
            return
        if self.api_key and path not in PUBLIC_STUDIO_ASSETS:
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
        if path == "/v1/offgrid/training":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "training_status"):
                self._send_error(handler, 503, "training is not available in this Studio")
                return
            try:
                self._send_json(handler, 200, self.runner.training_status())
            except (StudioError, TrainingError) as exc:
                self._send_error(handler, 400, str(exc))
            return
        if path == "/v1/offgrid/models":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "models"):
                self._send_error(handler, 503, "model names are not available in this Studio")
                return
            self._send_json(
                handler,
                200,
                {
                    "models": [
                        entry.as_dict() for entry in self.runner.models.entries
                    ],
                    "warnings": list(self.runner.models.warnings),
                },
            )
            return
        if path == "/v1/offgrid/tls":
            if not self._require_auth(handler, touch=False):
                return
            self._send_json(
                handler,
                200,
                {
                    "enabled": bool(self.uses_https),
                    "scheme": "https" if self.uses_https else "http",
                    "fingerprint": self.tls.fingerprint if self.tls is not None else "",
                    "guidance": HTTPS_GUIDANCE
                    if self.uses_https
                    else (
                        "HTTPS is off. Use --https to protect the access key, "
                        "session cookie and chat text on the local network."
                    ),
                    "certificate_warning": CERTIFICATE_WARNING_GUIDANCE,
                },
            )
            return
        if path == "/v1/offgrid/devices":
            if not self._require_owner(handler, touch=False):
                return
            if self.hub_access is None:
                self._send_error(handler, 503, "device pairing is not available in this Studio")
                return
            try:
                devices = self.hub_access.list_devices()
            except HubAccessError as exc:
                self._send_error(handler, exc.status or 400, str(exc))
                return
            self._send_json(
                handler,
                200,
                {
                    "devices": devices,
                    "count": len(devices),
                    "max_devices": HUB_ACCESS_MAX_DEVICES,
                },
            )
            return
        if path == "/v1/offgrid/history/export":
            if not self._require_auth(handler):
                return
            if self.history is None:
                self._send_error(handler, 503, "shared history is not available in this Studio")
                return
            try:
                payload = self.history.export_all()
            except HubHistoryError as exc:
                self._send_error(handler, 400, str(exc))
                return
            self._send_json(handler, 200, payload)
            return
        if path == "/v1/offgrid/history":
            if not self._require_auth(handler, touch=False):
                return
            if self.history is None:
                self._send_error(handler, 503, "shared history is not available in this Studio")
                return
            try:
                conversations = self.history.list_conversations()
                memory = self.history.export_memory()
            except HubHistoryError as exc:
                self._send_error(handler, 400, str(exc))
                return
            entries = memory.get("entries") or []
            self._send_json(
                handler,
                200,
                {
                    "conversations": conversations,
                    "count": len(conversations),
                    "memory_count": len(entries),
                    "memory": {
                        "available": bool(memory.get("available")),
                        "entries": len(entries),
                        "accepted": len(memory.get("accepted") or []),
                        "pending": len(memory.get("pending") or []),
                        "lessons": len(memory.get("lessons") or []),
                        "rejected": len(memory.get("rejected") or []),
                    },
                },
            )
            return
        if path == "/v1/offgrid/wall/idle":
            if not self._require_auth(handler, touch=False):
                return
            if self.wall is None:
                self._send_error(handler, 503, "wall lock is not available in this Studio")
                return
            try:
                self._send_json(handler, 200, self._wall_payload()["idle_view"])
            except WallLockError as exc:
                self._send_error(handler, exc.status or 400, str(exc))
            return
        if path == "/v1/offgrid/wall":
            if not self._require_auth(handler, touch=False):
                return
            if self.wall is None:
                self._send_error(handler, 503, "wall lock is not available in this Studio")
                return
            try:
                self._send_json(handler, 200, self._wall_payload())
            except WallLockError as exc:
                self._send_error(handler, exc.status or 400, str(exc))
            return
        if path == "/v1/offgrid/guard":
            if not self._require_auth(handler, touch=False):
                return
            self._send_json(handler, 200, self._guard_payload())
            return
        if path == "/v1/offgrid/fleet":
            # The page polls this in the background.  It must not keep an idle
            # session alive just because the tab is open.
            if not self._require_auth(handler, touch=False):
                return
            if self.runner is None or not hasattr(self.runner, "fleet_status"):
                self._send_error(handler, 503, "fleet status is not available in this Studio")
                return
            self._send_json(handler, 200, self.runner.fleet_status())
            return
        if path == "/v1/offgrid/phone":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "phone_status"):
                self._send_error(handler, 503, "phone access is not available in this Studio")
                return
            self._send_json(handler, 200, self.runner.phone_status())
            return
        if path == "/v1/offgrid/phone/remote":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "remote_status"):
                self._send_error(handler, 503, "remote access is not available in this Studio")
                return
            try:
                payload = self.runner.remote_status()
            except RemoteAccessError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"remote access status could not be read: {exc}")
                return
            self._send_json(handler, 200, payload)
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
        if path == "/v1/offgrid/mechanic":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "mechanic_status"):
                self._send_error(
                    handler, 503, "mechanic is not available in this Studio"
                )
                return
            try:
                self._send_json(handler, 200, self.runner.mechanic_status())
            except MechanicError as exc:
                self._send_error(handler, 400, str(exc))
            return
        if path == "/v1/offgrid/guides":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "guide_status"):
                self._send_error(
                    handler, 503, "build guides are not available in this Studio"
                )
                return
            try:
                self._send_json(handler, 200, self.runner.guide_status())
            except StudioError as exc:
                self._send_error(handler, 400, str(exc))
            return
        if path == "/v1/offgrid/guides/content":
            if not self._require_auth(handler):
                return
            if self.runner is None or not hasattr(self.runner, "guide_open"):
                self._send_error(
                    handler, 503, "saved guides are not available in this Studio"
                )
                return
            try:
                query = urllib.parse.parse_qs(parsed.query)
                rel_path = (query.get("path") or [""])[0]
                self._send_json(handler, 200, self.runner.guide_open(rel_path))
            except StudioError as exc:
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
                    self._models_payload()
                )
            else:
                self._send_json(handler, 200, self.runner.info() if self.runner else {})
            return
        if path.startswith("/v1/") or path.startswith("/models/"):
            self._send_error(handler, 404, "not found")
            return
        self._serve_static(handler, path)

    def _models_payload(self) -> Dict[str, Any]:
        """Describe the default model and every user-named model.

        The bundled llama.cpp UI uses this as its selector.  A named entry's
        id is the name the user chose, so selecting it sends that name back in
        the chat request where ``StudioRunner`` can route it.
        """
        data: List[Dict[str, Any]] = []
        entries = getattr(getattr(self.runner, "models", None), "entries", ())
        for entry in entries:
            data.append(
                {
                    "id": entry.name,
                    "object": "model",
                    "created": 0,
                    "owned_by": "offgrid",
                    "name": entry.name,
                    "description": entry.model or "automatic",
                    "status": {"value": "loaded"},
                }
            )
        data.append(
            {
                "id": MODEL_ID,
                "object": "model",
                "created": 0,
                "owned_by": "offgrid",
                "name": "OffGrid",
                "status": {"value": "loaded"},
            }
        )
        return {"object": "list", "data": data}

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
        try:
            parsed = urllib.parse.urlparse(handler.path)
        except ValueError:
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        path = urllib.parse.unquote(parsed.path or "/")
        if not path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            handler.close_connection = True
            self._send_error(handler, 400, "invalid request path")
            return
        if path in (
            "/login",
            "/v1/offgrid/session",
            "/v1/offgrid/login",
            "/v1/offgrid/pair/claim",
        ):
            self._handle_login(handler)
            return
        if path in (
            "/v1/offgrid/logout",
            "/v1/offgrid/session/logout",
            "/logout",
        ):
            self._handle_logout(handler)
            return
        if path == "/v1/offgrid/pair/code":
            if not self._require_owner(handler):
                return
            body = self._read_optional_json(handler)
            if body is None:
                return
            if self.hub_access is None:
                self._send_error(handler, 503, "device pairing is not available in this Studio")
                return
            try:
                ttl_value = body.get("ttl_seconds")
                meta = self.hub_access.create_pairing_code(
                    label_hint=str(body.get("label") or ""),
                    ttl_seconds=ttl_value,
                )
            except HubAccessError as exc:
                self._send_error(handler, exc.status or 400, str(exc))
                return
            payload = dict(meta)
            try:
                payload["qr_svg"] = qr_svg(str(meta.get("code") or ""))
            except Exception:  # noqa: BLE001 - the code text still works
                pass
            payload["login_url"] = self.url + "login"
            self._send_json(handler, 200, payload)
            return
        if path in (
            "/v1/offgrid/devices/revoke",
            "/v1/offgrid/devices/revoke-all",
        ):
            if not self._require_owner(handler):
                return
            body = self._read_optional_json(handler)
            if body is None:
                return
            if self.hub_access is None:
                self._send_error(handler, 503, "device pairing is not available in this Studio")
                return
            try:
                if path.endswith("revoke-all"):
                    count = self.hub_access.revoke_all_devices()
                    self._send_json(handler, 200, {"ok": True, "revoked": count})
                    return
                device_id = str(body.get("id") or body.get("device_id") or "").strip()
                if not device_id:
                    self._send_error(handler, 400, "a device id is required")
                    return
                if not self.hub_access.revoke_device(device_id):
                    self._send_error(handler, 404, "no paired device with that id")
                    return
            except HubAccessError as exc:
                self._send_error(handler, exc.status or 400, str(exc))
                return
            self._send_json(handler, 200, {"ok": True, "revoked": 1})
            return
        if path in (
            "/v1/offgrid/history/get",
            "/v1/offgrid/history/save",
            "/v1/offgrid/history/delete",
            "/v1/offgrid/history/clear",
            "/v1/offgrid/history/delete-memory",
            "/v1/offgrid/history/delete-all",
            "/v1/offgrid/history/import",
        ):
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.history is None:
                self._send_error(handler, 503, "shared history is not available in this Studio")
                return
            try:
                if path.endswith("/get"):
                    conversation = self.history.get_conversation(str(body.get("id") or ""))
                    if conversation is None:
                        self._send_error(handler, 404, "no saved conversation with that id")
                        return
                    self._send_json(handler, 200, conversation)
                    return
                if path.endswith("/save"):
                    data = body.get("conversation")
                    if not isinstance(data, dict):
                        data = body
                    saved = self.history.upsert_conversation(data)
                    self._send_json(handler, 200, {"ok": True, "conversation": saved})
                    return
                if path.endswith("/delete"):
                    ident = str(body.get("id") or "").strip()
                    if not ident:
                        self._send_error(handler, 400, "a conversation id is required")
                        return
                    if not self.history.delete_conversation(ident):
                        self._send_error(handler, 404, "no saved conversation with that id")
                        return
                    self._send_json(handler, 200, {"ok": True, "deleted": ident})
                    return
                if path.endswith("/clear"):
                    if body.get("confirm") is not True:
                        self._send_error(
                            handler, 400, "confirm must be true to clear shared history"
                        )
                        return
                    count = self.history.clear_conversations()
                    self._send_json(handler, 200, {"ok": True, "cleared": count})
                    return
                if path.endswith("/delete-memory"):
                    ids = body.get("ids")
                    if ids is not None:
                        if not isinstance(ids, list):
                            self._send_error(handler, 400, "ids must be a list of memory ids")
                            return
                        deleted = self.history.delete_memory_items(ids)
                        self._send_json(handler, 200, {"ok": True, "deleted": deleted})
                        return
                    if body.get("all") is True:
                        if body.get("confirm") is not True:
                            self._send_error(
                                handler,
                                400,
                                "confirm must be true to delete all memory entries",
                            )
                            return
                        deleted = self.history.delete_memory_items(None)
                        lessons = self.history.delete_lessons()
                        self._send_json(
                            handler,
                            200,
                            {"ok": True, "deleted": deleted, "lessons": lessons},
                        )
                        return
                    self._send_error(
                        handler,
                        400,
                        "provide ids, or all=true with confirm=true",
                    )
                    return
                if path.endswith("/delete-all"):
                    if body.get("confirm") is not True:
                        self._send_error(
                            handler, 400, "confirm must be true to delete history and memory"
                        )
                        return
                    counts = self.history.delete_all(confirm=True)
                    self._send_json(handler, 200, {"ok": True, "deleted": counts})
                    return
                if path.endswith("/import"):
                    raw = body.get("conversations")
                    if not isinstance(raw, list) or not raw:
                        self._send_error(handler, 400, "conversations must be a non-empty list")
                        return
                    if len(raw) > 200:
                        self._send_error(handler, 400, "too many conversations to import")
                        return
                    imported = 0
                    for item in raw:
                        if not isinstance(item, dict):
                            self._send_error(handler, 400, "each conversation must be an object")
                            return
                        self.history.upsert_conversation(item)
                        imported += 1
                    self._send_json(
                        handler,
                        200,
                        {"ok": True, "imported": imported, "conversations": self.history.list_conversations()},
                    )
                    return
            except HubHistoryError as exc:
                self._send_error(handler, 400, str(exc))
                return
        if path in (
            "/v1/offgrid/wall/lock",
            "/v1/offgrid/wall/unlock",
            "/v1/offgrid/wall/pin",
            "/v1/offgrid/wall/auto-lock",
            "/v1/offgrid/wall/activity",
        ):
            owner_only = path.endswith("/pin") or path.endswith("/auto-lock")
            if owner_only:
                if not self._require_owner(handler):
                    return
            elif not self._require_auth(handler):
                return
            body = self._read_optional_json(handler)
            if body is None:
                return
            if self.wall is None:
                self._send_error(handler, 503, "wall lock is not available in this Studio")
                return
            try:
                if path.endswith("/lock"):
                    self.wall.lock()
                    self._send_json(handler, 200, {"ok": True, "wall": self._wall_payload()})
                    return
                if path.endswith("/unlock"):
                    pin_value = body.get("pin")
                    if pin_value is not None and not isinstance(pin_value, str):
                        if isinstance(pin_value, bool) or not isinstance(pin_value, (int, float)):
                            self._send_error(handler, 400, "PIN must be digits")
                            return
                        pin_value = str(pin_value)
                    supplied: Optional[str] = None
                    if "access_key" in body:
                        supplied = str(body.get("access_key") or "")
                    elif "key" in body:
                        supplied = str(body.get("key") or "")
                    if pin_value is None and supplied is None:
                        self._send_error(handler, 400, "enter the PIN or the access key")
                        return
                    if not self.wall.unlock(
                        pin=pin_value,
                        access_key=self.api_key or None,
                        supplied_key=supplied,
                    ):
                        retry_after = self.wall.retry_after()
                        if retry_after > 0:
                            wait = max(1, int(math.ceil(retry_after)))
                            self._send_json(
                                handler,
                                429,
                                {
                                    "error": {
                                        "message": "too many PIN attempts; try again shortly",
                                        "type": "offgrid_error",
                                        "code": 429,
                                    }
                                },
                                extra={"Retry-After": str(wait)},
                            )
                            return
                        self._send_error(handler, 403, "PIN or access key was not accepted")
                        return
                    self._send_json(handler, 200, {"ok": True, "wall": self._wall_payload()})
                    return
                if path.endswith("/pin"):
                    action = str(body.get("action") or "set").strip().lower()
                    force = body.get("force") is True
                    current_pin = body.get("current_pin")
                    if current_pin is not None and not isinstance(current_pin, str):
                        current_pin = str(current_pin)
                    if action == "clear":
                        cleared = self.wall.clear_pin(current_pin, force=force)
                        self._send_json(
                            handler,
                            200,
                            {"ok": True, "cleared": bool(cleared), "wall": self._wall_payload()},
                        )
                        return
                    if action not in ("set", "change"):
                        self._send_error(handler, 400, "action must be set, change or clear")
                        return
                    new_pin = body.get("new_pin")
                    if new_pin is None:
                        new_pin = body.get("pin")
                    if new_pin is not None and not isinstance(new_pin, str):
                        if isinstance(new_pin, bool) or not isinstance(new_pin, (int, float)):
                            self._send_error(handler, 400, "PIN must be digits")
                            return
                        new_pin = str(new_pin)
                    self.wall.set_pin(new_pin if isinstance(new_pin, str) else "", current_pin, force=force)
                    self._send_json(handler, 200, {"ok": True, "wall": self._wall_payload()})
                    return
                if path.endswith("/auto-lock"):
                    self.wall.set_auto_lock(body.get("seconds"))
                    self._send_json(handler, 200, {"ok": True, "wall": self._wall_payload()})
                    return
                self.wall.note_activity()
                self._send_json(handler, 200, {"ok": True, "wall": self._wall_payload()})
                return
            except WallLockError as exc:
                self._send_error(handler, exc.status or 400, str(exc))
                return
        if path == "/v1/offgrid/chat/cancel":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            request_id = str(body.get("id") or body.get("request_id") or "").strip()
            if not request_id:
                self._send_error(handler, 400, "a chat request id is required")
                return
            try:
                cancelled = self.load_guard.cancel(request_id)
            except LoadGuardError as exc:
                self._send_error(handler, 400, str(exc))
                return
            if not cancelled:
                self._send_error(handler, 404, "no active or queued chat with that id")
                return
            self._send_json(
                handler,
                200,
                {"ok": True, "id": request_id, "cancelled": True, "load": self.load_guard.status()},
            )
            return
        if path == "/v1/offgrid/fleet/wake":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            name = str(body.get("name") or "").strip()
            if not name:
                self._send_error(handler, 400, "a peer name is required")
                return
            if self.runner is None or not hasattr(self.runner, "wake_peer"):
                self._send_error(handler, 503, "fleet wake is not available in this Studio")
                return
            try:
                result = self.runner.wake_peer(name)
            except StudioError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"peer could not be woken: {exc}")
                return
            self._send_json(handler, 200, result)
            return
        if path == "/v1/offgrid/models":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "models"):
                self._send_error(handler, 503, "model names are not available in this Studio")
                return
            action = str(body.get("action") or "").strip().lower()
            try:
                if action == "add":
                    entry = self.runner.models.add(
                        body.get("name"), body.get("endpoint"), body.get("model")
                    )
                    message = f"Named model '{entry.name}' added."
                elif action == "remove":
                    if not self.runner.models.remove(str(body.get("name") or "")):
                        self._send_error(handler, 404, "no model with that name")
                        return
                    message = "Named model removed."
                else:
                    self._send_error(handler, 400, "action must be add or remove")
                    return
            except ModelNameError as exc:
                self._send_error(handler, 400, str(exc))
                return
            self._send_json(
                handler,
                200,
                {
                    "message": message,
                    "models": [
                        entry.as_dict() for entry in self.runner.models.entries
                    ],
                },
            )
            return
        if path == "/v1/offgrid/guides/progress":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "guide_progress"):
                self._send_error(
                    handler, 503, "build guides are not available in this Studio"
                )
                return
            try:
                result = self.runner.guide_progress(body)
            except StudioError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(
                    handler, 500, f"guide marks could not be saved: {exc}"
                )
                return
            self._send_json(handler, 200, result)
            return
        if path == "/v1/offgrid/guides":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "guide_plan"):
                self._send_error(
                    handler, 503, "build guides are not available in this Studio"
                )
                return
            try:
                result = self.runner.guide_plan(body)
            except StudioError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"guide could not be built: {exc}")
                return
            self._send_json(handler, 200, result)
            return
        if path in (
            "/v1/offgrid/training/setup",
            "/v1/offgrid/training/run",
            "/v1/offgrid/training/lessons",
        ):
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "training_setup"):
                self._send_error(handler, 503, "training is not available in this Studio")
                return
            try:
                if path.endswith("/setup"):
                    result = self.runner.training_setup(body)
                elif path.endswith("/run"):
                    result = self.runner.training_run()
                else:
                    result = self.runner.training_lessons(
                        body.get("action"), body.get("ids")
                    )
            except TrainingBusy as exc:
                self._send_error(handler, 409, str(exc))
                return
            except (StudioError, TrainingError) as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"training stopped: {exc}")
                return
            self._send_json(handler, 200, result)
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
        if path == "/v1/offgrid/phone/remote/alert":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "remote_alert"):
                self._send_error(handler, 503, "remote access is not available in this Studio")
                return
            try:
                result = self.runner.remote_alert(
                    body.get("title"), body.get("text", ""), body.get("level", "notice")
                )
            except RemoteAccessError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"the alert could not be sent: {exc}")
                return
            self._send_json(handler, 200, result)
            return
        if path == "/v1/offgrid/mechanic/recalls":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if body.get("consent") is not True:
                self._send_error(
                    handler,
                    400,
                    "an online recall check needs consent=true; no data was sent",
                )
                return
            if self.runner is None or not hasattr(self.runner, "mechanic_recalls"):
                self._send_error(
                    handler, 503, "online recall checks are not available in this Studio"
                )
                return
            try:
                result = self.runner.mechanic_recalls(
                    body.get("id"), body.get("consent")
                )
            except MechanicError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"recall check stopped: {exc}")
                return
            self._send_json(handler, 200, result)
            return
        if path == "/v1/offgrid/mechanic/train":
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "mechanic_train"):
                self._send_error(
                    handler, 503, "mechanic training is not available in this Studio"
                )
                return
            accept = body.get("accept", False)
            if not isinstance(accept, bool):
                self._send_error(handler, 400, "accept must be true or false")
                return
            try:
                result = self.runner.mechanic_train(accept=accept)
            except (MechanicError, KnowledgeError) as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"mechanic training stopped: {exc}")
                return
            self._send_json(handler, 200, result)
            return
        if path in (
            "/v1/offgrid/mechanic/add",
            "/v1/offgrid/mechanic/remove",
            "/v1/offgrid/mechanic/diagnose",
        ):
            if not self._require_auth(handler):
                return
            body = self._read_json(handler)
            if body is None:
                return
            if self.runner is None or not hasattr(self.runner, "mechanic_add"):
                self._send_error(
                    handler, 503, "mechanic is not available in this Studio"
                )
                return
            try:
                if path.endswith("/add"):
                    result = self.runner.mechanic_add(body)
                elif path.endswith("/remove"):
                    result = self.runner.mechanic_remove(body.get("id"))
                else:
                    result = self.runner.mechanic_diagnose(
                        body.get("id"), body.get("symptom")
                    )
            except MechanicError as exc:
                self._send_error(handler, 400, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - browser needs a readable error
                self._send_error(handler, 500, f"mechanic stopped: {exc}")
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
            # Nothing consumed this request's body; close rather than letting
            # those bytes become the next request line.
            handler.close_connection = True
            self._send_error(handler, 404, "not found")
            return
        if not self._require_auth(handler):
            return
        body = self._read_json(handler)
        if body is None:
            return
        requested_max_tokens, max_tokens_error = self._chat_max_tokens(body)
        if max_tokens_error:
            self._send_error(handler, 400, max_tokens_error)
            return
        task = _last_user_message(body.get("messages"))
        if not task:
            self._send_error(handler, 400, "messages must contain a non-empty user message")
            return
        selected_model = str(body.get("model") or "").strip()
        registry = getattr(self.runner, "models", None)
        if registry is not None:
            wake_entry, wake_task = parse_wake_phrase(task, registry)
            if wake_entry is not None:
                selected_model = wake_entry.name
                task = wake_task
                if not task:
                    self._send_error(
                        handler, 400, "say what you want after the model name"
                    )
                    return
        if selected_model.casefold() == MODEL_ID:
            selected_model = ""
        if (
            selected_model
            and self.runner is not None
            and hasattr(self.runner, "models")
            and self.runner.models.resolve(selected_model) is None
        ):
            self._send_error(handler, 400, f"no model named '{selected_model}' is configured")
            return
        response_model = selected_model or MODEL_ID
        base_requested_max_tokens = requested_max_tokens
        throttle_decision = self._throttle_decision()
        throttle_level = str(throttle_decision.get("level") or "ok")
        if throttle_level == "pause":
            self._send_throttle_pause(handler, throttle_decision)
            return
        requested_max_tokens = self._apply_throttle_cap(
            throttle_decision, base_requested_max_tokens
        )
        client_request_id, request_error = self._request_id_from_chat_body(body)
        if request_error:
            self._send_error(handler, 400, request_error)
            return
        request_id = client_request_id or ("chatcmpl-" + uuid.uuid4().hex)
        created = int(time.time())
        raw_messages = body.get("messages")
        history_messages = self._history_messages_from(raw_messages)
        prior_messages = self._prior_messages(raw_messages)
        conversation_id = self._conversation_id_for_chat(
            body, raw_messages, history_messages
        )
        while True:
            try:
                self.load_guard.enqueue(request_id)
                break
            except DuplicateRequestError:
                if not client_request_id:
                    self._send_error(
                        handler, 409, "chat request id is already active"
                    )
                    return
                # A client may retry with an old id.  Give this request its
                # own generated id instead of rejecting a valid chat.
                client_request_id = ""
                request_id = "chatcmpl-" + uuid.uuid4().hex
                continue
            except QueueFullError as exc:
                self._record_guard_event("unavailable", "chat queue full", str(exc))
                pressure = self.load_guard.backpressure()
                retry_after = max(
                    1,
                    int(
                        exc.retry_after
                        or pressure.get("retry_after_seconds")
                        or 1
                    ),
                )
                self._send_json(
                    handler,
                    429,
                    {
                        "error": {
                            "message": "the chat queue is full; try again shortly",
                            "type": "offgrid_error",
                            "code": 429,
                        },
                        "backpressure": {
                            "level": pressure.get("level"),
                            "queue_depth": pressure.get("queue_depth"),
                            "queue_limit": pressure.get("queue_limit"),
                            "retry_after_seconds": retry_after,
                            "plain": pressure.get("plain"),
                        },
                    },
                    extra={
                        "Retry-After": str(retry_after),
                        "X-OffGrid-Throttle": throttle_level,
                    },
                )
                return
            except LoadGuardError as exc:
                self._send_error(handler, 409, str(exc))
                return
        try:
            self.load_guard.wait(request_id, timeout=self.chat_queue_timeout)
        except ChatCancelled:
            self._send_error(handler, 409, "chat request was cancelled")
            return
        except ChatTimeout:
            self._record_guard_event(
                "unavailable", "chat queue wait timed out", request_id
            )
            pressure = self.load_guard.backpressure()
            retry_after = max(
                10, min(120, int(pressure.get("retry_after_seconds") or 10))
            )
            self._send_json(
                handler,
                429,
                {
                    "error": {
                        "message": "timed out waiting for the current chat to finish; try again",
                        "type": "offgrid_error",
                        "code": 429,
                    }
                },
                extra={
                    "Retry-After": str(retry_after),
                    "X-OffGrid-Throttle": throttle_level,
                },
            )
            return
        except LoadGuardError as exc:
            self._send_error(handler, 409, str(exc))
            return
        # This request now owns the one active chat slot.  Check battery/heat
        # again: a burst may have queued this chat before a pause started.
        throttle_decision = self._throttle_decision()
        throttle_level = str(throttle_decision.get("level") or "ok")
        if throttle_level == "pause":
            self.load_guard.finish(request_id)
            self._send_throttle_pause(handler, throttle_decision)
            return
        requested_max_tokens = self._apply_throttle_cap(
            throttle_decision, base_requested_max_tokens
        )
        self._save_chat_history(conversation_id, history_messages)
        if bool(body.get("stream")):
            self._stream(
                handler,
                task,
                request_id,
                created,
                response_model,
                selected_model,
                guard_id=request_id,
                conversation_id=conversation_id,
                history_messages=history_messages,
                max_tokens=requested_max_tokens,
                throttle_level=throttle_level,
                context_messages=prior_messages,
            )
            return
        try:
            try:
                reply = self._run_chat(
                    task,
                    selected_model,
                    requested_max_tokens,
                    prior_messages,
                    request_id,
                )
            except StudioThrottled as exc:
                self._send_throttle_pause(handler, exc.decision)
                return
            except StudioBusy as exc:
                pressure = exc.backpressure or self.load_guard.backpressure()
                retry_after = max(
                    1,
                    int(
                        exc.retry_after
                        or pressure.get("retry_after_seconds")
                        or 1
                    ),
                )
                self._record_guard_event(
                    "unavailable", "studio runner busy", str(exc)[:160]
                )
                self._send_json(
                    handler,
                    429,
                    {
                        "error": {
                            "message": str(exc),
                            "type": "offgrid_error",
                            "code": 429,
                        },
                        "backpressure": {
                            "level": pressure.get("level"),
                            "queue_depth": pressure.get("queue_depth"),
                            "queue_limit": pressure.get("queue_limit"),
                            "retry_after_seconds": retry_after,
                            "plain": pressure.get("plain"),
                        },
                    },
                    extra={
                        "Retry-After": str(retry_after),
                        "X-OffGrid-Throttle": throttle_level,
                    },
                )
                return
            except (StudioError, ProviderError) as exc:
                self._send_error(handler, 502, str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - the browser needs a readable error
                self._send_error(handler, 500, f"the team stopped: {exc}")
                return
            if not isinstance(reply, dict):
                self._send_error(handler, 502, "the team returned no result")
                return
            if self.load_guard.is_cancelled(request_id):
                self._send_error(handler, 409, "chat request was cancelled")
                return
            content = str(reply.get("content") or "")
            self._save_chat_history(conversation_id, history_messages, content)
            self._send_json(
                handler,
                200,
                {
                    "id": request_id,
                    "object": "chat.completion",
                    "created": created,
                    "model": response_model,
                    "conversation_id": conversation_id,
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": content,
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": reply.get("usage") or {},
                    "context": reply.get("context"),
                    "meta": reply.get("meta"),
                },
                extra={
                    "X-OffGrid-Conversation": conversation_id,
                    "X-OffGrid-Request-Id": request_id,
                    "X-OffGrid-Throttle": throttle_level,
                },
            )
        finally:
            self.load_guard.finish(request_id)

    def _reject_body(
        self, handler: BaseHTTPRequestHandler, code: int, message: str
    ) -> None:
        # A rejected request body must not be left for the next keep-alive
        # request, where it could be interpreted as a request line.
        handler.close_connection = True
        self._send_error(handler, code, message)

    def _read_optional_json(
        self, handler: BaseHTTPRequestHandler
    ) -> Optional[Dict[str, Any]]:
        """Read a JSON body, or return an empty object when none was sent."""
        raw_length = handler.headers.get("Content-Length")
        if raw_length is None or str(raw_length).strip() in ("", "0"):
            return {}
        return self._read_json(handler)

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
        setattr(handler, "_offgrid_body_read", True)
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

    @staticmethod
    def _chat_max_tokens(body: Dict[str, Any]) -> Tuple[Optional[int], str]:
        """Read an optional OpenAI-style output limit from a chat body."""
        raw = body.get("max_tokens")
        if raw is None:
            raw = body.get("max_completion_tokens")
        if raw is None:
            return None, ""
        error = "max_tokens must be a positive whole number, or -1 for no limit"
        if isinstance(raw, bool):
            return None, error
        if isinstance(raw, int):
            value = raw
        elif isinstance(raw, float):
            if not math.isfinite(raw) or not raw.is_integer():
                return None, error
            value = int(raw)
        else:
            return None, error
        if value == -1:
            # The bundled Studio chat page sends -1 for "no limit". The hub
            # limit still applies in StudioChatRunner.run.
            return None, ""
        if value < 1:
            return None, error
        return value, ""

    def _run_chat(
        self,
        task: str,
        selected_model: str,
        max_tokens: Optional[int] = None,
        context_messages: Optional[List[Dict[str, Any]]] = None,
        guard_id: str = "",
    ) -> Any:
        if self.runner is None:
            return None
        if isinstance(self.runner, StudioChatRunner):
            if max_tokens is not None:
                return self.runner.run(
                    task, model=selected_model, max_tokens=max_tokens
                )
            return self.runner.run(task, model=selected_model)
        if isinstance(self.runner, StudioRunner):
            # The full team takes the bounded conversation, the heat/battery
            # reply cap and its queue guard inside its run.  guard_id marks a
            # slot the server already admitted on the shared guard.
            return self.runner.run(
                task,
                model=selected_model,
                max_tokens=max_tokens,
                context_messages=context_messages,
                guard_id=guard_id,
            )
        if selected_model:
            return self.runner.run(task, model=selected_model)
        return self.runner.run(task)

    def _stream(
        self,
        handler: BaseHTTPRequestHandler,
        task: str,
        request_id: str,
        created: int,
        model: str = MODEL_ID,
        selected_model: str = "",
        *,
        guard_id: str = "",
        conversation_id: str = "",
        history_messages: Optional[List[Dict[str, Any]]] = None,
        max_tokens: Optional[int] = None,
        throttle_level: str = "ok",
        context_messages: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Stream one guard-owned chat reply.

        The caller must already hold the guard slot for ``guard_id``.  This
        method releases it on every ordinary path, and hands it to a watcher
        if a cancelled worker is still running so the next chat cannot overlap.
        """
        handed_off = False
        worker_thread: Optional[threading.Thread] = None
        worker_finished = False
        try:
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
            handler.send_header("Cache-Control", "no-cache")
            handler.send_header("Connection", "close")
            handler.send_header("X-Accel-Buffering", "no")
            if conversation_id:
                handler.send_header("X-OffGrid-Conversation", conversation_id)
            handler.send_header("X-OffGrid-Request-Id", request_id)
            if throttle_level and throttle_level != "ok":
                handler.send_header("X-OffGrid-Throttle", throttle_level)
            handler.end_headers()
            handler.close_connection = True
            self._sse(
                handler,
                {
                    "id": request_id,
                    "conversation_id": conversation_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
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
                    results.put(
                        (
                            "ok",
                            self._run_chat(
                                task,
                                selected_model,
                                max_tokens,
                                context_messages,
                                guard_id,
                            ),
                        )
                    )
                except BaseException as exc:  # noqa: BLE001 - reported to the browser
                    results.put(("error", exc))

            thread = threading.Thread(
                target=work, daemon=True, name="offgrid-chat-worker"
            )
            worker_thread = thread
            thread.start()
            outcome = ""
            value: Any = None
            last_keepalive = time.monotonic()
            while True:
                if guard_id and self.load_guard.is_cancelled(guard_id):
                    self._sse_error(
                        handler, request_id, 409, "chat request was cancelled"
                    )
                    self._write(handler, b"data: [DONE]\n\n")
                    self._release_guard_after_thread(guard_id, thread)
                    handed_off = True
                    return
                try:
                    outcome, value = results.get(timeout=0.05)
                    worker_finished = True
                    break
                except queue.Empty:
                    if time.monotonic() - last_keepalive >= 10.0:
                        last_keepalive = time.monotonic()
                        if not self._write(handler, b": keepalive\n\n"):
                            self._release_guard_after_thread(guard_id, thread)
                            handed_off = True
                            return
            if outcome == "error":
                if isinstance(value, StudioThrottled):
                    content = f"\n\n**OffGrid paused heavy work:** {value}"
                elif isinstance(value, StudioBusy):
                    content = f"\n\n**OffGrid is busy:** {value}"
                else:
                    content = f"\n\n**OffGrid could not run this task:** {value}"
                usage: Dict[str, Any] = {}
                meta: Any = None
            else:
                reply = value if isinstance(value, dict) else {}
                content = str(reply.get("content") or "")
                usage = reply.get("usage") or {}
                meta = reply.get("meta")
                if guard_id and self.load_guard.is_cancelled(guard_id):
                    self._sse_error(
                        handler, request_id, 409, "chat request was cancelled"
                    )
                    self._write(handler, b"data: [DONE]\n\n")
                    return
                if conversation_id:
                    self._save_chat_history(
                        conversation_id, history_messages or [], content
                    )
            for start in range(0, len(content), 800):
                if guard_id and self.load_guard.is_cancelled(guard_id):
                    self._sse_error(
                        handler, request_id, 409, "chat request was cancelled"
                    )
                    self._write(handler, b"data: [DONE]\n\n")
                    return
                piece = content[start : start + 800]
                if not self._sse(
                    handler,
                    {
                        "id": request_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model,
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
                    "conversation_id": conversation_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": usage,
                    "meta": meta,
                },
            ):
                return
            self._write(handler, b"data: [DONE]\n\n")
        finally:
            if guard_id and not handed_off:
                # A client disconnect or write error can end this handler while
                # the worker is still running; keep the slot until it finishes.
                if (
                    worker_thread is not None
                    and not worker_finished
                    and worker_thread.is_alive()
                ):
                    self._release_guard_after_thread(guard_id, worker_thread)
                else:
                    self.load_guard.finish(guard_id)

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
