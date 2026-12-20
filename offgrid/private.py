"""Private permissions for local state that can contain personal material.

Session logs, memory, security history and connection baselines live under
``.offgrid``. On POSIX systems the directory is made ``0700`` and files are
created or hardened to ``0600``; on Windows the chmod calls are best-effort and
quietly skipped because ACLs, not POSIX mode bits, control access there.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional


def _harden_private_dir(path: Path) -> None:
    if os.name != "posix":
        return
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _state_root(path: Path) -> Optional[Path]:
    if path.name == ".offgrid":
        return path
    for ancestor in path.parents:
        if ancestor.name == ".offgrid":
            return ancestor
    return None


def ensure_private_dir(path: Path) -> Path:
    """Create a directory and make state directories owner-only on POSIX."""
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    state_root = _state_root(path)
    if state_root is None:
        _harden_private_dir(path)
    else:
        current = path
        while True:
            _harden_private_dir(current)
            if current == state_root:
                break
            current = current.parent
    return path


def harden_file(path: Path, mode: int = 0o600) -> None:
    """Make an existing file owner-only on POSIX; ignore unsupported systems."""
    if os.name != "posix":
        return
    try:
        os.chmod(Path(path), mode)
    except OSError:
        pass


def _open_flags(extra: int) -> int:
    flags = extra
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    return flags


def _fsync_directory(path: Path) -> None:
    """Best-effort durability for the directory entry created by replace.

    Directory fsync is not available on every platform and can fail on
    filesystems that do not expose it.  The atomic replace has already
    happened at this point, so a failed directory sync is not corruption and
    must not turn a successful save into an exception.
    """
    if os.name != "posix":
        return
    descriptor = None
    try:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        descriptor = os.open(str(path), flags)
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass


def write_private_text(path: Path, text: str) -> None:
    """Atomically write UTF-8 text with owner-only permissions.

    A fresh temporary file in the same directory is fully written and flushed
    before ``os.replace``.  A crash therefore leaves the old file intact, and
    a symlink at the destination is replaced instead of followed.
    """
    path = Path(path)
    ensure_private_dir(path.parent)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        harden_file(temporary)
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except BaseException:
        # The fdopen context owns the descriptor once entered; closing the raw
        # number again could hit a descriptor reused by another thread.
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    harden_file(path)


def append_private_text(path: Path, text: str) -> None:
    """Append UTF-8 text, creating the file and its directory privately."""
    path = Path(path)
    ensure_private_dir(path.parent)
    flags = _open_flags(os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    descriptor = os.open(str(path), flags, 0o600)
    try:
        with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
            handle.write(text)
    except BaseException:
        # fdopen owns the descriptor after it is created; do not double-close.
        raise
    harden_file(path)


def create_private_file(path: Path) -> None:
    """Create an empty owner-only file without truncating an existing one."""
    path = Path(path)
    ensure_private_dir(path.parent)
    if path.exists():
        harden_file(path)
        return
    flags = _open_flags(os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    descriptor = os.open(str(path), flags, 0o600)
    os.close(descriptor)
    harden_file(path)


def mode_of(path: Path) -> Optional[int]:
    """Return POSIX permission bits, or ``None`` on other platforms."""
    if os.name != "posix":
        return None
    try:
        return os.stat(Path(path)).st_mode & 0o777
    except OSError:
        return None
