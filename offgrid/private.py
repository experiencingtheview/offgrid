"""Private permissions for local state that can contain personal material.

Session logs, memory, security history and connection baselines live under
``.offgrid``. On POSIX systems the directory is made ``0700`` and files are
created or hardened to ``0600``. On Windows, state directories under
``.offgrid`` get an owner-only DACL through ``icacls`` where available, and
child files inherit it. The chmod calls are best-effort on other systems.
"""

from __future__ import annotations

import csv
import io
import os
import re
import stat
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Optional, Set, Tuple

_SID_RE = re.compile(r"^S-\d+(?:-\d+)+$")
_ACE_RE = re.compile(r"\(([^()]*)\)")
_SDDL_RE = re.compile(r"^D:[A-Z]*(?:\(|NO_ACCESS_CONTROL)")
_WINDOWS_LOCK = threading.Lock()
_WINDOWS_HARDENED: Set[Tuple[str, int, int]] = set()
_WINDOWS_IDENTITY: Optional[Tuple[Optional[str], Optional[str]]] = None
_WINDOWS_IDENTITY_LOADED = False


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


def _windows_tool(name: str) -> Path:
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    return Path(system_root) / "System32" / name


def _run_windows_tool(argv: list, timeout: int = 15) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(
            [str(item) for item in argv],
            capture_output=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _windows_identity() -> Tuple[Optional[str], Optional[str]]:
    """Return ``(DOMAIN\\user, SID)`` for the current account, cached."""
    global _WINDOWS_IDENTITY, _WINDOWS_IDENTITY_LOADED
    with _WINDOWS_LOCK:
        if _WINDOWS_IDENTITY_LOADED and _WINDOWS_IDENTITY is not None:
            return _WINDOWS_IDENTITY
    name: Optional[str] = None
    sid: Optional[str] = None
    completed = _run_windows_tool(
        [_windows_tool("whoami.exe"), "/user", "/fo", "csv", "/nh"], timeout=10
    )
    if completed is not None and completed.returncode == 0:
        text = completed.stdout.decode("utf-8", "replace").strip()
        try:
            row = next(csv.reader(io.StringIO(text)))
        except (StopIteration, csv.Error):
            row = []
        for value in row:
            value = value.strip()
            if value and name is None:
                name = value
            if _SID_RE.match(value):
                sid = value
    if not name:
        domain = os.environ.get("USERDOMAIN", "").strip()
        user = os.environ.get("USERNAME", "").strip()
        if user:
            name = f"{domain}\\{user}" if domain else user
    result = (name, sid)
    with _WINDOWS_LOCK:
        _WINDOWS_IDENTITY = result
        _WINDOWS_IDENTITY_LOADED = True
    return result


def _is_windows_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        info = path.lstat()
    except OSError:
        return False
    attributes = int(getattr(info, "st_file_attributes", 0))
    reparse = int(getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    return bool(attributes & reparse)


def _windows_path_key(path: Path) -> Optional[Tuple[str, int, int]]:
    try:
        info = path.stat()
    except OSError:
        return None
    return (
        os.path.normcase(os.path.abspath(str(path))),
        int(getattr(info, "st_dev", 0)),
        int(getattr(info, "st_ino", 0)),
    )


def _mark_windows_private(path: Path) -> None:
    key = _windows_path_key(path)
    if key is None:
        return
    with _WINDOWS_LOCK:
        _WINDOWS_HARDENED.add(key)


def _harden_windows_state_dir(path: Path, *, verify_first: bool = False) -> bool:
    """Best-effort owner-only DACL for one Windows state directory."""
    if os.name != "nt":
        return False
    path = Path(path)
    if _is_windows_link(path):
        return False
    key = _windows_path_key(path)
    if key is None:
        return False
    with _WINDOWS_LOCK:
        if key in _WINDOWS_HARDENED:
            return True
    if verify_first and windows_acl_owner_only(path) is True:
        with _WINDOWS_LOCK:
            _WINDOWS_HARDENED.add(key)
        return True
    name, sid = _windows_identity()
    if not name:
        return False
    icacls = _windows_tool("icacls.exe")
    owner_sid = _windows_owner_sid(path)
    if sid and owner_sid and owner_sid.strip().upper() != sid.strip().upper():
        # Full control lets this account take ownership; without it another
        # owner could still change the DACL even when every ACE names us.
        _run_windows_tool([icacls, str(path), "/setowner", name])
    # Python 3.15 creates ``mkdir(mode=0o700)`` folders with a protected DACL
    # that still allows SYSTEM, Administrators and Owner Rights.  A plain
    # /inheritance:r does not remove those explicit ACEs, so reset to the
    # parent ACL first and then keep only this account.
    reset = _run_windows_tool([icacls, str(path), "/reset"])
    if reset is None or reset.returncode != 0:
        return False
    grant = _run_windows_tool(
        [icacls, str(path), "/inheritance:r", "/grant:r", f"{name}:(OI)(CI)F"]
    )
    if grant is None or grant.returncode != 0:
        return False
    with _WINDOWS_LOCK:
        _WINDOWS_HARDENED.add(key)
    return True


def _ensure_windows_state_dir(path: Path, state_root: Path) -> Path:
    chain = []
    current = path
    while True:
        chain.append(current)
        if current == state_root:
            break
        current = current.parent
    try:
        pre_existing = {item for item in chain if item.exists()}
    except OSError:
        pre_existing = set()
    root_existed = state_root in pre_existing
    # Create the state root first and protect it, so new child directories
    # inherit the owner-only ACL instead of getting a protected, permissive
    # mode-based DACL from mkdir(mode=0o700).
    state_root.mkdir(parents=True, exist_ok=True)
    root_ok = False
    if state_root.is_dir():
        root_ok = _harden_windows_state_dir(state_root, verify_first=root_existed)
    if path != state_root:
        path.mkdir(parents=True, exist_ok=True)
        for item in reversed(chain):
            if item == state_root:
                continue
            if item in pre_existing:
                if item.is_dir():
                    _harden_windows_state_dir(item, verify_first=True)
            elif root_ok and item.is_dir():
                # A new folder under the protected root inherits its ACL.
                _mark_windows_private(item)
    return path


def _sddl_from_save_text(text: str) -> Optional[str]:
    """Pick the SDDL line from ``icacls /save`` output.

    The first line is the saved path.  On a ``D:`` drive that line also starts
    with ``D:``, so require the SDDL flag/ACE shape instead of a bare prefix.
    """
    for line in text.lstrip("\ufeff").splitlines():
        candidate = line.replace("\x00", "").strip()
        if _SDDL_RE.match(candidate):
            return candidate
    return None


def _read_windows_sddl(path: Path) -> Optional[str]:
    if os.name != "nt":
        return None
    descriptor, temporary_name = tempfile.mkstemp(prefix="offgrid-acl-", suffix=".txt")
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        try:
            temporary.unlink()
        except OSError:
            return None
        completed = _run_windows_tool(
            [_windows_tool("icacls.exe"), str(path), "/save", str(temporary)]
        )
        if completed is None or completed.returncode != 0:
            return None
        try:
            raw = temporary.read_bytes()
        except OSError:
            return None
        try:
            if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = raw.decode("utf-16")
            else:
                text = raw.decode("utf-16-le")
        except UnicodeError:
            return None
        return _sddl_from_save_text(text)
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass


def _sddl_owner_only(sddl: str, sid: str) -> Optional[bool]:
    if not sddl.startswith("D:"):
        return None
    dacl = sddl[2:]
    if dacl.startswith("NO_ACCESS_CONTROL") or not dacl.strip():
        return False
    start = dacl.find("(")
    if start == -1:
        return False
    aces = _ACE_RE.findall(dacl[start:])
    if not aces:
        return False
    target = sid.strip().upper()
    allowed = False
    for ace in aces:
        fields = ace.split(";")
        if len(fields) < 6:
            return None
        ace_type = fields[0].strip().upper()
        if ace_type not in ("A", "OA", "D", "OD"):
            return None
        trustee = fields[5].strip().upper()
        if trustee != target:
            return False
        if ace_type in ("A", "OA"):
            allowed = True
    return True if allowed else False


def _windows_owner_sid(path: Path) -> Optional[str]:
    """Return the owner SID of a Windows path, or ``None`` if unavailable."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
    except (ImportError, AttributeError):
        return None
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32.GetNamedSecurityInfoW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
        advapi32.ConvertSidToStringSidW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.LPWSTR),
        ]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
    except (AttributeError, OSError):
        return None
    SE_FILE_OBJECT = 1
    OWNER_SECURITY_INFORMATION = 1
    owner = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    try:
        result = advapi32.GetNamedSecurityInfoW(
            str(path),
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION,
            ctypes.byref(owner),
            None,
            None,
            None,
            ctypes.byref(descriptor),
        )
    except (OSError, ValueError):
        return None
    if result != 0:
        return None
    try:
        if not owner.value:
            return None
        text_ptr = wintypes.LPWSTR()
        if not advapi32.ConvertSidToStringSidW(owner, ctypes.byref(text_ptr)):
            return None
        try:
            return ctypes.wstring_at(text_ptr) if text_ptr.value else None
        finally:
            kernel32.LocalFree(text_ptr)
    finally:
        if descriptor.value:
            kernel32.LocalFree(descriptor)


def windows_acl_owner_only(path: Path) -> Optional[bool]:
    """Report whether a Windows path is owned and usable only by this user.

    Returns ``True`` only when the owner is the current account, every DACL
    entry belongs to that account, and at least one entry grants it access.
    Returns ``False`` when another principal or owner has access, inheritance
    is not the cause, or the path is a link; returns ``None`` when the check
    cannot run (for example on POSIX, on a filesystem without ACLs, or when
    the owner or DACL cannot be read).
    """
    if os.name != "nt":
        return None
    path = Path(path)
    if _is_windows_link(path):
        return False
    try:
        if not path.exists():
            return None
    except OSError:
        return None
    _name, sid = _windows_identity()
    if not sid:
        return None
    owner_sid = _windows_owner_sid(path)
    if owner_sid is None:
        return None
    if owner_sid.strip().upper() != sid.strip().upper():
        return False
    sddl = _read_windows_sddl(path)
    if sddl is None:
        return None
    return _sddl_owner_only(sddl, sid)


def ensure_private_dir(path: Path) -> Path:
    """Create a directory and make state directories owner-only."""
    path = Path(path)
    state_root = _state_root(path)
    if os.name == "nt" and state_root is not None:
        return _ensure_windows_state_dir(path, state_root)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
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
    """Make an existing file owner-only on POSIX; ignore unsupported systems.

    On Windows, private files inherit the protected ACL of their ``.offgrid``
    state directory, so no per-file chmod is needed here.
    """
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
