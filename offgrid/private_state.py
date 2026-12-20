"""Shared safe helpers for small private Command Center state files.

These helpers keep the same fail-closed path checks, private file permissions,
and UTC timestamp format for the lock, backup schedule, and saved field packet
presets.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Type

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def iso_stamp(seconds: float) -> str:
    """Format UTC seconds as an ISO timestamp, falling back to the current time."""
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime(_ISO_FORMAT)
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).strftime(_ISO_FORMAT)


def parse_iso_stamp(value: Any) -> Optional[float]:
    """Parse an ISO timestamp into UTC seconds, or return None when invalid."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return None


def utc_stamp(clock: Optional[Callable[[], float]] = None) -> str:
    """Return an ISO UTC timestamp from *clock*, ignoring invalid clock values."""
    try:
        seconds = float(clock()) if callable(clock) else time.time()
        if seconds != seconds:
            seconds = time.time()
    except Exception:  # noqa: BLE001 - keep timestamps usable if a clock fails
        seconds = time.time()
    return iso_stamp(seconds)


def safe_state_path(root: Path, path: Path) -> bool:
    """Return True when private state path guards are regular local folders/files."""
    for guard in (Path(root) / ".offgrid", Path(path).parent):
        try:
            if is_link_like(guard) or (guard.exists() and not guard.is_dir()):
                return False
        except OSError:
            return False
    try:
        if is_link_like(path) or Path(path).is_dir():
            return False
    except OSError:
        return False
    return True


def read_private_json(root: Path, path: Path) -> Any:
    """Read a private JSON file, returning None for missing, linked, or bad files."""
    if not safe_state_path(root, path):
        return None
    try:
        if not Path(path).is_file():
            return None
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None


def write_private_json(
    root: Path,
    path: Path,
    payload: Any,
    *,
    error_cls: Type[Exception],
    invalid_message: str,
    failure_prefix: str,
) -> None:
    """Write private JSON state atomically with private permissions."""
    if not safe_state_path(root, path):
        raise error_cls(invalid_message)
    try:
        ensure_private_dir(Path(path).parent)
        write_private_text(
            Path(path), json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        )
        harden_file(Path(path))
    except OSError as exc:
        raise error_cls(f"{failure_prefix}: {exc}") from None


__all__ = [
    "iso_stamp",
    "parse_iso_stamp",
    "utc_stamp",
    "safe_state_path",
    "read_private_json",
    "write_private_json",
]
