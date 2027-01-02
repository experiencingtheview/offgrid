"""Shared errors, validators and clock helpers for drone repeater modules."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Sequence

from .field_p5common import clean, finite_number, log_event, save_state, stamp
from .private_state import parse_iso_stamp

STATE_FILENAME = "drone-repeater.json"
MAX_NAME = 120
MAX_NOTE = 400


class DroneRepeaterError(ValueError):
    """A plain-language simulator input or state problem."""


class DroneRepeaterRefused(DroneRepeaterError):
    """An action was refused to keep limits, caps or the simulation honest."""


def text(value: Any, label: str, *, limit: int, allow_empty: bool = False) -> str:
    try:
        cleaned = clean(value, limit)
    except ValueError:
        raise DroneRepeaterError(
            f"{label} is too long; the maximum is {limit} characters and nothing was changed"
        ) from None
    if not cleaned and not allow_empty:
        raise DroneRepeaterError(f"{label} is required")
    return cleaned


def number(value: Any, label: str, *, minimum: float, maximum: float) -> float:
    parsed = finite_number(value, label, error_cls=DroneRepeaterError)
    if parsed < minimum or parsed > maximum:
        raise DroneRepeaterError(
            f"{label} must be between {minimum:g} and {maximum:g}"
        )
    return parsed


def integer(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    parsed = finite_number(value, label, error_cls=DroneRepeaterError)
    if not parsed.is_integer():
        raise DroneRepeaterError(f"{label} must be a whole number")
    result = int(parsed)
    if result < minimum or result > maximum:
        raise DroneRepeaterError(
            f"{label} must be between {minimum} and {maximum}"
        )
    return result


def choice(value: Any, label: str, choices: Sequence[str]) -> str:
    cleaned = text(value, label, limit=40).lower()
    if cleaned not in choices:
        raise DroneRepeaterError(
            f"{label} must be one of: " + ", ".join(choices)
        )
    return cleaned


def flag(value: Any, label: str) -> bool:
    cleaned = text(value, label, limit=20).lower()
    if cleaned in ("yes", "y", "true", "1"):
        return True
    if cleaned in ("no", "n", "false", "0"):
        return False
    raise DroneRepeaterError(f"{label} must be yes or no")


def clock_seconds(clock: Any = None) -> float:
    try:
        value = float(clock()) if callable(clock) else None
        if value is not None and math.isfinite(value):
            return value
    except Exception:  # noqa: BLE001 - keep timing usable if a clock fails
        pass
    parsed = parse_iso_stamp(stamp(clock))
    if parsed is not None:
        return parsed
    import time

    return time.time()


def save_drone_state(root: Path, filename: str, state: Mapping[str, Any]) -> None:
    save_state(root, filename, dict(state), error_cls=DroneRepeaterError)


def log_drone_action(
    root: Path,
    clock: Any,
    category: str,
    title: str,
    detail: str = "",
    **meta: Any,
) -> None:
    log_event(
        root,
        category,
        "drone-repeater",
        title,
        detail,
        at=stamp(clock),
        **meta,
    )
