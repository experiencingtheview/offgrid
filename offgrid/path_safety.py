"""Small filesystem safety checks shared by local features."""

from __future__ import annotations

import os
import stat
from pathlib import Path


def is_link_like(path: os.PathLike[str] | str) -> bool:
    """Return True for a symbolic link, Windows junction, or reparse point."""
    candidate = Path(path)
    try:
        if candidate.is_symlink():
            return True
    except OSError:
        pass
    try:
        info = os.lstat(candidate)
    except OSError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    reparse_flag = getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
    )
    return bool(attributes & reparse_flag)


def find_link_in_path(
    path: os.PathLike[str] | str,
    stop: os.PathLike[str] | str,
    *,
    include_stop: bool = False,
) -> Path | None:
    """Return the first link-like path from *stop* down to *path*, or None.

    By default the *stop* directory itself is accepted even when it is a link.
    Pass ``include_stop=True`` when the *stop* path must also be checked.
    """
    current = Path(os.path.abspath(str(path)))
    stop_path = Path(os.path.abspath(str(stop)))
    while True:
        if current == stop_path and not include_stop:
            return None
        if is_link_like(current):
            return current
        if current == stop_path or current.parent == current:
            return None
        current = current.parent
