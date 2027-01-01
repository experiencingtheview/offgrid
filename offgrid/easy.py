"""Friendly first-run setup for people who have never used a terminal.

The normal Studio command assumes that Python and a local model server already
exist.  That is a reasonable assumption for a developer and a terrible one for
someone who just downloaded OffGrid to try it.  This module is the front door
used by the double-click launchers:

* it runs a tiny local web page, so there is no prompt to answer in a console;
* it finds an existing Ollama / LM Studio / llama.cpp server when there is one;
* otherwise, with one click, it downloads a small llama.cpp engine and a
  starter Qwen model into this OffGrid folder, verifies the model checksum, and
  starts them;
* it offers a tiny 0.5B starter or the 3B model, accepts an existing local
  endpoint, and can prepare Studio without downloading a model at all;
* when a model answers it opens Studio, the actual chat interface.

Nothing is installed system-wide.  Nothing is sent anywhere except the two
downloads the user explicitly starts.  The model and runtime stay in the
OffGrid folder, next to the launchers.
"""

from __future__ import annotations

import atexit
import errno
import json
import os
import re
import signal
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse, urlsplit, urlunsplit

if os.name == "nt":
    import msvcrt
else:
    import fcntl

from . import __version__, hardware, language_packs, preflight, replacement
from .companion_apps import ChecklistError, ChecklistStore
from .config import Config
from .downloads import DownloadError, download as download_asset, sha256_file
from .fullbundle import (
    MODELS,
    RUNTIME_FINGERPRINT_NAME,
    RUNTIME_FINGERPRINT_SCHEMA,
    platform_key,
    resolve_model,
    extract,
    flatten_binary_dir,
    write_runtime_fingerprint,
)
from .http_servers import OffGridHTTPServer
from .providers import discover, local_http_opener
from .studio import StudioRunner, StudioServer
from .workspace import Workspace

WEB_DIR = Path(__file__).resolve().parent / "web"
STARTER_MODEL = "0.5b"
DEFAULT_PORT = 8099
ENGINE_FREE_BYTES = 1024 ** 3
RUNTIME_HEALTH_TIMEOUT_SECONDS = 15.0
MODEL_CONTEXT_DEFAULT = 8192
MODEL_CONTEXT_DISK_BACKED = 2048
DISK_BACKED_RAM_FRACTION = 0.75
MODEL_CHOICES: Dict[str, Dict[str, Any]] = {
    "0.5b": {
        "label": "Qwen2.5-Coder 0.5B",
        "size": "about 0.4 GB",
        "required_bytes": 1024 ** 3,
        "note": "fastest download; good for trying OffGrid and quick questions",
    },
    "3b": {
        "label": "Qwen2.5-Coder 3B",
        "size": "about 2 GB",
        "required_bytes": 3 * 1024 ** 3,
        "note": "better at multi-file code changes; needs more time and disk",
    },
}
MODEL_LABEL = str(MODEL_CHOICES[STARTER_MODEL]["label"])
TERMUX_ENGINE_HINT = (
    "Android needs the llama.cpp package from Termux. In Termux run "
    "`pkg install python llama-cpp`, then open OffGrid again. OffGrid does "
    "not download the desktop Linux engine because Android cannot run it."
)
UA = f"offgrid-easy/{__version__}"


def _is_android_termux() -> bool:
    """Return True when running inside Termux on Android.

    Termux is the supported Android environment: it provides a Bionic Python
    and its own llama.cpp package. Desktop Linux builds are not interchangeable
    because they are linked against glibc.
    """
    return bool(os.environ.get("TERMUX_VERSION")) or "com.termux" in os.environ.get(
        "PREFIX", ""
    )


def _termux_llama_server() -> Optional[Path]:
    """Return Termux's installed llama-server, if there is one."""
    if not _is_android_termux():
        return None
    found = shutil.which("llama-server")
    return Path(found).resolve() if found else None


def _open_browser(url: str) -> None:
    """Open *url*, using Termux's URL helper when it is installed."""
    if _is_android_termux():
        opener = shutil.which("termux-open-url")
        if opener:
            try:
                subprocess.Popen(
                    [opener, url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except OSError:
                pass
    try:
        webbrowser.open(url)
    except Exception:
        pass


# Stable llama.cpp release used for the first run. These are the official
# ggml-org CPU builds, pinned so setup does not depend on the GitHub API (which
# rate-limits anonymous users) or on a build that a still-supported older
# Linux cannot load. b9000 needs glibc 2.34, so Ubuntu 22.04 works.
_PINNED_LLAMA_TAG = "b9000"
_PINNED_LLAMA_ASSETS = {
    ("linux", "x64"): "llama-b9000-bin-ubuntu-x64.tar.gz",
    ("linux", "arm64"): "llama-b9000-bin-ubuntu-arm64.tar.gz",
    ("darwin", "arm64"): "llama-b9000-bin-macos-arm64.tar.gz",
    ("darwin", "x64"): "llama-b9000-bin-macos-x64.tar.gz",
    ("windows", "x64"): "llama-b9000-bin-win-cpu-x64.zip",
    ("windows", "arm64"): "llama-b9000-bin-win-cpu-arm64.zip",
}
PINNED_LLAMA = {
    key: (
        "https://github.com/ggml-org/llama.cpp/releases/download/"
        f"{_PINNED_LLAMA_TAG}/{name}",
        name,
    )
    for key, name in _PINNED_LLAMA_ASSETS.items()
}
# SHA-256 digests for the immutable b9000 assets above.  Setup refuses to
# install an engine when its platform has no pinned digest.
PINNED_LLAMA_SHA256 = {
    ("linux", "x64"): "4cd8ffbb0425c49c50b56ff6b3d0a9add9ad1ae469611b9edd038e20d6cdab36",
    ("linux", "arm64"): "575bc6c6d7171475846b96476470612d1158870506fb52fd11cf0d9cceb511b4",
    ("darwin", "arm64"): "e4531e819dd9fe4add199db998df55cf8bd20e18a67cbd1449b49409dc01c642",
    ("darwin", "x64"): "82b81368266b6290509c221484df073624c5325239d6f375d60589fa760519bc",
    ("windows", "x64"): "8294e287933d3212aa93a32e1ceb800722bede14d9692d405679d4ba77cf05db",
    ("windows", "arm64"): "bdb73edd8b05b9d5a0ba860e98e312f5c8aa591300a851b6c2d7359a139536f3",
}


class EasyError(Exception):
    """A setup step failed in a way the browser can explain."""


def _human_bytes(value: int) -> str:
    size = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def _model_size_bytes(model: Path) -> int:
    """Return the size of a GGUF, including every shard when it is split."""
    try:
        size = model.stat().st_size
    except OSError:
        return 0
    match = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", model.name, re.IGNORECASE)
    if not match:
        return size
    prefix = model.name[: match.start()]
    pattern = f"{prefix}-*-of-{match.group(2)}.gguf"
    try:
        shards = [
            path for path in model.parent.glob(pattern) if path.is_file()
        ]
    except OSError:
        return size
    total = 0
    for shard in shards:
        try:
            total += shard.stat().st_size
        except OSError:
            continue
    return total or size


INSTALL_LOCK_NAME = ".offgrid-install.lock"


class InstallLock:
    """An advisory lock shared by every setup process using this app folder."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._fd: Optional[int] = None
        self._lock_kind = ""

    @property
    def held(self) -> bool:
        return self._fd is not None

    def acquire(self) -> bool:
        """Try to take the lock without waiting; return False when held."""
        if self._fd is not None:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(
                str(self.path),
                os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0),
                0o600,
            )
        except OSError as exc:
            raise EasyError(
                f"Setup could not create its install lock at {self.path}: {exc}"
            ) from exc
        try:
            if os.name == "nt":
                # Windows byte-range locks need a byte to lock, and the first
                # process to create the file may leave it empty.
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                self._lock_kind = "msvcrt"
            else:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._lock_kind = "flock"
                except OSError as exc:
                    # Android's shared storage and some FUSE mounts do not
                    # implement flock. POSIX record locks (lockf) do work
                    # there, so use them instead of reporting a false
                    # "already running" setup.
                    unsupported = {
                        getattr(errno, name)
                        for name in ("ENOSYS", "EOPNOTSUPP", "ENOTSUP", "EINVAL")
                        if hasattr(errno, name)
                    }
                    if exc.errno not in unsupported:
                        raise
                    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._lock_kind = "lockf"
        except OSError:
            try:
                os.close(fd)
            except OSError:
                pass
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        fd = self._fd
        self._fd = None
        if fd is None:
            return
        try:
            if os.name == "nt":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            elif self._lock_kind == "lockf":
                fcntl.lockf(fd, fcntl.LOCK_UN)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        self._lock_kind = ""
        try:
            os.close(fd)
        except OSError:
            pass


def install_lock_path(app_root: Path) -> Path:
    """Return the shared setup and runtime lock path for *app_root*.

    The lock sits beside the app folder on desktop systems so a combined
    update can replace the app directory while holding it; Windows refuses to
    rename a directory that contains an open lock file.  Termux keeps the lock
    in private home storage because its shared storage may not support locks.
    """
    root = Path(app_root)
    if _is_android_termux():
        # /sdcard is a FUSE view; file locks may be unavailable there.
        # Keep the lock beside Termux's private state instead.
        return Path.home() / ".offgrid" / INSTALL_LOCK_NAME
    try:
        resolved = root.expanduser().resolve()
    except (OSError, RuntimeError):
        resolved = root.expanduser()
    return resolved.parent / f".{resolved.name}{INSTALL_LOCK_NAME}"


def _free_port(preferred: int) -> int:
    """Return a localhost port, preferring the friendly default."""
    for candidate in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", candidate))
                return int(sock.getsockname()[1])
            except OSError:
                continue
    raise EasyError("cannot find a free local port")


def _probe(endpoint: str, timeout: float = 2.0) -> Tuple[bool, str]:
    """Check one OpenAI-compatible endpoint without raising at the UI."""
    url = endpoint.rstrip("/") + "/models"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": UA})
        with local_http_opener().open(request, timeout=timeout) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return False, ""
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return False, ""
    entries = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(entries, list):
        names = [str(item.get("id")) for item in entries if isinstance(item, dict) and item.get("id")]
        if names:
            return True, names[0]
    return False, ""


def _normalize_endpoint(value: str) -> str:
    """Accept an address typed by a person and keep it on this computer."""
    candidate = str(value or "").strip()
    if not candidate:
        raise EasyError(
            "Enter the address of your local model server, such as "
            "127.0.0.1:11434/v1."
        )
    if "://" not in candidate:
        candidate = "http://" + candidate
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as exc:
        raise EasyError(
            "That server address is not valid. Include the port, for example "
            "127.0.0.1:11434/v1."
        ) from exc
    if parsed.scheme not in ("http", "https"):
        raise EasyError("Use an http:// or https:// address for the local model server.")
    if parsed.query or parsed.fragment:
        raise EasyError("Remove the query or fragment from the server address.")
    if parsed.username or parsed.password:
        raise EasyError("Remove the username and password from the server address.")
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise EasyError(
            "OffGrid only connects to a model server on this computer. "
            "Use 127.0.0.1, localhost, or ::1."
        )
    if port is not None and not (1 <= port <= 65535):
        raise EasyError("That server port is not valid.")
    path = parsed.path.rstrip("/")
    if not path:
        path = "/v1"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))

class EasyController:
    """State and one-click installation for the setup page."""

    def __init__(
        self,
        config: Config,
        workspace_root: Path,
        *,
        allow_disk_model: bool = False,
    ) -> None:
        self.config = config
        self.allow_disk_model = bool(allow_disk_model)
        self.workspace_root = Path(workspace_root).expanduser().resolve()
        self.app_root = self._find_app_root()
        self._lock = threading.RLock()
        self._install_lock = threading.Lock()
        self._install_lock_guard: Optional[InstallLock] = None
        self._studio_server: Optional[StudioServer] = None
        self._studio_thread: Optional[threading.Thread] = None
        self._child: Optional[subprocess.Popen[Any]] = None
        self._endpoint = ""
        self._model_name = ""
        self._ready = False
        self._stage = "checking"
        self._message = "Checking this computer..."
        self._done = 0
        self._total = 0
        self._error = ""
        self._source = ""
        self._server_url = ""
        self._studio_url = ""
        self._preflight: Optional[preflight.PreflightReport] = None
        self._selected_model = STARTER_MODEL
        self._deferred = False
        self._disk_backed = False
        self._model_file_bytes = 0
        self._model_context = MODEL_CONTEXT_DEFAULT
        self._disk_warning = ""
        self._runtime_cleanup_pending = False

    # -- paths -----------------------------------------------------------
    def _find_app_root(self) -> Path:
        """Use the unpacked OffGrid folder when it is writable.

        A wheel install has no writable launcher folder, so it stores the
        runtime and model under the user's home instead.  Both choices are
        local and are shown in the setup page.
        """
        candidate = Path(__file__).resolve().parent.parent
        if (candidate / "OffGrid.sh").is_file() and os.access(candidate, os.W_OK):
            return candidate
        return Path.home() / ".offgrid" / "easy"

    @property
    def models_dir(self) -> Path:
        return self.app_root / "models"

    @property
    def runtime_dir(self) -> Path:
        return self.app_root / "runtime" / "llama"

    @property
    def downloads_dir(self) -> Path:
        return self.app_root / ".downloads"

    @property
    def _install_file_lock(self) -> InstallLock:
        if self._install_lock_guard is None:
            self._install_lock_guard = InstallLock(
                install_lock_path(self.app_root)
            )
        return self._install_lock_guard

    def _model_path(self) -> Optional[Path]:
        try:
            files = sorted(self.models_dir.glob("*.gguf"))
        except OSError:
            return None
        return files[0] if files else None

    def _llama_binary(self) -> Optional[Path]:
        if _is_android_termux():
            # Never fall back to a copied desktop runtime on Android: those
            # binaries are linked against glibc and fail under Bionic.
            return _termux_llama_server()
        names = ("llama-server.exe", "llama-server")
        for name in names:
            direct = self.runtime_dir / name
            if direct.is_file() and self._runtime_fingerprint_ok(direct):
                return direct
        try:
            for name in names:
                for found in self.runtime_dir.rglob(name):
                    if found.is_file() and self._runtime_fingerprint_ok(found):
                        return found
        except OSError:
            pass
        return None

    def _runtime_fingerprint_ok(
        self, binary: Path, directory: Optional[Path] = None
    ) -> bool:
        """Check that *binary* belongs to the complete runtime in *directory*."""
        os_name, arch = platform_key()
        root = Path(directory) if directory is not None else self.runtime_dir
        try:
            payload = json.loads(
                (root / RUNTIME_FINGERPRINT_NAME).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return False
        if not isinstance(payload, dict):
            return False
        if payload.get("schema") != RUNTIME_FINGERPRINT_SCHEMA:
            return False
        if payload.get("platform") != f"{os_name}-{arch}":
            return False
        if not isinstance(payload.get("version"), str) or not payload["version"]:
            return False
        if not isinstance(payload.get("archive_sha256"), str):
            return False
        try:
            return payload.get("binary_sha256") == sha256_file(binary)
        except OSError:
            return False

    def _runtime_health_ok(self, binary: Path) -> bool:
        """Run a short, read-only engine startup check before committing it."""
        command = [str(binary), "--version"]
        kwargs: Dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "stdin": subprocess.DEVNULL,
            "timeout": RUNTIME_HEALTH_TIMEOUT_SECONDS,
            "check": False,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(command, **kwargs)
        except (OSError, subprocess.SubprocessError, ValueError):
            return False
        return completed.returncode == 0

    @staticmethod
    def _remove_runtime_tree(path: Path) -> bool:
        """Remove a runtime tree or link without following links; report success."""
        return replacement.remove_tree(path)

    def _cleanup_pending_runtime_backup(self) -> bool:
        """Finish cleanup left by an update whose verified engine is in place."""
        wanted = self.runtime_dir
        backup = wanted.with_name(wanted.name + ".old")
        if (
            not wanted.is_dir()
            or wanted.is_symlink()
            or not backup.is_dir()
            or backup.is_symlink()
        ):
            return False
        binary = self._llama_binary()
        if binary is None or not self._runtime_health_ok(binary):
            return False
        if not self._remove_runtime_tree(backup):
            self._runtime_cleanup_pending = True
            return False
        self._runtime_cleanup_pending = False
        resolved = PINNED_LLAMA.get(platform_key())
        if resolved:
            try:
                (self.downloads_dir / resolved[1]).unlink()
            except OSError:
                pass
        return True

    def _write_runtime_fingerprint(
        self, binary: Path, directory: Optional[Path] = None
    ) -> None:
        os_name, arch = platform_key()
        expected = PINNED_LLAMA_SHA256.get((os_name, arch), "")
        if not expected:
            raise EasyError(
                "The AI engine for this computer has no pinned checksum, so its "
                "runtime fingerprint cannot be recorded."
            )
        try:
            write_runtime_fingerprint(
                directory or self.runtime_dir,
                binary,
                platform=f"{os_name}-{arch}",
                version=_PINNED_LLAMA_TAG,
                archive_sha256=expected,
            )
        except OSError as exc:
            raise EasyError(
                "The AI engine was installed, but its runtime fingerprint could "
                f"not be recorded: {exc}"
            ) from exc

    # -- public state ----------------------------------------------------
    def status(self) -> Dict[str, Any]:
        with self._lock:
            percent = int(self._done * 100 / self._total) if self._total else 0
            choice = MODEL_CHOICES.get(self._selected_model, MODEL_CHOICES[STARTER_MODEL])
            models = []
            for key, spec in MODEL_CHOICES.items():
                models.append(
                    {
                        "key": key,
                        "label": spec["label"],
                        "size": spec["size"],
                        "note": spec["note"],
                        "selected": key == self._selected_model,
                    }
                )
            return {
                "ready": self._ready,
                "android": _is_android_termux(),
                "stage": self._stage,
                "message": self._message,
                "error": self._error,
                "source": self._source,
                "server_url": self._server_url,
                "studio_url": self._studio_url,
                "workspace": str(self.workspace_root),
                "app_folder": str(self.app_root),
                "model": choice["label"],
                "model_key": self._selected_model,
                "model_size": choice["size"],
                "disk_backed": self._disk_backed,
                "model_file_bytes": self._model_file_bytes,
                "model_context": self._model_context,
                "disk_warning": self._disk_warning,
                "deferred": self._deferred,
                "models": models,
                "language_packs": self.language_packs_status(),
                "preflight": self._preflight.as_dict() if self._preflight else None,
                "progress": {
                    "done": self._done,
                    "total": self._total,
                    "percent": percent,
                    "label": _human_bytes(self._done) if self._done else "",
                },
            }

    # -- language packs --------------------------------------------------
    def _language_pack_dirs(self) -> list:
        return [self.app_root / language_packs.PACK_DIR_NAME]

    def language_packs_status(self) -> Dict[str, Any]:
        return language_packs.describe(
            self.workspace_root, extra_dirs=self._language_pack_dirs()
        )

    def language_choice_status(self) -> Dict[str, Any]:
        payload = self.language_packs_status()
        return {
            "ok": True,
            "language": payload.get("install_language"),
            **payload,
        }

    def apply_language_packs(self, payload: Any) -> Dict[str, Any]:
        """Install or remove optional language packs from the setup page."""
        with self._lock:
            try:
                selected = language_packs.parse_selection(payload)
                language_packs.apply_selection(
                    self.workspace_root,
                    selected,
                    extra_dirs=self._language_pack_dirs(),
                )
            except language_packs.PackError as exc:
                raise EasyError(str(exc)) from None
        return self.status()

    def apply_language_choice(self, payload: Any) -> Dict[str, Any]:
        """Save setup step one language choice and ensure its base pack exists."""
        body = payload if isinstance(payload, dict) else {}
        code = body.get("language", body.get("code", ""))
        if not isinstance(code, str) or not code.strip():
            raise EasyError("language is required")
        with self._lock:
            try:
                language_packs.set_install_language(
                    self.workspace_root,
                    code.strip().lower(),
                    extra_dirs=self._language_pack_dirs(),
                )
            except language_packs.PackError as exc:
                raise EasyError(str(exc)) from None
        return self.language_choice_status()

    def _set(
        self,
        stage: str,
        message: str,
        *,
        done: Optional[int] = None,
        total: Optional[int] = None,
        error: str = "",
    ) -> None:
        with self._lock:
            self._stage = stage
            self._message = message
            self._error = error
            if done is not None:
                self._done = max(0, done)
            if total is not None:
                self._total = max(0, total)

    def _mark_ready(self, endpoint: str, source: str) -> str:
        with self._lock:
            if source != "download":
                # A previous large local model must not mislabel an existing
                # server as disk-backed.
                self._disk_backed = False
                self._model_file_bytes = 0
                self._model_context = MODEL_CONTEXT_DEFAULT
                self._disk_warning = ""
            self.config.endpoint = endpoint
            self.config.model_deferred = False
            self._server_url = endpoint
            self._endpoint = endpoint
            self._source = source
            self._deferred = False
            # Studio is part of readiness: if its port cannot be opened, do
            # not report a ready setup page that can never continue.
            self._ready = False
            self._error = ""
            self._stage = "loading"
            self._message = "Opening OffGrid..."
            self._done = 0
            self._total = 0
        studio = self._start_studio()
        with self._lock:
            self._ready = True
            self._stage = "ready"
            if self._disk_backed:
                self._message = (
                    "OffGrid is ready. The model is disk-backed, so output may "
                    "be very slow."
                )
            else:
                self._message = "OffGrid is ready."
        return studio

    # -- discovery / startup ---------------------------------------------
    def _refresh_preflight(self) -> preflight.PreflightReport:
        """Inspect this machine before setup is allowed to download anything."""
        with self._lock:
            choice = MODEL_CHOICES.get(self._selected_model, MODEL_CHOICES[STARTER_MODEL])
        label = str(choice["label"])
        required = int(choice["required_bytes"])
        if _termux_llama_server() is None:
            # Termux supplies the engine as a package. Do not reserve space for
            # an engine download that will never happen on Android.
            required += ENGINE_FREE_BYTES
        try:
            report = preflight.run(
                self.app_root,
                self.workspace_root,
                downloads_dir=self.downloads_dir,
                models_dir=self.models_dir,
                runtime_dir=self.runtime_dir,
                required_bytes=required,
                model_label=label,
                network=not self.config.offline,
            )
        except Exception as exc:  # noqa: BLE001 - never hide setup behind diagnostics
            report = preflight.failed_report(
                str(exc),
                app_root=self.app_root,
                workspace=self.workspace_root,
                model_label=label,
            )
        with self._lock:
            self._preflight = report
        return report

    def _show_preflight_block(self, report: preflight.PreflightReport) -> None:
        self._set(
            "preflight",
            "This computer needs attention before setup downloads anything.",
            error=report.summary,
        )

    def check(self) -> Dict[str, Any]:
        """Look for a server or a previously downloaded local model."""
        with self._lock:
            if not self._ready:
                self._deferred = False
                if self._source == "deferred":
                    self._source = ""
        self._set("checking", "Looking for an AI on this computer...")
        if _probe(self.config.resolved_endpoint())[0]:
            return self._mark_ready(self.config.resolved_endpoint(), "existing")
        found = discover(self.config)
        if found:
            endpoint, names = found[0]
            self.config.model = names[0] if names else ""
            return self._mark_ready(endpoint, "existing")

        if _probe("http://127.0.0.1:8089/v1")[0]:
            return self._mark_ready("http://127.0.0.1:8089/v1", "existing")

        model = self._model_path()
        binary = self._llama_binary()
        if model and binary:
            self._set("loading", "Starting the AI that is already on this computer...")
            try:
                endpoint = self._start_model_server(model, binary)
            except EasyError as exc:
                self._set("error", "The local AI could not start.", error=str(exc))
                return self.status()
            return self._mark_ready(endpoint, "download")

        report = self._refresh_preflight()
        if not report.ok:
            self._show_preflight_block(report)
            return self.status()
        self._set(
            "needs-model",
            "No local AI found yet. Choose a starter model to download, or skip it for now.",
        )
        return self.status()

    def _start_model_server(self, model: Path, binary: Path) -> str:
        endpoint = ""
        for port in preflight.MODEL_PORTS:
            if _probe(f"http://127.0.0.1:{port}/v1")[0]:
                return f"http://127.0.0.1:{port}/v1"
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                try:
                    sock.bind(("127.0.0.1", port))
                except OSError:
                    continue
            endpoint = f"http://127.0.0.1:{port}/v1"
            break
        if not endpoint:
            raise EasyError("no free local port is available for the model server")

        logs = self.app_root / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        model_bytes = _model_size_bytes(model)
        try:
            ram_gb_value = float(hardware.ram_gb() or 0.0)
        except (OSError, TypeError, ValueError):
            ram_gb_value = 0.0
        disk_backed = bool(
            ram_gb_value > 0
            and model_bytes
            > ram_gb_value * DISK_BACKED_RAM_FRACTION * 1024 ** 3
        )
        self._disk_backed = disk_backed
        self._model_file_bytes = model_bytes
        self._model_context = (
            MODEL_CONTEXT_DISK_BACKED if disk_backed else MODEL_CONTEXT_DEFAULT
        )
        self._disk_warning = ""
        if disk_backed:
            self._disk_warning = (
                f"{model.name} is {_human_bytes(model_bytes)}, but this computer "
                f"reports {ram_gb_value:g} GB RAM. It can only be streamed from "
                "disk; expect very slow output and sustained disk reads."
            )
            if not self.allow_disk_model:
                raise EasyError(
                    self._disk_warning
                    + " Re-run `offgrid easy --allow-disk-model` only if you "
                    "accept that, preferably with an NVMe SSD. It may still "
                    "fail to allocate. Use only a trusted GGUF file."
                )
            self._set(
                "loading",
                "Starting a disk-backed model. Expect very slow output...",
            )
        log_handle = (logs / "llama.log").open("ab")
        command = [
            str(binary),
            "-m",
            str(model),
            "--host",
            "127.0.0.1",
            "--port",
            endpoint.rsplit(":", 1)[1].split("/", 1)[0],
            "-c",
            str(self._model_context),
            "--jinja",
        ]
        try:
            self._child = subprocess.Popen(
                command,
                cwd=str(self.app_root),
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
            )
        except OSError as exc:
            log_handle.close()
            raise EasyError(f"could not start the local AI: {exc}") from exc

        deadline = time.time() + 180
        while time.time() < deadline:
            if _probe(endpoint)[0]:
                log_handle.close()
                return endpoint
            if self._child.poll() is not None:
                log_handle.close()
                tail = ""
                try:
                    tail = (logs / "llama.log").read_text(encoding="utf-8", errors="replace")[-800:]
                except OSError:
                    pass
                raise EasyError(
                    "the local AI stopped before it was ready"
                    + (f": {tail.strip()}" if tail.strip() else "")
                )
            time.sleep(1.0)
        log_handle.close()
        if self._child is not None and self._child.poll() is None:
            try:
                self._child.terminate()
                self._child.wait(timeout=3)
            except Exception:
                try:
                    self._child.kill()
                    self._child.wait(timeout=3)
                except Exception:
                    pass
        raise EasyError("the local AI took too long to start")

    # -- installation ----------------------------------------------------
    def choose_model(self, model_key: Optional[str] = None) -> Dict[str, Any]:
        """Remember which starter model the next download should use."""
        key = str(model_key or "").strip()
        if key not in MODEL_CHOICES:
            raise EasyError("That model is not one of the starter choices.")
        with self._lock:
            if self._ready:
                return self.status()
            if self._install_lock.locked():
                raise EasyError("Setup is already downloading a model. Wait for it to finish.")
            if key != self._selected_model:
                self._selected_model = key
                # The old report described the old model's disk requirement.
                self._preflight = None
        return self.status()

    def start_install(self, model_key: Optional[str] = None) -> Dict[str, Any]:
        """Kick off the one-button install, or report that it is already busy."""
        if model_key:
            key = str(model_key).strip()
            if key not in MODEL_CHOICES:
                raise EasyError("That model is not one of the starter choices.")
            with self._lock:
                if self._ready:
                    return self.status()
                if self._install_lock.locked():
                    return self.status()
                changed = key != self._selected_model
                self._selected_model = key
                if changed:
                    self._preflight = None
                report = None if changed else self._preflight
        else:
            with self._lock:
                if self._ready:
                    return self.status()
                report = self._preflight
        if report is not None and not report.ok:
            self._show_preflight_block(report)
            return self.status()
        if not self._install_lock.acquire(blocking=False):
            return self.status()
        try:
            file_lock_acquired = self._install_file_lock.acquire()
        except Exception:
            self._install_lock.release()
            raise
        if not file_lock_acquired:
            self._install_lock.release()
            self._set(
                "error",
                "Setup is already running in another OffGrid window.",
                error="Wait for the other setup window to finish, then try again.",
            )
            return self.status()
        with self._lock:
            report = self._preflight
            choice = MODEL_CHOICES.get(self._selected_model, MODEL_CHOICES[STARTER_MODEL])
        if report is not None and not report.ok:
            self._show_preflight_block(report)
            self._install_file_lock.release()
            self._install_lock.release()
            return self.status()
        self._set("preparing", f"Getting {choice['label']} ready...")
        try:
            thread = threading.Thread(target=self._install_worker, daemon=True)
            thread.start()
        except Exception:
            self._install_file_lock.release()
            self._install_lock.release()
            raise
        return self.status()

    def _install_worker(self) -> None:
        try:
            self._install_locked()
        except EasyError as exc:
            self._set("error", "Setup could not finish.", error=str(exc))
        except Exception as exc:  # noqa: BLE001 - surfaced to a non-technical user
            self._set(
                "error",
                "Setup could not finish.",
                error=(
                    f"{exc}. Check your internet connection and try again. "
                    "If it keeps failing, install Ollama from ollama.com/download."
                ),
            )
        finally:
            self._install_file_lock.release()
            self._install_lock.release()

    def _install_locked(self) -> None:
        # Finish a backup cleanup that a previous successful update could not
        # finish, but only when the current engine is present and healthy.
        self._cleanup_pending_runtime_backup()
        with self._lock:
            model_key = self._selected_model
        choice = MODEL_CHOICES.get(model_key, MODEL_CHOICES[STARTER_MODEL])
        # Re-check in case another server was started while the button was
        # clicked (for example, the user opened Ollama).
        if _probe(self.config.resolved_endpoint())[0]:
            self._mark_ready(self.config.resolved_endpoint(), "existing")
            return
        found = discover(self.config)
        if found:
            endpoint, names = found[0]
            self.config.model = names[0] if names else ""
            self._mark_ready(endpoint, "existing")
            return

        model = self._model_path()
        binary = self._llama_binary()
        if not (model and binary):
            # This is the last moment before the first download starts.  Re-run
            # the checks here as well: the page may have been open for a while,
            # or another local server may have disappeared since it loaded.
            report = self._refresh_preflight()
            if not report.ok:
                self._show_preflight_block(report)
                return
            if _termux_llama_server() is None:
                self._set("engine", "Downloading the local AI engine...")
                self._require_free_space(ENGINE_FREE_BYTES, "AI engine")
            binary = self._ensure_runtime()

        if model is None:
            self._require_free_space(
                int(choice["required_bytes"]), f"{choice['label']} model"
            )
            model = self._download_model(model_key)

        self._set("loading", "Starting the AI for the first time...")
        endpoint = self._start_model_server(model, binary)
        self._mark_ready(endpoint, "download")

    def _ensure_runtime(self) -> Path:
        if _is_android_termux():
            server = _termux_llama_server()
            if server is not None:
                return server
            raise EasyError(TERMUX_ENGINE_HINT)
        os_name, arch = platform_key()
        # The pinned release is tried first: it is deterministic, needs no API
        # call and is known to load on Ubuntu 22.04 as well as current systems.
        resolved = PINNED_LLAMA.get((os_name, arch))
        if not resolved:
            raise EasyError(
                "No ready-made AI engine is available for this computer. "
                "Install Ollama from ollama.com/download, start it, then click Check again."
            )
        url, name = resolved
        sha256 = PINNED_LLAMA_SHA256.get((os_name, arch), "")
        if not sha256:
            raise EasyError(
                "The AI engine for this computer has no pinned checksum, so OffGrid "
                "will not install it. Install Ollama from ollama.com/download instead."
            )
        wanted = self.runtime_dir
        backup = wanted.with_name(wanted.name + ".old")
        failed = wanted.with_name(wanted.name + ".failed")
        if wanted.is_symlink() or backup.is_symlink() or failed.is_symlink():
            raise EasyError("the AI engine folder must not be a symbolic link")
        self._cleanup_pending_runtime_backup()
        archive = self.downloads_dir / name
        self._download(url, archive, sha256, "Downloading the local AI engine")
        staging = self.runtime_dir.parent / "llama-tmp"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        try:
            extract(archive, staging)
        except Exception as exc:
            # Keep the verified archive.  The next click can reuse it after the
            # user frees space instead of downloading the engine again.
            shutil.rmtree(staging, ignore_errors=True)
            raise EasyError(
                "The AI engine archive could not be unpacked. Check that the "
                "OffGrid folder has enough free space, then try again; the "
                "verified download will be reused."
            ) from exc
        binary_name = "llama-server.exe" if os_name == "windows" else "llama-server"
        located = flatten_binary_dir(staging, binary_name)
        if not located:
            shutil.rmtree(staging, ignore_errors=True)
            raise EasyError(
                "The downloaded AI engine did not contain llama-server. The "
                "verified archive was kept for another attempt; if this keeps "
                "happening, install Ollama from ollama.com/download."
            )
        found = located
        if not found.is_file():
            shutil.rmtree(staging, ignore_errors=True)
            raise EasyError("the AI engine was downloaded but could not be found")
        try:
            found.chmod(found.stat().st_mode | 0o111)
        except OSError:
            pass
        # Write the fingerprint inside the staging tree, so installing the
        # runtime and publishing its fingerprint are one directory move.  The
        # staged tree must pass fingerprint verification and its startup check
        # before the current runtime is touched.
        try:
            self._write_runtime_fingerprint(found, directory=staging)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        if not self._runtime_fingerprint_ok(found, directory=staging):
            shutil.rmtree(staging, ignore_errors=True)
            raise EasyError(
                "The downloaded AI engine did not pass its fingerprint check. "
                "The verified archive was kept for another attempt."
            )
        if not self._runtime_health_ok(found):
            shutil.rmtree(staging, ignore_errors=True)
            raise EasyError(
                "The downloaded AI engine failed its startup check. "
                "The verified archive was kept for another attempt; if this "
                "keeps happening, install Ollama from ollama.com/download."
            )
        try:
            result = replacement.replace_tree(
                staging,
                wanted,
                health_checker=lambda root: self._runtime_health_ok(
                    Path(root) / binary_name
                ),
                backup=backup,
                failed=failed,
                remover=self._remove_runtime_tree,
                label="runtime",
            )
        except replacement.ReplacementError as exc:
            if exc.stage == "health":
                self._runtime_cleanup_pending = False
                raise EasyError(
                    "The AI engine was installed but failed its final check; "
                    "the previous engine was restored. The verified archive was "
                    "kept for another attempt."
                ) from exc
            shutil.rmtree(staging, ignore_errors=True)
            raise EasyError(
                "The AI engine could not be installed. Check that the OffGrid "
                "folder has enough free space, then try again; the verified "
                "download will be reused."
            ) from exc
        found = self._llama_binary() if wanted.is_dir() else None
        if not found:
            found = wanted / binary_name
        cleanup_ok = (
            bool(result.get("backup_removed"))
            if result.get("had_destination")
            else True
        )
        self._runtime_cleanup_pending = not cleanup_ok
        if cleanup_ok:
            try:
                archive.unlink()
            except OSError:
                pass
        return found

    def _require_free_space(self, required: int, label: str = "starter model") -> None:
        self.models_dir.mkdir(parents=True, exist_ok=True)
        try:
            free = shutil.disk_usage(self.models_dir).free
        except OSError:
            return
        if free < required:
            raise EasyError(
                f"There is not enough free disk space for the {label}. "
                f"OffGrid needs about {_human_bytes(required)} free; "
                f"this folder has {_human_bytes(free)}. Free some space and try again."
            )

    def _download_model(self, model_key: Optional[str] = None) -> Path:
        key = str(model_key or STARTER_MODEL)
        if key not in MODEL_CHOICES:
            key = STARTER_MODEL
        choice = MODEL_CHOICES[key]
        resolved = resolve_model(key, False)
        if not resolved:
            raise EasyError("the starter model is not available; try again later")
        url, name, spec = resolved
        self.models_dir.mkdir(parents=True, exist_ok=True)
        destination = self.models_dir / name
        self._download(
            url,
            destination,
            str(spec.get("sha256") or ""),
            f"Downloading {choice['label']}",
        )
        if not destination.is_file() or destination.stat().st_size == 0:
            raise EasyError("the model download did not produce a model file")
        return destination

    def _download(
        self,
        url: str,
        destination: Path,
        expected_sha256: str,
        label: str,
    ) -> None:
        """Download with a browser-visible progress bar and checksum check."""
        destination.parent.mkdir(parents=True, exist_ok=True)

        def report(done: int, total: Optional[int]) -> None:
            self._set("downloading", label, done=done, total=total or 0)

        try:
            download_asset(
                url,
                destination,
                expected_sha256,
                timeout=120,
                progress=report,
                user_agent=UA,
            )
        except DownloadError as exc:
            raise EasyError(str(exc)) from exc
        except OSError as exc:
            raise EasyError(f"{label} could not be saved: {exc}") from exc
        self._set("downloading", f"{label} downloaded.", done=1, total=1)

    @staticmethod
    def _sha256(path: Path) -> str:
        return sha256_file(path)

    def connect_endpoint(self, endpoint: str) -> Dict[str, Any]:
        """Use an Ollama or other OpenAI-compatible server already running."""
        with self._lock:
            if self._ready:
                return self.status()
            if self._install_lock.locked():
                raise EasyError("Setup is already downloading a model. Wait for it to finish.")
        target = _normalize_endpoint(endpoint)
        ok, name = _probe(target)
        if not ok:
            raise EasyError(
                f"No OpenAI-compatible server answered at {target}. Start Ollama, "
                "LM Studio, or llama-server, then try again."
            )
        with self._lock:
            self.config.endpoint = target
            self.config.endpoints = ()
            if name:
                self.config.model = name
        self._mark_ready(target, "existing")
        return self.status()

    def defer_model(self) -> Dict[str, Any]:
        """Open Studio without a model, so a large download is never forced."""
        with self._lock:
            if self._ready:
                return self.status()
            if self._install_lock.locked():
                raise EasyError("Setup is already downloading a model. Wait for it to finish.")
            self._deferred = True
            self._source = "deferred"
            self._ready = False
            self._error = ""
            self._stage = "loading"
            self._message = "Opening OffGrid without a model..."
            self._done = 0
            self._total = 0
            # Leave endpoint empty so Studio can still autodiscover a server
            # if the user starts Ollama after skipping the download.
            self.config.endpoint = ""
            self.config.endpoints = ()
            self.config.model = ""
            self.config.model_deferred = True
        try:
            studio = self._start_studio()
        except EasyError as exc:
            self._set("error", "OffGrid could not open.", error=str(exc))
            return self.status()
        with self._lock:
            # Keep readiness false so the setup page stays usable: the user can
            # connect a server or download a model there, then click Open.
            self._studio_url = studio
            self._ready = False
            self._stage = "deferred"
            self._message = (
                "Studio is ready to open without a model. You can also connect "
                "a server or download a model here first."
            )
        return self.status()

    # -- Studio ----------------------------------------------------------
    def _start_studio(self) -> str:
        with self._lock:
            if self._studio_url:
                return self._studio_url
        try:
            self.workspace_root.mkdir(parents=True, exist_ok=True)
            runner = StudioRunner(self.config, Workspace(self.workspace_root))
            server = StudioServer("127.0.0.1", 0, runner)
        except OSError as exc:
            raise EasyError(f"could not open the OffGrid app: {exc}") from exc
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        with self._lock:
            self._studio_server = server
            self._studio_thread = thread
            self._studio_url = server.url
            return server.url

    def open_studio(self) -> str:
        if not self._ready and not self._studio_url:
            raise EasyError("the app is not ready yet")
        return self._start_studio()

    def close(self) -> None:
        server = self._studio_server
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass
        child = self._child
        if child is not None and child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=3)
            except Exception:
                try:
                    child.kill()
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# tiny setup web server
# ---------------------------------------------------------------------------
class _EasyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self.server.easy.handle_get(self)  # type: ignore[attr-defined]

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        self.server.easy.handle_post(self)  # type: ignore[attr-defined]


class EasyServer:
    """The setup page and its small local JSON API."""

    def __init__(self, controller: EasyController, host: str = "127.0.0.1", port: int = 0) -> None:
        self.controller = controller
        self.httpd = OffGridHTTPServer((host, port), _EasyHandler)
        self.httpd.daemon_threads = True
        self.httpd.easy = self  # type: ignore[attr-defined]
        from . import immune

        immune.protect(_EasyHandler)
        immune.attach(
            self.httpd, getattr(controller, "workspace_root", None), "easy"
        )

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def serve_forever(self) -> None:
        self.httpd.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    # -- transport -------------------------------------------------------
    @staticmethod
    def _send(
        handler: BaseHTTPRequestHandler,
        code: int,
        content_type: str,
        body: bytes,
        *,
        cache: str = "no-store",
    ) -> None:
        handler.send_response(code)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", cache)
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.send_header(
            "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'none'",
        )
        handler.end_headers()
        if body:
            handler.wfile.write(body)

    def _json(self, handler: BaseHTTPRequestHandler, code: int, payload: Dict[str, Any]) -> None:
        self._send(
            handler,
            code,
            "application/json; charset=utf-8",
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )

    def _static(self, handler: BaseHTTPRequestHandler, relative: str) -> None:
        try:
            candidate = (WEB_DIR / relative).resolve()
            candidate.relative_to(WEB_DIR)
        except (OSError, ValueError, RuntimeError):
            self._json(handler, 404, {"error": {"message": "not found"}})
            return
        if not candidate.is_file():
            self._json(handler, 404, {"error": {"message": "not found"}})
            return
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
        }.get(candidate.suffix.lower(), "application/octet-stream")
        try:
            body = candidate.read_bytes()
        except OSError:
            self._json(handler, 404, {"error": {"message": "not found"}})
            return
        self._send(handler, 200, content_type, body, cache="no-cache")

    def _apps_store(self) -> Any:
        store = getattr(self, "_apps_store_instance", None)
        if store is None:
            root = getattr(self.controller, "workspace_root", None)
            if root is None:
                raise ChecklistError("the setup workspace is not available")
            store = ChecklistStore(root)
            self._apps_store_instance = store
        return store

    def _apps_snapshot(self, query: str) -> Dict[str, Any]:
        params = parse_qs(query or "")
        platform = (params.get("platform") or ["android"])[0]
        online_raw = (params.get("online") or ["1"])[0].strip().lower()
        online = online_raw not in ("0", "false", "no", "off")
        return self._apps_store().snapshot(
            "phone_hub", platform=platform, online=online
        )

    def _apps_action(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._apps_store().apply_action("phone_hub", payload)

    @staticmethod
    def _same_origin(handler: BaseHTTPRequestHandler) -> bool:
        # Reject DNS rebinding before comparing Origin.  A page on an
        # attacker-controlled name can resolve that name to 127.0.0.1 and
        # send a matching Origin and Host; the Host must still be loopback.
        host_header = handler.headers.get("Host", "")
        try:
            hostname = (urlparse(f"//{host_header}").hostname or "").lower()
        except ValueError:
            handler.close_connection = True
            return False
        if hostname not in ("127.0.0.1", "localhost", "::1"):
            handler.close_connection = True
            return False
        origin = handler.headers.get("Origin", "")
        if not origin:
            return True
        try:
            origin_host = urlparse(origin).netloc.lower()
        except ValueError:
            handler.close_connection = True
            return False
        if origin_host == host_header.lower():
            return True
        # A refused POST may still have an unread body.  Never interpret that
        # body as the start of another request on this keep-alive connection.
        handler.close_connection = True
        return False

    # -- routes ----------------------------------------------------------
    def handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        # Setup stays on loopback.  Rejecting a foreign Host here also stops a
        # DNS-rebinding page from reading setup state or health over GET.
        if not self._same_origin(handler):
            self._json(handler, 403, {"error": {"message": "unexpected Host header"}})
            return
        try:
            parsed = urlparse(handler.path)
        except ValueError:
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "invalid request path"}})
            return
        path = unquote(parsed.path or "/")
        if "\x00" in path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "invalid request path"}})
            return
        if path in ("/", "/setup"):
            self._static(handler, "setup.html")
            return
        if path == "/api/status":
            self._json(handler, 200, self.controller.status())
            return
        if path == "/api/language-choice":
            self._json(handler, 200, self.controller.language_choice_status())
            return
        if path == "/api/apps":
            try:
                self._json(handler, 200, self._apps_snapshot(parsed.query))
            except ChecklistError as exc:
                self._json(handler, 400, {"error": {"message": str(exc)}})
            return
        if path == "/health":
            self._json(handler, 200, {"status": "ok", "app": "OffGrid setup"})
            return
        if path in ("/setup.css", "/setup.js", "/setup-i18n.js", "/offgrid.svg"):
            self._static(handler, path.lstrip("/"))
            return
        self._json(handler, 404, {"error": {"message": "not found"}})

    def _read_payload(self, handler: BaseHTTPRequestHandler) -> Optional[Dict[str, Any]]:
        """Read one bounded JSON object without leaving body bytes behind."""
        if handler.headers.get("Transfer-Encoding"):
            handler.close_connection = True
            self._json(
                handler, 400, {"error": {"message": "chunked request bodies are not supported"}}
            )
            return None
        try:
            length = int(handler.headers.get("Content-Length") or 0)
        except ValueError:
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "invalid Content-Length"}})
            return None
        if length < 0:
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "invalid Content-Length"}})
            return None
        if length == 0:
            return {}
        if length > 65536:
            handler.close_connection = True
            self._json(handler, 413, {"error": {"message": "request body is too large"}})
            return None
        raw = handler.rfile.read(length)
        if len(raw) != length:
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "request body ended early"}})
            return None
        try:
            decoded = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "request body must be JSON"}})
            return None
        if not isinstance(decoded, dict):
            handler.close_connection = True
            self._json(
                handler, 400, {"error": {"message": "request body must be a JSON object"}}
            )
            return None
        return decoded

    def handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        if not self._same_origin(handler):
            self._json(handler, 403, {"error": {"message": "cross-origin request refused"}})
            return
        try:
            parsed = urlparse(handler.path)
        except ValueError:
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "invalid request path"}})
            return
        path = unquote(parsed.path or "/")
        if "\x00" in path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            handler.close_connection = True
            self._json(handler, 400, {"error": {"message": "invalid request path"}})
            return
        payload = self._read_payload(handler)
        if payload is None:
            return
        if path == "/api/model":
            try:
                self._json(handler, 200, self.controller.choose_model(payload.get("model")))
            except EasyError as exc:
                self._json(handler, 400, {"error": {"message": str(exc)}})
            return
        if path == "/api/install":
            try:
                self._json(
                    handler,
                    202,
                    self.controller.start_install(payload.get("model")),
                )
            except EasyError as exc:
                self._json(handler, 400, {"error": {"message": str(exc)}})
            return
        if path == "/api/language-packs":
            try:
                self._json(
                    handler,
                    200,
                    self.controller.apply_language_packs(payload),
                )
            except EasyError as exc:
                self._json(handler, 400, {"error": {"message": str(exc)}})
            return
        if path == "/api/language-choice":
            try:
                self._json(
                    handler,
                    200,
                    self.controller.apply_language_choice(payload),
                )
            except EasyError as exc:
                self._json(handler, 400, {"error": {"message": str(exc)}})
            return
        if path == "/api/connect":
            try:
                self._json(
                    handler,
                    200,
                    self.controller.connect_endpoint(payload.get("endpoint") or ""),
                )
            except EasyError as exc:
                self._json(handler, 400, {"error": {"message": str(exc)}})
            return
        if path == "/api/defer":
            try:
                self._json(handler, 200, self.controller.defer_model())
            except EasyError as exc:
                self._json(handler, 409, {"error": {"message": str(exc)}})
            return
        if path == "/api/recheck":
            try:
                self._json(handler, 200, self.controller.check())
            except EasyError as exc:
                self._json(handler, 500, {"error": {"message": str(exc)}})
            return
        if path == "/api/open":
            try:
                url = self.controller.open_studio()
                self._json(handler, 200, {"studio_url": url})
            except EasyError as exc:
                self._json(handler, 409, {"error": {"message": str(exc)}})
            return
        if path == "/api/apps":
            try:
                self._json(handler, 200, self._apps_action(payload))
            except ChecklistError as exc:
                self._json(handler, 400, {"error": {"message": str(exc)}})
            return
        self._json(handler, 404, {"error": {"message": "not found"}})


def run_easy(
    config: Config,
    workspace_root: Path,
    *,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    allow_disk_model: bool = False,
) -> int:
    """Run the setup page, or Studio directly when a model is already ready."""
    controller = EasyController(
        config, workspace_root, allow_disk_model=allow_disk_model
    )

    def _stop_on_signal(_signum: int, _frame: Any) -> None:
        # A closed terminal sends SIGHUP/SIGTERM instead of Ctrl+C. Stop the
        # model process with the window instead of leaving it running.
        controller.close()
        raise SystemExit(0)

    old_handlers = {}
    for signal_name in ("SIGTERM", "SIGHUP"):
        signum = getattr(signal, signal_name, None)
        if signum is not None:
            try:
                old_handlers[signum] = signal.getsignal(signum)
                signal.signal(signum, _stop_on_signal)
            except (OSError, ValueError):
                pass
    atexit.register(controller.close)
    try:
        try:
            controller.check()
        except EasyError as exc:
            controller._set("error", "OffGrid could not finish its first check.", error=str(exc))
        if controller.status().get("ready") and not _is_android_termux():
            url = controller.open_studio()
            print()
            print("  OffGrid is ready.")
            print(f"  Open: {url}")
            if open_browser:
                _open_browser(url)
            print("  Keep this window open while you use OffGrid. Ctrl+C stops it.")
            try:
                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                print()
                print("  Stopped OffGrid.")
            return 0

        chosen = _free_port(port)
        server = EasyServer(controller, host=host, port=chosen)
        print()
        print("  OffGrid setup is open in your browser.", flush=True)
        print(f"  If it did not open: {server.url}", flush=True)
        print("  No commands to type. Keep this window open while setup runs.")
        if open_browser:
            _open_browser(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()
            print("  Stopped OffGrid setup.")
        finally:
            try:
                server.stop()
            except Exception:
                pass
        return 0
    finally:
        controller.close()
        for signum, handler in old_handlers.items():
            try:
                signal.signal(signum, handler)
            except (OSError, ValueError):
                pass


if __name__ == "__main__":
    print("Run OffGrid with no arguments, or: offgrid easy", file=sys.stderr)
    raise SystemExit(2)
