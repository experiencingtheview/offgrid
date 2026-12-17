"""Read-only idle gate for automatic learning and doctor passes.

Automatic maintenance should use free time: when the user is not active and
the machine is not busy. This module answers that question without writing
anything and without touching the network.

Two local signals are used:

- the newest user session log directly under the private state folder
  (``SessionLog`` writes ``YYYYMMDD-HHMMSS.jsonl`` there);
- the operating system's 1-minute CPU load average, when available.

Internal logs (sync, hub events, security history, maintenance, pairing and
camera logs) are not user activity. An unknown load average never blocks.
Idle means no recent user activity and load under the limit.
"""

from __future__ import annotations

import math
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

IDLE_NOTE = (
    "Free-time checks use only local signals: the newest user session log in "
    "the private state folder, and the 1-minute CPU load average when the "
    "system provides it. They never contact the network. Unknown load does "
    "not block. Idle means no recent user activity and load under the limit."
)

DEFAULT_QUIET_MINUTES = 15.0

# SessionLog names runs like 20260101-120000.jsonl (a timestamp stem only).
_SESSION_LOG_RE = re.compile(r"^\d{8}-\d{6}\.jsonl$")

# Logs written by OffGrid services, never by the user's own runs or chat.
INTERNAL_LOG_NAMES = frozenset(
    {
        "sync.jsonl",
        "security.jsonl",
        "events.jsonl",
        "hub.jsonl",
        "maintenance.jsonl",
        "pairing.jsonl",
        "camera.jsonl",
        "notices.jsonl",
    }
)


def _iso(timestamp: float) -> str:
    if timestamp <= 0:
        return ""
    try:
        return (
            datetime.fromtimestamp(timestamp, tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )
    except (OverflowError, OSError, ValueError):
        return ""


def _duration_text(seconds: float) -> str:
    """Short plain duration: '45 sec', '2 min', '1.5 hr', '2 days'."""
    try:
        value = max(0.0, float(seconds))
    except (TypeError, ValueError):
        value = 0.0
    if value < 60:
        return f"{int(value)} sec"
    if value < 3600:
        text = f"{value / 60.0:.1f}".rstrip("0").rstrip(".")
        return f"{text} min"
    if value < 86400:
        text = f"{value / 3600.0:.1f}".rstrip("0").rstrip(".")
        return f"{text} hr"
    text = f"{value / 86400.0:.1f}".rstrip("0").rstrip(".")
    unit = "day" if text == "1" else "days"
    return f"{text} {unit}"


def _number_text(value: float) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def _parse_minutes(value: Any, *, strict: bool) -> float:
    """Validate quiet minutes. Strict for explicit arguments, forgiving for config."""
    if isinstance(value, bool):
        if strict:
            raise ValueError("quiet_minutes must be a positive number")
        return DEFAULT_QUIET_MINUTES
    try:
        minutes = float(value)
    except (TypeError, ValueError):
        if strict:
            raise ValueError("quiet_minutes must be a positive number")
        return DEFAULT_QUIET_MINUTES
    if not math.isfinite(minutes) or minutes <= 0:
        if strict:
            raise ValueError("quiet_minutes must be a positive number")
        return DEFAULT_QUIET_MINUTES
    return minutes


def _os_load_average() -> Optional[float]:
    """Return the 1-minute load average, or None when the OS cannot report it."""
    getter = getattr(os, "getloadavg", None)
    if getter is None:
        return None
    try:
        values = getter()
    except (OSError, AttributeError):
        return None
    if not values:
        return None
    try:
        return float(values[0])
    except (TypeError, ValueError):
        return None


def _coerce_paths(value: Any) -> Tuple[Path, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes, os.PathLike)):
        items: Sequence[Any] = (value,)
    else:
        try:
            items = tuple(value)
        except TypeError:
            return ()
    paths: List[Path] = []
    for item in items:
        try:
            paths.append(Path(item))
        except (TypeError, ValueError):
            continue
    return tuple(paths)


class IdleGate:
    """Read-only check for free time: recent activity and CPU load.

    ``workspace`` may be a ``Workspace`` object (with ``.root``) or a path.
    Explicit ``quiet_minutes`` must be a finite number greater than zero;
    a bad value in ``config.self_improve_idle_minutes`` falls back to 15.
    """

    def __init__(
        self,
        workspace: Any,
        config: Any = None,
        quiet_minutes: Optional[float] = None,
        clock: Optional[Callable[[], float]] = None,
        load_average: Optional[Callable[[], Optional[float]]] = None,
        cpu_count: Optional[int] = None,
        activity_paths: Optional[Union[str, os.PathLike, Sequence[Any]]] = None,
    ) -> None:
        if workspace is None or isinstance(workspace, (str, bytes, os.PathLike)):
            raw_root: Any = workspace if workspace is not None else "."
        else:
            raw_root = getattr(workspace, "root", workspace)
        try:
            self.root = Path(raw_root if raw_root is not None else ".").expanduser()
        except (TypeError, ValueError):
            self.root = Path(".")

        raw_state: Any = ".offgrid"
        if config is not None:
            raw_state = getattr(config, "session_dir", ".offgrid")
        try:
            state_text = str(raw_state or ".offgrid")
        except Exception:  # noqa: BLE001 - a broken config falls back to default
            state_text = ".offgrid"
        state_path = Path(state_text)
        if not state_path.is_absolute():
            state_path = self.root / state_path
        self.state_dir = state_path

        if quiet_minutes is not None:
            self.quiet_minutes = _parse_minutes(quiet_minutes, strict=True)
        else:
            configured: Any = DEFAULT_QUIET_MINUTES
            if config is not None:
                configured = getattr(
                    config, "self_improve_idle_minutes", DEFAULT_QUIET_MINUTES
                )
            self.quiet_minutes = _parse_minutes(configured, strict=False)
        self.quiet_seconds = self.quiet_minutes * 60.0

        self._clock: Callable[[], float] = clock if callable(clock) else time.time
        if load_average is None:
            self._load_average: Callable[[], Optional[float]] = _os_load_average
        elif callable(load_average):
            self._load_average = load_average
        else:
            self._load_average = _os_load_average

        if cpu_count is None:
            try:
                count = os.cpu_count() or 1
            except Exception:  # noqa: BLE001 - unknown CPU count falls back to 1
                count = 1
        else:
            if isinstance(cpu_count, bool):
                count = 1
            else:
                try:
                    count = int(cpu_count)
                except (TypeError, ValueError):
                    count = 1
        self.cpu_count = max(1, count)
        self.load_limit = max(0.5, self.cpu_count * 0.8)
        self._activity_paths = _coerce_paths(activity_paths)

    # -- read-only helpers -------------------------------------------------
    def _now(self, now: Optional[float] = None) -> float:
        if now is not None and not isinstance(now, bool):
            try:
                value = float(now)
            except (TypeError, ValueError):
                value = None
            if value is not None and math.isfinite(value):
                return value
        try:
            value = float(self._clock())
        except Exception:  # noqa: BLE001 - a broken clock falls back to wall time
            return time.time()
        if not math.isfinite(value):
            return time.time()
        return value

    def _state_bounds(self) -> Optional[Tuple[Path, Path]]:
        state = self.state_dir
        try:
            if state.is_symlink() or not state.is_dir():
                return None
            resolved = state.resolve(strict=True)
        except (OSError, RuntimeError):
            return None
        return state, resolved

    def _candidate_files(
        self, state: Path, resolved_state: Path
    ) -> List[Tuple[float, str]]:
        raws: List[Path] = []
        if self._activity_paths:
            raws.extend(self._activity_paths)
        else:
            try:
                with os.scandir(state) as entries:
                    for entry in entries:
                        name = entry.name
                        if name.lower() in INTERNAL_LOG_NAMES:
                            continue
                        if not _SESSION_LOG_RE.match(name):
                            continue
                        raws.append(Path(name))
            except OSError:
                return []

        found: List[Tuple[float, str]] = []
        seen = set()
        for raw in raws:
            name = raw.name
            if name.lower() in INTERNAL_LOG_NAMES:
                continue
            try:
                candidate = raw if raw.is_absolute() else state / raw
                if candidate.is_symlink():
                    continue
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(resolved_state)
                if not resolved.is_file():
                    continue
                stat = resolved.stat()
                mtime = float(stat.st_mtime)
            except (OSError, RuntimeError, ValueError):
                continue
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            try:
                display = str(candidate.relative_to(state))
            except ValueError:
                display = candidate.name
            found.append((mtime, display))
        return found

    # -- public queries ----------------------------------------------------
    def last_activity(self) -> Optional[Tuple[float, str]]:
        """Newest user session log as ``(mtime, name)``, or None. Read-only."""
        bounds = self._state_bounds()
        if bounds is None:
            return None
        state, resolved_state = bounds
        items = self._candidate_files(state, resolved_state)
        if not items:
            return None
        mtime, name = max(items, key=lambda item: (item[0], item[1]))
        return float(mtime), name

    def load_1m(self) -> Optional[float]:
        """The 1-minute CPU load average, or None when it is unknown."""
        try:
            raw = self._load_average()
        except Exception:  # noqa: BLE001 - unknown load never blocks
            return None
        if raw is None:
            return None
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(value) or value < 0:
            return None
        return value

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        """Return the idle state and the plain reasons for it. Read-only."""
        current = self._now(now)
        activity = self.last_activity()
        if activity is None:
            last_ts = 0.0
            last_file = ""
            quiet_for: Optional[float] = None
            quiet_ok = True
        else:
            last_ts, last_file = activity
            quiet_for = max(0.0, current - last_ts)
            quiet_ok = quiet_for >= self.quiet_seconds

        load = self.load_1m()
        load_available = load is not None
        load_ok = True if load is None else load <= self.load_limit
        idle = bool(quiet_ok and load_ok)

        if not quiet_ok:
            reason = f"user activity {_duration_text(quiet_for or 0.0)} ago"
        elif not load_ok:
            reason = (
                f"CPU load {_number_text(load)} is above limit "
                f"{_number_text(self.load_limit)}"
            )
        elif load_available:
            reason = "no recent user activity and load is low"
        else:
            reason = "no recent user activity; CPU load is not available"

        return {
            "idle": idle,
            "quiet_minutes": self.quiet_minutes,
            "quiet_seconds": self.quiet_seconds,
            "last_activity": last_ts,
            "last_activity_iso": _iso(last_ts),
            "last_activity_file": last_file,
            "quiet_for": quiet_for,
            "load_1m": load,
            "load_limit": self.load_limit,
            "load_ok": bool(load_ok),
            "load_available": bool(load_available),
            "reason": reason,
            "note": IDLE_NOTE,
        }

    def is_idle(self, now: Optional[float] = None) -> bool:
        """True when there is no recent user activity and load is under the limit."""
        return bool(self.snapshot(now)["idle"])

    def wait_seconds(self, now: Optional[float] = None) -> float:
        """Seconds until the quiet period is met; 0 when idle or only load blocks."""
        snap = self.snapshot(now)
        if snap["idle"]:
            return 0.0
        quiet_for = snap["quiet_for"]
        if quiet_for is None or quiet_for >= self.quiet_seconds:
            # No recent activity: only a high CPU load blocks, and time alone
            # does not fix that, so do not tell the caller to wait for quiet.
            return 0.0
        remaining = self.quiet_seconds - float(quiet_for)
        if remaining <= 0:
            return 0.0
        return float(min(remaining, self.quiet_seconds))

    def describe(self, now: Optional[float] = None) -> str:
        """One plain line: idle or busy, and why."""
        snap = self.snapshot(now)
        state = "idle" if snap["idle"] else "busy"
        return f"free-time check: {state} - {snap['reason']}"


def maintenance_idle_gate(workspace: Any, config: Any = None) -> IdleGate:
    """Convenience constructor for maintenance and doctor passes."""
    return IdleGate(workspace, config)


__all__ = [
    "IDLE_NOTE",
    "INTERNAL_LOG_NAMES",
    "DEFAULT_QUIET_MINUTES",
    "IdleGate",
    "maintenance_idle_gate",
]
