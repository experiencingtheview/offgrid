"""Shared path checks for the configured library folder.

Coding sections and the coding workbench must exclude the library folder so
private notes and manuals never appear as code files.  This module keeps that
path logic in one place for both callers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence, Tuple


def library_prefix_parts(value: Any) -> Tuple[str, ...]:
    """Return casefolded folder parts for the configured library folder."""
    raw = str(value or "").strip() or "offgrid-library"
    normalized = raw.replace("\\", "/")
    parts = tuple(part for part in normalized.split("/") if part)
    if (
        Path(raw).is_absolute()
        or not parts
        or any(part in (".", "..") or part.startswith(".") for part in parts)
    ):
        return ("offgrid-library",)
    return tuple(part.casefold() for part in parts)


def is_library_path(parts: Sequence[str], prefix: Sequence[str]) -> bool:
    """Return True when *parts* starts with the library folder prefix."""
    if not prefix or len(parts) < len(prefix):
        return False
    return tuple(part.casefold() for part in parts[: len(prefix)]) == tuple(prefix)


__all__ = ["library_prefix_parts", "is_library_path"]
