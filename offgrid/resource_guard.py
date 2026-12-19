"""Live memory and disk guard for the embedded local model.

The profile limits are checked before a model starts, but a small model can
still use more memory than expected once it loads its context, and a disk can
fill while it runs.  This module watches the running child at a slow interval,
stops it before the saved limits are crossed, and keeps a short private event
log of any limit stop.

Only the Python standard library is used.  Sampling is best effort: when a
platform cannot report memory or heat, the sample is ``None`` and the guard
does not guess.
"""

from __future__ import annotations

import copy
import glob
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

GIB = 1024 ** 3
GUARD_EVENTS_FILENAME = "guard-events.jsonl"
DEFAULT_GUARD_INTERVAL_SECONDS = 2.0
MIN_GUARD_INTERVAL_SECONDS = 0.01
MAX_GUARD_EVENTS = 100
MAX_GUARD_EVENT_BYTES = 64 * 1024
MIN_FREE_DISK_GB = 0.1
MAX_SCAN_FILES = 50_000
FIT_HEADROOM = 1.25

_EVENT_REASONS = ("ram_limit", "disk_limit", "disk_low")
_METRIC_KEYS = (
    "process_rss_gb",
    "ram_limit_gb",
    "disk_used_gb",
    "disk_limit_gb",
    "free_disk_gb",
    "min_free_disk_gb",
    "battery_percent",
    "thermal_c",
)
_SECRET_RE = re.compile(
    r"(?i)(bearer\s+\S+|(?:token|secret|password|passwd|api[_-]?key|access[_-]?key)"
    r"\s*[:=]\s*['\"]?[^\s'\",;]+)"
)
_VM_RSS_RE = re.compile(r"^VmRSS:\s+(\d+)\s+kB", re.MULTILINE)


class GuardError(RuntimeError):
    """A guard event could not be read or written safely."""


def _clean_text(value: Any, limit: int = 240) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    text = _SECRET_RE.sub("[redacted]", text)
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _finite_number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _clean_limit(value: Any) -> Optional[float]:
    number = _finite_number(value)
    if number is None or number < 0:
        return None
    return number


def _clean_metrics(raw: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    for key in _METRIC_KEYS:
        if key not in raw:
            continue
        number = _finite_number(raw.get(key))
        if number is not None:
            out[key] = round(number, 4)
    return out


def _sanitize_event(raw: Any) -> Dict[str, Any]:
    """Return only whitelisted, secret-free fields for one guard event."""
    source = raw if isinstance(raw, dict) else {}
    at = _finite_number(source.get("at"))
    if at is None or at < 0:
        at = 0.0
    reasons_raw = source.get("reasons")
    reasons: List[str] = []
    if isinstance(reasons_raw, (list, tuple)):
        for item in reasons_raw:
            name = str(item or "")
            if name in _EVENT_REASONS and name not in reasons:
                reasons.append(name)
    event: Dict[str, Any] = {
        "at": round(at, 3),
        "kind": "guard",
        "event": "model_stopped",
        "reasons": reasons,
        "message": _clean_text(source.get("message"), 300),
        "metrics": _clean_metrics(source.get("metrics")),
    }
    model = _clean_text(source.get("model"), 120)
    if model:
        event["model"] = model
    return event


def _load_events(path: Path) -> List[Dict[str, Any]]:
    path = Path(path)
    if is_link_like(path) or not path.is_file():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    events: List[Dict[str, Any]] = []
    # A damaged or very large file is read from the end only; the log is
    # bounded by design and never contains secrets.
    lines = raw.splitlines()[-MAX_GUARD_EVENTS * 2 :]
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            events.append(_sanitize_event(item))
    return events[-MAX_GUARD_EVENTS:]


def append_guard_event(path: Path, event: Dict[str, Any]) -> Dict[str, Any]:
    """Atomically append one sanitized event and keep the log bounded."""
    target = Path(path)
    if is_link_like(target):
        raise GuardError("the guard event log is a symbolic link; refusing to write")
    ensure_private_dir(target.parent)
    clean = _sanitize_event(event)
    events = _load_events(target)
    events.append(clean)
    events = events[-MAX_GUARD_EVENTS:]
    while events:
        payload = "".join(
            json.dumps(item, ensure_ascii=True, sort_keys=True) + "\n"
            for item in events
        )
        if len(payload.encode("utf-8")) <= MAX_GUARD_EVENT_BYTES or len(events) == 1:
            break
        events.pop(0)
    try:
        write_private_text(target, payload)
        harden_file(target)
    except OSError as exc:
        raise GuardError(f"the guard event log could not be written: {exc}") from None
    return clean


def read_guard_events(path: Path, limit: int = 20) -> List[Dict[str, Any]]:
    """Read the newest sanitized guard events.  Never writes."""
    try:
        count = int(limit)
    except (TypeError, ValueError):
        count = 20
    count = max(0, min(MAX_GUARD_EVENTS, count))
    if count == 0:
        return []
    return copy.deepcopy(_load_events(Path(path))[-count:])


# ---------------------------------------------------------------------------
# sampling helpers
# ---------------------------------------------------------------------------

def _windows_process_rss_bytes(pid: int) -> Optional[int]:
    try:
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

        handle = None
        for access in (0x0400 | 0x0010, 0x1000 | 0x0010):
            handle = kernel32.OpenProcess(access, False, int(pid))
            if handle:
                break
        if not handle:
            return None
        try:
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(ProcessMemoryCounters)
            ok = psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            )
            if not ok:
                return None
            value = int(counters.WorkingSetSize)
            return value if value > 0 else None
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None


def process_rss_bytes(pid: Any) -> Optional[int]:
    """Best-effort resident memory of one process, in bytes, or ``None``."""
    try:
        number = int(pid)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    if os.name == "nt":
        return _windows_process_rss_bytes(number)
    proc_status = Path("/proc") / str(number) / "status"
    try:
        if proc_status.is_file():
            text = proc_status.read_text(encoding="utf-8", errors="replace")
            found = _VM_RSS_RE.search(text)
            if found:
                value = int(found.group(1)) * 1024
                return value if value > 0 else None
    except OSError:
        pass
    try:
        result = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(number)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1.5,
            check=False,
        )
        if getattr(result, "returncode", 1) != 0:
            return None
        for line in str(getattr(result, "stdout", "") or "").splitlines():
            line = line.strip()
            if line.isdigit():
                value = int(line) * 1024
                return value if value > 0 else None
    except Exception:
        return None
    return None


def _existing_anchor(path: Path) -> Path:
    candidate = Path(path).expanduser()
    try:
        candidate = candidate.resolve()
    except OSError:
        pass
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    return candidate


def free_disk_gb(path: Any) -> Optional[float]:
    """Free disk space in GB for a path, or ``None`` when unavailable."""
    if path is None:
        return None
    try:
        usage = shutil.disk_usage(str(_existing_anchor(Path(path))))
        return max(0.0, float(usage.free) / GIB)
    except (OSError, ValueError):
        return None


def directory_usage_gb(
    paths: Iterable[Any], max_files: int = MAX_SCAN_FILES
) -> Optional[float]:
    """Sum regular files under *paths* without following links."""
    total = 0
    seen = 0
    looked = False
    for raw in paths or ():
        try:
            root = Path(raw)
        except TypeError:
            continue
        try:
            if is_link_like(root) or not root.exists():
                continue
            looked = True
            if root.is_file():
                try:
                    info = root.lstat()
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    total += int(info.st_size)
                    seen += 1
                continue
            for current, dirnames, filenames in os.walk(root, followlinks=False):
                base = Path(current)
                dirnames[:] = [
                    name
                    for name in dirnames
                    if not is_link_like(base / name)
                ]
                for name in filenames:
                    candidate = base / name
                    try:
                        if is_link_like(candidate):
                            continue
                        info = candidate.lstat()
                    except OSError:
                        continue
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    total += int(info.st_size)
                    seen += 1
                    if seen >= max_files:
                        return total / GIB
        except OSError:
            continue
    if not looked:
        return None
    return total / GIB


def _read_linux_number(pattern: str, low: float, high: float) -> Optional[float]:
    try:
        names = sorted(glob.glob(pattern))
    except Exception:
        return None
    for name in names[:4]:
        try:
            value = float(Path(name).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if value > 1000 and high <= 200:
            value = value / 1000.0
        if low <= value <= high:
            return round(value, 1)
    return None


def read_battery_percent() -> Optional[float]:
    """Read battery charge from Linux sysfs when it is easy; else ``None``."""
    if not sys.platform.startswith("linux"):
        return None
    value = _read_linux_number("/sys/class/power_supply/BAT*/capacity", 0.0, 100.0)
    if value is not None:
        return value
    return _read_linux_number("/sys/class/power_supply/battery/capacity", 0.0, 100.0)


def read_thermal_c() -> Optional[float]:
    """Read a thermal zone temperature in Celsius on Linux when available."""
    if not sys.platform.startswith("linux"):
        return None
    return _read_linux_number("/sys/class/thermal/thermal_zone*/temp", -20.0, 150.0)


def fit_estimate(
    *,
    model_gb: float = 0.0,
    required_ram_gb: float = 0.0,
    observed_rss_gb: Optional[float] = None,
    ram_limit_gb: Optional[float] = None,
    headroom: float = FIT_HEADROOM,
) -> Dict[str, Any]:
    """Turn a measured run into a simple fit estimate.

    The catalog requirement is the minimum.  When a real run gave an observed
    resident memory value, the recommendation adds headroom above that value
    so the next start has room to load the model and context.
    """
    model_value = max(0.0, _finite_number(model_gb) or 0.0)
    required = max(0.0, _finite_number(required_ram_gb) or 0.0)
    observed = _finite_number(observed_rss_gb)
    if observed is not None and observed < 0:
        observed = None
    ratio = _finite_number(headroom)
    if ratio is None or ratio < 1.0:
        ratio = FIT_HEADROOM
    recommended = required
    if observed is not None and observed > 0:
        recommended = max(recommended, observed * ratio)
    limit = _clean_limit(ram_limit_gb)
    used_for_level = observed if observed is not None else (required or None)
    verdict = "unknown"
    fits_limits = True
    reasons: List[str] = []
    if limit is not None and used_for_level is not None:
        if used_for_level > limit + 1e-9:
            verdict = "does_not_fit"
            fits_limits = False
            reasons.append(
                f"observed {used_for_level:g} GB is above the {limit:g} GB RAM limit"
            )
        elif recommended > limit + 1e-9 or used_for_level > limit * 0.8 + 1e-9:
            verdict = "tight"
            reasons.append(
                f"the model used {used_for_level:g} GB of a {limit:g} GB RAM limit"
            )
        else:
            verdict = "good"
    return {
        "model_gb": round(model_value, 3),
        "required_ram_gb": round(required, 2),
        "observed_rss_gb": round(observed, 3) if observed is not None else None,
        "recommended_ram_gb": round(recommended, 2),
        "ram_limit_gb": round(limit, 2) if limit is not None else None,
        "headroom": round(ratio, 2),
        "fits_limits": bool(fits_limits),
        "verdict": verdict,
        "reasons": reasons,
    }


# ---------------------------------------------------------------------------
# live guard
# ---------------------------------------------------------------------------

class ResourceGuard:
    """Watch one local model process and stop it when saved limits are crossed.

    ``rss_sampler(pid)`` returns bytes or ``None``.  ``free_disk_sampler()``
    and ``disk_used_sampler()`` return GB or ``None``.  All samplers and the
    clock can be injected for tests.  The guard calls ``on_breach(event)``
    once after it writes the event; it never restarts the process itself.
    """

    def __init__(
        self,
        *,
        ram_limit_gb: Any = None,
        disk_limit_gb: Any = None,
        pid_getter: Callable[[], Any],
        on_breach: Optional[Callable[[Dict[str, Any]], None]] = None,
        used_roots: Sequence[Any] = (),
        free_disk_path: Any = None,
        event_log_path: Any = None,
        interval: Any = DEFAULT_GUARD_INTERVAL_SECONDS,
        rss_sampler: Optional[Callable[[Any], Optional[int]]] = None,
        free_disk_sampler: Optional[Callable[[], Optional[float]]] = None,
        disk_used_sampler: Optional[Callable[[], Optional[float]]] = None,
        battery_sampler: Optional[Callable[[], Optional[float]]] = None,
        thermal_sampler: Optional[Callable[[], Optional[float]]] = None,
        clock: Callable[[], float] = time.time,
        model: str = "",
        low_free_disk_gb: Any = MIN_FREE_DISK_GB,
    ) -> None:
        self.ram_limit_gb = _clean_limit(ram_limit_gb)
        self.disk_limit_gb = _clean_limit(disk_limit_gb)
        self.pid_getter = pid_getter
        self.on_breach = on_breach
        self.used_roots = tuple(used_roots or ())
        self.free_disk_path = free_disk_path
        self.event_log_path = Path(event_log_path) if event_log_path else None
        interval_value = _finite_number(interval)
        if interval_value is None:
            interval_value = DEFAULT_GUARD_INTERVAL_SECONDS
        self.interval = max(MIN_GUARD_INTERVAL_SECONDS, interval_value)
        self.rss_sampler = rss_sampler or process_rss_bytes
        self.free_disk_sampler = free_disk_sampler
        self.disk_used_sampler = disk_used_sampler
        self.battery_sampler = battery_sampler
        self.thermal_sampler = thermal_sampler
        self.clock = clock or time.time
        self.model = _clean_text(model, 120)
        low = _clean_limit(low_free_disk_gb)
        if low is None:
            low = MIN_FREE_DISK_GB
        self.low_free_disk_gb = low
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state = "stopped"
        self._metrics: Dict[str, Any] = {}
        self._breach: Optional[Dict[str, Any]] = None
        self._log_error = ""
        self._callback_error = ""

    # -- sampling ------------------------------------------------------
    def _sample(self) -> Dict[str, Any]:
        pid: Any = None
        try:
            pid = self.pid_getter()
        except Exception:
            pid = None
        rss_bytes: Optional[int] = None
        try:
            raw_rss = self.rss_sampler(pid) if self.rss_sampler is not None else None
            number = _finite_number(raw_rss)
            if number is not None and number >= 0:
                rss_bytes = int(number)
        except Exception:
            rss_bytes = None
        rss_gb = round(rss_bytes / GIB, 4) if rss_bytes is not None else None

        if self.free_disk_sampler is not None:
            try:
                free = _finite_number(self.free_disk_sampler())
            except Exception:
                free = None
        elif self.free_disk_path is not None:
            free = free_disk_gb(self.free_disk_path)
        else:
            free = None
        if free is not None and free < 0:
            free = None

        if self.disk_used_sampler is not None:
            try:
                used = _finite_number(self.disk_used_sampler())
            except Exception:
                used = None
        elif self.used_roots:
            used = directory_usage_gb(self.used_roots)
        else:
            used = None
        if used is not None and used < 0:
            used = None

        battery: Optional[float] = None
        try:
            battery_fn = self.battery_sampler or read_battery_percent
            battery = _finite_number(battery_fn())
        except Exception:
            battery = None
        if battery is not None and not (0.0 <= battery <= 100.0):
            battery = None

        thermal: Optional[float] = None
        try:
            thermal_fn = self.thermal_sampler or read_thermal_c
            thermal = _finite_number(thermal_fn())
        except Exception:
            thermal = None
        if thermal is not None and not (-50.0 <= thermal <= 200.0):
            thermal = None

        return {
            "checked_at": round(float(self.clock()), 3),
            "process_rss_gb": round(rss_gb, 4) if rss_gb is not None else None,
            "free_disk_gb": round(free, 4) if free is not None else None,
            "disk_used_gb": round(used, 4) if used is not None else None,
            "battery_percent": round(battery, 1) if battery is not None else None,
            "thermal_c": round(thermal, 1) if thermal is not None else None,
        }

    def _breach_reasons(self, metrics: Dict[str, Any]) -> List[str]:
        reasons: List[str] = []
        rss = _finite_number(metrics.get("process_rss_gb"))
        if (
            self.ram_limit_gb is not None
            and rss is not None
            and rss > self.ram_limit_gb + 1e-9
        ):
            reasons.append("ram_limit")
        used = _finite_number(metrics.get("disk_used_gb"))
        if (
            self.disk_limit_gb is not None
            and used is not None
            and used > self.disk_limit_gb + 1e-9
        ):
            reasons.append("disk_limit")
        free = _finite_number(metrics.get("free_disk_gb"))
        if (
            self.low_free_disk_gb is not None
            and free is not None
            and free < self.low_free_disk_gb - 1e-9
        ):
            reasons.append("disk_low")
        return reasons

    def _message(self, reasons: Sequence[str], metrics: Dict[str, Any]) -> str:
        parts: List[str] = []
        rss = _finite_number(metrics.get("process_rss_gb"))
        used = _finite_number(metrics.get("disk_used_gb"))
        free = _finite_number(metrics.get("free_disk_gb"))
        if "ram_limit" in reasons:
            parts.append(
                "memory use is "
                + (f"{rss:g} GB" if rss is not None else "unknown")
                + ", above the "
                + (f"{self.ram_limit_gb:g} GB" if self.ram_limit_gb is not None else "saved")
                + " RAM limit"
            )
        if "disk_limit" in reasons:
            parts.append(
                "OffGrid data uses "
                + (f"{used:g} GB" if used is not None else "unknown")
                + ", above the "
                + (f"{self.disk_limit_gb:g} GB" if self.disk_limit_gb is not None else "saved")
                + " disk limit"
            )
        if "disk_low" in reasons:
            parts.append(
                "free disk space is "
                + (f"{free:g} GB" if free is not None else "unknown")
                + f", below the {self.low_free_disk_gb:g} GB safe reserve"
            )
        if not parts:
            return "a saved system limit was crossed"
        return "Stopped the local model because " + "; ".join(parts) + "."

    def _event_for(
        self, reasons: Sequence[str], metrics: Dict[str, Any]
    ) -> Dict[str, Any]:
        event_metrics = {
            "process_rss_gb": metrics.get("process_rss_gb"),
            "ram_limit_gb": self.ram_limit_gb,
            "disk_used_gb": metrics.get("disk_used_gb"),
            "disk_limit_gb": self.disk_limit_gb,
            "free_disk_gb": metrics.get("free_disk_gb"),
            "min_free_disk_gb": self.low_free_disk_gb,
            "battery_percent": metrics.get("battery_percent"),
            "thermal_c": metrics.get("thermal_c"),
        }
        return _sanitize_event(
            {
                "at": metrics.get("checked_at") or self.clock(),
                "kind": "guard",
                "event": "model_stopped",
                "reasons": list(reasons),
                "message": self._message(reasons, metrics),
                "metrics": event_metrics,
                "model": self.model,
            }
        )

    def run_once(self) -> Dict[str, Any]:
        """Take one sample and stop the guard with a breach if a limit is crossed."""
        with self._lock:
            if self._state == "breached":
                return copy.deepcopy(self._metrics)
            metrics = self._sample()
            self._metrics = metrics
            reasons = self._breach_reasons(metrics)
            if not reasons:
                return copy.deepcopy(metrics)
            event = self._event_for(reasons, metrics)
            self._breach = event
            self._state = "breached"
            self._stop_event.set()
            if self.event_log_path is not None:
                try:
                    append_guard_event(self.event_log_path, event)
                except Exception as exc:
                    self._log_error = _clean_text(exc, 200)
            callback = self.on_breach
        if callback is not None:
            try:
                callback(copy.deepcopy(event))
            except Exception as exc:
                with self._lock:
                    self._callback_error = _clean_text(exc, 200)
        return copy.deepcopy(metrics)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self.run_once()
            if self._state == "breached":
                break
            if self._stop_event.wait(self.interval):
                break

    # -- lifecycle -----------------------------------------------------
    def start(self) -> Dict[str, Any]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self.status()
            if self._state == "breached":
                self._state = "stopped"
                self._breach = None
            self._stop_event.clear()
            self._state = "watching"
            thread = threading.Thread(
                target=self._run,
                name="offgrid-resource-guard",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return self.status()

    def stop(self, join: bool = True) -> Dict[str, Any]:
        self._stop_event.set()
        thread = self._thread
        if (
            join
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=max(1.0, min(10.0, self.interval * 4 + 1.0)))
        with self._lock:
            if self._state == "watching":
                self._state = "stopped"
            if self._thread is thread and (thread is None or not thread.is_alive()):
                pass
            return self.status()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            thread = self._thread
            return {
                "enabled": True,
                "state": self._state,
                "interval_seconds": round(self.interval, 3),
                "limits": {
                    "ram_limit_gb": self.ram_limit_gb,
                    "disk_limit_gb": self.disk_limit_gb,
                    "min_free_disk_gb": self.low_free_disk_gb,
                },
                "metrics": copy.deepcopy(self._metrics),
                "breach": copy.deepcopy(self._breach),
                "event_log": str(self.event_log_path) if self.event_log_path else "",
                "log_error": self._log_error,
                "callback_error": self._callback_error,
                "thread_alive": bool(thread is not None and thread.is_alive()),
            }


def disabled_guard_status() -> Dict[str, Any]:
    """Guard status shape when monitoring is turned off by the caller."""
    return {
        "enabled": False,
        "state": "off",
        "interval_seconds": 0.0,
        "limits": {},
        "metrics": {},
        "breach": None,
        "event_log": "",
        "log_error": "",
        "callback_error": "",
        "thread_alive": False,
    }
