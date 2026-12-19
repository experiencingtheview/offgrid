"""Independent, on-demand local model runtime for the OffGrid command center.

The command center must not depend on a separately installed Ollama, LM Studio
or other model service.  This module looks for the pinned llama.cpp runtime and
a local GGUF model inside the OffGrid folder (or the private command-center
folder when the app folder is read-only).  Nothing starts and nothing downloads
until the user explicitly asks for it.

The model server is started lazily on 127.0.0.1, with the CPU thread and memory
limits from the system profile.  ``status()`` is strictly read-only: it never
probes an external service, starts a process or downloads a file.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .config import Config
from .fullbundle import MODELS
from .path_safety import find_link_in_path, is_link_like
from .private import ensure_private_dir, harden_file, write_private_text
from .resource_guard import (
    DEFAULT_GUARD_INTERVAL_SECONDS,
    GUARD_EVENTS_FILENAME,
    ResourceGuard,
    disabled_guard_status,
)

DEFAULT_MODEL_KEY = "0.5b"
DEFAULT_WAIT_SECONDS = 30.0
DEFAULT_CONTEXT = 4096
MIN_CONTEXT = 512
MAX_CONTEXT = 131072
PREFERRED_PORTS = (8089, 8090, 8091, 8092)
STATE_DIRECTORY = ".offgrid/command-center"
LOG_FILENAME = "llama.log"
RUNTIME_NAMES = ("llama-server.exe", "llama-server")
RUNTIME_FINGERPRINT_NAME = ".offgrid-runtime.json"
RUNTIME_FINGERPRINT_SCHEMA = 1
MODEL_MANIFEST_NAME = "models.json"
RUNTIME_FILE_LIMIT = 2000
SUSPICIOUS_RUNTIME_SUFFIXES = frozenset(
    {
        ".bat",
        ".cmd",
        ".ps1",
        ".vbs",
        ".vbe",
        ".js",
        ".jse",
        ".wsf",
        ".wsh",
        ".hta",
        ".lnk",
        ".scr",
        ".pif",
        ".msi",
        ".reg",
    }
)
RUNTIME_ARCHIVE_ESTIMATE_GB = 0.5
DISK_RESERVE_GB = 0.25
GPU_NOTE = (
    "The pinned llama.cpp runtime is a CPU-only build. GPU settings are saved, "
    "but this runtime does not use a graphics chip and no GPU flags are passed."
)
DEFAULT_LIMITS: Dict[str, Any] = {
    "ram_limit_gb": None,
    "disk_limit_gb": None,
    "cpu_threads": None,
    "vram_limit_gb": 0.0,
    "model_gb_max": None,
    "allow_gpu": False,
    "on_demand_model": True,
}
PREFERRED_MODEL_ORDER = ("0.5b", "3b", "7b", "12b", "14b", "35b", "80b")


class EmbeddedRuntimeError(Exception):
    """The local model runtime could not be prepared or started."""


class _ProvisionCancelled(BaseException):
    """Internal control flow used to stop a background download safely.

    ``downloads._progress`` swallows ordinary ``Exception`` values so a UI
    callback cannot corrupt a transfer.  A BaseException subclass gets through
    that guard and is caught only by the background job thread.
    """


def _utc_stamp(seconds: Optional[float] = None) -> str:
    try:
        value = time.time() if seconds is None else float(seconds)
        return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, TypeError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _boolean(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _platform_string() -> str:
    try:
        from .fullbundle import platform_key

        os_name, arch = platform_key()
        return f"{os_name}-{arch}"
    except Exception:
        return "unknown-unknown"


def _pinned_runtime_version() -> str:
    try:
        from . import easy

        tag = getattr(easy, "_PINNED_LLAMA_TAG", "")
        if isinstance(tag, str) and tag.strip():
            return tag.strip()
    except Exception:
        pass
    return "pinned"


def _safe_relative(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        return None
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts:
        return None
    if any(part in ("", ".", "..") for part in path.parts):
        return None
    if any(":" in part for part in path.parts):
        return None
    return path.as_posix()


def _model_label(key: str, spec: Dict[str, Any]) -> str:
    try:
        from . import easy

        choice = getattr(easy, "MODEL_CHOICES", {}).get(key)
        if isinstance(choice, dict) and choice.get("label"):
            return str(choice["label"])
    except Exception:
        pass
    return str(spec.get("file") or key)


def _required_ram_gb(spec: Dict[str, Any]) -> float:
    explicit = _number(spec.get("min_ram_gb"))
    if explicit is not None and explicit > 0:
        return explicit
    needed = _number(spec.get("ram_gb"))
    if needed is not None and needed > 0:
        return needed
    text = str(spec.get("ram") or "")
    found = re.search(r"(\d+(?:\.\d+)?)", text)
    if found:
        try:
            return float(found.group(1))
        except ValueError:
            pass
    gb = _number(spec.get("gb")) or 0.0
    return round(max(1.0, gb * 1.5), 2)


def _model_gb(spec: Dict[str, Any]) -> float:
    value = _number(spec.get("gb"))
    return round(value, 3) if value is not None and value >= 0 else 0.0


def _model_vram_gb(spec: Dict[str, Any]) -> float:
    value = _number(spec.get("vram_gb"))
    return round(value, 3) if value is not None and value >= 0 else 0.0


class EmbeddedRuntime:
    """Own and start one local llama.cpp server only when it is needed.

    ``downloader`` may be replaced for tests.  Its signature is
    ``downloader(url, destination, expected_sha256, progress=progress)``.
    ``extractor(archive, destination_dir)``, ``probe(endpoint)``,
    ``process_factory(argv, **kwargs)``, ``port_finder(preferred_ports)`` and
    ``provider_factory(config)`` can also be injected.
    """

    def __init__(
        self,
        root: Path,
        profile: Any = None,
        app_root: Optional[Path] = None,
        config: Optional[Config] = None,
        *,
        downloader: Optional[Callable[..., Any]] = None,
        extractor: Optional[Callable[[Path, Path], Any]] = None,
        probe: Optional[Callable[[str], Any]] = None,
        process_factory: Optional[Callable[..., Any]] = None,
        port_finder: Optional[Callable[[Sequence[int]], int]] = None,
        provider_factory: Optional[Callable[[Config], Any]] = None,
        which: Optional[Callable[[str], Optional[str]]] = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        rss_sampler: Optional[Callable[[Any], Optional[int]]] = None,
        disk_free_sampler: Optional[Callable[[], Optional[float]]] = None,
        disk_used_sampler: Optional[Callable[[], Optional[float]]] = None,
        battery_sampler: Optional[Callable[[], Optional[float]]] = None,
        thermal_sampler: Optional[Callable[[], Optional[float]]] = None,
        guard_interval: float = DEFAULT_GUARD_INTERVAL_SECONDS,
        guard_enabled: bool = True,
        guard_clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = Path(root).expanduser()
        self.profile = profile
        if app_root is None:
            override = os.environ.get("OFFGRID_COMMAND_APP_ROOT", "").strip()
            if override:
                app_root = Path(override).expanduser()
            else:
                candidate = Path(__file__).resolve().parent.parent
                if (candidate / "OffGrid.sh").is_file() and os.access(candidate, os.W_OK):
                    app_root = candidate
                else:
                    app_root = self.root / STATE_DIRECTORY / "runtime-root"
        self.app_root = Path(app_root).expanduser()
        self.models_dir = self.app_root / "models"
        self.private_models_dir = self.root / STATE_DIRECTORY / "models"
        self.runtime_dir = self.app_root / "runtime" / "llama"
        self.downloads_dir = self.app_root / ".downloads"
        self.state_dir = self.root / STATE_DIRECTORY
        self.log_path = self.state_dir / LOG_FILENAME
        self.config = config or Config(workspace=str(self.root))
        self.downloader = downloader
        self.extractor = extractor
        self.probe = probe
        self.process_factory = process_factory or subprocess.Popen
        self.port_finder = port_finder
        self.provider_factory = provider_factory
        self.which = which or shutil.which
        self.clock = clock or time.time
        self.sleep = sleep or time.sleep
        self._rss_sampler = rss_sampler
        self._disk_free_sampler = disk_free_sampler
        self._disk_used_sampler = disk_used_sampler
        self._battery_sampler = battery_sampler
        self._thermal_sampler = thermal_sampler
        try:
            interval = float(guard_interval)
        except (TypeError, ValueError):
            interval = DEFAULT_GUARD_INTERVAL_SECONDS
        self._guard_interval = max(0.01, interval)
        self._guard_enabled = bool(guard_enabled)
        self._guard_clock = guard_clock or time.time
        self._lock = threading.RLock()
        self._child: Any = None
        self._log_handle: Any = None
        self._endpoint = ""
        self._owned = False
        self._starting = False
        self._selected_key = ""
        self._last_error = ""
        self._guard: Optional[ResourceGuard] = None
        self._guard_generation = 0
        self._guard_breach: Optional[Dict[str, Any]] = None
        self._provision_lock = threading.Lock()
        self._provision_job: Optional[Dict[str, Any]] = None
        self._provision_thread: Optional[threading.Thread] = None
        self._provision_cancel = threading.Event()
        self._last_status_snapshot: Optional[Dict[str, Any]] = None

    def _check_link_ancestors(self, path: Path, stop: Path) -> None:
        linked = find_link_in_path(path, stop, include_stop=True)
        if linked is not None:
            raise EmbeddedRuntimeError(
                "the local AI path is a link or junction; remove it first: "
                f"{linked}"
            )

    # ------------------------------------------------------------------
    # profile limits
    # ------------------------------------------------------------------
    def _profile_data(self) -> Any:
        if self.profile is not None:
            return self.profile
        path = self.state_dir / "profile.json"
        try:
            if is_link_like(path) or not path.is_file():
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _limits(self) -> Dict[str, Any]:
        limits = dict(DEFAULT_LIMITS)
        source = self._profile_data()
        raw: Any = None
        if isinstance(source, dict):
            raw = source.get("limits") if isinstance(source.get("limits"), dict) else source
        elif source is not None:
            method = getattr(source, "limits", None)
            if callable(method):
                try:
                    raw = method()
                except Exception:
                    raw = None
        if isinstance(raw, dict):
            for key in DEFAULT_LIMITS:
                if key not in raw:
                    continue
                value = raw[key]
                if key in ("allow_gpu", "on_demand_model"):
                    limits[key] = _boolean(value)
                elif key in ("ram_limit_gb", "disk_limit_gb", "vram_limit_gb", "model_gb_max"):
                    if value is None or value == "":
                        limits[key] = None if key != "vram_limit_gb" else 0.0
                    else:
                        number = _number(value)
                        if number is not None and number >= 0:
                            limits[key] = number
                elif key == "cpu_threads":
                    number = _number(value)
                    if number is not None and number >= 1:
                        limits[key] = int(number)
        return limits

    def _check_fit_reasons(
        self,
        *,
        required_ram_gb: float,
        required_disk_gb: float,
        required_vram_gb: float = 0.0,
        model_gb: Optional[float] = None,
    ) -> List[str]:
        model_size = required_disk_gb if model_gb is None else model_gb
        source = self._profile_data()
        if source is not None and not isinstance(source, dict):
            checker = getattr(source, "check_fit", None)
            if callable(checker):
                try:
                    result = checker(
                        required_ram_gb,
                        required_disk_gb,
                        required_vram_gb=required_vram_gb,
                        model_gb=model_size,
                    )
                except Exception as exc:
                    raise EmbeddedRuntimeError(
                        f"the system limits could not be checked: {exc}"
                    ) from None
                if isinstance(result, dict):
                    reasons = result.get("reasons")
                    if result.get("ok") is True:
                        return []
                    if isinstance(reasons, list):
                        return [str(item) for item in reasons if str(item).strip()]
                    if isinstance(reasons, str) and reasons.strip():
                        return [reasons.strip()]
                    return ["the model does not fit the saved system limits"]
        limits = self._limits()
        reasons: List[str] = []
        maximum = _number(limits.get("model_gb_max"))
        if maximum is not None and model_size > maximum + 1e-9:
            reasons.append(
                f"model needs {model_size:g} GB, above the {maximum:g} GB model limit"
            )
        ram = _number(limits.get("ram_limit_gb"))
        if ram is not None and required_ram_gb > ram + 1e-9:
            reasons.append(
                f"model needs {required_ram_gb:g} GB RAM, above the {ram:g} GB RAM limit"
            )
        disk = _number(limits.get("disk_limit_gb"))
        if disk is not None and required_disk_gb > disk + 1e-9:
            reasons.append(
                f"model needs {required_disk_gb:g} GB disk, above the {disk:g} GB disk limit"
            )
        vram = _number(limits.get("vram_limit_gb"))
        if (
            _boolean(limits.get("allow_gpu"))
            and vram is not None
            and vram > 0
            and required_vram_gb > vram + 1e-9
        ):
            reasons.append(
                f"model needs {required_vram_gb:g} GB VRAM, above the {vram:g} GB graphics limit"
            )
        return reasons

    def _enforce_spec_fit(self, key: str, spec: Dict[str, Any]) -> None:
        reasons = self._check_fit_reasons(
            required_ram_gb=_required_ram_gb(spec),
            required_disk_gb=_model_gb(spec),
            required_vram_gb=_model_vram_gb(spec),
            model_gb=_model_gb(spec),
        )
        if reasons:
            raise EmbeddedRuntimeError(
                f"model '{key}' does not fit your system limits: " + "; ".join(reasons)
            )

    def _enforce_custom_model_fit(self, path: Path) -> None:
        try:
            size_gb = max(0.0, path.stat().st_size / (1024 ** 3))
        except OSError as exc:
            raise EmbeddedRuntimeError(f"could not read the local model: {exc}") from None
        reasons = self._check_fit_reasons(
            required_ram_gb=round(max(1.0, size_gb * 1.5), 2),
            required_disk_gb=round(size_gb, 3),
            required_vram_gb=0.0,
            model_gb=round(size_gb, 3),
        )
        if reasons:
            raise EmbeddedRuntimeError(
                "the local model does not fit your system limits: " + "; ".join(reasons)
            )

    def _cpu_capacity(self) -> int:
        source = self._profile_data()
        measured: Any = None
        if isinstance(source, dict):
            measured = source.get("measured")
        elif source is not None:
            method = getattr(source, "measured", None)
            if callable(method):
                try:
                    measured = method()
                except Exception:
                    measured = None
        if isinstance(measured, dict):
            value = _number(measured.get("cpu_count"))
            if value is not None and value >= 1:
                return max(1, int(value))
        return max(1, int(os.cpu_count() or 1))

    def _threads(self, limits: Dict[str, Any]) -> int:
        capacity = self._cpu_capacity()
        value = _number(limits.get("cpu_threads"))
        if value is None or value < 1:
            value = float(max(1, min(4, capacity)))
        return max(1, min(capacity, int(value)))

    def _disk_anchor(self) -> Path:
        candidate = self.app_root
        while not candidate.exists() and candidate != candidate.parent:
            candidate = candidate.parent
        return candidate

    def _free_disk_gb(self) -> Optional[float]:
        """Return free space in GB, using an injectable sampler when given.

        ``disk_free_sampler`` is shared with the live resource guard and must
        return GB (or ``None`` when unknown).  Provisioning uses the same
        value so disk checks and the guard agree and tests can inject a fixed
        free-space number without patching ``shutil``.
        """
        sampler = self._disk_free_sampler
        if sampler is not None:
            try:
                value = float(sampler())
            except Exception:
                return None
            if value != value or value in (float("inf"), float("-inf")):
                return None
            return max(0.0, value)
        try:
            usage = shutil.disk_usage(self._disk_anchor())
            return max(0.0, float(usage.free) / (1024 ** 3))
        except OSError:
            return None

    @staticmethod
    def _part_size(destination: Path) -> int:
        """Return the size of a safe ``.part`` file next to *destination*."""
        part = destination.with_name(destination.name + ".part")
        try:
            if is_link_like(part) or not part.is_file():
                return 0
            return max(0, int(part.stat().st_size))
        except OSError:
            return 0

    def _provision_disk_plan(self, model_key: str) -> Dict[str, Any]:
        """Estimate disk space for a model download without changing files.

        The plan leaves out the SHA-256 checks done by ``provision``.  It
        reports the space needed after any resumable ``.part`` file, the
        reserved margin, the free space before and the expected free space
        after a successful download.
        """
        key = str(model_key or DEFAULT_MODEL_KEY).strip().lower()
        spec = MODELS.get(key) or {}
        model_gb = _model_gb(spec) if spec else 0.0
        filename = str(spec.get("file") or "")
        model_download_gb = 0.0
        model_partial_bytes = 0
        model_present = False
        if spec and filename:
            destination = self.models_dir / filename
            try:
                model_present = destination.is_file() and not is_link_like(destination)
            except OSError:
                model_present = False
            if not model_present:
                model_partial_bytes = self._part_size(destination)
                model_download_gb = max(
                    0.0, model_gb - model_partial_bytes / (1024 ** 3)
                )

        try:
            binary = self._runtime_binary()
        except Exception:
            binary = None
        runtime_needs_install = binary is None
        if binary is not None:
            try:
                integrity, _detail = self._quick_runtime_integrity(binary)
            except Exception:
                integrity = "invalid"
            if integrity in ("invalid", "incomplete"):
                runtime_needs_install = True

        runtime_download_gb = 0.0
        runtime_partial_bytes = 0
        runtime_asset_known = False
        if runtime_needs_install:
            runtime_download_gb = RUNTIME_ARCHIVE_ESTIMATE_GB
            archive_name = ""
            try:
                _url, archive_name, _sha = self._runtime_asset()
            except Exception:
                archive_name = ""
            if archive_name:
                runtime_asset_known = True
                archive = self.downloads_dir / archive_name
                try:
                    archive_present = archive.is_file() and not is_link_like(archive)
                except OSError:
                    archive_present = False
                if archive_present:
                    runtime_download_gb = 0.0
                else:
                    runtime_partial_bytes = self._part_size(archive)
                    runtime_download_gb = max(
                        0.0,
                        RUNTIME_ARCHIVE_ESTIMATE_GB
                        - runtime_partial_bytes / (1024 ** 3),
                    )

        needed_gb = round(model_download_gb + runtime_download_gb, 3)
        reserve_gb = DISK_RESERVE_GB
        total_needed_gb = round(needed_gb + reserve_gb, 3)
        free = self._free_disk_gb()
        free_before = round(free, 3) if free is not None else None
        free_after = round(free - needed_gb, 3) if free is not None else None
        enough = None if free is None else bool(free + 1e-9 >= total_needed_gb)
        resumed_bytes = model_partial_bytes + runtime_partial_bytes
        return {
            "model_key": key,
            "model_gb": round(model_gb, 3),
            "model_download_gb": round(model_download_gb, 3),
            "runtime_gb": RUNTIME_ARCHIVE_ESTIMATE_GB if runtime_needs_install else 0.0,
            "runtime_download_gb": round(runtime_download_gb, 3),
            "runtime_asset_known": bool(runtime_asset_known),
            "needed_gb": needed_gb,
            "reserve_gb": reserve_gb,
            "total_needed_gb": total_needed_gb,
            "free_before_gb": free_before,
            "free_after_gb": free_after,
            "enough_space": enough,
            "resume": bool(resumed_bytes > 0),
            "resumed_bytes": int(resumed_bytes),
            "model_partial_bytes": int(model_partial_bytes),
            "runtime_partial_bytes": int(runtime_partial_bytes),
            "model_present": bool(model_present),
            "runtime_needs_install": bool(runtime_needs_install),
        }

    # ------------------------------------------------------------------
    # live resource guard
    # ------------------------------------------------------------------
    def _guard_roots(self) -> List[Path]:
        return [
            self.models_dir,
            self.runtime_dir,
            self.downloads_dir,
            self.state_dir,
        ]

    def _guard_pid(self) -> Optional[int]:
        child = self._child
        if child is None:
            return None
        try:
            if child.poll() is not None:
                return None
        except Exception:
            pass
        pid = getattr(child, "pid", None)
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return None
        return pid

    def _on_guard_breach(self, generation: int, report: Dict[str, Any]) -> None:
        with self._lock:
            if generation != self._guard_generation:
                return
            self._guard_breach = copy.deepcopy(report)
            if self._child is not None:
                self._terminate_child_locked()
            self._endpoint = ""
            self._owned = False
            self._starting = False
            message = str(report.get("message") or "a saved system limit was crossed").strip()
            self._last_error = "the safety guard stopped the local model. " + message

    def _build_guard_locked(self, key: str) -> ResourceGuard:
        limits = self._limits()
        spec = MODELS.get(key) if key in MODELS else {}
        model_label = _model_label(key, spec) if spec else ""
        if not model_label:
            model_path = self._model_path(key)
            model_label = model_path.name if model_path is not None else ""
        generation = self._guard_generation
        return ResourceGuard(
            ram_limit_gb=limits.get("ram_limit_gb"),
            disk_limit_gb=limits.get("disk_limit_gb"),
            pid_getter=self._guard_pid,
            on_breach=lambda report, gen=generation: self._on_guard_breach(gen, report),
            used_roots=self._guard_roots(),
            free_disk_path=self._disk_anchor(),
            event_log_path=self.state_dir / GUARD_EVENTS_FILENAME,
            interval=self._guard_interval,
            rss_sampler=self._rss_sampler,
            free_disk_sampler=self._disk_free_sampler,
            disk_used_sampler=self._disk_used_sampler,
            battery_sampler=self._battery_sampler,
            thermal_sampler=self._thermal_sampler,
            clock=self._guard_clock,
            model=model_label,
        )

    def _guard_status_locked(self) -> Dict[str, Any]:
        if not self._guard_enabled:
            return disabled_guard_status()
        guard = self._guard
        if guard is not None:
            try:
                status = guard.status()
            except Exception as exc:  # noqa: BLE001 - status must stay available
                status = disabled_guard_status()
                status["enabled"] = True
                status["state"] = "error"
                status["log_error"] = str(exc)[:200]
            if not status.get("breach") and self._guard_breach:
                status["breach"] = copy.deepcopy(self._guard_breach)
            return status
        limits = self._limits()
        return {
            "enabled": True,
            "state": "idle",
            "interval_seconds": round(self._guard_interval, 3),
            "limits": {
                "ram_limit_gb": limits.get("ram_limit_gb"),
                "disk_limit_gb": limits.get("disk_limit_gb"),
            },
            "metrics": {},
            "breach": copy.deepcopy(self._guard_breach),
            "event_log": str(self.state_dir / GUARD_EVENTS_FILENAME),
            "log_error": "",
            "callback_error": "",
            "thread_alive": False,
        }

    def select_model(self, model_key: str) -> Dict[str, Any]:
        """Choose a catalog model for the next start or proof run."""
        key = str(model_key or "").strip().lower()
        if key not in MODELS:
            raise EmbeddedRuntimeError(
                f"unknown local model '{key}'; choose one of: {', '.join(self._catalog_keys())}"
            )
        with self._lock:
            self._selected_key = key
            return self._status_locked()

    def _disk_space_error(self, required_gb: float, free_gb: float) -> str:
        needed = round(required_gb + DISK_RESERVE_GB, 3)
        return (
            f"not enough free disk space: need {needed:g} GB "
            f"({required_gb:g} GB plus {DISK_RESERVE_GB:g} GB reserve), "
            f"but only {free_gb:g} GB is free"
        )

    def _enforce_free_disk(self, required_gb: float) -> None:
        if required_gb <= 0:
            return
        free = self._free_disk_gb()
        if free is None:
            return
        needed = required_gb + DISK_RESERVE_GB
        if free + 1e-9 < needed:
            raise EmbeddedRuntimeError(self._disk_space_error(required_gb, free))

    # ------------------------------------------------------------------
    # runtime/model integrity manifests
    # ------------------------------------------------------------------
    def _runtime_manifest_path(self) -> Path:
        return self.runtime_dir / RUNTIME_FINGERPRINT_NAME

    def _model_manifest_path(self) -> Path:
        return self.state_dir / MODEL_MANIFEST_NAME

    def _verify_runtime(self, binary: Path) -> Dict[str, Any]:
        """Verify the complete runtime tree when an install manifest exists.

        Manually supplied runtime binaries without a manifest stay usable, but
        any runtime installed by this module carries a manifest with every
        file's SHA-256 (binary, DLLs and shared libraries).  A missing or
        modified dependency is refused instead of failing later with a cryptic
        loader error.
        """
        if is_link_like(self.runtime_dir):
            raise EmbeddedRuntimeError(
                "the local AI runtime folder is a link or junction; remove it before starting"
            )
        manifest = self._runtime_manifest_path()
        if is_link_like(manifest):
            raise EmbeddedRuntimeError(
                "the local AI runtime manifest is a symbolic link; provision the runtime again"
            )
        if not manifest.exists():
            return {"verified": False, "files": 0}
        if not manifest.is_file():
            raise EmbeddedRuntimeError(
                "the local AI runtime manifest is not a regular file; provision the runtime again"
            )
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise EmbeddedRuntimeError(
                f"the local AI runtime manifest is damaged: {exc}; provision the runtime again"
            ) from None
        if not isinstance(payload, dict):
            raise EmbeddedRuntimeError(
                "the local AI runtime manifest is damaged; provision the runtime again"
            )
        if payload.get("schema") != RUNTIME_FINGERPRINT_SCHEMA:
            raise EmbeddedRuntimeError(
                "the local AI runtime manifest has an unsupported version; provision the runtime again"
            )
        expected_platform = _platform_string()
        if payload.get("platform") != expected_platform:
            raise EmbeddedRuntimeError(
                "the local AI runtime was installed for another platform; provision the runtime again"
            )
        if not isinstance(payload.get("version"), str) or not payload["version"].strip():
            raise EmbeddedRuntimeError(
                "the local AI runtime manifest has no version; provision the runtime again"
            )
        if not isinstance(payload.get("archive_sha256"), str):
            raise EmbeddedRuntimeError(
                "the local AI runtime manifest has no archive checksum; provision the runtime again"
            )
        if is_link_like(binary):
            raise EmbeddedRuntimeError(
                "the local AI runtime binary is a symbolic link; provision the runtime again"
            )
        root = self.runtime_dir.resolve()
        try:
            binary_resolved = binary.resolve(strict=True)
            binary_rel = binary_resolved.relative_to(root).as_posix()
        except (OSError, RuntimeError, ValueError):
            raise EmbeddedRuntimeError(
                "the local AI runtime binary is outside the managed runtime folder; "
                "provision the runtime again or use a manual runtime without a manifest"
            ) from None
        if binary_rel:
            try:
                if _sha256_file(binary_resolved) != str(payload.get("binary_sha256") or "").lower():
                    raise EmbeddedRuntimeError(
                        "the local AI runtime binary was changed or is incomplete; provision the runtime again"
                    )
            except OSError as exc:
                raise EmbeddedRuntimeError(
                    f"could not verify the local AI runtime binary: {exc}"
                ) from None
            files = payload.get("files")
            if files is None:
                return {"verified": True, "files": 0}
            if not isinstance(files, dict) or not files:
                raise EmbeddedRuntimeError(
                    "the local AI runtime manifest has no file list; provision the runtime again"
                )
            if len(files) > RUNTIME_FILE_LIMIT:
                raise EmbeddedRuntimeError(
                    "the local AI runtime manifest lists too many files; provision the runtime again"
                )
            for raw_rel, expected_hash in sorted(files.items()):
                rel = _safe_relative(raw_rel)
                if rel is None or rel == RUNTIME_FINGERPRINT_NAME:
                    raise EmbeddedRuntimeError(
                        "the local AI runtime manifest contains an unsafe path; provision the runtime again"
                    )
                if not isinstance(expected_hash, str) or not re.fullmatch(
                    r"[0-9a-f]{64}", expected_hash.lower()
                ):
                    raise EmbeddedRuntimeError(
                        "the local AI runtime manifest has an invalid checksum; provision the runtime again"
                    )
                target = self.runtime_dir.joinpath(*PurePosixPath(rel).parts)
                if is_link_like(target) or not target.is_file():
                    raise EmbeddedRuntimeError(
                        f"the local AI runtime is incomplete (missing {rel}); "
                        "provision the runtime again with explicit permission"
                    )
                try:
                    actual = _sha256_file(target)
                except OSError as exc:
                    raise EmbeddedRuntimeError(
                        f"could not verify the local AI runtime file {rel}: {exc}"
                    ) from None
                if actual != expected_hash.lower():
                    raise EmbeddedRuntimeError(
                        f"the local AI runtime file {rel} was changed or is incomplete; "
                        "provision the runtime again with explicit permission"
                    )
            if binary_rel not in {_safe_relative(key) for key in files}:
                raise EmbeddedRuntimeError(
                    "the local AI runtime manifest does not list its server binary; "
                    "provision the runtime again"
                )
            return {"verified": True, "files": len(files)}
        return {"verified": False, "files": 0}

    def _quick_runtime_integrity(self, binary: Optional[Path]) -> Tuple[str, str]:
        """Cheap status-only view of the runtime manifest (no file hashing)."""
        if binary is None:
            return "missing", "the llama.cpp runtime is not installed"
        if is_link_like(self.runtime_dir):
            return "invalid", "the runtime folder is a link or junction"
        manifest = self._runtime_manifest_path()
        if is_link_like(manifest):
            return "invalid", "the runtime manifest is a symbolic link"
        if not manifest.exists():
            return "unmanaged", "manually supplied runtime (no install manifest)"
        if not manifest.is_file():
            return "invalid", "the runtime manifest is not a regular file"
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "invalid", "the runtime manifest is damaged"
        if (
            not isinstance(payload, dict)
            or payload.get("schema") != RUNTIME_FINGERPRINT_SCHEMA
            or payload.get("platform") != _platform_string()
        ):
            return "invalid", "the runtime manifest does not match this computer"
        files = payload.get("files")
        if isinstance(files, dict):
            if len(files) > RUNTIME_FILE_LIMIT:
                return "invalid", "the runtime manifest lists too many files"
            root = self.runtime_dir.resolve()
            try:
                binary_rel = binary.resolve(strict=True).relative_to(root).as_posix()
            except (OSError, RuntimeError, ValueError):
                binary_rel = ""
            if not binary_rel:
                return "unmanaged", "runtime binary is outside the managed runtime folder"
            for raw_rel, expected_hash in files.items():
                rel = _safe_relative(raw_rel)
                if rel is None or not isinstance(expected_hash, str):
                    return "invalid", "the runtime manifest has an unsafe entry"
                target = self.runtime_dir.joinpath(*PurePosixPath(rel).parts)
                if is_link_like(target) or not target.is_file():
                    return "incomplete", f"the runtime file is missing: {rel}"
            if binary_rel not in {_safe_relative(key) for key in files}:
                return "incomplete", "the runtime binary is not listed in the manifest"
            return "recorded", "runtime files are present and will be verified before start"
        return "recorded", "runtime manifest is present"

    def _validate_extracted_tree(self, root: Path) -> None:
        if is_link_like(root):
            raise EmbeddedRuntimeError("the runtime extract folder is a symbolic link")
        count = 0
        for current, dirnames, filenames in os.walk(root, followlinks=False):
            base = Path(current)
            for name in list(dirnames):
                candidate = base / name
                if is_link_like(candidate):
                    raise EmbeddedRuntimeError(
                        f"refusing symbolic link in the runtime archive: {candidate.relative_to(root)}"
                    )
            for name in filenames:
                candidate = base / name
                if is_link_like(candidate):
                    raise EmbeddedRuntimeError(
                        f"refusing symbolic link in the runtime archive: {candidate.relative_to(root)}"
                    )
                if candidate.suffix.lower() in SUSPICIOUS_RUNTIME_SUFFIXES:
                    raise EmbeddedRuntimeError(
                        "refusing a script or installer file in the runtime archive: "
                        f"{candidate.relative_to(root)}"
                    )
                try:
                    mode = candidate.lstat().st_mode
                except OSError as exc:
                    raise EmbeddedRuntimeError(
                        f"could not inspect the extracted runtime: {exc}"
                    ) from None
                if not candidate.is_file() or not (mode & 0o170000) == 0o100000:
                    raise EmbeddedRuntimeError(
                        f"refusing special file in the runtime archive: {candidate.relative_to(root)}"
                    )
                count += 1
                if count > RUNTIME_FILE_LIMIT:
                    raise EmbeddedRuntimeError(
                        "the runtime archive contains too many files; refusing to install it"
                    )
        if count == 0:
            raise EmbeddedRuntimeError("the runtime archive was empty")

    def _resolve_staged_binary(self, root: Path) -> Optional[Path]:
        for name in RUNTIME_NAMES:
            direct = root / name
            if direct.is_file() and not is_link_like(direct):
                return direct
        for name in RUNTIME_NAMES:
            for found in sorted(root.rglob(name)):
                if found.is_file() and not is_link_like(found):
                    return found
        return None

    def _write_runtime_manifest(
        self,
        root: Path,
        binary: Path,
        *,
        archive_sha256: str,
        archive_name: str = "",
    ) -> Path:
        manifest = root / RUNTIME_FINGERPRINT_NAME
        if is_link_like(manifest) or manifest.is_file():
            manifest.unlink()
        files: Dict[str, str] = {}
        for path in sorted(root.rglob("*")):
            if is_link_like(path):
                raise EmbeddedRuntimeError(
                    "refusing a link or junction in the runtime archive"
                )
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if rel == RUNTIME_FINGERPRINT_NAME:
                continue
            files[rel] = _sha256_file(path)
        if not files:
            raise EmbeddedRuntimeError("the runtime archive had no usable files")
        binary_rel = binary.relative_to(root).as_posix()
        if binary_rel not in files:
            raise EmbeddedRuntimeError("the runtime binary could not be recorded")
        payload = {
            "schema": RUNTIME_FINGERPRINT_SCHEMA,
            "platform": _platform_string(),
            "version": _pinned_runtime_version(),
            "archive_sha256": str(archive_sha256 or ""),
            "archive_name": str(archive_name or ""),
            "binary": binary_rel,
            "binary_sha256": files[binary_rel],
            "files": files,
        }
        write_private_text(
            manifest,
            json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        )
        harden_file(manifest)
        return manifest

    def _load_model_manifest(self) -> Dict[str, Any]:
        path = self._model_manifest_path()
        if (
            is_link_like(self.state_dir.parent)
            or is_link_like(self.state_dir)
            or is_link_like(path)
        ):
            raise EmbeddedRuntimeError(
                "the local model manifest path uses a link or junction; provision the model again"
            )
        if not path.exists():
            return {}
        if not path.is_file():
            raise EmbeddedRuntimeError(
                "the local model manifest is not a regular file; provision the model again"
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise EmbeddedRuntimeError(
                f"the local model manifest is damaged: {exc}; provision the model again"
            ) from None
        if not isinstance(data, dict):
            raise EmbeddedRuntimeError(
                "the local model manifest is damaged; provision the model again"
            )
        return data

    def _record_model_manifest(
        self, filename: str, sha256: str, size: int, key: str = ""
    ) -> None:
        ensure_private_dir(self.state_dir)
        manifest = self._load_model_manifest()
        manifest[filename] = {
            "sha256": sha256.lower(),
            "size": int(size),
            "key": key,
        }
        path = self._model_manifest_path()
        write_private_text(
            path,
            json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        )
        harden_file(path)

    def _verify_model_file(self, path: Path) -> None:
        manifest = self._load_model_manifest()
        entry = manifest.get(path.name)
        recorded_size: Optional[int] = None
        if entry is not None:
            if not isinstance(entry, dict):
                raise EmbeddedRuntimeError(
                    "the local model record is damaged; provision the model again"
                )
            expected = str(entry.get("sha256") or "").lower()
            size_value = entry.get("size")
            if isinstance(size_value, int) and size_value >= 0:
                recorded_size = size_value
        else:
            spec: Optional[Dict[str, Any]] = None
            for catalog_key in self._catalog_keys():
                candidate = MODELS.get(catalog_key) or {}
                if str(candidate.get("file") or "") == path.name:
                    spec = candidate
                    break
            if spec is None:
                return
            expected = str(spec.get("sha256") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise EmbeddedRuntimeError(
                "the local model record has no valid checksum; provision the model again"
            )
        try:
            if is_link_like(path) or not path.is_file():
                raise OSError("not a regular file")
            actual_size = path.stat().st_size
            if recorded_size is not None and actual_size != recorded_size:
                raise EmbeddedRuntimeError(
                    "the local model file size changed; provision the model again with explicit permission"
                )
            actual = _sha256_file(path)
        except OSError as exc:
            raise EmbeddedRuntimeError(
                f"could not verify the local model file: {exc}"
            ) from None
        if actual != expected:
            raise EmbeddedRuntimeError(
                "the local model file was changed or is incomplete (SHA-256 mismatch); "
                "provision the model again with explicit permission"
            )

    # ------------------------------------------------------------------
    # files and discovery (read-only)
    # ------------------------------------------------------------------
    def _runtime_binary(self) -> Optional[Path]:
        override = os.environ.get("OFFGRID_COMMAND_RUNTIME_BINARY", "").strip()
        if override:
            candidate = Path(override).expanduser()
            if is_link_like(candidate):
                return None
            return candidate if candidate.is_file() else None
        try:
            if os.environ.get("TERMUX_VERSION") or "com.termux" in os.environ.get(
                "PREFIX", ""
            ):
                found = self.which("llama-server")
                if found:
                    candidate = Path(found)
                    if is_link_like(candidate):
                        return None
                    path = candidate.resolve()
                    if path.is_file():
                        return path
        except Exception:
            pass
        for name in RUNTIME_NAMES:
            direct = self.runtime_dir / name
            if direct.is_file() and not is_link_like(direct):
                return direct
        try:
            if self.runtime_dir.is_dir() and not is_link_like(self.runtime_dir):
                for name in RUNTIME_NAMES:
                    for found in sorted(self.runtime_dir.rglob(name)):
                        if found.is_file() and not is_link_like(found):
                            return found
        except OSError:
            pass
        return None

    def _catalog_keys(self) -> List[str]:
        keys = list(MODELS.keys())
        ordered = [key for key in PREFERRED_MODEL_ORDER if key in keys]
        ordered.extend(key for key in keys if key not in ordered)
        return ordered

    def _detect_model_key(self) -> str:
        explicit = str(os.environ.get("OFFGRID_COMMAND_MODEL", "") or "").strip()
        if explicit and explicit in MODELS:
            filename = str(MODELS[explicit].get("file") or "")
            for directory in (self.models_dir, self.private_models_dir):
                candidate = directory / filename
                if candidate.is_file() and not is_link_like(candidate):
                    return explicit
            return explicit
        for key in self._catalog_keys():
            spec = MODELS.get(key) or {}
            filename = str(spec.get("file") or "")
            if not filename:
                continue
            for directory in (self.models_dir, self.private_models_dir):
                candidate = directory / filename
                if candidate.is_file() and not is_link_like(candidate):
                    return key
        return ""

    def _model_path(self, key: str) -> Optional[Path]:
        if key and key in MODELS:
            spec = MODELS[key]
            filename = str(spec.get("file") or "")
            if not filename:
                return None
            for directory in (self.models_dir, self.private_models_dir):
                candidate = directory / filename
                if candidate.is_file() and not is_link_like(candidate):
                    return candidate
            return None
        for directory in (self.models_dir, self.private_models_dir):
            try:
                models = sorted(
                    path
                    for path in directory.glob("*.gguf")
                    if path.is_file() and not is_link_like(path)
                )
            except OSError:
                continue
            if models:
                return models[0]
        return None

    def _limits_for_status(self) -> Dict[str, Any]:
        return self._limits()

    def _model_catalog(self, limits: Dict[str, Any]) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for key in self._catalog_keys():
            spec = MODELS.get(key) or {}
            size = _model_gb(spec)
            ram = _required_ram_gb(spec)
            reasons: List[str] = []
            maximum = _number(limits.get("model_gb_max"))
            if maximum is not None and size > maximum + 1e-9:
                reasons.append(f"above {maximum:g} GB model limit")
            ram_limit = _number(limits.get("ram_limit_gb"))
            if ram_limit is not None and ram > ram_limit + 1e-9:
                reasons.append(f"needs {ram:g} GB RAM, above limit")
            disk_limit = _number(limits.get("disk_limit_gb"))
            if disk_limit is not None and size > disk_limit + 1e-9:
                reasons.append(f"above {disk_limit:g} GB disk limit")
            filename = str(spec.get("file") or "")
            provisioned = False
            if filename:
                for directory in (self.models_dir, self.private_models_dir):
                    candidate = directory / filename
                    try:
                        if candidate.is_file() and not is_link_like(candidate):
                            provisioned = True
                            break
                    except OSError:
                        continue
            rows.append(
                {
                    "key": key,
                    "label": _model_label(key, spec),
                    "file": filename,
                    "gb": size,
                    "ram": str(spec.get("ram") or ""),
                    "ram_gb": ram,
                    "note": str(spec.get("note") or ""),
                    "provisioned": provisioned,
                    "fits_limits": not reasons,
                    "limit_reasons": reasons,
                }
            )
        return rows

    # ------------------------------------------------------------------
    # background provisioning jobs
    # ------------------------------------------------------------------
    @staticmethod
    def _clean_job_error(exc: BaseException) -> str:
        text = "".join(
            ch if (ord(ch) >= 32 or ch in "\n\t") else " " for ch in str(exc or "")
        ).strip()
        return text[:400] or "provisioning failed"

    def _provision_plan_key(self, preferred: str = "") -> str:
        """Pick a catalog key for the read-only disk plan."""
        for candidate in (
            preferred,
            self._selected_key,
            self._detect_model_key(),
            DEFAULT_MODEL_KEY,
        ):
            key = str(candidate or "").strip().lower()
            if key in MODELS:
                return key
        keys = self._catalog_keys()
        return keys[0] if keys else ""

    def provision_status(self) -> Dict[str, Any]:
        """Return a non-blocking snapshot of the current or last provision job."""
        with self._provision_lock:
            job = copy.deepcopy(self._provision_job) if self._provision_job else None
            active = bool(job and job.get("state") == "running")
        job_key = ""
        if isinstance(job, dict):
            job_key = str(job.get("model_key") or "").strip().lower()
        plan_key = self._provision_plan_key(job_key)
        plan: Optional[Dict[str, Any]] = None
        if plan_key in MODELS:
            try:
                plan = self._provision_disk_plan(plan_key)
            except Exception:
                plan = None
        return {
            "ok": True,
            "active": active,
            "job": job,
            "provision_disk": plan,
        }

    def start_provision(
        self, model_key: str, *, allow_download: bool = True
    ) -> Dict[str, Any]:
        """Start a background provision job after the same checks as provision."""
        key = str(model_key or DEFAULT_MODEL_KEY).strip().lower()
        if key not in MODELS:
            raise EmbeddedRuntimeError(
                f"unknown local model '{key}'; choose one of: {', '.join(self._catalog_keys())}"
            )
        if not allow_download:
            raise EmbeddedRuntimeError(
                "downloading the local model needs explicit permission; "
                "call provision(model_key, allow_download=True) after the user agrees"
            )
        # Refuse an impossible download before a background thread starts.
        # The same plan powers the read-only status so the page can warn
        # before the user confirms a download.
        try:
            plan = self._provision_disk_plan(key)
        except Exception:
            plan = None
        if plan is not None and plan.get("enough_space") is False:
            required = float(plan.get("needed_gb") or 0.0)
            free = float(plan.get("free_before_gb") or 0.0)
            raise EmbeddedRuntimeError(self._disk_space_error(required, free))
        # Capture the pre-job status while the runtime lock is free so status()
        # callers still get an honest snapshot during the download.
        self.status()
        with self._provision_lock:
            current = self._provision_job
            if current and current.get("state") == "running":
                raise EmbeddedRuntimeError(
                    "a model download is already running; wait for it to finish or cancel it first"
                )
            cancel_event = threading.Event()
            stamp = _utc_stamp()
            job: Dict[str, Any] = {
                "model_key": key,
                "state": "running",
                "active": True,
                "phase": "checking",
                "message": "Checking limits and local files",
                "received_bytes": 0,
                "total_bytes": None,
                "percent": None,
                "speed_bps": None,
                "eta_seconds": None,
                "resuming": bool(plan.get("resume")) if plan else False,
                "resumed_bytes": int(plan.get("resumed_bytes") or 0) if plan else 0,
                "free_disk_before_gb": plan.get("free_before_gb") if plan else None,
                "free_disk_after_gb": plan.get("free_after_gb") if plan else None,
                "disk_needed_gb": plan.get("needed_gb") if plan else None,
                "started_at": stamp,
                "updated_at": stamp,
                "finished_at": "",
                "error": "",
                "result": None,
            }
            self._provision_job = job
            self._provision_cancel = cancel_event
            thread = threading.Thread(
                target=self._run_provision_job,
                args=(key, cancel_event),
                name=f"offgrid-provision-{key}",
                daemon=True,
            )
            self._provision_thread = thread
            thread.start()
        out = self.provision_status()
        return {"ok": True, **out}

    def _run_provision_job(self, key: str, cancel_event: threading.Event) -> None:
        def update(**fields: Any) -> None:
            with self._provision_lock:
                if self._provision_job is not None:
                    self._provision_job.update(fields)
                    self._provision_job["updated_at"] = _utc_stamp()

        def check_cancelled() -> None:
            if cancel_event.is_set():
                raise _ProvisionCancelled()

        speed_state: Dict[str, Any] = {
            "time": None,
            "bytes": None,
            "speed": None,
            "eta": None,
        }

        def clock_now() -> Optional[float]:
            try:
                value = float(self.clock())
            except Exception:
                return None
            if value != value or value in (float("inf"), float("-inf")):
                return None
            return value

        def on_download(kind: str, filename: str, resume_bytes: int) -> None:
            check_cancelled()
            try:
                start_at = max(0, int(resume_bytes))
            except (TypeError, ValueError, OverflowError):
                start_at = 0
            speed_state.update(
                {"time": clock_now(), "bytes": start_at, "speed": None, "eta": None}
            )
            update(
                resuming=bool(start_at > 0),
                resumed_bytes=start_at,
                received_bytes=start_at,
                speed_bps=None,
                eta_seconds=None,
            )
            check_cancelled()

        def on_progress(received: Any, total: Any) -> None:
            check_cancelled()
            try:
                done = max(0, int(received))
            except (TypeError, ValueError, OverflowError):
                done = 0
            try:
                expected = int(total) if total is not None else None
                if expected is not None and expected < 0:
                    expected = None
            except (TypeError, ValueError, OverflowError):
                expected = None
            now = clock_now()
            prev_time = speed_state["time"]
            prev_bytes = speed_state["bytes"]
            speed = speed_state["speed"]
            eta = speed_state["eta"]
            if prev_bytes is None:
                speed_state["time"] = now
                speed_state["bytes"] = done
            elif done < prev_bytes:
                # The server ignored Range and the download restarted at zero.
                speed = None
                eta = None
                speed_state.update(
                    {"time": now, "bytes": done, "speed": None, "eta": None}
                )
            elif done > prev_bytes and prev_time is not None and now is not None and now > prev_time:
                instant = (done - prev_bytes) / (now - prev_time)
                if instant >= 0:
                    if speed is None:
                        speed = instant
                    else:
                        speed = speed * 0.6 + instant * 0.4
                    if expected is not None and expected > done and speed > 0:
                        eta = (expected - done) / speed
                    elif expected is not None and done >= expected:
                        eta = 0.0
                    else:
                        eta = None
                    speed_state.update(
                        {
                            "time": now,
                            "bytes": done,
                            "speed": speed,
                            "eta": eta,
                        }
                    )
            percent = None
            if expected is not None and expected > 0:
                percent = max(0, min(100, int(round(done * 100.0 / expected))))
            with self._provision_lock:
                if self._provision_job is not None:
                    fields: Dict[str, Any] = {
                        "phase": "downloading",
                        "message": "Downloading or resuming local files",
                        "received_bytes": done,
                        "total_bytes": expected,
                        "percent": percent,
                        "speed_bps": round(speed, 1) if speed is not None else None,
                        "eta_seconds": round(eta, 1) if eta is not None else None,
                        "updated_at": _utc_stamp(),
                    }
                    resumed = int(self._provision_job.get("resumed_bytes") or 0)
                    if self._provision_job.get("resuming") and done < resumed:
                        fields["resuming"] = False
                        fields["resumed_bytes"] = 0
                    self._provision_job.update(fields)
            check_cancelled()

        def on_phase(phase: str, message: str) -> None:
            check_cancelled()
            fields: Dict[str, Any] = {
                "phase": phase,
                "message": message,
            }
            if phase in ("downloading_model", "downloading_runtime", "downloading"):
                fields.update(
                    {
                        "received_bytes": 0,
                        "total_bytes": None,
                        "percent": None,
                        "speed_bps": None,
                        "eta_seconds": None,
                    }
                )
            update(**fields)
            check_cancelled()

        try:
            update(
                state="running",
                active=True,
                phase="checking",
                message="Checking limits and local files",
            )
            check_cancelled()
            result = self.provision(
                key,
                allow_download=True,
                progress=on_progress,
                _phase_callback=on_phase,
                _download_callback=on_download,
            )
            check_cancelled()
            summary = {}
            if isinstance(result, dict):
                for field in (
                    "state",
                    "model_key",
                    "model_found",
                    "runtime_found",
                    "needs_provision",
                ):
                    if field in result:
                        summary[field] = result[field]
            update(
                state="success",
                active=False,
                phase="done",
                message="Model files are ready",
                percent=100,
                finished_at=_utc_stamp(),
                error="",
                result=summary,
            )
        except _ProvisionCancelled:
            update(
                state="cancelled",
                active=False,
                phase="cancelled",
                message="Download cancelled. Partial files can resume later.",
                finished_at=_utc_stamp(),
                error="download cancelled",
                speed_bps=None,
                eta_seconds=None,
            )
        except BaseException as exc:  # noqa: BLE001 - the job thread must not die
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                pass
            update(
                state="failed",
                active=False,
                phase="failed",
                message="The model could not be provisioned",
                finished_at=_utc_stamp(),
                error=self._clean_job_error(exc),
                speed_bps=None,
                eta_seconds=None,
            )
        finally:
            with self._provision_lock:
                if self._provision_job is not None:
                    self._provision_job["active"] = False
                    self._provision_job["updated_at"] = _utc_stamp()
                    if not self._provision_job.get("finished_at"):
                        self._provision_job["finished_at"] = _utc_stamp()

    def cancel_provision(self) -> Dict[str, Any]:
        """Ask the active background provision job to stop at its next check."""
        with self._provision_lock:
            job = self._provision_job
            active = bool(job and job.get("state") == "running")
            if active:
                self._provision_cancel.set()
                job["message"] = "Cancelling the download..."
                job["updated_at"] = _utc_stamp()
            snapshot = copy.deepcopy(job) if job else None
        return {
            "ok": True,
            "active": active,
            "cancelling": active,
            "job": snapshot,
        }

    def cleanup_partial_downloads(self) -> Dict[str, Any]:
        """Remove only recognized partial downloads and stale runtime staging.

        This delegates to the shared cleanup owner so the model jobs route and
        the privacy panel always remove the same bounded set of files.
        """
        from .control_cleanup import CleanupError, cleanup_partial_downloads

        if self.provision_status().get("active"):
            raise EmbeddedRuntimeError(
                "a model download is running; wait for it to finish or cancel it before cleanup"
            )
        with self._lock:
            if self.provision_status().get("active"):
                raise EmbeddedRuntimeError(
                    "a model download is running; wait for it to finish or cancel it before cleanup"
                )
            try:
                return cleanup_partial_downloads(self, confirm=True)
            except CleanupError as exc:
                raise EmbeddedRuntimeError(str(exc)) from None

    # ------------------------------------------------------------------
    # health inspection and repair
    # ------------------------------------------------------------------
    def _runtime_issue_file(self, exc: Exception, binary: Optional[Path]) -> str:
        message = str(exc)
        match = re.search(r"\(missing ([^)]+)\)", message)
        if match:
            return match.group(1).strip()
        if "manifest" in message.lower():
            return RUNTIME_FINGERPRINT_NAME
        if binary is not None:
            try:
                return binary.resolve().relative_to(self.runtime_dir.resolve()).as_posix()
            except (OSError, RuntimeError, ValueError):
                return binary.name
        return "runtime binary"

    def _inspect_runtime_issue(self) -> Optional[Dict[str, Any]]:
        binary = self._runtime_binary()
        if binary is None:
            return {
                "kind": "runtime",
                "file": "llama-server",
                "reason": "the local AI runtime binary is missing",
            }
        try:
            self._verify_runtime(binary)
        except EmbeddedRuntimeError as exc:
            return {
                "kind": "runtime",
                "file": self._runtime_issue_file(exc, binary),
                "reason": str(exc),
            }
        return None

    def _inspect_model_issue(self, model_key: str) -> Optional[Dict[str, Any]]:
        key = str(model_key or "").strip().lower()
        if not key:
            key = self._selected_key or self._detect_model_key()
        if key not in MODELS:
            return {
                "kind": "model",
                "file": "model",
                "model_key": key,
                "reason": "no local model is installed or selected",
            }
        path = self._model_path(key)
        if path is None or is_link_like(path) or not path.is_file():
            filename = str((MODELS.get(key) or {}).get("file") or key)
            return {
                "kind": "model",
                "file": filename,
                "model_key": key,
                "reason": "the local model file is missing",
            }
        try:
            self._verify_model_file(path)
        except EmbeddedRuntimeError as exc:
            return {
                "kind": "model",
                "file": path.name,
                "model_key": key,
                "path": str(path),
                "reason": str(exc),
            }
        return None

    def inspect_health(self, model_key: str = "") -> Dict[str, Any]:
        """Verify the engine and model and name any broken file."""
        issues: List[Dict[str, Any]] = []
        runtime_issue = self._inspect_runtime_issue()
        if runtime_issue:
            issues.append(runtime_issue)
        key = str(model_key or "").strip().lower()
        if not key:
            key = self._selected_key or self._detect_model_key()
        if key and key in MODELS:
            model_issue = self._inspect_model_issue(key)
            if model_issue:
                issues.append(model_issue)
        elif not issues:
            model_issue = self._inspect_model_issue("")
            if model_issue:
                issues.append(model_issue)
        return {
            "ok": True,
            "healthy": not issues,
            "model_key": key,
            "issues": issues,
            "issue_count": len(issues),
        }

    def repair_health(self, model_key: str = "", allow_download: bool = False) -> Dict[str, Any]:
        """Repair only the broken engine or model file after clear permission."""
        report = self.inspect_health(model_key)
        if report.get("healthy"):
            return {**report, "repaired": False, "result": self.status()}
        if allow_download is not True:
            raise EmbeddedRuntimeError(
                "repairing the local engine or model needs allow_download=true"
            )
        issues = [item for item in report.get("issues") or [] if isinstance(item, dict)]
        key = str(report.get("model_key") or model_key or self._selected_key or self._detect_model_key() or "").strip().lower()
        if key not in MODELS:
            key = str(DEFAULT_MODEL_KEY or "").strip().lower()
        if key not in MODELS:
            keys = self._catalog_keys()
            key = keys[0] if keys else DEFAULT_MODEL_KEY
        # Remove only the named broken model file; the provisioning path then
        # reuses every healthy file and replaces only the failed component.
        for issue in issues:
            if issue.get("kind") != "model":
                continue
            path = self._model_path(str(issue.get("model_key") or key))
            if path is None:
                continue
            try:
                if is_link_like(path) or not path.is_file():
                    continue
                self._check_link_ancestors(path.parent, self.app_root if path.parent == self.models_dir else self.root)
                path.unlink()
            except (OSError, EmbeddedRuntimeError) as exc:
                raise EmbeddedRuntimeError(
                    f"could not remove the broken model file {path.name}: {exc}"
                ) from None
        try:
            result = self.provision(key, allow_download=True)
        except EmbeddedRuntimeError:
            raise
        after = self.inspect_health(key)
        return {
            "ok": True,
            "healthy": bool(after.get("healthy")),
            "repaired": True,
            "model_key": key,
            "issues_fixed": issues,
            "issues": after.get("issues") or [],
            "result": result,
        }

    # ------------------------------------------------------------------
    # status
    # ------------------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        # A background provision holds the runtime lock while it works.  Return
        # the last honest snapshot with live job progress instead of waiting.
        if not self._lock.acquire(blocking=False):
            fallback = (
                copy.deepcopy(self._last_status_snapshot)
                if isinstance(self._last_status_snapshot, dict)
                else {}
            )
            job = self.provision_status().get("job")
            fallback["provision"] = copy.deepcopy(job)
            fallback["provision_job"] = copy.deepcopy(job)
            fallback.setdefault("state", "not_provisioned")
            fallback.setdefault("runtime_found", False)
            fallback.setdefault("model_found", False)
            fallback.setdefault("models", self._model_catalog(self._limits()))
            try:
                plan_key = self._provision_plan_key(str(fallback.get("model_key") or ""))
                if plan_key in MODELS:
                    fallback["provision_disk"] = self._provision_disk_plan(plan_key)
            except Exception:
                pass
            return fallback
        try:
            return self._status_locked()
        finally:
            self._lock.release()

    def _status_locked(self) -> Dict[str, Any]:
        limits = self._limits_for_status()
        binary = self._runtime_binary()
        key = self._selected_key or self._detect_model_key()
        model_path = self._model_path(key)
        if model_path is not None and key not in MODELS:
            key = ""
        running = False
        endpoint = ""
        owned = False
        child_running = False
        if self._child is not None:
            try:
                child_running = self._child.poll() is None
            except Exception:
                child_running = True
            if not child_running:
                self._child = None
                self._owned = False
                self._endpoint = ""
        if self._endpoint and (self._child is None or child_running):
            if self._probe_safe(self._endpoint):
                running = True
                endpoint = self._endpoint
                owned = self._owned
        if running:
            state = "running"
        elif self._starting:
            state = "starting"
        elif self._last_error:
            state = "error"
        elif binary is None or model_path is None:
            state = "not_provisioned"
        else:
            state = "stopped"
        if state == "running":
            message = "the local model is running on this computer"
        elif state == "starting":
            message = "the local model is starting"
        elif state == "error":
            message = self._last_error or "the local model could not start"
        elif state == "not_provisioned":
            missing = []
            if binary is None:
                missing.append("llama.cpp runtime")
            if model_path is None:
                missing.append("local GGUF model")
            message = (
                "Missing " + " and ".join(missing) + ". "
                "Nothing is downloaded by itself; provision the local model explicitly."
            )
        else:
            message = "the local model is ready and will start only when needed"
        spec = MODELS.get(key) if key in MODELS else {}
        filename = str(spec.get("file") or "") if spec else (model_path.name if model_path else "")
        integrity, integrity_detail = self._quick_runtime_integrity(binary)
        if (
            state not in ("running", "starting")
            and integrity in ("invalid", "incomplete")
        ):
            state = "error"
            message = integrity_detail
        gpu_supported = False
        gpu_requested = bool(_boolean(limits.get("allow_gpu"))) and (
            (_number(limits.get("vram_limit_gb")) or 0.0) > 0
        )
        gpu_enabled = bool(gpu_supported and gpu_requested)
        on_demand = _boolean(limits.get("on_demand_model", True))
        effective = {
            "cpu_threads": self._threads(limits),
            "context": self._context_size(),
            "gpu_supported": gpu_supported,
            "gpu_enabled": gpu_enabled,
            "gpu_requested": gpu_requested,
            "on_demand_model": on_demand,
            "ram_limit_gb": limits.get("ram_limit_gb"),
            "disk_limit_gb": limits.get("disk_limit_gb"),
            "vram_limit_gb": limits.get("vram_limit_gb"),
        }
        provision = self.provision_status()
        disk_plan: Optional[Dict[str, Any]] = None
        try:
            plan_key = self._provision_plan_key(key)
            if plan_key in MODELS:
                disk_plan = self._provision_disk_plan(plan_key)
        except Exception:
            disk_plan = None
        out = {
            "state": state,
            "runtime_found": binary is not None,
            "runtime_integrity": integrity,
            "runtime_detail": integrity_detail,
            "model_found": model_path is not None,
            "model": model_path.name if model_path is not None else filename,
            "model_key": key,
            "model_file": filename,
            "model_label": _model_label(key, spec) if spec else (model_path.name if model_path else ""),
            "models": self._model_catalog(limits),
            "endpoint": endpoint,
            "owned": owned,
            "on_demand": on_demand,
            "gpu_supported": gpu_supported,
            "gpu_enabled": gpu_enabled,
            "gpu_note": GPU_NOTE,
            "effective_limits": effective,
            "limits": dict(limits),
            "message": message,
            "needs_provision": (
                binary is None
                or model_path is None
                or integrity in ("invalid", "incomplete")
            ),
            "log": str(self.log_path),
            "guard": self._guard_status_locked(),
            "provision": copy.deepcopy(provision.get("job")),
            "provision_job": copy.deepcopy(provision.get("job")),
            "provision_disk": disk_plan,
        }
        self._last_status_snapshot = copy.deepcopy(out)
        return out

    def remove_model(self, key: str) -> Dict[str, Any]:
        """Remove one provisioned model file that is not running."""
        clean = str(key or "").strip().lower()
        if clean not in MODELS:
            raise EmbeddedRuntimeError("unknown local model")
        with self._lock:
            status = self._status_locked()
            child_alive = False
            if self._child is not None:
                try:
                    child_alive = self._child.poll() is None
                except Exception:
                    child_alive = True
            if status.get("state") in ("running", "starting") or child_alive:
                raise EmbeddedRuntimeError("stop the running model before removing a model")
            filename = str((MODELS.get(clean) or {}).get("file") or "")
            if not filename:
                raise EmbeddedRuntimeError("that model has no local file to remove")
            found: List[Path] = []
            for directory, stop in (
                (self.models_dir, self.app_root),
                (self.private_models_dir, self.root),
            ):
                self._check_link_ancestors(directory, stop)
                if is_link_like(directory):
                    raise EmbeddedRuntimeError("the model folder must not be a link or junction")
                candidate = directory / filename
                if is_link_like(candidate):
                    raise EmbeddedRuntimeError("the model file must not be a link or junction")
                try:
                    if not candidate.exists():
                        continue
                    if not candidate.is_file():
                        raise EmbeddedRuntimeError("the model path must be a regular file")
                    resolved = candidate.resolve()
                    resolved.relative_to(directory.resolve())
                except EmbeddedRuntimeError:
                    raise
                except (OSError, ValueError):
                    raise EmbeddedRuntimeError("the model file is outside the model folder") from None
                found.append(candidate)
            if not found:
                raise EmbeddedRuntimeError("that model is not downloaded")
            try:
                freed = 0
                for candidate in found:
                    freed += int(candidate.stat().st_size)
                    candidate.unlink()
            except OSError as exc:
                raise EmbeddedRuntimeError(f"the model file could not be removed: {exc}") from None
            try:
                manifest = self._load_model_manifest()
                if filename in manifest:
                    manifest.pop(filename, None)
                    manifest_path = self._model_manifest_path()
                    write_private_text(
                        manifest_path,
                        json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                    )
                    harden_file(manifest_path)
            except Exception:  # noqa: BLE001 - removing the model file is what matters
                pass
            if self._selected_key == clean:
                self._selected_key = ""
            return {"ok": True, "removed": clean, "freed_bytes": freed, "status": self._status_locked()}

    def _probe_safe(self, endpoint: str) -> bool:
        try:
            if self.probe is not None:
                return bool(self.probe(endpoint))
            url = endpoint.rstrip("/") + "/models"
            request = urllib.request.Request(url, method="GET")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=1.5) as response:
                if int(getattr(response, "status", 200)) != 200:
                    return False
                raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                return False
            data = json.loads(raw.decode("utf-8", errors="replace"))
            return isinstance(data, (dict, list))
        except Exception:
            return False

    # ------------------------------------------------------------------
    # provisioning (explicit download only)
    # ------------------------------------------------------------------
    def _default_downloader(
        self,
        url: str,
        destination: Path,
        expected_sha256: str,
        progress: Optional[Callable[[int, Optional[int]], None]] = None,
    ) -> Path:
        from .downloads import download

        return download(
            url,
            destination,
            expected_sha256,
            progress=progress,
        )

    def _call_downloader(
        self,
        url: str,
        destination: Path,
        expected_sha256: str,
        progress: Optional[Callable[[int, Optional[int]], None]] = None,
    ) -> None:
        downloader = self.downloader or self._default_downloader
        accepts_progress = True
        try:
            parameters = inspect.signature(downloader).parameters.values()
        except (TypeError, ValueError):
            parameters = ()
        else:
            accepts_progress = any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                or (
                    parameter.name == "progress"
                    and parameter.kind
                    in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
                )
                for parameter in parameters
            )
        if accepts_progress:
            downloader(url, destination, expected_sha256, progress=progress)
        else:
            downloader(url, destination, expected_sha256)

    def _runtime_asset(self) -> Tuple[str, str, str]:
        try:
            from . import easy
            from .fullbundle import platform_key
        except Exception as exc:
            raise EmbeddedRuntimeError(f"runtime catalog is unavailable: {exc}") from None
        os_name, arch = platform_key()
        asset = getattr(easy, "PINNED_LLAMA", {}).get((os_name, arch))
        digest = getattr(easy, "PINNED_LLAMA_SHA256", {}).get((os_name, arch), "")
        if not asset or not digest:
            raise EmbeddedRuntimeError(
                f"no pinned llama.cpp runtime is available for {os_name}/{arch}. "
                "Place a local llama-server binary in the app runtime/llama folder."
            )
        url, name = asset[0], asset[1]
        return str(url), str(name), str(digest)

    def _extract_runtime(
        self,
        archive: Path,
        destination: Path,
        *,
        archive_sha256: str = "",
        archive_name: str = "",
    ) -> None:
        """Install the complete extracted runtime tree atomically.

        The archive's binary, DLLs and shared libraries must stay together; a
        lone ``llama-server`` file cannot start on Windows or on Linux/macOS
        builds that ship shared libraries.  Extraction goes into a sibling
        staging folder, is validated, gets a file manifest, then replaces the
        runtime folder in one rename.
        """
        if is_link_like(destination):
            raise EmbeddedRuntimeError(
                "the local AI runtime folder is a link or junction; remove it before provisioning"
            )
        self._check_link_ancestors(destination, self.app_root)
        ensure_private_dir(destination.parent)
        staging = destination.with_name(destination.name + ".provision")
        backup = destination.with_name(destination.name + ".old")
        for stale in (staging, backup):
            if is_link_like(stale):
                stale.unlink()
            elif stale.is_dir():
                shutil.rmtree(stale, ignore_errors=True)
            elif stale.exists():
                stale.unlink()
        ensure_private_dir(staging)
        moved_old = False
        installed = False
        try:
            if self.extractor is not None:
                self.extractor(archive, staging)
            else:
                from .fullbundle import extract

                try:
                    extract(archive, staging)
                except SystemExit as exc:
                    raise EmbeddedRuntimeError(
                        f"the runtime archive could not be extracted: {exc}"
                    ) from None
                except Exception as exc:
                    raise EmbeddedRuntimeError(
                        f"the runtime archive was refused or could not be extracted safely: {exc}"
                    ) from None
            self._validate_extracted_tree(staging)
            staged_binary = self._resolve_staged_binary(staging)
            if staged_binary is None:
                raise EmbeddedRuntimeError(
                    "the runtime archive did not contain a llama-server binary; "
                    "the archive may not match this computer"
                )
            if os.name == "posix":
                try:
                    staged_binary.chmod(staged_binary.stat().st_mode | 0o111)
                except OSError:
                    pass
            self._write_runtime_manifest(
                staging,
                staged_binary,
                archive_sha256=archive_sha256,
                archive_name=archive_name,
            )
            if destination.exists() or is_link_like(destination):
                if is_link_like(destination) or destination.is_file():
                    destination.unlink()
                else:
                    shutil.move(str(destination), str(backup))
                    moved_old = True
            try:
                os.replace(str(staging), str(destination))
            except OSError:
                shutil.move(str(staging), str(destination))
            installed = True
        except EmbeddedRuntimeError:
            raise
        except Exception as exc:
            raise EmbeddedRuntimeError(
                f"the local AI runtime could not be installed: {exc}"
            ) from None
        finally:
            if not installed:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                if moved_old and backup.exists() and not destination.exists():
                    try:
                        shutil.move(str(backup), str(destination))
                    except OSError:
                        pass
            elif backup.exists():
                shutil.rmtree(backup, ignore_errors=True)

    def provision(
        self,
        model_key: str = DEFAULT_MODEL_KEY,
        allow_download: bool = False,
        progress: Optional[Callable[[int, Optional[int]], None]] = None,
        _phase_callback: Optional[Callable[[str, str], None]] = None,
        _download_callback: Optional[Callable[[str, str, int], None]] = None,
    ) -> Dict[str, Any]:
        """Download the pinned runtime and model after explicit permission.

        This is the only method that touches the network.  Calling it without
        ``allow_download=True`` gives an actionable error and changes nothing.
        Disk, RAM and model-size limits are checked before anything downloads.
        """
        key = str(model_key or DEFAULT_MODEL_KEY).strip().lower()
        if key not in MODELS:
            raise EmbeddedRuntimeError(
                f"unknown local model '{key}'; choose one of: {', '.join(self._catalog_keys())}"
            )
        if not allow_download:
            raise EmbeddedRuntimeError(
                "downloading the local model needs explicit permission; "
                "call provision(model_key, allow_download=True) after the user agrees"
            )
        spec = MODELS[key]

        def notify_phase(phase: str, message: str) -> None:
            if not callable(_phase_callback):
                return
            try:
                _phase_callback(phase, message)
            except Exception:  # noqa: BLE001 - progress hints must not break setup
                pass

        def notify_download(kind: str, filename: str, resume_bytes: int) -> None:
            if not callable(_download_callback):
                return
            try:
                _download_callback(kind, filename, int(resume_bytes))
            except Exception:  # noqa: BLE001 - job hints must not break setup
                pass

        notify_phase("checking", "Checking limits and local files")
        self._enforce_spec_fit(key, spec)
        with self._lock:
            filename = str(spec.get("file") or "")
            expected_model_sha = str(spec.get("sha256") or "").strip().lower()
            repo = str(spec.get("repo") or "")
            if not filename or not repo or not re.fullmatch(r"[0-9a-f]{64}", expected_model_sha):
                raise EmbeddedRuntimeError(
                    f"the catalog entry for '{key}' has no pinned model checksum"
                )
            self._check_link_ancestors(self.models_dir, self.app_root)
            self._check_link_ancestors(self.runtime_dir, self.app_root)
            self._check_link_ancestors(self.log_path, self.root)
            destination = self.models_dir / filename
            if is_link_like(destination):
                raise EmbeddedRuntimeError(
                    f"the model path is a link or junction; remove it before downloading: {destination}"
                )
            model_ok = False
            if destination.is_file():
                try:
                    model_ok = _sha256_file(destination) == expected_model_sha
                except OSError:
                    model_ok = False
            runtime_binary = self._runtime_binary()
            runtime_needs_install = runtime_binary is None
            if runtime_binary is not None:
                try:
                    self._verify_runtime(runtime_binary)
                except EmbeddedRuntimeError:
                    # A damaged managed runtime is reinstalled from the pinned
                    # archive (after its checksum passes) rather than reused.
                    runtime_needs_install = True
            model_gb = _model_gb(spec)
            model_partial_bytes = 0 if model_ok else self._part_size(destination)
            model_download_gb = (
                0.0
                if model_ok
                else max(0.0, model_gb - model_partial_bytes / (1024 ** 3))
            )
            runtime_download_gb = 0.0
            if runtime_needs_install:
                runtime_download_gb = RUNTIME_ARCHIVE_ESTIMATE_GB
                runtime_archive_name = ""
                try:
                    _runtime_url, runtime_archive_name, _runtime_sha = self._runtime_asset()
                except Exception:
                    runtime_archive_name = ""
                if runtime_archive_name:
                    runtime_archive = self.downloads_dir / runtime_archive_name
                    try:
                        runtime_archive_present = runtime_archive.is_file() and not is_link_like(
                            runtime_archive
                        )
                    except OSError:
                        runtime_archive_present = False
                    if runtime_archive_present:
                        runtime_download_gb = 0.0
                    else:
                        runtime_download_gb = max(
                            0.0,
                            RUNTIME_ARCHIVE_ESTIMATE_GB
                            - self._part_size(runtime_archive) / (1024 ** 3),
                        )
            extra_disk_gb = round(model_download_gb + runtime_download_gb, 3)
            reasons = self._check_fit_reasons(
                required_ram_gb=_required_ram_gb(spec),
                required_disk_gb=extra_disk_gb,
                required_vram_gb=_model_vram_gb(spec),
                model_gb=model_gb,
            )
            if reasons:
                raise EmbeddedRuntimeError(
                    f"model '{key}' does not fit your system limits: "
                    + "; ".join(reasons)
                )
            self._enforce_free_disk(extra_disk_gb)
            ensure_private_dir(self.state_dir)
            self.models_dir.mkdir(parents=True, exist_ok=True)
            if not model_ok:
                notify_phase("downloading_model", f"Downloading {filename}")
                notify_download("model", filename, model_partial_bytes)
                url = f"https://huggingface.co/{repo}/resolve/main/{filename}?download=true"
                try:
                    self._call_downloader(url, destination, expected_model_sha, progress)
                except EmbeddedRuntimeError:
                    raise
                except Exception as exc:
                    raise EmbeddedRuntimeError(
                        f"the local model could not be downloaded: {exc}"
                    ) from None
                if is_link_like(destination) or not destination.is_file():
                    raise EmbeddedRuntimeError("the download did not produce a model file")
                notify_phase("verifying_model", f"Verifying {filename}")
                actual = _sha256_file(destination)
                if actual != expected_model_sha:
                    try:
                        destination.unlink()
                    except OSError:
                        pass
                    raise EmbeddedRuntimeError(
                        f"the downloaded model failed its SHA-256 check "
                        f"(expected {expected_model_sha[:12]}..., got {actual[:12]}...); "
                        "the bad file was removed"
                    )
                harden_file(destination)
                model_sha = actual
            else:
                model_sha = expected_model_sha
            try:
                self._record_model_manifest(
                    filename, model_sha, destination.stat().st_size, key
                )
            except OSError as exc:
                raise EmbeddedRuntimeError(
                    f"the verified model record could not be saved: {exc}"
                ) from None

            runtime_binary = self._runtime_binary()
            if runtime_needs_install or runtime_binary is None:
                self.runtime_dir.parent.mkdir(parents=True, exist_ok=True)
                self.downloads_dir.mkdir(parents=True, exist_ok=True)
                url, archive_name, runtime_sha = self._runtime_asset()
                archive = self.downloads_dir / archive_name
                runtime_ok = False
                if archive.is_file():
                    try:
                        runtime_ok = _sha256_file(archive) == runtime_sha
                    except OSError:
                        runtime_ok = False
                if not runtime_ok:
                    notify_phase("downloading_runtime", f"Downloading {archive_name}")
                    notify_download("runtime", archive_name, self._part_size(archive))
                    try:
                        self._call_downloader(url, archive, runtime_sha, progress)
                    except Exception as exc:
                        raise EmbeddedRuntimeError(
                            f"the local AI runtime could not be downloaded: {exc}"
                        ) from None
                    if not archive.is_file():
                        raise EmbeddedRuntimeError("the runtime download produced no archive")
                    notify_phase("verifying_runtime", f"Verifying {archive_name}")
                    actual = _sha256_file(archive)
                    if actual != runtime_sha:
                        try:
                            archive.unlink()
                        except OSError:
                            pass
                        raise EmbeddedRuntimeError(
                            "the downloaded llama.cpp runtime failed its SHA-256 check; "
                            "the bad archive was removed"
                        )
                notify_phase("extracting_runtime", "Installing the local engine")
                try:
                    self._extract_runtime(
                        archive,
                        self.runtime_dir,
                        archive_sha256=runtime_sha,
                        archive_name=archive_name,
                    )
                except EmbeddedRuntimeError:
                    raise
                except Exception as exc:
                    raise EmbeddedRuntimeError(
                        f"the local AI runtime could not be extracted: {exc}"
                    ) from None
                runtime_binary = self._runtime_binary()
                if runtime_binary is None:
                    raise EmbeddedRuntimeError(
                        "the runtime was downloaded but no llama-server binary was found; "
                        "the archive may not match this computer"
                    )
                self._verify_runtime(runtime_binary)
                try:
                    archive.unlink()
                except OSError:
                    pass
            self._selected_key = key
            self._last_error = ""
            if not _boolean(self._limits().get("on_demand_model", True)):
                notify_phase("starting_model", "Starting the local model")
                # The user explicitly turned on-demand loading off.  They
                # already gave permission to install, so start the installed
                # model now; if it cannot start, keep the install and report.
                try:
                    return self.start()
                except EmbeddedRuntimeError as exc:
                    self._last_error = str(exc)
            notify_phase("finishing", "Saving the local model record")
            return self._status_locked()

    # ------------------------------------------------------------------
    # lazy process start / stop
    # ------------------------------------------------------------------
    def _find_free_port(self, preferred: Sequence[int]) -> int:
        ports: List[int] = []
        env_port = str(os.environ.get("OFFGRID_COMMAND_MODEL_PORT", "") or "").strip()
        if env_port:
            try:
                numeric = int(env_port)
                if 1 <= numeric <= 65535:
                    ports.append(numeric)
            except ValueError:
                pass
        for port in preferred:
            if port not in ports:
                ports.append(int(port))
        for port in ports:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                try:
                    sock.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _context_size(self) -> int:
        raw = str(os.environ.get("OFFGRID_COMMAND_MODEL_CONTEXT", "") or "").strip()
        try:
            value = int(raw) if raw else DEFAULT_CONTEXT
        except ValueError:
            value = DEFAULT_CONTEXT
        return max(MIN_CONTEXT, min(MAX_CONTEXT, value))

    def _close_log_locked(self) -> None:
        handle = self._log_handle
        self._log_handle = None
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass

    def _terminate_child_locked(self) -> None:
        child = self._child
        self._child = None
        self._owned = False
        if child is not None:
            try:
                alive = child.poll() is None
            except Exception:
                alive = True
            if alive:
                try:
                    child.terminate()
                except Exception:
                    pass
                waited = False
                if hasattr(child, "wait"):
                    try:
                        child.wait(timeout=5)
                        waited = True
                    except Exception:
                        waited = False
                if not waited:
                    try:
                        child.kill()
                    except Exception:
                        pass
                    if hasattr(child, "wait"):
                        try:
                            child.wait(timeout=2)
                        except Exception:
                            pass
        self._close_log_locked()

    def start(self, wait_seconds: float = DEFAULT_WAIT_SECONDS) -> Dict[str, Any]:
        """Start the pinned local runtime for the selected model on demand."""
        with self._lock:
            current = self._status_locked()
            if current["state"] == "running":
                return current
            # Invalidate any old guard from a previous run before a new child
            # is started.  A late callback from that guard is then ignored.
            self._guard_generation += 1
            old_guard = self._guard
            if old_guard is not None:
                try:
                    old_guard.stop(join=False)
                except Exception:
                    pass
                self._guard = None
            if self._child is not None:
                self._terminate_child_locked()
            binary = self._runtime_binary()
            key = self._selected_key or self._detect_model_key()
            model_path = self._model_path(key)
            if binary is None or model_path is None:
                raise EmbeddedRuntimeError(
                    "the independent local model is not installed yet. "
                    "Run provision(model_key, allow_download=True) with your permission first; "
                    "nothing was downloaded or started."
                )
            try:
                self._verify_runtime(binary)
                self._verify_model_file(model_path)
            except EmbeddedRuntimeError as exc:
                self._last_error = str(exc)
                raise
            if key in MODELS:
                self._enforce_spec_fit(key, MODELS[key])
            else:
                self._enforce_custom_model_fit(model_path)
            limits = self._limits()
            ports = list(PREFERRED_PORTS)
            try:
                if self.port_finder is not None:
                    port = int(self.port_finder(ports))
                else:
                    port = self._find_free_port(ports)
            except EmbeddedRuntimeError:
                raise
            except Exception as exc:
                raise EmbeddedRuntimeError(f"no free local port for the model: {exc}") from None
            if not (1 <= port <= 65535):
                raise EmbeddedRuntimeError("the model server port is not valid")
            endpoint = f"http://127.0.0.1:{port}/v1"
            command = [
                str(binary),
                "-m",
                str(model_path),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "-c",
                str(self._context_size()),
                "--threads",
                str(self._threads(limits)),
                "--jinja",
            ]
            # Pinned llama.cpp assets are CPU-only builds.  GPU requests are
            # stored in the profile for other tools, but this runtime passes
            # no GPU flags and reports gpu_supported/gpu_enabled honestly.
            try:
                self._check_link_ancestors(self.log_path, self.root)
                ensure_private_dir(self.state_dir)
                if is_link_like(self.log_path):
                    raise EmbeddedRuntimeError(
                        "the model log path is a link or junction"
                    )
                self._log_handle = self.log_path.open("ab")
            except EmbeddedRuntimeError:
                raise
            except OSError as exc:
                raise EmbeddedRuntimeError(f"could not open the model log: {exc}") from None
            self._starting = True
            self._last_error = ""
            try:
                child = self.process_factory(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=self._log_handle,
                    stderr=subprocess.STDOUT,
                    cwd=str(self.app_root),
                )
            except Exception as exc:
                self._starting = False
                self._close_log_locked()
                self._last_error = f"the local model could not start: {exc}"
                raise EmbeddedRuntimeError(self._last_error) from None
            self._child = child
            self._owned = True
            self._endpoint = endpoint
            deadline = time.monotonic() + max(0.05, min(120.0, float(wait_seconds or 0.05)))
            ready = False
            while True:
                try:
                    exited = child.poll() is not None
                except Exception:
                    exited = False
                if exited:
                    self._last_error = (
                        "the local model exited before it became ready; "
                        f"check {self.log_path}"
                    )
                    break
                if self._probe_safe(endpoint):
                    ready = True
                    break
                if time.monotonic() >= deadline:
                    self._last_error = (
                        "the local model did not answer in time; "
                        f"check {self.log_path}"
                    )
                    break
                remaining = max(0.0, deadline - time.monotonic())
                self.sleep(min(0.25, max(0.01, remaining)))
            self._starting = False
            if not ready:
                self._terminate_child_locked()
                self._endpoint = ""
                raise EmbeddedRuntimeError(self._last_error)
            self._selected_key = key
            self._guard_breach = None
            if self._guard_enabled:
                try:
                    guard = self._build_guard_locked(key)
                    self._guard = guard
                    guard.start()
                except Exception as exc:  # pragma: no cover - thread failure
                    self._guard = None
                    self._terminate_child_locked()
                    self._endpoint = ""
                    self._last_error = f"the resource guard could not start: {exc}"
                    raise EmbeddedRuntimeError(self._last_error) from None
            return self._status_locked()

    def ensure_running(self, wait_seconds: float = DEFAULT_WAIT_SECONDS) -> Dict[str, Any]:
        return self.start(wait_seconds=wait_seconds)

    def stop(self) -> Dict[str, Any]:
        # Stop and join the guard before taking the runtime lock.  The guard
        # callback also takes the runtime lock, so holding it here while
        # joining could deadlock.
        guard = self._guard
        if guard is not None:
            try:
                guard.stop(join=True)
            except Exception:
                pass
        with self._lock:
            self._guard_generation += 1
            self._terminate_child_locked()
            self._endpoint = ""
            self._starting = False
            self._last_error = ""
            return self._status_locked()

    # ------------------------------------------------------------------
    # provider integration
    # ------------------------------------------------------------------
    def provider(self) -> Any:
        status = self.status()
        if status["state"] != "running":
            status = self.start()
        endpoint = str(status.get("endpoint") or "")
        if not endpoint:
            raise EmbeddedRuntimeError("the local model server is not running")
        if self.provider_factory is not None:
            config = copy.copy(self.config)
            config.endpoint = endpoint
            config.model = ""
            return self.provider_factory(config)
        from .providers import LocalProvider

        config = copy.copy(self.config)
        config.endpoint = endpoint
        config.model = ""
        config.endpoints = ()
        config.fleet = False
        return LocalProvider(config)

    def chat(self, messages: Sequence[Any], **kwargs: Any) -> Any:
        """Ensure the embedded model is running, then send one chat request."""
        provider = self.provider()
        if not hasattr(provider, "chat"):
            raise EmbeddedRuntimeError("the local model provider cannot answer chat")
        return provider.chat(messages, **kwargs)

    def __enter__(self) -> "EmbeddedRuntime":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.stop()
        return False
