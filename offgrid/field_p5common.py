"""Shared small helpers for the Round 11 priority-five field tools.

These helpers keep the same local-only state, safety-block shape and CLI
error handling across ten separate feature modules.  They use no network,
account, telemetry or cloud service.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .field_log import FieldLogError, record as log_record
from .field_sources import format_safety_text, source_records
from .private_state import read_private_json, safe_state_path, utc_stamp, write_private_json

STATE_DIRECTORY = ".offgrid/field"


def clean(value: Any, limit: int) -> str:
    """Collapse whitespace and bound a text value."""
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def finite_number(value: Any, label: str, *, error_cls: type = ValueError) -> float:
    """Parse a finite number and reject NaN, infinity and booleans."""
    if isinstance(value, bool):
        raise error_cls(f"{label} must be a number")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        raise error_cls(f"{label} must be a number") from None
    if not math.isfinite(parsed):
        raise error_cls(f"{label} must be a finite number")
    return parsed


def state_path(root: Path, filename: str) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / filename


def load_state(root: Path, filename: str, default: Dict[str, Any]) -> Dict[str, Any]:
    raw = read_private_json(Path(root).expanduser(), state_path(root, filename))
    return raw if isinstance(raw, dict) else default


def save_state(
    root: Path,
    filename: str,
    state: Dict[str, Any],
    *,
    error_cls: type,
) -> None:
    path = state_path(root, filename)
    if not safe_state_path(Path(root).expanduser(), path):
        raise error_cls("the local state path is not safe to write")
    write_private_json(
        Path(root).expanduser(),
        path,
        state,
        error_cls=error_cls,
        invalid_message="the local state path is not safe to write",
        failure_prefix="the local state could not be saved",
    )


def log_event(
    root: Path,
    category: str,
    tool: str,
    title: str,
    detail: str = "",
    *,
    at: Optional[str] = None,
    **meta: Any,
) -> None:
    try:
        log_record(
            root,
            category,
            tool,
            title,
            detail,
            meta=meta,
            at=at,
        )
    except (FieldLogError, OSError):
        pass


def safety_block(
    hazard: str,
    *,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "hazard": hazard,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def stamp(clock: Any = None) -> str:
    return utc_stamp(clock)


def print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def fail(prefix: str, message: str, as_json: bool, *, refused: bool = False) -> None:
    if as_json:
        print_json({"ok": False, "error": message, "refused": refused})
    else:
        print(("Refused: " if refused else prefix + ": ") + message)


def new_id(prefix: str, existing: Sequence[Any]) -> str:
    """Return a short unique id without relying on network or randomness APIs."""
    import uuid

    used = {str(item) for item in existing}
    for _ in range(20):
        candidate = f"{prefix}-{uuid.uuid4().hex[:8]}"
        if candidate not in used:
            return candidate
    raise ValueError("could not create a unique id")


def safety_lines(safety: Dict[str, Any]) -> List[str]:
    """Return the shared plain safety lines for one safety block."""
    return format_safety_text(safety).splitlines()
