"""Shared house armed state for the phone page and Command Center.

Both surfaces read and write the same small private file under
``.offgrid/house-state.json`` so arm and disarm stay in sync.  A missing,
corrupt or unsafe file is treated as disarmed instead of crashing either UI.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .private_state import (
    iso_stamp,
    read_private_json,
    utc_stamp,
    write_private_json,
)

STATE_VERSION = 1
STATE_FILENAME = "house-state.json"
_SOURCE_CLEAN = re.compile(r"[^a-z0-9_-]+")
_LOCK = threading.Lock()


class HouseStateError(ValueError):
    """A house state value that cannot be saved."""


def state_path(root: Path) -> Path:
    return Path(root) / ".offgrid" / STATE_FILENAME


def armed_label(armed: bool) -> str:
    return "Armed" if armed else "Disarmed"


def _clean_source(value: Any) -> str:
    text = _SOURCE_CLEAN.sub("_", str(value or "").strip().lower()).strip("_")
    return text[:40] or "local"


def read_state(root: Path) -> Dict[str, Any]:
    with _LOCK:
        return _read_locked(root)


def _read_locked(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, state_path(root))
    armed = False
    changed_at = ""
    changed_by = ""
    if isinstance(raw, dict) and raw.get("version") == STATE_VERSION:
        if isinstance(raw.get("armed"), bool):
            armed = raw["armed"]
        stamp = raw.get("changed_at")
        if isinstance(stamp, str) and len(stamp) <= 40:
            changed_at = stamp
        source = raw.get("changed_by")
        if isinstance(source, str) and source:
            changed_by = _clean_source(source)
    return {
        "armed": armed,
        "label": armed_label(armed),
        "changed_at": changed_at,
        "changed_by": changed_by,
    }


def set_armed(
    root: Path,
    armed: Any,
    *,
    source: str = "local",
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Save the house armed state and return the saved public state."""

    if not isinstance(armed, bool):
        raise HouseStateError("armed must be true or false")
    clean_source = _clean_source(source)
    if clock is not None:
        try:
            changed_at = iso_stamp(float(clock()))
        except Exception:  # noqa: BLE001 - keep timestamps usable if a clock fails
            changed_at = utc_stamp()
    else:
        changed_at = utc_stamp()
    payload = {
        "version": STATE_VERSION,
        "armed": armed,
        "changed_at": changed_at,
        "changed_by": clean_source,
    }
    with _LOCK:
        write_private_json(
            root,
            state_path(root),
            payload,
            error_cls=HouseStateError,
            invalid_message="The house state location is not safe.",
            failure_prefix="The house state could not be saved",
        )
    return {
        "armed": armed,
        "label": armed_label(armed),
        "changed_at": changed_at,
        "changed_by": clean_source,
    }


__all__ = [
    "HouseStateError",
    "STATE_FILENAME",
    "STATE_VERSION",
    "armed_label",
    "read_state",
    "set_armed",
    "state_path",
]
