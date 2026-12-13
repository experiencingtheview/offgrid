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
from .phone import DEFAULT_PORT as PHONE_DEFAULT_PORT
from .phone import PhoneError, PhoneGateway
from .private import mode_of, write_private_text
from .providers import ProviderError, open_provider
from .session import SessionLog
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
        self._teams: Dict[str, Team] = {}
        self.models: ModelRegistry = load_registry(config, workspace.root)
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

    def run(self, task: str, model: str = "") -> Dict[str, Any]:
        task = (task or "").strip()
        if not task:
            raise StudioError("empty message")
        selected = str(model or "").strip()
        config = self.config
        key = ""
        if selected and selected.casefold() != MODEL_ID:
            entry = self.models.resolve(selected)
            if entry is None:
                raise StudioError(f"no model named '{selected}' is configured")
            key = entry.name.casefold()
            config = config_for_model(self.config, entry)
        with self._lock:
            team = self._teams.get(key)
            if team is None:
                team = self._build_team(config)
                self._teams[key] = team
            result = team.run(task, verify_override=config.verify_command)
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
        return {
            "app": "OffGrid Studio",
            "workspace": str(self.workspace.root),
            "endpoint": "" if deferred else self.config.resolved_endpoint(),
            "model": "no model selected" if deferred else (self.config.model or "auto"),
            "models": [entry.as_dict() for entry in self.models.entries],
            "deferred": deferred,
            "agents": agents,
            "custom_agents": len(self.custom_agents),
            "warnings": warnings,
        }

    def busy(self) -> bool:
        return self._lock.locked()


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

    def __init__(self, config: Config, workspace: Workspace) -> None:
        self.config = config
        self.workspace = workspace
        self.models: ModelRegistry = load_registry(config, workspace.root)
        self.warnings: List[str] = list(self.models.warnings)
        self._lock = threading.Lock()
        self._histories: Dict[str, List[Message]] = {}
        self._providers: Dict[str, Any] = {}
        self._fleet: Any = None
        self._fleet_lock = threading.Lock()

    def _fleet_registry(self) -> Any:
        with self._fleet_lock:
            if self._fleet is None:
                from .fleet import Fleet

                self._fleet = Fleet(self.config).load()
            return self._fleet

    def _selected(self, model: str) -> Tuple[str, Config]:
        selected = str(model or "").strip()
        if not selected or selected.casefold() == MODEL_ID:
            return "", self.config
        entry = self.models.resolve(selected)
        if entry is None:
            raise StudioError(f"no model named '{selected}' is configured")
        return entry.name.casefold(), config_for_model(self.config, entry)

    def _provider(self, key: str, config: Config) -> Any:
        provider = self._providers.get(key)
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

    def run(self, task: str, model: str = "") -> Dict[str, Any]:
        task = (task or "").strip()
        if not task:
            raise StudioError("empty message")
        key, config = self._selected(model)
        with self._lock:
            provider = self._provider(key, config)
            history = self._histories.setdefault(key, [])
            messages = [
                Message("system", CHAT_ONLY_SYSTEM),
                *history,
                Message("user", task),
            ]
            completion = provider.chat(
                messages,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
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
        route = getattr(provider, "last_route", "")
        if isinstance(route, str) and route:
            if route == "local":
                where = "this phone"
                failed = getattr(provider, "last_peer_failure", "")
                if isinstance(failed, str) and failed:
                    where += f"; {_peer_label(failed)} did not answer"
            else:
                where = f"{_peer_label(route)} (LAN peer)"
            # Say where the answer came from; history stays without this line.
            text += f"\n\n_Computed on {where}._"
        prompt_tokens = int(getattr(completion, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(completion, "completion_tokens", 0) or 0)
        return {
            "content": text,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            "meta": {
                "changed": [],
                "verify": {"command": "", "ok": None},
                "agents": [{"agent": "ai", "turns": 1, "tool_calls": 0}],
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
        return {
            "app": "OffGrid Studio",
            "mode": "chat-only",
            "workspace": str(self.workspace.root),
            "endpoint": "" if deferred else self.config.resolved_endpoint(),
            "model": "no model selected" if deferred else (self.config.model or "auto"),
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

    def fleet_status(self) -> Dict[str, Any]:
        """Return each registered peer's current state for the hub page.

        The hub's loaded registry is the source of truth, so the page cannot
        show a peer that chat will not use.  A newly scanned peer appears
        after the hub restarts, as described in the hub docs.  The short
        timeout keeps the page usable when one peer is asleep.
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
            reachable = fleet.ping(peer, timeout=1.0)
            awake = bool(reachable and peer.models)
            any_awake = any_awake or awake
            peers.append(
                {
                    "name": peer.name,
                    "awake": awake,
                    "reachable": reachable,
                    "models": list(peer.models),
                    "latency_ms": peer.latency_ms if reachable else 0,
                }
            )
        return {"enabled": True, "peers": peers, "any_awake": any_awake}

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
    timeout = 20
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
        runner: Optional[Any] = None,
        api_key: str = "",
        session_idle_seconds: float = STUDIO_IDLE_SECONDS,
        session_ttl_seconds: float = STUDIO_SESSION_SECONDS,
        login_max_attempts: int = LOGIN_MAX_FAILURES,
        login_window_seconds: float = LOGIN_WINDOW_SECONDS,
        session_file: Optional[Path] = None,
    ) -> None:
        self.host = str(host or "").strip()
        self.runner = runner
        self.api_key = (api_key or "").strip()
        workspace_root = getattr(getattr(runner, "workspace", None), "root", None)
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
        self.httpd = ThreadingHTTPServer((host, port), _StudioHandler)
        self.httpd.daemon_threads = True
        self.httpd.studio = self  # type: ignore[attr-defined]
        from . import immune

        immune.protect(_StudioHandler)
        immune.attach(self.httpd, workspace_root, "studio")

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
        # Do not clear sessions here.  A hub battery pause or restart must keep
        # the phone signed in; the session file is updated on login and logout.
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
        # Lax, not Strict: a home-screen shortcut or bookmark opens the page
        # from another app, and Strict would withhold the cookie from that
        # top-level navigation, so the signed-in user would see the form again.
        cookie[STUDIO_COOKIE]["samesite"] = "Lax"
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
                extra = {
                    "Set-Cookie": self._session_cookie(
                        token, int(self.sessions.remaining(token))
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
        request_id = "chatcmpl-" + uuid.uuid4().hex
        created = int(time.time())
        if bool(body.get("stream")):
            self._stream(handler, task, request_id, created, response_model, selected_model)
            return
        try:
            reply = (
                self.runner.run(task, model=selected_model)
                if self.runner and selected_model
                else self.runner.run(task) if self.runner else None
            )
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
                "model": response_model,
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
        model: str = MODEL_ID,
        selected_model: str = "",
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
                        self.runner.run(task, model=selected_model)
                        if self.runner and selected_model
                        else self.runner.run(task) if self.runner else None,
                    )
                )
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
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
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
