"""A local training suite for software and hardware diagnostics.

This is deliberately not a hidden model-weight training job.  OffGrid trains
its *usable knowledge* from measured evidence: it scans selected source trees,
checks Python syntax, optionally runs a test command, probes the machine, and
turns the result into pending lessons in the same reviewed memory used by the
rest of the agent team.  A local model can add a small reflective summary, but
its output is validated and stays pending.

The suite is stdlib-only and offline by default.  Reports and setup files live
under ``.offgrid/training`` with private permissions.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .agents import get_agent
from .config import Config
from .hardware import probe, recommend
from .learn import Lesson, Retrospective
from .memory import MemoryStore
from .models import Message
from .primary import primary_block
from .private import ensure_private_dir, mode_of, write_private_text
from .providers import LocalProvider, ProviderError, open_provider
from .tools import ToolBox
from .workspace import IGNORE_DIRS, IGNORE_SUFFIXES, Workspace

try:  # POSIX advisory locks release automatically when the process exits.
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - exercised on non-POSIX platforms
    _fcntl = None
try:  # Windows byte-range locks also release with the process handle.
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - exercised on POSIX platforms
    _msvcrt = None

TRAINING_DIR = "training"
CONFIG_FILE = "config.json"
RUNS_DIR = "runs"
HISTORY_FILE = "history.json"
RUN_LOCK_FILE = "run.lock"
SCAN_CACHE_FILE = "scan-cache.json"
SCAN_CACHE_VERSION = 2
SCAN_CACHE_MAX_BYTES = 8 * 1024 * 1024
CONFIG_MAX_BYTES = 256 * 1024
HISTORY_MAX_BYTES = 8 * 1024 * 1024
REPORT_MAX_BYTES = 8 * 1024 * 1024
SCAN_CACHE_MAX_DIRS = 10000
SCAN_CACHE_MAX_TARGETS = 256
LOCK_METADATA_MAX = 4096
LOCK_STALE_SECONDS = 6 * 60 * 60
MAX_REPORT_OUTPUT = 6000
MAX_TEST_OUTPUT = MAX_REPORT_OUTPUT
MAX_TEST_FAILURES = 100
TEST_READ_CHUNK = 4096
TEST_FAILURE_MESSAGE = 240
DURATION_ALERT_RATIO = 0.25
DURATION_ALERT_MIN_SECONDS = 1.0
MAX_LESSON_CHARS = 320
MAX_SAMPLE_FILES = 12
DEFAULT_MAX_FILES = 4000
DEFAULT_TEST_TIMEOUT = 300
MAX_TEST_TIMEOUT = 3600
DEFAULT_KEEP_REPORTS = 50
MAX_KEEP_REPORTS = 10000
CONFIG_VERSION = 1

_MANIFESTS = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements.txt",
    "Pipfile",
    "poetry.lock",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "Cargo.toml",
    "Cargo.lock",
    "go.mod",
    "go.sum",
    "Makefile",
    "CMakeLists.txt",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "Gemfile",
    "composer.json",
    "Dockerfile",
    "docker-compose.yml",
}

_LANGUAGES = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".rs": "Rust",
    ".go": "Go",
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".hpp": "C++",
    ".java": "Java",
    ".kt": "Kotlin",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".swift": "Swift",
    ".sh": "Shell",
    ".bash": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "CSS",
    ".md": "Markdown",
    ".rst": "reStructuredText",
    ".json": "JSON",
    ".toml": "TOML",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".xml": "XML",
}


class TrainingError(Exception):
    """A setup or training report problem the user can act on."""


class TrainingBusy(TrainingError):
    """Another training run holds the cross-process workspace lock."""

    def __init__(self, owner: Optional[Dict[str, Any]] = None) -> None:
        self.owner = _lock_owner(owner or {})
        super().__init__(_busy_message(self.owner))


def _lock_owner(info: Dict[str, Any]) -> Dict[str, Any]:
    """Return display-safe owner fields; never expose the lock token."""
    owner: Dict[str, Any] = {}
    pid = info.get("pid")
    if isinstance(pid, int) and pid > 0:
        owner["pid"] = pid
    for key, limit in (
        ("host", 120),
        ("action", 80),
        ("started_at", 80),
        ("state", 20),
    ):
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            owner[key] = value.strip()[:limit]
    started = info.get("started")
    if isinstance(started, (int, float)) and math.isfinite(float(started)):
        owner["started"] = float(started)
    return owner


def _busy_message(owner: Dict[str, Any]) -> str:
    details: List[str] = []
    if owner.get("pid"):
        details.append(f"pid {owner['pid']}")
    if owner.get("started_at"):
        details.append(f"started {owner['started_at']}")
    suffix = f" ({', '.join(details)})" if details else ""
    return (
        f"another training run is already running{suffix}; "
        "wait for it to finish or run `offgrid training status`."
    )


def _read_bounded_json(path: Path, max_bytes: int) -> Any:
    """Read a local JSON file without allocating beyond a hard byte limit."""
    limit = max(0, int(max_bytes))
    with Path(path).open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"JSON file is larger than {limit} bytes: {path}")
    return json.loads(raw.decode("utf-8"))


def _read_lock_info(path: Path) -> Dict[str, Any]:
    """Read bounded lock metadata without following or blocking on it."""
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file():
            return {}
        with path.open("rb") as handle:
            raw = handle.read(LOCK_METADATA_MAX + 1)
    except OSError:
        return {}
    if len(raw) > LOCK_METADATA_MAX:
        return {}
    raw = raw.split(b"\n", 1)[0]
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _process_alive(pid: int) -> Optional[bool]:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes  # noqa: PLC0415 - Windows-only, lazily loaded

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                kernel32.CloseHandle(handle)
            except Exception:  # noqa: BLE001 - best effort only
                pass
            return True
        except Exception:  # noqa: BLE001 - an unknown PID is not proof of death
            return None
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None


def _process_start(pid: int) -> Optional[str]:
    """Linux process start token, used to detect a recycled PID."""
    if os.name != "posix":
        return None
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8")
        fields = stat.rsplit(")", 1)[1].split()
        return fields[19] if len(fields) > 19 else None
    except (OSError, ValueError, IndexError):
        return None


def _owner_alive(info: Dict[str, Any]) -> Optional[bool]:
    pid = info.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return None
    host = str(info.get("host") or "").strip()
    if host and host != platform.node():
        # A shared filesystem can hold another host's lock.  Only the age rule
        # can safely decide whether that writer is stale.
        return None
    alive = _process_alive(pid)
    if alive is None or not alive:
        return alive
    expected_start = info.get("pid_start")
    current_start = _process_start(pid)
    if (
        isinstance(expected_start, str)
        and current_start is not None
        and expected_start != current_start
    ):
        return False
    return True


def _lock_age(info: Dict[str, Any], path: Path) -> float:
    started = info.get("started")
    if isinstance(started, (int, float)) and math.isfinite(float(started)):
        return max(0.0, time.time() - float(started))
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return 0.0


def _open_lock_file(path: Path) -> int:
    if path.is_symlink():
        raise TrainingError(f"training lock is a symlink: {path}")
    flags = os.O_RDWR | os.O_CREAT
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(str(path), flags, 0o600)
        if os.name == "posix":
            try:
                os.fchmod(descriptor, 0o600)
            except OSError:
                pass
        return descriptor
    except OSError as exc:
        raise TrainingError(f"could not open training lock {path}: {exc}") from None


_SHARED_LOCK_PLATFORMS = (
    "darwin",
    "ios",
    "freebsd",
    "openbsd",
    "netbsd",
    "dragonfly",
)


def _lock_families_shared(platform_name: str) -> bool:
    """Return True when flock and fcntl/lockf use one per-file lock table.

    Linux keeps the two lock families in separate spaces. macOS and the BSDs
    keep both in one table, so a process that holds flock cannot also take
    lockf: the second call sees its own lock and fails with EAGAIN.
    """
    return str(platform_name or "").strip().lower().startswith(
        _SHARED_LOCK_PLATFORMS
    )


def _take_os_lock(descriptor: int) -> str:
    if _fcntl is not None:
        _fcntl.flock(descriptor, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        if hasattr(_fcntl, "lockf") and not _lock_families_shared(sys.platform):
            # On Linux, lockf is layered on top because record locks and BSD
            # locks have different behavior on some network/overlay
            # filesystems; requiring both prevents a false free result there.
            try:
                os.lseek(descriptor, 0, os.SEEK_SET)
                _fcntl.lockf(descriptor, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
            except OSError:
                _fcntl.flock(descriptor, _fcntl.LOCK_UN)
                raise
            return "posix-lockf"
        return "posix-flock"
    if _msvcrt is not None:
        try:
            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"\n")
                os.fsync(descriptor)
            os.lseek(descriptor, 0, os.SEEK_SET)
            _msvcrt.locking(descriptor, _msvcrt.LK_NBLCK, 1)
        except OSError:
            raise
        return "windows"
    raise TrainingError(
        "this platform has no cross-process file locking; training cannot start safely"
    )


def _release_os_lock(descriptor: int, kind: str) -> None:
    if kind in ("posix-flock", "posix-lockf") and _fcntl is not None:
        if kind == "posix-lockf" and hasattr(_fcntl, "lockf"):
            try:
                os.lseek(descriptor, 0, os.SEEK_SET)
                _fcntl.lockf(descriptor, _fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            _fcntl.flock(descriptor, _fcntl.LOCK_UN)
        except OSError:
            pass
    elif kind == "windows" and _msvcrt is not None:
        try:
            os.lseek(descriptor, 0, os.SEEK_SET)
            _msvcrt.locking(descriptor, _msvcrt.LK_UNLCK, 1)
        except OSError:
            pass


def _write_lock_info(
    descriptor: int, action: str, state: str, token: str
) -> Dict[str, Any]:
    started = time.time()
    payload = {
        "pid": os.getpid(),
        "host": platform.node(),
        "started": started,
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started)),
        "action": str(action or "training run")[:80],
        "state": state,
        "token": token,
    }
    pid_start = _process_start(os.getpid())
    if pid_start is not None:
        payload["pid_start"] = pid_start
    data = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
    os.lseek(descriptor, 0, os.SEEK_SET)
    written = 0
    while written < len(data):
        chunk = os.write(descriptor, data[written:])
        if chunk <= 0:
            raise OSError("could not write training lock metadata")
        written += chunk
    try:
        os.ftruncate(descriptor, len(data))
    except OSError:
        pass
    os.fsync(descriptor)
    return payload


def training_lock_status(path: Path) -> Dict[str, Any]:
    """Describe the cross-process training lock without acquiring it."""
    path = Path(path)
    key = _training_lock_key(path)
    with _TRAINING_LOCK_GUARD:
        cached = _HELD_TRAINING_META.get(key)
    # Do not open and close the lock file while this process owns it: POSIX
    # record locks are released when any descriptor for that file is closed.
    # The cached owner metadata answers status reads without touching the file.
    info = dict(cached) if cached is not None else _read_lock_info(path)
    owner_alive = _owner_alive(info)
    age = _lock_age(info, path)
    state = str(info.get("state") or ("running" if info.get("pid") else "idle"))
    if state != "running":
        running = False
    elif owner_alive is True:
        running = True
    elif owner_alive is False:
        running = False
    else:
        # Another host owns a shared lock file; only age is available.
        running = age < LOCK_STALE_SECONDS
    metadata_missing = bool(not info and path.is_file() and not path.is_symlink())
    stale = bool(
        (
            info
            and state == "running"
            and not running
            and (owner_alive is False or age >= LOCK_STALE_SECONDS)
        )
        or metadata_missing
    )
    owner = _lock_owner(info) if (running or stale) else {}
    return {
        "running": running,
        "stale": stale,
        "owner": owner or None,
        "path": str(path),
    }


# fcntl record locks are per-process, so the registry is needed to stop two
# TrainingLock instances in one process from both passing the OS lock.
_TRAINING_LOCK_GUARD = threading.Lock()
_HELD_TRAINING_LOCKS: set = set()
_HELD_TRAINING_META: Dict[str, Dict[str, Any]] = {}


def _training_lock_key(path: Path) -> str:
    return os.path.realpath(str(path))


class TrainingLock:
    """Workspace-wide training lock with automatic stale-owner recovery.

    The OS file lock is the authority and is released automatically if the
    process dies.  The JSON metadata is only for a readable owner/status; a
    lock left by a dead process is therefore reclaimed simply by acquiring the
    OS lock again, and the next writer replaces the stale metadata.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._descriptor = -1
        self._kind = ""
        self._token = ""
        self._action = "training run"
        self._key = ""

    def acquire(self, action: str = "training run") -> "TrainingLock":
        key = _training_lock_key(self.path)
        with _TRAINING_LOCK_GUARD:
            if key in _HELD_TRAINING_LOCKS:
                cached = _HELD_TRAINING_META.get(key) or {}
                raise TrainingBusy(dict(cached))
            _HELD_TRAINING_LOCKS.add(key)
        self._key = key
        try:
            ensure_private_dir(self.path.parent)
            descriptor = _open_lock_file(self.path)
            try:
                kind = _take_os_lock(descriptor)
            except OSError:
                info = _read_lock_info(self.path)
                try:
                    os.close(descriptor)
                except OSError:
                    pass
                raise TrainingBusy(info) from None
            except TrainingError:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
                raise
            self._descriptor = descriptor
            self._kind = kind
            self._token = secrets.token_hex(16)
            self._action = str(action or "training run")[:80]
            # Make a local owner record before writing the file so a status
            # read from another thread never needs to open the locked file.
            with _TRAINING_LOCK_GUARD:
                started = time.time()
                _HELD_TRAINING_META[key] = {
                    "pid": os.getpid(),
                    "host": platform.node(),
                    "started": started,
                    "started_at": time.strftime(
                        "%Y-%m-%d %H:%M:%S", time.localtime(started)
                    ),
                    "action": self._action,
                    "state": "running",
                }
            try:
                payload = _write_lock_info(
                    descriptor, self._action, "running", self._token
                )
                with _TRAINING_LOCK_GUARD:
                    _HELD_TRAINING_META[key] = payload
            except OSError as exc:
                _release_os_lock(descriptor, kind)
                try:
                    os.close(descriptor)
                except OSError:
                    pass
                self._descriptor = -1
                raise TrainingError(
                    f"could not write training lock metadata {self.path}: {exc}"
                ) from None
            return self
        except BaseException:
            self._forget_key()
            raise

    def _forget_key(self) -> None:
        if not self._key:
            return
        with _TRAINING_LOCK_GUARD:
            _HELD_TRAINING_LOCKS.discard(self._key)
            _HELD_TRAINING_META.pop(self._key, None)
        self._key = ""

    def release(self) -> None:
        descriptor = self._descriptor
        if descriptor < 0:
            self._forget_key()
            return
        self._descriptor = -1
        try:
            _write_lock_info(descriptor, self._action, "idle", self._token)
        except OSError:
            pass
        _release_os_lock(descriptor, self._kind)
        try:
            os.close(descriptor)
        except OSError:
            pass
        self._forget_key()

    def __enter__(self) -> "TrainingLock":
        return self.acquire()

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.release()


def _bool_value(
    raw: Dict[str, Any], key: str, default: bool, warnings: List[str]
) -> bool:
    """Read a boolean field without coercing arbitrary strings to true."""
    if key not in raw:
        return default
    value = raw[key]
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "yes", "on", "1"):
            warnings.append(
                f"training {key} is a string; reading {value!r} as true "
                "(use a JSON boolean)"
            )
            return True
        if text in ("false", "no", "off", "0"):
            warnings.append(
                f"training {key} is a string; reading {value!r} as false "
                "(use a JSON boolean)"
            )
            return False
    warnings.append(
        f"training {key} must be true or false; using {str(default).lower()}"
    )
    return default


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TrainingConfig:
    """What the user opted into, stored in ``.offgrid/training/config.json``."""

    version: int = CONFIG_VERSION
    software_paths: Tuple[str, ...] = (".",)
    hardware: bool = True
    run_tests: bool = False
    test_command: str = ""
    model_summary: bool = True
    accept_diagnostics: bool = False
    interval: float = 3600.0
    max_files: int = DEFAULT_MAX_FILES
    keep_reports: int = DEFAULT_KEEP_REPORTS
    test_timeout: int = DEFAULT_TEST_TIMEOUT
    created: float = 0.0
    updated: float = 0.0

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def normalized(self) -> "TrainingConfig":
        paths: List[str] = []
        for raw in self.software_paths or (".",):
            text = str(raw or "").strip()
            if not text:
                continue
            if text not in paths:
                paths.append(text)
        if not paths:
            paths = ["."]
        try:
            interval = float(self.interval)
        except (TypeError, ValueError, OverflowError):
            interval = 3600.0
        if not math.isfinite(interval):
            interval = 3600.0
        interval = max(1.0, min(interval, 7 * 24 * 3600.0))
        try:
            max_files = int(self.max_files)
        except (TypeError, ValueError, OverflowError):
            max_files = DEFAULT_MAX_FILES
        max_files = max(100, min(max_files, 50000))
        try:
            keep_reports = int(self.keep_reports)
        except (TypeError, ValueError, OverflowError):
            keep_reports = DEFAULT_KEEP_REPORTS
        keep_reports = max(1, min(keep_reports, MAX_KEEP_REPORTS))
        try:
            test_timeout = int(self.test_timeout)
        except (TypeError, ValueError, OverflowError):
            test_timeout = DEFAULT_TEST_TIMEOUT
        test_timeout = max(1, min(test_timeout, MAX_TEST_TIMEOUT))
        return replace(
            self,
            software_paths=tuple(paths),
            interval=interval,
            max_files=max_files,
            keep_reports=keep_reports,
            test_timeout=test_timeout,
            test_command=str(self.test_command or "").replace("\x00", "").strip()[:500],
        )

    @classmethod
    def from_dict(cls, raw: Any, warnings: Optional[List[str]] = None) -> "TrainingConfig":
        warnings = warnings if warnings is not None else []
        if not isinstance(raw, dict):
            warnings.append("training config must be a JSON object; using defaults")
            return cls()
        try:
            version = int(raw.get("version", CONFIG_VERSION) or CONFIG_VERSION)
        except (TypeError, ValueError, OverflowError):
            version = CONFIG_VERSION
            warnings.append(
                "training config version is not a number; reading it as "
                f"version {CONFIG_VERSION}"
            )
        if version > CONFIG_VERSION:
            warnings.append(
                f"training config version {version} is newer than this OffGrid "
                f"supports (version {CONFIG_VERSION}); refusing to read it and "
                "using safe defaults"
            )
            return cls()
        if version < 1:
            warnings.append(
                f"unknown training config version {version}; reading it as "
                f"version {CONFIG_VERSION}"
            )
            version = CONFIG_VERSION

        paths = raw.get("software_paths", (".",))
        if isinstance(paths, str):
            paths = (paths,)
        if not isinstance(paths, (list, tuple)):
            warnings.append("training software_paths is not a list; using '.'")
            paths = (".",)
        clean_paths: List[str] = []
        for item in paths:
            if not isinstance(item, str):
                warnings.append(
                    "training software_paths entries must be text; skipping one"
                )
                continue
            text = item.strip()
            if not text:
                continue
            if "\x00" in text:
                warnings.append(
                    "training software paths contain a NUL byte; skipping that path"
                )
                continue
            if text not in clean_paths:
                clean_paths.append(text)
        if not clean_paths:
            clean_paths = ["."]

        try:
            interval = float(raw.get("interval", 3600.0))
        except (TypeError, ValueError, OverflowError):
            interval = 3600.0
            warnings.append("training interval is not a number; using 3600 seconds")
        if not math.isfinite(interval):
            interval = 3600.0
            warnings.append("training interval is not finite; using 3600 seconds")
        try:
            max_files = int(raw.get("max_files", DEFAULT_MAX_FILES))
        except (TypeError, ValueError, OverflowError):
            max_files = DEFAULT_MAX_FILES
            warnings.append("training max_files is not a number; using the default")
        try:
            keep_reports = int(raw.get("keep_reports", DEFAULT_KEEP_REPORTS))
        except (TypeError, ValueError, OverflowError):
            keep_reports = DEFAULT_KEEP_REPORTS
            warnings.append("training keep_reports is not a number; using the default")
        try:
            test_timeout = int(raw.get("test_timeout", DEFAULT_TEST_TIMEOUT))
        except (TypeError, ValueError, OverflowError):
            test_timeout = DEFAULT_TEST_TIMEOUT
            warnings.append("training test_timeout is not a number; using 300 seconds")
        try:
            created = float(raw.get("created", 0.0) or 0.0)
        except (TypeError, ValueError, OverflowError):
            created = 0.0
        if not math.isfinite(created):
            created = 0.0
        try:
            updated = float(raw.get("updated", 0.0) or 0.0)
        except (TypeError, ValueError, OverflowError):
            updated = 0.0
        if not math.isfinite(updated):
            updated = 0.0
        raw_command = raw.get("test_command", "")
        if not isinstance(raw_command, str):
            warnings.append(
                "training test_command must be text; using an empty command"
            )
            test_command = ""
        elif "\x00" in raw_command:
            warnings.append(
                "training test_command contains a NUL byte; using an empty command"
            )
            test_command = ""
        else:
            test_command = raw_command
        return cls(
            version=version,
            software_paths=tuple(clean_paths),
            hardware=_bool_value(raw, "hardware", True, warnings),
            run_tests=_bool_value(raw, "run_tests", False, warnings),
            test_command=test_command,
            model_summary=_bool_value(raw, "model_summary", True, warnings),
            accept_diagnostics=_bool_value(
                raw, "accept_diagnostics", False, warnings
            ),
            interval=interval,
            max_files=max_files,
            keep_reports=keep_reports,
            test_timeout=test_timeout,
            created=created,
            updated=updated,
        ).normalized()


@dataclass(frozen=True)
class TrainingPaths:
    root: Path
    state: Path
    config: Path
    runs: Path
    history: Path

    @property
    def lock(self) -> Path:
        return self.state / RUN_LOCK_FILE

    @property
    def scan_cache(self) -> Path:
        return self.state / SCAN_CACHE_FILE


def training_paths(root: Path, config: Config) -> TrainingPaths:
    """Resolve the private training directory, confined to the workspace."""
    root_path = Path(root)
    raw_session = str(
        getattr(config, "session_dir", ".offgrid") or ".offgrid"
    ).strip()
    if not raw_session:
        raw_session = ".offgrid"
    if "\x00" in raw_session:
        raise TrainingError("training session_dir contains a NUL byte")
    try:
        candidate = Path(raw_session).expanduser()
    except (OSError, ValueError, RuntimeError) as exc:
        raise TrainingError(
            f"could not resolve training session_dir {raw_session!r}: {exc}"
        ) from None
    if candidate.is_absolute():
        raise TrainingError(
            "training session_dir must be a relative path inside the workspace, "
            f"not {raw_session!r}"
        )
    try:
        workspace = root_path.resolve()
        session = (workspace / candidate).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise TrainingError(
            f"could not resolve training session_dir {raw_session!r}: {exc}"
        ) from None
    try:
        relative_session = session.relative_to(workspace)
    except ValueError:
        raise TrainingError(
            f"training session_dir {raw_session!r} is outside the workspace "
            f"({workspace}); choose a relative path inside it"
        ) from None
    state = root_path / relative_session / TRAINING_DIR
    for label, path, expected in (
        ("state", state, "directory"),
        ("config", state / CONFIG_FILE, "file"),
        ("runs", state / RUNS_DIR, "directory"),
        ("history", state / HISTORY_FILE, "file"),
        ("lock", state / RUN_LOCK_FILE, "file"),
    ):
        if path.is_symlink():
            raise TrainingError(
                f"training {label} is a symlink: {path}; "
                f"replace it with a real {expected}"
            )
        if not path.exists():
            continue
        if expected == "directory" and not path.is_dir():
            raise TrainingError(f"training {label} is not a directory: {path}")
        if expected == "file" and not path.is_file():
            raise TrainingError(f"training {label} is not a regular file: {path}")
        try:
            resolved_path = path.resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise TrainingError(
                f"could not resolve training {label} {path}: {exc}"
            ) from None
        try:
            resolved_path.relative_to(workspace)
        except ValueError:
            raise TrainingError(
                f"training {label} {path} resolves outside the workspace "
                f"({workspace})"
            ) from None
    return TrainingPaths(
        root=root_path,
        state=state,
        config=state / CONFIG_FILE,
        runs=state / RUNS_DIR,
        history=state / HISTORY_FILE,
    )


def load_training_config(path: Path) -> Tuple[TrainingConfig, Tuple[str, ...]]:
    """Load setup without making a missing file an error."""
    path = Path(path)
    if not path.is_file():
        return TrainingConfig(), (f"training is not set up yet: {path}",)
    try:
        raw = _read_bounded_json(path, CONFIG_MAX_BYTES)
    except (OSError, ValueError) as exc:
        return TrainingConfig(), (f"could not read training config {path}: {exc}",)
    warnings: List[str] = []
    config = TrainingConfig.from_dict(raw, warnings)
    return config, tuple(warnings)


def save_training_config(path: Path, config: TrainingConfig) -> TrainingConfig:
    """Write a setup file atomically with owner-only permissions."""
    normalized = replace(config.normalized(), updated=time.time())
    if not normalized.created:
        normalized = replace(normalized, created=normalized.updated)
    ensure_private_dir(Path(path).parent)
    write_private_text(
        Path(path),
        json.dumps(normalized.as_dict(), indent=2, sort_keys=True) + "\n",
    )
    return normalized


def resolve_training_target(root: Path, raw: str) -> Tuple[str, Path]:
    """Resolve one software target and keep it inside the workspace."""
    text = str(raw or "").strip()
    if not text:
        raise TrainingError("software paths cannot be empty")
    if "\x00" in text:
        raise TrainingError(
            "software path contains a NUL byte; choose a real path inside the workspace"
        )
    root = Path(root).resolve()
    try:
        candidate = Path(text).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        resolved = candidate.resolve()
    except (OSError, ValueError) as exc:
        raise TrainingError(f"could not resolve software path {text!r}: {exc}") from None
    try:
        relative = resolved.relative_to(root)
    except ValueError:
        raise TrainingError(
            f"software path {text!r} is outside the workspace ({root}); "
            "choose a workspace or a path inside it"
        ) from None
    if not resolved.exists():
        raise TrainingError(f"software path does not exist: {text}")
    if not resolved.is_dir() and not resolved.is_file():
        raise TrainingError(f"software path is not a regular file or directory: {text}")
    rel = "." if relative == Path(".") else relative.as_posix()
    return rel, resolved


def normalize_training_paths(root: Path, paths: Sequence[str]) -> Tuple[str, ...]:
    out: List[str] = []
    for raw in paths or (".",):
        rel, _ = resolve_training_target(root, raw)
        if rel not in out:
            out.append(rel)
    return tuple(out or (".",))


def _new_run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _compact(text: Any, limit: int = MAX_LESSON_CHARS) -> str:
    value = re.sub(r"\s+", " ", str(text or "").strip())
    if len(value) > limit:
        value = value[: limit - 1].rstrip() + "\u2026"
    return value


def _clip_output(text: Any, limit: int = MAX_REPORT_OUTPUT) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    head = max(1, limit // 2)
    return value[:head] + "\n... output trimmed ...\n" + value[-head:]


_TEST_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_PYTEST_FAILURE = re.compile(
    r"^(?P<kind>FAILED|ERROR)\s+(?P<case>\S+)"
    r"(?:\s+-\s+(?P<message>.*))?$"
)
_UNITTEST_FAILURE = re.compile(
    r"^(?P<kind>FAIL|ERROR):\s+(?P<case>[^\s(]+)\s+\((?P<path>[^)]+)\)"
)


def _test_failure_message(value: Any) -> str:
    return " ".join(str(value or "").split())[:TEST_FAILURE_MESSAGE]


def parse_test_failures(output: Any) -> List[Dict[str, str]]:
    """Extract recognizable pytest and unittest failures from bounded output.

    Unknown formats deliberately produce no cases: the suite-level check remains
    authoritative, and the parser never invents a test identity from arbitrary
    output.  A case is identified by its file and test name so a changed error
    message does not make an ongoing failure look new.
    """
    text = output if isinstance(output, str) else ""
    text = _TEST_ANSI.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    found: Dict[Tuple[str, str], Dict[str, str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _PYTEST_FAILURE.match(line)
        if match:
            raw_case = match.group("case")
            path, separator, case = raw_case.partition("::")
            if not separator:
                path, case = raw_case, ""
            if not path and not case:
                continue
            key = (path, case)
            item = found.setdefault(
                key,
                {
                    "path": path,
                    "case": case,
                    "kind": "error"
                    if match.group("kind") == "ERROR"
                    else "failure",
                    "message": "",
                },
            )
            message = _test_failure_message(match.group("message"))
            if message:
                item["message"] = message
        else:
            match = _UNITTEST_FAILURE.match(line)
            if not match:
                continue
            path = match.group("path").strip()
            case = match.group("case").strip()
            if not path and not case:
                continue
            found.setdefault(
                (path, case),
                {
                    "path": path,
                    "case": case,
                    "kind": "error"
                    if match.group("kind") == "ERROR"
                    else "failure",
                    "message": "",
                },
            )
        if len(found) >= MAX_TEST_FAILURES:
            break
    return sorted(
        found.values(),
        key=lambda item: (item["path"], item["case"], item["message"]),
    )


class _BoundedOutput:
    """Keep the start and end of a stream without retaining all of it."""

    def __init__(self, limit: int = MAX_TEST_OUTPUT) -> None:
        self.limit = max(2, int(limit))
        self.head_limit = self.limit // 2
        self.tail_limit = self.limit - self.head_limit
        self.head: List[str] = []
        self.head_size = 0
        self.tail: List[str] = []
        self.tail_size = 0
        self.total = 0

    def feed(self, chunk: str) -> None:
        if not chunk:
            return
        self.total += len(chunk)
        if self.head_size < self.head_limit:
            take = min(len(chunk), self.head_limit - self.head_size)
            self.head.append(chunk[:take])
            self.head_size += take
            chunk = chunk[take:]
        if not chunk:
            return
        self.tail.append(chunk)
        self.tail_size += len(chunk)
        while self.tail_size > self.tail_limit and self.tail:
            excess = self.tail_size - self.tail_limit
            first = self.tail[0]
            if len(first) <= excess:
                self.tail.pop(0)
                self.tail_size -= len(first)
            else:
                self.tail[0] = first[excess:]
                self.tail_size -= excess
                break

    def text(self) -> str:
        head = "".join(self.head)
        tail = "".join(self.tail)
        removed = self.total - len(head) - len(tail)
        if removed > 0:
            return head + f"\n... [{removed} characters trimmed] ...\n" + tail
        return head + tail


def _stop_test_process(proc: subprocess.Popen) -> None:
    """Stop a timed-out test command and its children where possible."""
    if os.name == "posix":
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except OSError:
            pass
    if os.name == "nt":
        # shell=True makes proc the command shell, not the test process.
        # Kill the whole tree so a timed-out test does not keep running and
        # holding its output pipe open.
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _report_timestamp(value: Any) -> float:
    try:
        stamp = float(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return stamp if math.isfinite(stamp) else 0.0


def _report_row(data: Dict[str, Any], path: Path) -> Dict[str, Any]:
    """The compact history row stored in the private index."""
    checks = data.get("checks")
    checks = checks if isinstance(checks, list) else []
    lessons = data.get("lessons")
    lesson_count = len(lessons) if isinstance(lessons, list) else 0
    software = data.get("software")
    software = software if isinstance(software, dict) else {}
    tests = software.get("tests")
    tests = tests if isinstance(tests, dict) else {}
    files = software.get("files", 0)
    try:
        files = max(0, int(files))
    except (TypeError, ValueError, OverflowError):
        files = 0
    test_ok = tests.get("ok")
    if not isinstance(test_ok, bool):
        test_ok = None
    return {
        # The filename is canonical: it is what last_report() opens later.
        "id": path.stem,
        "timestamp": _report_timestamp(data.get("timestamp")),
        "healthy": bool(data.get("healthy")),
        "failed": [
            str(item.get("name"))
            for item in checks
            if isinstance(item, dict)
            and item.get("ok") is False
            and item.get("required", True)
        ],
        "lessons": lesson_count,
        "software_files": files,
        "test_ok": test_ok,
    }


# ---------------------------------------------------------------------------
# diagnostics
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TrainingCheck:
    name: str
    category: str
    ok: bool
    detail: str
    fix: str = ""
    required: bool = True
    evidence: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "name": self.name,
            "category": self.category,
            "ok": self.ok,
            "required": self.required,
            "detail": self.detail,
        }
        if self.fix:
            out["fix"] = self.fix
        if self.evidence:
            out["evidence"] = self.evidence
        return out


@dataclass
class TestRun:
    command: str
    ran: bool = False
    ok: Optional[bool] = None
    exit_code: Optional[int] = None
    output: str = ""
    reason: str = ""
    failures: List[Dict[str, str]] = field(default_factory=list)
    duration: float = 0.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "command": self.command,
            "ran": self.ran,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "output": _clip_output(self.output),
            "reason": self.reason,
            "failures": [dict(item) for item in self.failures],
            "duration": round(max(0.0, float(self.duration)), 3),
        }


@dataclass
class TargetInfo:
    path: str
    kind: str
    files: int = 0
    languages: Dict[str, int] = field(default_factory=dict)
    manifests: List[str] = field(default_factory=list)
    sample_files: List[str] = field(default_factory=list)
    truncated: bool = False
    error: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SoftwareSnapshot:
    targets: List[TargetInfo] = field(default_factory=list)
    files: int = 0
    languages: Dict[str, int] = field(default_factory=dict)
    manifests: List[str] = field(default_factory=list)
    syntax_errors: List[Dict[str, Any]] = field(default_factory=list)
    syntax_scanned: int = 0
    tests: Optional[TestRun] = None
    truncated: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "targets": [item.as_dict() for item in self.targets],
            "files": self.files,
            "languages": dict(self.languages),
            "manifests": list(self.manifests),
            "syntax_errors": list(self.syntax_errors),
            "syntax_scanned": self.syntax_scanned,
            "tests": self.tests.as_dict() if self.tests is not None else None,
            "truncated": self.truncated,
        }


@dataclass
class HardwareSnapshot:
    capability: Dict[str, Any] = field(default_factory=dict)
    recommendation: str = ""
    devices: Dict[str, Any] = field(default_factory=dict)
    devices_error: str = ""
    probe_error: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "capability": dict(self.capability),
            "recommendation": self.recommendation,
            "devices": dict(self.devices),
            "devices_error": self.devices_error,
            "probe_error": self.probe_error,
        }


@dataclass
class TrainingReport:
    id: str
    timestamp: float
    config: TrainingConfig
    checks: List[TrainingCheck]
    software: SoftwareSnapshot
    hardware: HardwareSnapshot
    model: Dict[str, Any]
    config_warnings: List[str] = field(default_factory=list)
    pruned_reports: int = 0
    lessons: List[Dict[str, Any]] = field(default_factory=list)
    lesson_skipped: str = ""
    comparison: Dict[str, Any] = field(default_factory=dict)
    healthy_baseline: Dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> List[TrainingCheck]:
        return [check for check in self.checks if not check.ok and check.required]

    @property
    def optional_failed(self) -> List[TrainingCheck]:
        return [check for check in self.checks if not check.ok and not check.required]

    @property
    def healthy(self) -> bool:
        return not self.failed

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "healthy": self.healthy,
            "config": self.config.as_dict(),
            "config_warnings": list(self.config_warnings),
            "pruned_reports": self.pruned_reports,
            "checks": [check.as_dict() for check in self.checks],
            "software": self.software.as_dict(),
            "hardware": self.hardware.as_dict(),
            "model": dict(self.model),
            "lessons": list(self.lessons),
            "lesson_skipped": self.lesson_skipped,
            "comparison": dict(self.comparison),
            "healthy_baseline": dict(self.healthy_baseline),
        }


def _comparison_int(value: Any) -> Optional[int]:
    """Return a non-negative integer from untrusted report data."""
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number >= 0 else None


def _comparison_duration(value: Any) -> Optional[float]:
    """Return a finite, non-negative duration in seconds, or None."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return round(number, 3)


def _comparison_timestamp(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _comparison_report(value: Any) -> Dict[str, Any]:
    if isinstance(value, TrainingReport):
        return value.as_dict()
    return value if isinstance(value, dict) else {}


def _comparison_checks(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    checks = data.get("checks")
    if not isinstance(checks, list):
        return []
    return [item for item in checks if isinstance(item, dict)]


def _comparison_check_key(
    check: Dict[str, Any], *, required: bool
) -> Tuple[str, str, str]:
    """Identify a failed check.

    Required failures keep their existing category/name identity.  Optional
    warnings include detail so same-named warnings (training config warnings
    do) stay distinct and a changed warning is visible as a new/fixed pair.
    """
    return (
        str(check.get("category") or ""),
        str(check.get("name") or ""),
        "" if required else str(check.get("detail") or ""),
    )


def _comparison_failed_checks(
    data: Dict[str, Any],
) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
    """Return every failed check, retaining whether it was required."""
    failed: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for check in _comparison_checks(data):
        if check.get("ok") is not False:
            continue
        required = check.get("required", True) is not False
        failed[_comparison_check_key(check, required=required)] = {
            "name": str(check.get("name") or ""),
            "category": str(check.get("category") or ""),
            "detail": str(check.get("detail") or ""),
            "required": required,
        }
    return failed


def _comparison_software(data: Dict[str, Any]) -> Dict[str, Any]:
    software = data.get("software")
    return software if isinstance(software, dict) else {}


def _comparison_test_info(data: Dict[str, Any]) -> Tuple[bool, Optional[float]]:
    """Return whether tests ran and their duration, when one was reported."""
    tests = _comparison_software(data).get("tests")
    if not isinstance(tests, dict) or tests.get("ran") is not True:
        return False, None
    return True, _comparison_duration(tests.get("duration"))


def _comparison_test_ok(data: Dict[str, Any]) -> bool:
    tests = _comparison_software(data).get("tests")
    return bool(
        isinstance(tests, dict)
        and tests.get("ran") is True
        and tests.get("ok") is True
    )


def _comparison_test_failures(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """Normalize individual test failures saved in a report."""
    tests = _comparison_software(data).get("tests")
    if not isinstance(tests, dict) or tests.get("ran") is not True:
        return []
    failures = tests.get("failures")
    if not isinstance(failures, list):
        return []
    result: Dict[Tuple[str, str], Dict[str, str]] = {}
    for item in failures[:MAX_TEST_FAILURES]:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "").strip()
        case = str(item.get("case") or "").strip()
        if not path and not case:
            continue
        normalized = {
            "path": path,
            "case": case,
            "kind": "error" if item.get("kind") == "error" else "failure",
            "message": str(item.get("message") or "").strip()[:TEST_FAILURE_MESSAGE],
        }
        result.setdefault((path, case), normalized)
    return sorted(
        result.values(),
        key=lambda item: (item["path"], item["case"], item["message"]),
    )


def _comparison_test_changes(
    previous: Dict[Tuple[str, str], Dict[str, str]],
    current: Dict[Tuple[str, str], Dict[str, str]],
    available: bool,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], Dict[str, Any]]:
    """Return new/fixed individual test failures and their counts."""
    new = (
        [item for key, item in current.items() if key not in previous]
        if available
        else []
    )
    fixed = [item for key, item in previous.items() if key not in current]
    for changes in (new, fixed):
        changes.sort(key=lambda item: (item["path"], item["case"], item["message"]))
    counts = {
        "previous": len(previous) if available else None,
        "current": len(current),
        "delta": len(current) - len(previous) if available else None,
        "new": len(new) if available else 0,
        "fixed": len(fixed),
    }
    return new, fixed, counts


def _comparison_alerts(
    new_failures: List[Dict[str, Any]],
    *,
    previous_duration: Optional[float],
    current_duration: Optional[float],
    duration_delta: Optional[float],
    previous_test_ok: bool,
    current_test_ok: bool,
) -> List[Dict[str, str]]:
    """Build local, report-only alerts for regressions in this comparison."""
    alerts: List[Dict[str, str]] = []
    for item in new_failures:
        category = str(item.get("category") or "").strip()
        name = str(item.get("name") or "").strip()
        detail = str(item.get("detail") or "").strip()
        subject = " · ".join(part for part in (category, name) if part)
        alerts.append(
            {
                "kind": "new_failure",
                "severity": "required",
                "title": "New required failure",
                "detail": subject + ((": " + detail) if detail else ":"),
            }
        )
    if (
        previous_test_ok
        and current_test_ok
        and previous_duration is not None
        and current_duration is not None
        and duration_delta is not None
        and duration_delta > 0
    ):
        threshold = max(
            DURATION_ALERT_MIN_SECONDS,
            previous_duration * DURATION_ALERT_RATIO,
        )
        if duration_delta >= threshold:
            percent = (
                f", +{duration_delta / previous_duration * 100:.0f}%"
                if previous_duration > 0
                else ""
            )
            alerts.append(
                {
                    "kind": "duration_regression",
                    "severity": "warning",
                    "title": "Test duration regression",
                    "detail": (
                        f"{previous_duration:.2f}s -> {current_duration:.2f}s "
                        f"(+{duration_delta:.2f}s{percent})"
                    ),
                }
            )
    return alerts


def _comparison_syntax_errors(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    errors = _comparison_software(data).get("syntax_errors")
    if not isinstance(errors, list):
        return []
    result: List[Dict[str, Any]] = []
    for error in errors:
        if not isinstance(error, dict):
            continue
        result.append(
            {
                "path": str(error.get("path") or ""),
                "line": _comparison_int(error.get("line")) or 0,
                "message": str(error.get("message") or ""),
            }
        )
    return result


def _comparison_lesson_count(data: Dict[str, Any]) -> int:
    lessons = data.get("lessons")
    return len(lessons) if isinstance(lessons, list) else 0


def _comparison_changes(
    previous: Dict[Tuple[str, str, str], Dict[str, Any]],
    current: Dict[Tuple[str, str, str], Dict[str, Any]],
    available: bool,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Return new/fixed checks and their counts for one failure group."""
    new = (
        [item for key, item in current.items() if key not in previous]
        if available
        else []
    )
    fixed = [item for key, item in previous.items() if key not in current]
    for changes in (new, fixed):
        changes.sort(
            key=lambda item: (
                item["category"],
                item["name"],
                item["detail"],
            )
        )
    counts = {
        "previous": len(previous) if available else None,
        "current": len(current),
        "delta": len(current) - len(previous) if available else None,
        "new": len(new) if available else 0,
        "fixed": len(fixed) if available else 0,
    }
    return new, fixed, counts


def compare_training_reports(
    previous: Any, current: Any
) -> Dict[str, Any]:
    """Compare a training report with the previous saved report.

    Required failures are compared by category and name; optional warnings also
    include detail so same-named warnings remain distinct.  Both groups keep
    separate change lists and counts.  Syntax errors use path, line, and message
    so a moved or reworded error is still visible as a change.  Duration is
    compared only when both reports actually ran a test; older reports without
    a duration remain usable and report no delta.
    """
    current_data = _comparison_report(current)
    previous_data = _comparison_report(previous)
    available = bool(previous_data)

    current_failed = _comparison_failed_checks(current_data)
    previous_failed = (
        _comparison_failed_checks(previous_data) if available else {}
    )
    current_required = {
        key: item for key, item in current_failed.items() if item["required"]
    }
    previous_required = {
        key: item for key, item in previous_failed.items() if item["required"]
    }
    current_warnings = {
        key: item for key, item in current_failed.items() if not item["required"]
    }
    previous_warnings = {
        key: item for key, item in previous_failed.items() if not item["required"]
    }
    new_failures, fixed_failures, failure_counts = _comparison_changes(
        previous_required, current_required, available
    )
    new_warnings, fixed_warnings, warning_counts = _comparison_changes(
        previous_warnings, current_warnings, available
    )

    current_tests = _comparison_test_failures(current_data)
    previous_tests = (
        _comparison_test_failures(previous_data) if available else []
    )
    current_test_map = {(item["path"], item["case"]): item for item in current_tests}
    previous_test_map = {(item["path"], item["case"]): item for item in previous_tests}
    new_tests, fixed_tests, test_failure_counts = _comparison_test_changes(
        previous_test_map, current_test_map, available
    )

    current_ran, current_duration = _comparison_test_info(current_data)
    previous_ran, previous_duration = (
        _comparison_test_info(previous_data)
        if available
        else (False, None)
    )
    duration_delta = (
        round(current_duration - previous_duration, 3)
        if current_duration is not None and previous_duration is not None
        else None
    )
    alerts = _comparison_alerts(
        new_failures,
        previous_duration=previous_duration,
        current_duration=current_duration,
        duration_delta=duration_delta,
        previous_test_ok=_comparison_test_ok(previous_data) if available else False,
        current_test_ok=_comparison_test_ok(current_data),
    )

    current_files = _comparison_int(
        _comparison_software(current_data).get("files")
    ) or 0
    previous_files = (
        _comparison_int(_comparison_software(previous_data).get("files"))
        if available
        else None
    )
    current_lessons = _comparison_lesson_count(current_data)
    previous_lessons = (
        _comparison_lesson_count(previous_data) if available else None
    )

    current_syntax = _comparison_syntax_errors(current_data)
    previous_syntax = (
        _comparison_syntax_errors(previous_data) if available else []
    )
    current_syntax_keys = {
        (item["path"], item["line"], item["message"])
        for item in current_syntax
    }
    previous_syntax_keys = {
        (item["path"], item["line"], item["message"])
        for item in previous_syntax
    }
    new_syntax = (
        [
            item
            for item in current_syntax
            if (item["path"], item["line"], item["message"])
            not in previous_syntax_keys
        ]
        if available
        else []
    )
    fixed_syntax = [
        item
        for item in previous_syntax
        if (item["path"], item["line"], item["message"])
        not in current_syntax_keys
    ]
    for changes in (new_syntax, fixed_syntax):
        changes.sort(
            key=lambda item: (item["path"], item["line"], item["message"])
        )

    return {
        "available": available,
        "current_id": str(current_data.get("id") or ""),
        "previous_id": str(previous_data.get("id") or ""),
        "previous_timestamp": (
            _comparison_timestamp(previous_data.get("timestamp"))
            if available
            else None
        ),
        "new_failures": new_failures,
        "fixed_failures": fixed_failures,
        "new_warnings": new_warnings,
        "fixed_warnings": fixed_warnings,
        "new_test_failures": new_tests,
        "fixed_test_failures": fixed_tests,
        "failures": failure_counts,
        "warnings": warning_counts,
        "test_failures": test_failure_counts,
        "alerts": alerts,
        "test_duration": {
            "previous": previous_duration,
            "current": current_duration,
            "delta": duration_delta,
            "previous_ran": previous_ran,
            "current_ran": current_ran,
        },
        "files": {
            "previous": previous_files,
            "current": current_files,
            "delta": (
                current_files - previous_files
                if previous_files is not None
                else None
            ),
        },
        "lessons": {
            "previous": previous_lessons,
            "current": current_lessons,
            "delta": (
                current_lessons - previous_lessons
                if previous_lessons is not None
                else None
            ),
        },
        "syntax_errors": {
            "previous": len(previous_syntax) if available else None,
            "current": len(current_syntax),
            "delta": (
                len(current_syntax) - len(previous_syntax)
                if available
                else None
            ),
            "new": new_syntax,
            "fixed": fixed_syntax,
        },
    }


def _check(
    name: str,
    category: str,
    ok: bool,
    detail: str,
    fix: str = "",
    required: bool = True,
    **evidence: Any,
) -> TrainingCheck:
    return TrainingCheck(
        name=name,
        category=category,
        ok=ok,
        detail=detail,
        fix=fix,
        required=required,
        evidence={key: value for key, value in evidence.items() if value not in (None, "", [], {})},
    )


class TrainingSuite:
    """Diagnose, learn, and save one or more local training cycles."""

    def __init__(
        self,
        workspace: Workspace,
        config: Config,
        training: Optional[TrainingConfig] = None,
        provider: Optional[LocalProvider] = None,
        approve: Optional[Callable[[str], bool]] = None,
    ) -> None:
        self.workspace = workspace
        self.root = Path(workspace.root)
        self.config = config
        self.paths = training_paths(self.root, config)
        self.training = training or TrainingConfig()
        self.provider = provider
        self.approve = approve
        self._policy_tools: Optional[ToolBox] = None
        self._run_lock: Optional[TrainingLock] = None
        self._run_lock_thread = 0
        self._provider_checked = False
        self._provider_detail = ""
        loaded, warnings = load_training_config(self.paths.config)
        self.config_warnings = (
            warnings if training is None or self.paths.config.is_file() else ()
        )
        self.training = loaded if training is None else training

    # -- model and hardware -------------------------------------------------
    def _get_provider(self) -> Optional[LocalProvider]:
        if self.provider is not None:
            return self.provider
        if self._provider_checked:
            return None
        self._provider_checked = True
        try:
            provider = open_provider(self.config)
            ok, detail = provider.health()
            self._provider_detail = str(detail)
            if ok:
                self.provider = provider
            return provider if ok else None
        except (ProviderError, OSError) as exc:
            self._provider_detail = str(exc)
            return None
        except Exception as exc:  # noqa: BLE001 - diagnostics must not crash
            self._provider_detail = f"{type(exc).__name__}: {exc}"
            return None

    def _model_info(self) -> Dict[str, Any]:
        if not self.training.model_summary:
            return {
                "enabled": False,
                "reachable": False,
                "endpoint": self.config.resolved_endpoint(),
                "model": self.config.model,
                "detail": "model summaries are disabled in training setup",
            }
        info: Dict[str, Any] = {
            "enabled": True,
            "reachable": False,
            "endpoint": self.config.resolved_endpoint(),
            "model": self.config.model,
            "detail": "",
        }
        provider = self._get_provider()
        if provider is None:
            info["detail"] = self._provider_detail or "no local model provider is available"
            return info
        try:
            ok, detail = provider.health()
        except Exception as exc:  # noqa: BLE001 - diagnostics must not crash
            info["detail"] = f"model health check failed: {exc}"
            return info
        info["reachable"] = bool(ok)
        info["detail"] = str(detail)
        info["model"] = getattr(provider, "model", self.config.model)
        return info

    def _hardware_info(self, refresh: bool) -> HardwareSnapshot:
        if not self.training.hardware:
            return HardwareSnapshot(devices={"enabled": False})
        try:
            capability = probe(str(self.root), refresh=refresh)
            data = capability.as_dict()
            data["recommendation"] = recommend(capability)
        except Exception as exc:  # noqa: BLE001 - diagnostics must report, not crash
            return HardwareSnapshot(probe_error=f"{type(exc).__name__}: {exc}")
        snapshot = HardwareSnapshot(capability=data, recommendation=data["recommendation"])
        try:
            from .devices import DeviceError, DeviceManager

            manager = DeviceManager(self.root, self.config)
            try:
                snapshot.devices = manager.list_data()
                snapshot.devices["warnings"] = list(manager.warnings)
            finally:
                manager.close()
        except (DeviceError, OSError, ValueError) as exc:
            snapshot.devices_error = str(exc)
        except Exception as exc:  # noqa: BLE001 - optional hardware must not break training
            snapshot.devices_error = f"{type(exc).__name__}: {exc}"
        return snapshot

    # -- software -----------------------------------------------------------
    @staticmethod
    def _iter_target_files(target: Path) -> Iterable[Path]:
        if target.is_file():
            yield target
            return
        for dirpath, dirnames, filenames in os.walk(str(target), followlinks=False):
            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in IGNORE_DIRS and not name.startswith(".")
            )
            for name in sorted(filenames):
                if name.startswith(".") or name.endswith(IGNORE_SUFFIXES):
                    continue
                path = Path(dirpath) / name
                if path.is_symlink():
                    continue
                yield path

    def _scan_cache_signature(self) -> str:
        try:
            root = str(self.root.resolve())
        except (OSError, RuntimeError, ValueError):
            root = str(self.root)
        payload = {
            "version": SCAN_CACHE_VERSION,
            "root": root,
            "config": self.training.as_dict(),
        }
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            default=str,
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _read_scan_cache(self) -> Dict[str, Any]:
        path = self.paths.scan_cache
        try:
            if path.is_symlink() or not path.is_file():
                return {}
            if path.stat().st_size > SCAN_CACHE_MAX_BYTES:
                try:
                    path.unlink()
                except OSError:
                    pass
                return {}
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - a broken cache is only a cache miss
            return {}
        if not isinstance(raw, dict):
            return {}
        if raw.get("version") != SCAN_CACHE_VERSION:
            return {}
        try:
            signature = self._scan_cache_signature()
        except Exception:  # noqa: BLE001 - a cache miss is always safe
            return {}
        if raw.get("signature") != signature:
            return {}
        if not isinstance(raw.get("targets"), list):
            return {}
        if len(raw["targets"]) > SCAN_CACHE_MAX_TARGETS:
            return {}
        if not isinstance(raw.get("syntax"), dict):
            return {}
        return raw

    def _write_scan_cache(
        self, targets: List[Dict[str, Any]], syntax: Dict[str, Any]
    ) -> None:
        """Persist the bounded incremental scan cache, never failing a cycle."""
        try:
            max_files = max(0, int(self.training.max_files))
        except (TypeError, ValueError, OverflowError):
            max_files = 0
        clean_targets: List[Dict[str, Any]] = []
        directory_budget = SCAN_CACHE_MAX_DIRS
        file_budget = max_files
        for entry in targets[:SCAN_CACHE_MAX_TARGETS]:
            if not isinstance(entry, dict):
                continue
            raw_files = entry.get("files")
            raw_dirs = entry.get("directories")
            if not isinstance(raw_files, list) or not isinstance(raw_dirs, list):
                continue
            files = [str(item) for item in raw_files if isinstance(item, str)]
            if len(files) > file_budget:
                # A partial file list would look complete to the next run.
                continue
            directories: List[List[Any]] = []
            too_many_directories = False
            for item in raw_dirs:
                if len(directories) >= directory_budget:
                    too_many_directories = True
                    break
                if not isinstance(item, (list, tuple)) or len(item) != 2:
                    continue
                if (
                    not isinstance(item[0], str)
                    or not isinstance(item[1], str)
                    or not item[1]
                ):
                    continue
                directories.append([item[0], item[1]])
            if too_many_directories:
                # A partial directory fingerprint would miss later changes.
                continue
            file_budget -= len(files)
            directory_budget -= len(directories)
            clean_targets.append(
                {
                    "path": str(entry.get("path") or ""),
                    "kind": str(entry.get("kind") or ""),
                    "files": files,
                    "directories": directories,
                    "truncated": bool(entry.get("truncated")),
                }
            )
        clean_syntax: Dict[str, Any] = {}
        for rel, entry in list(syntax.items())[:max_files]:
            if not isinstance(rel, str) or not isinstance(entry, dict):
                continue
            clean_syntax[rel] = entry
        try:
            signature = self._scan_cache_signature()
        except Exception:  # noqa: BLE001 - the cache is only an optimization
            return
        payload = {
            "version": SCAN_CACHE_VERSION,
            "signature": signature,
            "targets": clean_targets,
            "syntax": clean_syntax,
        }
        text = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            default=str,
        ) + "\n"
        if len(text.encode("utf-8")) > SCAN_CACHE_MAX_BYTES:
            try:
                self.paths.scan_cache.unlink()
            except OSError:
                pass
            return
        try:
            write_private_text(self.paths.scan_cache, text)
        except Exception:  # noqa: BLE001 - the cache must never fail a cycle
            pass

    def _cached_target_files(
        self, entry: Any, target: Path, kind: str
    ) -> Optional[List[Path]]:
        """Return a cached target listing only while its fingerprint is valid."""
        if not isinstance(entry, dict) or entry.get("kind") != kind:
            return None
        if not isinstance(entry.get("truncated"), bool):
            return None
        try:
            root = self.root.resolve()
        except (OSError, RuntimeError, ValueError):
            return None
        if kind == "file":
            raw_files = entry.get("files")
            if not isinstance(raw_files, list) or len(raw_files) > 1:
                return None
            if target.is_symlink() or not target.is_file():
                return None
            return [target] if raw_files else []
        raw_dirs = entry.get("directories")
        if (
            not isinstance(raw_dirs, list)
            or not raw_dirs
            or len(raw_dirs) > SCAN_CACHE_MAX_DIRS
        ):
            return None
        checked_dirs: set = set()
        for item in raw_dirs:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                return None
            rel, fingerprint = item
            if (
                not isinstance(rel, str)
                or not isinstance(fingerprint, str)
                or not fingerprint
                or "\x00" in rel
                or Path(rel).is_absolute()
            ):
                return None
            if rel in checked_dirs:
                return None
            checked_dirs.add(rel)
            candidate = root if rel == "." else root / rel
            try:
                resolved_candidate = candidate.resolve()
                resolved_candidate.relative_to(root)
            except (OSError, RuntimeError, ValueError):
                return None
            if candidate.is_symlink() or not resolved_candidate.is_dir():
                return None
            actual = self._directory_fingerprint(resolved_candidate)
            if actual is None or actual != fingerprint:
                return None
        if self._cache_relative(target) not in checked_dirs:
            return None
        try:
            max_files = max(0, int(self.training.max_files))
        except (TypeError, ValueError, OverflowError):
            return None
        raw_files = entry.get("files")
        if not isinstance(raw_files, list) or len(raw_files) > max_files:
            return None
        files: List[Path] = []
        for raw in raw_files:
            if (
                not isinstance(raw, str)
                or not raw
                or "\x00" in raw
                or Path(raw).is_absolute()
            ):
                return None
            candidate = root / raw
            try:
                resolved = candidate.resolve()
                resolved.relative_to(root)
                resolved.relative_to(target)
            except (OSError, RuntimeError, ValueError):
                return None
            if candidate.is_symlink() or not resolved.is_file():
                return None
            files.append(resolved)
        return files

    @staticmethod
    def _directory_fingerprint(path: Path) -> Optional[str]:
        """Fingerprint a directory by mtime and entry names.

        Windows directory mtimes have coarse resolution, so a new file added
        in the same clock tick can leave the mtime unchanged.  Entry names and
        kinds catch that without trusting the timestamp alone.
        """
        try:
            stat = path.stat()
            mtime = int(
                getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1000000000))
            )
            names: List[str] = []
            with os.scandir(path) as entries:
                for entry in entries:
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        return None
                    names.append(entry.name + ("/" if is_dir else ""))
        except OSError:
            return None
        encoded = "\x00".join(sorted(names)).encode(
            "utf-8", errors="surrogatepass"
        )
        digest = hashlib.sha256(encoded).hexdigest()
        return f"{mtime}:{digest}"

    def _walk_scan_target(
        self,
        target: Path,
        kind: str,
        limit: int,
        seen: Optional[set] = None,
    ) -> Tuple[List[Path], List[Tuple[str, str]], bool, bool]:
        """Walk one target and record directory fingerprints for cache validation.

        ``seen`` contains files selected by earlier targets.  Skipping those
        before applying the remaining limit preserves the global cap when
        targets overlap: a duplicate must not consume a slot that a later,
        distinct file in the same target can still use.
        """
        seen = seen if seen is not None else set()
        if kind == "file":
            if str(target) in seen:
                return [], [], limit == 0, True
            if limit <= 0:
                return [], [], True, True
            return [target], [], False, True
        files: List[Path] = []
        directories: List[Tuple[str, str]] = []
        truncated = False
        cacheable = True
        walk_errors: List[OSError] = []
        try:
            root = self.root.resolve()
        except (OSError, RuntimeError, ValueError):
            root = self.root
        for dirpath, dirnames, filenames in os.walk(
            str(target), followlinks=False, onerror=walk_errors.append
        ):
            directory = Path(dirpath)
            if len(directories) >= SCAN_CACHE_MAX_DIRS:
                cacheable = False
            else:
                try:
                    rel_dir = directory.relative_to(root).as_posix()
                except ValueError:
                    cacheable = False
                else:
                    fingerprint = self._directory_fingerprint(directory)
                    if fingerprint is None:
                        cacheable = False
                    else:
                        directories.append((rel_dir, fingerprint))
            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in IGNORE_DIRS
                and not name.startswith(".")
                and not (directory / name).is_symlink()
            )
            for name in sorted(filenames):
                if name.startswith(".") or name.endswith(IGNORE_SUFFIXES):
                    continue
                path = directory / name
                if path.is_symlink():
                    continue
                if len(files) >= limit:
                    truncated = True
                    return (
                        files,
                        directories,
                        truncated,
                        cacheable and not walk_errors,
                    )
                if str(path) in seen:
                    continue
                files.append(path)
        return files, directories, truncated, cacheable and not walk_errors

    def _cache_relative(self, path: Path) -> str:
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            try:
                return path.resolve().relative_to(self.root.resolve()).as_posix()
            except (OSError, RuntimeError, ValueError):
                return ""

    @staticmethod
    def _cache_file_values(stat: os.stat_result) -> Dict[str, int]:
        return {
            "size": int(stat.st_size),
            "mtime_ns": int(
                getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1000000000))
            ),
            "mode": int(stat.st_mode),
        }

    def _scan_syntax(
        self, files: Iterable[Path], cached: Dict[str, Any]
    ) -> Tuple[List[Dict[str, Any]], int, Dict[str, Any]]:
        """Compile only Python files whose metadata changed since the cache."""
        errors: List[Dict[str, Any]] = []
        scanned = 0
        fresh: Dict[str, Any] = {}
        cached = cached if isinstance(cached, dict) else {}
        for file in files:
            if (
                file.suffix.lower() != ".py"
                or file.is_symlink()
                or not file.is_file()
            ):
                continue
            try:
                stat = file.stat()
            except OSError:
                continue
            rel = self._cache_relative(file)
            if not rel:
                continue
            values = self._cache_file_values(stat)
            if int(stat.st_size) > 2 * 1024 * 1024:
                fresh[rel] = {**values, "status": "too-large"}
                continue
            candidate = cached.get(rel)
            if isinstance(candidate, dict) and all(
                candidate.get(key) == value for key, value in values.items()
            ):
                status = candidate.get("status")
                if status == "ok":
                    scanned += 1
                    fresh[rel] = {**values, "status": "ok"}
                    continue
                if status == "error":
                    line = candidate.get("line")
                    line = line if isinstance(line, int) and line >= 0 else 0
                    message = str(candidate.get("message") or "")[:2000]
                    scanned += 1
                    errors.append(
                        {"path": rel, "line": line, "message": message}
                    )
                    fresh[rel] = {
                        **values,
                        "status": "error",
                        "line": line,
                        "message": message,
                    }
                    if len(errors) >= 20:
                        break
                    continue
            try:
                source = file.read_text(encoding="utf-8", errors="replace")
                scanned += 1
                compile(source, str(file), "exec")
            except SyntaxError as exc:
                line = exc.lineno or 0
                message = str(exc.msg or exc)
                errors.append({"path": rel, "line": line, "message": message})
                fresh[rel] = {
                    **values,
                    "status": "error",
                    "line": line,
                    "message": message,
                }
                if len(errors) >= 20:
                    break
            except OSError as exc:
                errors.append(
                    {"path": rel, "line": 0, "message": f"could not read: {exc}"}
                )
            else:
                fresh[rel] = {**values, "status": "ok"}
        return errors, scanned, fresh

    def _target_info(
        self, rel: str, kind: str, files: List[Path], truncated: bool
    ) -> TargetInfo:
        info = TargetInfo(path=rel, kind=kind, truncated=truncated)
        info.files = len(files)
        for path in files:
            suffix = path.suffix.lower()
            language = _LANGUAGES.get(suffix)
            if language:
                info.languages[language] = info.languages.get(language, 0) + 1
            if path.name in _MANIFESTS and path.name not in info.manifests:
                info.manifests.append(path.name)
            if len(info.sample_files) < MAX_SAMPLE_FILES:
                try:
                    info.sample_files.append(path.relative_to(self.root).as_posix())
                except ValueError:
                    info.sample_files.append(str(path))
        return info

    def _software_info(self, run_tests: Optional[bool]) -> SoftwareSnapshot:
        # Create private training state before fingerprinting directories so a
        # first cache write does not invalidate the workspace root it recorded.
        try:
            ensure_private_dir(self.paths.state)
        except Exception:  # noqa: BLE001 - the cache is only an optimization
            pass
        report = SoftwareSnapshot()
        seen: set = set()
        selected: List[Path] = []
        max_files = self.training.max_files
        specs: Dict[int, Tuple[str, Path, str]] = {}
        invalid: Dict[int, TargetInfo] = {}
        for index, raw in enumerate(self.training.software_paths):
            try:
                rel, target = resolve_training_target(self.root, raw)
            except TrainingError as exc:
                invalid[index] = TargetInfo(
                    path=str(raw), kind="invalid", error=str(exc)
                )
                continue
            specs[index] = (rel, target, "file" if target.is_file() else "directory")

        cache = self._read_scan_cache()
        cached_syntax = cache.get("syntax") if cache else {}
        cached_syntax = cached_syntax if isinstance(cached_syntax, dict) else {}
        cached_targets: Dict[str, Tuple[Dict[str, Any], List[Path]]] = {}
        cache_hit = bool(cache) and not invalid and len(specs) == len(
            {item[0] for item in specs.values()}
        )
        if cache_hit:
            by_path: Dict[str, Any] = {}
            for entry in cache.get("targets") or []:
                if not isinstance(entry, dict):
                    continue
                name = str(entry.get("path") or "")
                if name and name not in by_path:
                    by_path[name] = entry
            for rel, target, kind in specs.values():
                entry = by_path.get(rel)
                files = self._cached_target_files(entry, target, kind)
                if files is None:
                    cache_hit = False
                    cached_targets = {}
                    break
                cached_targets[rel] = (entry, files)

        target_entries: List[Dict[str, Any]] = []
        for index in range(len(self.training.software_paths)):
            if index in invalid:
                report.targets.append(invalid[index])
                continue
            rel, target, kind = specs[index]
            files: List[Path]
            truncated = False
            entry: Optional[Dict[str, Any]] = None
            directories: List[Tuple[str, str]] = []
            if cache_hit:
                entry, files = cached_targets[rel]
                truncated = bool(entry.get("truncated"))
                raw_dirs = entry.get("directories")
                if isinstance(raw_dirs, list):
                    directories = [
                        (str(item[0]), str(item[1]))
                        for item in raw_dirs
                        if isinstance(item, (list, tuple))
                        and len(item) == 2
                        and isinstance(item[0], str)
                        and isinstance(item[1], str)
                    ]
            else:
                remaining = max(0, max_files - len(seen))
                files, directories, truncated, cacheable = self._walk_scan_target(
                    target, kind, remaining, seen
                )
                if cacheable:
                    entry = {
                        "path": rel,
                        "kind": kind,
                        "files": [],
                        "directories": [
                            [directory, fingerprint]
                            for directory, fingerprint in directories
                        ],
                        "truncated": truncated,
                    }
            chosen: List[Path] = []
            for path in files:
                if len(seen) >= max_files:
                    truncated = True
                    break
                key = str(path)
                if key in seen:
                    continue
                seen.add(key)
                selected.append(path)
                chosen.append(path)
            if entry is not None:
                entry = {
                    "path": rel,
                    "kind": kind,
                    "files": [
                        cache_rel
                        for cache_rel in (
                            self._cache_relative(path) for path in chosen
                        )
                        if cache_rel
                    ],
                    "directories": [
                        [directory, fingerprint]
                        for directory, fingerprint in directories
                    ],
                    "truncated": truncated,
                }
                target_entries.append(entry)
            info = self._target_info(rel, kind, chosen, truncated)
            if info.truncated:
                report.truncated = True
            report.files += info.files
            for language, count in info.languages.items():
                report.languages[language] = report.languages.get(language, 0) + count
            for manifest in info.manifests:
                if manifest not in report.manifests:
                    report.manifests.append(manifest)
            report.targets.append(info)

        syntax_errors, syntax_scanned, syntax_cache = self._scan_syntax(
            selected, cached_syntax
        )
        report.syntax_errors = syntax_errors
        report.syntax_scanned = syntax_scanned
        self._write_scan_cache(target_entries, syntax_cache)

        command = (
            self.training.test_command.strip()
            or str(self.config.verify_command or "").strip()
            or self._detect_test_command(seen)
        )
        requested = self.training.run_tests if run_tests is None else bool(run_tests)
        report.tests = self._run_tests(command, requested)
        return report

    def _detect_test_command(self, files: Iterable[str]) -> str:
        names = {Path(item).name for item in files}
        if self.config.verify_command:
            return self.config.verify_command.strip()
        has_python_tests = any(
            Path(item).name.startswith("test_") and item.endswith(".py") for item in files
        ) or (self.root / "tests").is_dir()
        if has_python_tests and (
            "pyproject.toml" in names
            or "setup.cfg" in names
            or "pytest.ini" in names
            or "tox.ini" in names
        ):
            return "python3 -m pytest -q"
        if "package.json" in names:
            return "npm test"
        if "Cargo.toml" in names:
            return "cargo test"
        if "go.mod" in names:
            return "go test ./..."
        if "Makefile" in names:
            return "make test"
        return ""

    def _authorize_test_command(self, command: str) -> Tuple[bool, str]:
        """Apply the same shell policy as every other OffGrid command."""
        if self._policy_tools is None:
            self._policy_tools = ToolBox(
                self.workspace, self.config, approve=self.approve
            )
        return self._policy_tools.authorize(command)

    def _run_tests(self, command: str, requested: bool) -> TestRun:
        if not requested:
            return TestRun(
                command=command,
                reason="tests are disabled in training setup; enable them explicitly to run a command",
            )
        if not command:
            return TestRun(command="", reason="no test command was configured or detected")
        allowed, policy_reason = self._authorize_test_command(command)
        if not allowed:
            return TestRun(command=command, reason=policy_reason)
        try:
            seconds = max(
                1, min(int(self.training.test_timeout), MAX_TEST_TIMEOUT)
            )
        except (TypeError, ValueError, OverflowError):
            seconds = DEFAULT_TEST_TIMEOUT
        started = time.monotonic()
        output = _BoundedOutput()
        popen_options: Dict[str, Any] = {}
        if os.name == "posix":
            popen_options["start_new_session"] = True
        try:
            proc = subprocess.Popen(
                command,
                shell=True,
                cwd=str(self.root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                **popen_options,
            )
        except (OSError, ValueError) as exc:
            return TestRun(
                command=command,
                ran=False,
                reason=f"could not start test command: {exc}",
                duration=round(max(0.0, time.monotonic() - started), 3),
            )

        def drain() -> None:
            stream = proc.stdout
            if stream is None:
                return
            try:
                while True:
                    chunk = stream.read(TEST_READ_CHUNK)
                    if not chunk:
                        break
                    output.feed(chunk)
            except (OSError, ValueError):
                pass

        reader = threading.Thread(target=drain, name="training-test-output", daemon=True)
        reader.start()
        timed_out = False
        try:
            exit_code = proc.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop_test_process(proc)
            try:
                proc.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                pass
            exit_code = 124
        reader.join(timeout=5)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        captured = output.text()
        elapsed = round(max(0.0, time.monotonic() - started), 3)
        if timed_out:
            return TestRun(
                command=command,
                ran=True,
                ok=False,
                exit_code=124,
                reason=f"test command timed out after {seconds} second(s)",
                output=captured,
                failures=parse_test_failures(captured),
                duration=elapsed,
            )
        return TestRun(
            command=command,
            ran=True,
            ok=exit_code == 0,
            exit_code=exit_code,
            output=captured,
            failures=parse_test_failures(captured) if exit_code != 0 else [],
            duration=elapsed,
        )

    # -- the report ---------------------------------------------------------
    def diagnose(
        self,
        *,
        refresh: bool = False,
        run_tests: Optional[bool] = None,
    ) -> TrainingReport:
        checks: List[TrainingCheck] = []
        checks.append(
            _check(
                "workspace",
                "training",
                self.root.is_dir() and os.access(str(self.root), os.W_OK),
                f"{self.root}" if self.root.is_dir() else "workspace is missing",
                "choose a writable workspace with --workspace",
            )
        )
        if self.paths.state.exists() and self.paths.state.is_symlink():
            checks.append(
                _check(
                    "state",
                    "training",
                    False,
                    f"training state is a symlink: {self.paths.state}",
                    "replace it with a real private directory",
                )
            )
        else:
            state_mode = mode_of(self.paths.state) if self.paths.state.is_dir() else None
            exposed = state_mode is not None and bool(state_mode & 0o077)
            checks.append(
                _check(
                    "state",
                    "training",
                    not exposed,
                    f"{self.paths.state}" if self.paths.state.is_dir() else "not created yet",
                    "run training setup or chmod 700 the training state directory",
                    required=False,
                )
            )
        if self.paths.config.is_file():
            checks.append(
                _check(
                    "training-config",
                    "training",
                    True,
                    str(self.paths.config),
                )
            )
        else:
            checks.append(
                _check(
                    "training-config",
                    "training",
                    True,
                    "not set up yet; defaults are being used",
                    "run `offgrid training setup` to save a repeatable setup",
                    required=False,
                )
            )
        for warning in self.config_warnings:
            checks.append(
                _check(
                    "training-config-warning",
                    "training",
                    False,
                    warning,
                    "fix or recreate the training config",
                    required=False,
                )
            )

        software = self._software_info(run_tests)
        for target in software.targets:
            if target.error:
                checks.append(
                    _check(
                        f"software-target:{target.path}",
                        "software",
                        False,
                        target.error,
                        "fix the path in training setup",
                    )
                )
            else:
                detail = f"{target.files} source file(s)"
                if target.truncated:
                    detail += f"; capped at {self.training.max_files}"
                checks.append(
                    _check(
                        f"software-target:{target.path}",
                        "software",
                        True,
                        detail,
                        required=True,
                    )
                )
        if software.files == 0 and not any(item.error for item in software.targets):
            checks.append(
                _check(
                    "software-inventory",
                    "software",
                    True,
                    "no readable source files found yet",
                    required=False,
                )
            )
        else:
            checks.append(
                _check(
                    "software-inventory",
                    "software",
                    True,
                    f"{software.files} file(s), {len(software.languages)} language(s); "
                    f"manifests: {', '.join(software.manifests[:5]) or 'none'}",
                )
            )
        syntax_ok = not software.syntax_errors
        checks.append(
            _check(
                "python-syntax",
                "software",
                syntax_ok,
                (
                    f"{software.syntax_scanned} Python file(s) parsed"
                    if syntax_ok
                    else f"{len(software.syntax_errors)} syntax error(s); first: "
                    f"{software.syntax_errors[0]['path']}:{software.syntax_errors[0]['line']} "
                    f"{software.syntax_errors[0]['message']}"
                ),
                "fix the reported Python syntax before training",
                required=bool(software.syntax_errors),
                errors=software.syntax_errors[:5],
            )
        )
        if software.tests is not None:
            test = software.tests
            if test.ran:
                checks.append(
                    _check(
                        "software-tests",
                        "software",
                        bool(test.ok),
                        f"`{test.command}` exited {test.exit_code}",
                        "read the test output and fix the failure",
                        required=True,
                        exit_code=test.exit_code,
                    )
                )
            elif (run_tests if run_tests is not None else self.training.run_tests):
                checks.append(
                    _check(
                        "software-tests",
                        "software",
                        False,
                        test.reason,
                        "configure a test command or enable shell access",
                        required=True,
                        command=test.command,
                    )
                )
            else:
                checks.append(
                    _check(
                        "software-tests",
                        "software",
                        True,
                        test.reason,
                        "enable tests in training setup to execute them",
                        required=False,
                        command=test.command,
                    )
                )

        hardware = self._hardware_info(refresh)
        if not self.training.hardware:
            checks.append(
                _check(
                    "hardware",
                    "hardware",
                    True,
                    "hardware probing is disabled in training setup",
                    required=False,
                )
            )
        elif hardware.capability:
            capability = hardware.capability
            checks.append(
                _check(
                    "hardware",
                    "hardware",
                    True,
                    f"{capability.get('tier', 'unknown')} tier, "
                    f"{capability.get('cpu_count', '?')} cores, "
                    f"{capability.get('ram_gb', 0):g} GB RAM; "
                    f"recommended: {hardware.recommendation}",
                )
            )
            free = float(capability.get("disk_free_gb") or 0.0)
            if free <= 0:
                checks.append(
                    _check(
                        "disk",
                        "hardware",
                        True,
                        "free disk space could not be measured",
                        "check the workspace filesystem",
                        required=False,
                    )
                )
            else:
                checks.append(
                    _check(
                        "disk",
                        "hardware",
                        free >= 1.0,
                        f"{free:g} GB free",
                        "free space before the next training cycle",
                        required=True,
                    )
                )
        else:
            checks.append(
                _check(
                    "hardware",
                    "hardware",
                    False,
                    hardware.probe_error
                    or "hardware probe returned no capability data",
                    "run `offgrid hardware --refresh` and inspect the error",
                )
            )
        if hardware.devices_error:
            checks.append(
                _check(
                    "device-registry",
                    "hardware",
                    False,
                    hardware.devices_error,
                    "fix or move the device registry",
                    required=False,
                )
            )
        elif hardware.devices.get("enabled") is False:
            checks.append(
                _check(
                    "device-registry",
                    "hardware",
                    True,
                    "hardware probing is disabled",
                    required=False,
                )
            )
        else:
            devices = hardware.devices.get("devices") or []
            warnings = hardware.devices.get("warnings") or []
            checks.append(
                _check(
                    "device-registry",
                    "hardware",
                    not warnings,
                    (
                        f"{len(devices)} configured device(s), "
                        f"{sum(len(item.get('points') or []) for item in devices)} point(s)"
                        if devices
                        else "no device registry configured (optional)"
                    ),
                    "review the device registry warnings",
                    required=False,
                    warnings=list(warnings)[:8],
                )
            )

        model = self._model_info()
        model_enabled = bool(model.get("enabled"))
        checks.append(
            _check(
                "model-summary",
                "training",
                (not model_enabled) or bool(model.get("reachable")),
                str(model.get("detail") or "model unavailable"),
                "start a local model server and retry, or disable model summaries",
                required=False,
                endpoint=model.get("endpoint"),
                model=model.get("model"),
            )
        )

        checks.append(self._memory_check())
        return TrainingReport(
            id=_new_run_id(),
            timestamp=time.time(),
            config=self.training,
            checks=checks,
            software=software,
            hardware=hardware,
            model=model,
            config_warnings=list(self.config_warnings),
        )

    def _memory_check(self) -> TrainingCheck:
        if not getattr(self.config, "memory", True):
            return _check(
                "memory",
                "training",
                True,
                "memory and learned lessons are disabled in configuration",
                "enable memory if you want training lessons to persist",
                required=False,
            )
        path = self.root / str(getattr(self.config, "memory_dir", ".offgrid") or ".offgrid") / "memory.db"
        if not path.is_file():
            return _check(
                "memory",
                "training",
                True,
                "lesson store does not exist yet; a training run will create it",
                required=False,
                path=str(path),
            )
        try:
            memory = MemoryStore(path)
            stats = memory.stats()
            memory.close()
            return _check(
                "memory",
                "training",
                True,
                f"{stats.get('total', 0)} accepted, {stats.get('pending', 0)} pending lesson(s)",
                required=False,
                path=str(path),
            )
        except Exception as exc:  # noqa: BLE001 - report a broken learning store honestly
            return _check(
                "memory",
                "training",
                False,
                f"could not open the lesson store: {exc}",
                "repair or move the memory database, or disable training",
                required=True,
            )

    # -- turning evidence into lessons -------------------------------------
    def _deterministic_lessons(self, report: TrainingReport) -> List[Lesson]:
        out: List[Lesson] = []
        capability = report.hardware.capability
        if self.training.hardware and capability:
            languages = ", ".join(
                f"{name} {count}" for name, count in sorted(report.software.languages.items())[:4]
            )
            text = (
                f"Training hardware profile: {capability.get('os', '?')} "
                f"{capability.get('machine', '?')}, {capability.get('cpu_count', 0)} cores, "
                f"{float(capability.get('ram_gb') or 0):g} GB RAM, "
                f"{', '.join(capability.get('accelerators') or []) or 'no GPU'}; "
                f"tier {capability.get('tier', 'unknown')}. Recommended model: "
                f"{report.hardware.recommendation}."
            )
            if languages:
                text += f" Software mix: {languages}."
            out.append(
                Lesson(
                    text=_compact(text),
                    kind="fact",
                    confidence=0.9,
                    key="training:hardware",
                    source="training:diagnostics",
                )
            )
        for target in report.software.targets:
            if target.error:
                continue
            languages = ", ".join(
                f"{name} {count}" for name, count in sorted(target.languages.items())
            ) or "no recognised languages"
            text = (
                f"Training software target `{target.path}`: {target.files} file(s), "
                f"{languages}; manifests: {', '.join(target.manifests) or 'none'}."
            )
            if report.software.tests and report.software.tests.command:
                text += f" Test command: `{report.software.tests.command}`."
            out.append(
                Lesson(
                    text=_compact(text),
                    kind="repo",
                    confidence=0.9,
                    key=f"training:software:{target.path}",
                    source="training:diagnostics",
                )
            )
        if report.software.syntax_errors:
            first = report.software.syntax_errors[0]
            text = (
                f"Training found {len(report.software.syntax_errors)} Python syntax "
                f"error(s); first at {first.get('path')}:{first.get('line')} "
                f"({first.get('message')})."
            )
            out.append(
                Lesson(
                    text=_compact(text),
                    kind="warning",
                    confidence=0.95,
                    key="training:python-syntax",
                    source="training:diagnostics",
                )
            )
        tests = report.software.tests
        if tests is not None and tests.ran:
            text = (
                f"Training test command `{tests.command}` "
                f"{'passed' if tests.ok else 'failed'} with exit {tests.exit_code}."
            )
            out.append(
                Lesson(
                    text=_compact(text),
                    kind="repo" if tests.ok else "warning",
                    confidence=0.9,
                    key="training:tests",
                    source="training:diagnostics",
                    verify_command=tests.command,
                    verify_output=tests.output,
                )
            )
        elif tests is not None and self.training.run_tests and not tests.ran:
            out.append(
                Lesson(
                    text=_compact(
                        f"Training could not run tests: {tests.reason}. "
                        f"Command: `{tests.command or '(none detected)'}`."
                    ),
                    kind="warning",
                    confidence=0.85,
                    key="training:tests-skipped",
                    source="training:diagnostics",
                )
            )
        covered = set()
        if report.software.syntax_errors:
            covered.add("python-syntax")
        if tests is not None and (tests.ran or self.training.run_tests):
            covered.add("software-tests")
        for check in report.failed:
            if check.name in covered:
                continue
            text = f"Training diagnostic `{check.name}` failed: {check.detail}."
            if check.fix:
                text += f" Fix: {check.fix}."
            out.append(
                Lesson(
                    text=_compact(text),
                    kind="warning",
                    confidence=0.95,
                    key=f"training:check:{check.name}",
                    source="training:diagnostics",
                )
            )
        devices = report.hardware.devices.get("devices") or []
        if devices:
            out.append(
                Lesson(
                    text=_compact(
                        f"Training hardware registry has {len(devices)} device(s) and "
                        f"{sum(len(item.get('points') or []) for item in devices)} point(s); "
                        f"policy {report.hardware.devices.get('policy', 'unknown')}."
                    ),
                    kind="fact",
                    confidence=0.9,
                    key="training:devices",
                    source="training:diagnostics",
                )
            )
        return out

    def _reflective_lessons(self, report: TrainingReport) -> Tuple[List[Lesson], str]:
        if not self.training.model_summary:
            return [], "model summaries are disabled"
        if not getattr(self.config, "memory", True):
            return [], "memory is disabled"
        provider = self._get_provider()
        if provider is None:
            return [], self._provider_detail or "no local model provider is available"

        checks = [
            {
                "name": check.name,
                "ok": check.ok,
                "detail": check.detail,
                "fix": check.fix,
            }
            for check in report.checks
        ]
        facts = (
            "TRAINING DIAGNOSTICS\n"
            + json.dumps(
                {
                    "hardware": report.hardware.capability,
                    "software": {
                        "files": report.software.files,
                        "languages": report.software.languages,
                        "targets": [
                            {
                                "path": target.path,
                                "files": target.files,
                                "manifests": target.manifests,
                            }
                            for target in report.software.targets
                        ],
                        "test": (
                            {
                                "command": report.software.tests.command,
                                "ran": report.software.tests.ran,
                                "ok": report.software.tests.ok,
                                "exit_code": report.software.tests.exit_code,
                                "reason": report.software.tests.reason,
                            }
                            if report.software.tests
                            else None
                        ),
                        "syntax_errors": report.software.syntax_errors[:5],
                    },
                    "checks": checks,
                },
                ensure_ascii=False,
            )[:9000]
            + "\n\nOnly state a durable lesson that is supported by the diagnostics "
            "above. Do not invent commands, versions, files or hardware. Return JSON "
            'of the form {"lessons": [{"text": "...", "kind": "fact|lesson|warning", '
            '"confidence": 0.5}]}. At most three lessons; return an empty list if the '
            "evidence does not support one."
        )
        spec = get_agent("archivist")
        primary = primary_block(
            getattr(self.config, "principal", ""),
            getattr(self.config, "household", ()),
            getattr(self.config, "caretaker", ""),
            getattr(self.config, "caretaker_household", ()),
        )
        try:
            completion = provider.chat(
                [Message("system", spec.system(primary)), Message("user", facts)],
                temperature=0.1,
                max_tokens=500,
            )
        except (ProviderError, OSError) as exc:
            return [], f"model summary failed: {exc}"
        except Exception as exc:  # noqa: BLE001 - a broken model must not lose diagnostics
            return [], f"model summary failed: {type(exc).__name__}: {exc}"
        data = Retrospective._extract_json(getattr(completion, "text", "") or "")
        if not data or not isinstance(data.get("lessons"), list):
            return [], "model returned no usable lessons JSON"
        out: List[Lesson] = []
        for raw in data["lessons"][:3]:
            if isinstance(raw, str):
                text, kind, confidence = raw, "lesson", 0.5
            elif isinstance(raw, dict):
                text = str(raw.get("text") or "")
                kind = str(raw.get("kind") or "lesson")
                try:
                    confidence = float(raw.get("confidence", 0.5))
                except (TypeError, ValueError):
                    confidence = 0.5
            else:
                continue
            text = _compact(text)
            if len(text) < 12 or Retrospective._is_noise(text):
                continue
            if kind not in ("fact", "lesson", "warning", "correction"):
                kind = "lesson"
            out.append(
                Lesson(
                    text=text,
                    kind=kind,
                    confidence=max(0.3, min(0.7, confidence)),
                    source="training:model",
                )
            )
        return out, ""

    def learn(
        self,
        report: TrainingReport,
        *,
        accept_diagnostics: Optional[bool] = None,
    ) -> Tuple[List[Dict[str, Any]], str]:
        if not getattr(self.config, "memory", True):
            return [], "memory is disabled; no lessons were stored"
        lessons = self._deterministic_lessons(report)
        reflective, skipped = self._reflective_lessons(report)
        lessons.extend(reflective)
        if not lessons:
            return [], skipped
        accept = (
            self.training.accept_diagnostics
            if accept_diagnostics is None
            else bool(accept_diagnostics)
        )
        path = self.root / str(getattr(self.config, "memory_dir", ".offgrid") or ".offgrid") / "memory.db"
        stored: List[Dict[str, Any]] = []
        try:
            memory = MemoryStore(path)
        except Exception as exc:  # noqa: BLE001 - report, never crash the training cycle
            return [], f"could not open the lesson store: {exc}"
        try:
            for lesson in lessons:
                # Model-generated lessons always wait for a human. Measured
                # diagnostic facts may be accepted only when the user explicitly
                # opted into that in setup or on the command line.
                status = (
                    "accepted"
                    if accept and lesson.source == "training:diagnostics"
                    else "pending"
                )
                new_id = memory.remember(
                    lesson.text,
                    kind=lesson.kind,
                    source=lesson.source,
                    confidence=lesson.confidence,
                    key=lesson.key,
                    status=status,
                    verify_command=lesson.verify_command,
                    verify_output=lesson.verify_output,
                )
                existing = memory.get_by_key(lesson.key) if lesson.key else None
                if new_id is not None:
                    lesson.id = new_id
                elif existing is not None:
                    lesson.id = existing.id
                    status = existing.status
                else:
                    # A duplicate without a stable key merged into an existing row;
                    # it is already represented there, so there is nothing new to show.
                    continue
                stored.append(
                    {
                        "id": lesson.id,
                        "text": lesson.text,
                        "kind": lesson.kind,
                        "confidence": lesson.confidence,
                        "source": lesson.source,
                        "status": status,
                        "verify_command": lesson.verify_command,
                        "verify_output": _clip_output(lesson.verify_output, 1000),
                    }
                )
        except Exception as exc:  # noqa: BLE001 - keep the diagnostic report
            skipped = (
                (skipped + "; ") if skipped else ""
            ) + f"could not store all lessons: {type(exc).__name__}: {exc}"
        finally:
            try:
                memory.close()
            except Exception:  # noqa: BLE001 - closing must not lose the report
                pass
        return stored, skipped

    # -- persistence and status --------------------------------------------
    def save_report(self, report: TrainingReport) -> Path:
        """Persist a report, its history row, and retention changes atomically."""
        current_thread = threading.get_ident()
        if self._run_lock is not None and self._run_lock_thread == current_thread:
            return self._save_report_locked(report)
        lock = TrainingLock(self.paths.lock)
        lock.acquire("training report")
        self._run_lock = lock
        self._run_lock_thread = current_thread
        try:
            return self._save_report_locked(report)
        finally:
            self._run_lock_thread = 0
            self._run_lock = None
            lock.release()

    def _save_report_locked(self, report: TrainingReport) -> Path:
        ensure_private_dir(self.paths.runs)
        path = self.paths.runs / (report.id + ".json")
        report.pruned_reports = 0
        write_private_text(
            path,
            json.dumps(report.as_dict(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        )
        row = _report_row(report.as_dict(), path)
        rows = self._read_history()
        if rows is None:
            rows = self._scan_history()
        rows = [row] + [item for item in rows if item.get("id") != row["id"]]
        self._write_history(rows)
        report.pruned_reports = self._prune_reports()
        if report.pruned_reports:
            # Keep the saved report honest about the retention action it caused.
            write_private_text(
                path,
                json.dumps(
                    report.as_dict(), indent=2, sort_keys=True, ensure_ascii=False
                )
                + "\n",
            )
        return path

    def _read_history(self) -> Optional[List[Dict[str, Any]]]:
        try:
            data = _read_bounded_json(self.paths.history, HISTORY_MAX_BYTES)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("reports"), list):
            return None
        return [
            item
            for item in data["reports"]
            if isinstance(item, dict) and item.get("id")
        ]

    def _write_history(self, rows: List[Dict[str, Any]]) -> None:
        ensure_private_dir(self.paths.state)
        write_private_text(
            self.paths.history,
            json.dumps({"version": 1, "reports": rows}, indent=2, sort_keys=True)
            + "\n",
        )

    def _report_files(self) -> Iterable[Path]:
        """Report files in the private runs directory, excluding symlinks."""
        if not self.paths.runs.is_dir():
            return
        for path in sorted(self.paths.runs.glob("*.json")):
            if path.is_symlink() or not path.is_file():
                continue
            yield path

    def _valid_report_id(self, row: Dict[str, Any]) -> str:
        """Return a canonical report id only while its report file exists."""
        raw_id = str(row.get("id") or "").strip()
        ident = Path(raw_id).name
        if not raw_id or raw_id != ident or ident in (".", ".."):
            return ""
        path = self.paths.runs / (ident + ".json")
        if path.is_symlink() or not path.is_file():
            return ""
        return ident

    def _scan_history(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for path in self._report_files():
            try:
                data = _read_bounded_json(path, REPORT_MAX_BYTES)
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                rows.append(_report_row(data, path))
        rows.sort(
            key=lambda item: _report_timestamp(item.get("timestamp")),
            reverse=True,
        )
        return rows

    def _prune_reports(self) -> int:
        try:
            keep = max(
                1, min(int(self.training.keep_reports), MAX_KEEP_REPORTS)
            )
        except (TypeError, ValueError, OverflowError):
            keep = DEFAULT_KEEP_REPORTS
        reports: List[Tuple[float, Path]] = []
        for path in self._report_files():
            try:
                reports.append((path.stat().st_mtime, path))
            except OSError:
                continue
        reports.sort(key=lambda item: (item[0], item[1].stem), reverse=True)
        removed = 0
        for _, path in reports[keep:]:
            try:
                path.unlink()
                removed += 1
            except OSError:
                continue
        rows = self._read_history()
        if rows is not None:
            existing, _ = self._reconcile_history(rows)
            if len(existing) > keep:
                existing = existing[:keep]
            if existing != rows:
                self._write_history(existing)
        return removed

    def run_once(
        self,
        *,
        learn: bool = True,
        refresh: bool = False,
        run_tests: Optional[bool] = None,
        accept_diagnostics: Optional[bool] = None,
    ) -> TrainingReport:
        """Run one complete cycle while holding the workspace training lock.

        The lock covers diagnostics, learning, report persistence, pruning,
        and history updates so a CLI, Studio, or scheduled process cannot
        interleave those writes with another cycle.
        """
        current_thread = threading.get_ident()
        lock = TrainingLock(self.paths.lock)
        lock.acquire("training run")
        self._run_lock = lock
        self._run_lock_thread = current_thread
        try:
            # Read the previous report while the lock is held so the comparison
            # is against the run that finished immediately before this one.
            previous = self.last_report()
            report = self.diagnose(refresh=refresh, run_tests=run_tests)
            if learn:
                try:
                    report.lessons, report.lesson_skipped = self.learn(
                        report, accept_diagnostics=accept_diagnostics
                    )
                except Exception as exc:  # noqa: BLE001 - diagnostics still get a report
                    report.lesson_skipped = (
                        f"learning failed: {type(exc).__name__}: {exc}"
                    )
                # The pre-learning check described the store before this cycle
                # wrote to it.  Refresh that one check so the saved report
                # reflects the real final counts.
                for index, check in enumerate(report.checks):
                    if check.name == "memory":
                        report.checks[index] = self._memory_check()
                        break
            report.comparison = compare_training_reports(previous, report)
            healthy = self.last_healthy_report()
            if healthy and (
                not previous or healthy.get("id") != previous.get("id")
            ):
                report.healthy_baseline = compare_training_reports(healthy, report)
            self.save_report(report)
            return report
        finally:
            self._run_lock_thread = 0
            self._run_lock = None
            lock.release()

    def _reconcile_history(
        self, rows: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Drop rows without report files and add reports created outside a run."""
        indexed: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            ident = self._valid_report_id(row)
            if not ident or ident in indexed:
                continue
            current = dict(row)
            current["id"] = ident
            indexed[ident] = current

        for path in self._report_files():
            ident = path.stem
            if ident in indexed:
                continue
            try:
                data = _read_bounded_json(path, REPORT_MAX_BYTES)
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                indexed[ident] = _report_row(data, path)

        result = sorted(
            indexed.values(),
            key=lambda item: (
                _report_timestamp(item.get("timestamp")),
                str(item.get("id") or ""),
            ),
            reverse=True,
        )
        return result, result != rows

    def history(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self._read_history()
        changed = False
        if rows is None:
            rows = self._scan_history()
            changed = self.paths.runs.is_dir()
        else:
            rows, changed = self._reconcile_history(rows)
            changed = changed and self.paths.state.is_dir()
        if changed:
            self._write_history_if_idle(rows)
        return rows[: max(1, int(limit))]

    def _write_history_if_idle(self, rows: List[Dict[str, Any]]) -> None:
        """Repair the index only when no other process is training.

        A running cycle owns the lock throughout its report/prune/history
        sequence.  Status and history reads are still useful during that time,
        but they must not repair the index behind the writer's back; the next
        idle read or cycle will repair it.
        """
        current_thread = threading.get_ident()
        if self._run_lock is not None and self._run_lock_thread == current_thread:
            self._write_history(rows)
            return
        lock = TrainingLock(self.paths.lock)
        try:
            lock.acquire("history repair")
        except TrainingBusy:
            return
        try:
            self._write_history(rows)
        finally:
            lock.release()

    def last_report(self) -> Optional[Dict[str, Any]]:
        rows = self.history(limit=1)
        if not rows:
            return None
        name = self._valid_report_id(rows[0])
        if not name:
            return None
        try:
            path = self.paths.runs / (name + ".json")
            data = _read_bounded_json(path, REPORT_MAX_BYTES)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        data["id"] = name
        return data

    def last_healthy_report(self) -> Optional[Dict[str, Any]]:
        """Return the newest saved report whose required checks passed."""
        for row in self.history(limit=MAX_KEEP_REPORTS):
            if row.get("healthy") is not True:
                continue
            name = self._valid_report_id(row)
            if not name:
                continue
            try:
                path = self.paths.runs / (name + ".json")
                data = _read_bounded_json(path, REPORT_MAX_BYTES)
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict) or data.get("healthy") is not True:
                continue
            data["id"] = name
            return data
        return None

    def _memory_stats(self) -> Dict[str, Any]:
        if not getattr(self.config, "memory", True):
            return {"total": 0, "pending": 0, "path": ""}
        path = self.root / str(getattr(self.config, "memory_dir", ".offgrid") or ".offgrid") / "memory.db"
        if not path.is_file():
            return {"total": 0, "pending": 0, "path": str(path)}
        try:
            memory = MemoryStore(path)
            try:
                return memory.stats()
            finally:
                memory.close()
        except Exception as exc:  # noqa: BLE001 - status must remain readable
            return {"total": 0, "pending": 0, "path": str(path), "error": str(exc)}

    def status(self) -> Dict[str, Any]:
        last = self.last_report()
        last_checks = last.get("checks") if last else None
        if not isinstance(last_checks, list):
            last_checks = []
        lock_status = training_lock_status(self.paths.lock)
        return {
            "running": bool(lock_status.get("running")),
            "lock": lock_status,
            "config_path": str(self.paths.config),
            "config_ready": self.paths.config.is_file(),
            "config": self.training.as_dict(),
            "config_warnings": list(self.config_warnings),
            "reports": str(self.paths.runs),
            "last_report": (
                {
                    "id": last.get("id"),
                    "timestamp": last.get("timestamp"),
                    "healthy": last.get("healthy"),
                    "failed": [
                        str(item.get("name"))
                        for item in last_checks
                        if isinstance(item, dict)
                        and not item.get("ok")
                        and item.get("required", True)
                    ],
                }
                if last
                else None
            ),
            "memory": self._memory_stats(),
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
        }


__all__ = [
    "CONFIG_FILE",
    "RUN_LOCK_FILE",
    "RUNS_DIR",
    "SCAN_CACHE_FILE",
    "TrainingBusy",
    "TrainingCheck",
    "TrainingConfig",
    "TrainingError",
    "TrainingLock",
    "TrainingPaths",
    "TrainingReport",
    "TrainingSuite",
    "compare_training_reports",
    "load_training_config",
    "parse_test_failures",
    "normalize_training_paths",
    "resolve_training_target",
    "save_training_config",
    "training_lock_status",
    "training_paths",
]
