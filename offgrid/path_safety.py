"""Small filesystem safety checks shared by local features."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path
from typing import Iterable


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


def allowed_local_roots(
    extra_roots: Iterable[os.PathLike[str] | str] = (),
) -> list[str]:
    """Return the local folders that command-line paths may live in."""
    roots: list[str] = []
    seen: set[str] = set()
    candidates: list[object] = [Path.home(), tempfile.gettempdir(), Path.cwd()]
    candidates.extend(extra_roots)
    for item in candidates:
        try:
            absolute = os.path.abspath(os.path.expanduser(str(item)))
            resolved = os.path.realpath(absolute)
        except (OSError, TypeError, ValueError):
            continue
        for value in (absolute, resolved):
            key = os.path.normcase(value.rstrip(os.sep) or os.sep)
            if key not in seen:
                seen.add(key)
                roots.append(value)
    return roots


def validated_local_path(
    path: os.PathLike[str] | str,
    *,
    label: str = "path",
    extra_roots: Iterable[os.PathLike[str] | str] = (),
) -> Path:
    """Return a normalized local path inside an allowed root folder.

    The path is expanded, made absolute, and checked against the user's home,
    the temporary folder, the current folder and any *extra_roots*. Link-like
    components below the matched root are refused. Raise ValueError with a
    plain-language message when the path is not safe to use.
    """
    text = "" if path is None else str(path)
    text = text.strip()
    if not text or "\x00" in text:
        raise ValueError(f"the {label} must be a local folder or file path")
    try:
        absolute = os.path.abspath(os.path.expanduser(text))
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError(f"the {label} is not a valid local path: {exc}") from None
    trimmed = absolute.rstrip(os.sep) or os.sep
    probe = os.path.normcase(trimmed + os.sep)
    for root in allowed_local_roots(extra_roots):
        prefix = os.path.normcase(root.rstrip(os.sep) + os.sep)
        if probe.startswith(prefix):
            candidate = Path(probe[:-1] or os.sep)
            if find_link_in_path(candidate, root) is not None:
                raise ValueError(
                    f"the {label} must not contain a symbolic link or junction"
                )
            return candidate
    raise ValueError(
        f"the {label} must stay inside your home, current or temporary folder"
    )
