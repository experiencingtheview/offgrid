"""Private permissions for local state that can contain personal material.

Session logs, memory, security history and connection baselines live under
``.offgrid``. On POSIX systems the directory is made ``0700`` and files are
created or hardened to ``0600``. On Windows, state directories under
``.offgrid`` get an owner-only DACL rebuilt with the Windows security API, and
child files inherit it. The same owner-only rule can be applied to an existing
private file or folder, and the previous owner and DACL can be saved and
restored for a reversible security action. The chmod calls are best-effort on
other systems.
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
from typing import Any, Dict, Mapping, Optional, Set, Tuple

WINDOWS_ACL_SNAPSHOT_VERSION = 1
_MAX_WINDOWS_SDDL_CHARS = 32 * 1024

_SID_RE = re.compile(r"^S-\d+(?:-\d+)+$")
_ACE_RE = re.compile(r"\(([^()]*)\)")
_SDDL_RE = re.compile(r"^D:[A-Z]*(?:\(|NO_ACCESS_CONTROL)")
_WINDOWS_LOCK = threading.Lock()
_WINDOWS_HARDENED: Set[Tuple[str, int, int]] = set()
_WINDOWS_IDENTITY: Optional[Tuple[Optional[str], Optional[str]]] = None
_WINDOWS_IDENTITY_LOADED = False
_WINDOWS_TOKEN_OWNER_ALIGNED = False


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


def _align_windows_token_owner(sid: str) -> None:
    """Make new objects created by this process default to *sid* as owner.

    An elevated or service process can get a token whose default owner is
    BUILTIN\\Administrators.  A file written directly into a protected state
    folder would then be owned by that group, not by the current account.
    Align the token owner once, best effort, so new private files stay
    owner-only.
    """
    global _WINDOWS_TOKEN_OWNER_ALIGNED
    if os.name != "nt" or not sid:
        return
    with _WINDOWS_LOCK:
        if _WINDOWS_TOKEN_OWNER_ALIGNED:
            return

    def _mark_aligned() -> None:
        global _WINDOWS_TOKEN_OWNER_ALIGNED
        with _WINDOWS_LOCK:
            _WINDOWS_TOKEN_OWNER_ALIGNED = True

    try:
        import ctypes
        from ctypes import wintypes

        class _Luid(ctypes.Structure):
            _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

        class _LuidAndAttributes(ctypes.Structure):
            _fields_ = [("Luid", _Luid), ("Attributes", wintypes.DWORD)]

        class _TokenPrivileges(ctypes.Structure):
            _fields_ = [
                ("PrivilegeCount", wintypes.DWORD),
                ("Privileges", _LuidAndAttributes),
            ]

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32.ConvertStringSidToSidW.argtypes = [
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL
        advapi32.ConvertSidToStringSidW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.LPWSTR),
        ]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        advapi32.LookupPrivilegeValueW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.POINTER(_Luid),
        ]
        advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
        advapi32.AdjustTokenPrivileges.argtypes = [
            wintypes.HANDLE,
            wintypes.BOOL,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.SetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        advapi32.SetTokenInformation.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        psid = ctypes.c_void_p()
        if not advapi32.ConvertStringSidToSidW(sid, ctypes.byref(psid)) or not psid.value:
            return
        try:
            token = wintypes.HANDLE()
            access = 0x0008 | 0x0020 | 0x0080
            if not advapi32.OpenProcessToken(
                kernel32.GetCurrentProcess(), access, ctypes.byref(token)
            ):
                return
            try:
                buffer = ctypes.create_string_buffer(256)
                needed = wintypes.DWORD()
                if advapi32.GetTokenInformation(
                    token, 4, buffer, 256, ctypes.byref(needed)
                ):
                    current = ctypes.c_void_p.from_buffer(buffer).value
                    if current:
                        text = wintypes.LPWSTR()
                        if advapi32.ConvertSidToStringSidW(
                            current, ctypes.byref(text)
                        ) and text.value:
                            try:
                                if text.value.strip().upper() == sid.strip().upper():
                                    _mark_aligned()
                                    return
                            finally:
                                kernel32.LocalFree(text)
                enabled = []
                for name in ("SeRestorePrivilege", "SeTakeOwnershipPrivilege"):
                    luid = _Luid()
                    if not advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
                        continue
                    privileges = _TokenPrivileges()
                    privileges.PrivilegeCount = 1
                    privileges.Privileges.Luid = luid
                    privileges.Privileges.Attributes = 0x00000002
                    ctypes.set_last_error(0)
                    adjusted = advapi32.AdjustTokenPrivileges(
                        token, False, ctypes.byref(privileges), 0, None, None
                    )
                    # ERROR_NOT_ALL_ASSIGNED means the privilege was not held.
                    if adjusted and ctypes.get_last_error() != 1300:
                        enabled.append(luid)
                owner_value = ctypes.c_void_p(psid.value)
                if not advapi32.SetTokenInformation(
                    token,
                    4,
                    ctypes.byref(owner_value),
                    ctypes.sizeof(ctypes.c_void_p),
                ):
                    return
                _mark_aligned()
                for luid in enabled:
                    privileges = _TokenPrivileges()
                    privileges.PrivilegeCount = 1
                    privileges.Privileges.Luid = luid
                    privileges.Privileges.Attributes = 0
                    advapi32.AdjustTokenPrivileges(
                        token, False, ctypes.byref(privileges), 0, None, None
                    )
            finally:
                kernel32.CloseHandle(token)
        finally:
            kernel32.LocalFree(psid)
    except Exception:
        return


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


def _forget_windows_private(path: Path) -> None:
    key = _windows_path_key(path)
    if key is None:
        return
    with _WINDOWS_LOCK:
        _WINDOWS_HARDENED.discard(key)


def tighten_windows_acl(path: Path, *, verify_first: bool = True) -> bool:
    """Give one existing private file or folder an owner-only Windows DACL.

    The current account becomes the owner and keeps full control; inherited
    and extra explicit ACEs are removed.  Symlinks, junctions and reparse
    points are refused.  Returns True only when the result verifies as
    owner-only with :func:`windows_acl_owner_only`.
    """
    if os.name != "nt":
        return False
    path = Path(path)
    if _is_windows_link(path):
        return False
    try:
        info = path.lstat()
    except OSError:
        return False
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        return False
    if verify_first and windows_acl_owner_only(path) is True:
        _mark_windows_private(path)
        return True
    name, sid = _windows_identity()
    if not name or not sid:
        return False
    # Do not rely on icacls /reset or /inheritance:r here.  Some Windows images
    # (including GitHub-hosted runners) copy a parent DACL as explicit ACEs
    # without the inherited flag, so /reset can copy them back as explicit
    # entries and /inheritance:r then leaves them in place.  Rebuild a
    # protected DACL that contains only this account instead.
    if not _set_windows_owner_only_acl(path, sid, stat.S_ISDIR(info.st_mode)):
        return False
    if windows_acl_owner_only(path) is not True:
        return False
    _mark_windows_private(path)
    return True


def _windows_owner_only_sddl(sid: str, is_directory: bool) -> str:
    """Return the protected owner-only SDDL for *sid*."""
    if is_directory:
        return f"O:{sid}D:P(A;OICI;FA;;;{sid})"
    return f"O:{sid}D:P(A;;FA;;;{sid})"


def _set_windows_owner_only_acl(path: Path, sid: str, is_directory: bool) -> bool:
    """Replace the owner and DACL with one protected ACE for *sid*."""
    if os.name != "nt":
        return False
    libraries = _windows_security_libraries()
    if libraries is None:
        return False
    ctypes, wintypes, advapi32, kernel32 = libraries
    sddl = _windows_owner_only_sddl(sid, is_directory)
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, 1, ctypes.byref(descriptor), None
    ):
        return False
    try:
        if not descriptor.value:
            return False
        owner = ctypes.c_void_p()
        owner_defaulted = wintypes.BOOL()
        if not advapi32.GetSecurityDescriptorOwner(
            descriptor, ctypes.byref(owner), ctypes.byref(owner_defaulted)
        ) or not owner.value:
            return False
        present = wintypes.BOOL()
        dacl = ctypes.c_void_p()
        dacl_defaulted = wintypes.BOOL()
        if not advapi32.GetSecurityDescriptorDacl(
            descriptor,
            ctypes.byref(present),
            ctypes.byref(dacl),
            ctypes.byref(dacl_defaulted),
        ) or not present.value or not dacl.value:
            return False
        protection = 0x80000000
        flags = 0x00000001 | 0x00000004 | protection
        result = advapi32.SetNamedSecurityInfoW(
            str(path), 1, flags, owner, None, dacl, None
        )
        if result != 0:
            # A previous owner may be another account.  If this account already
            # owns the path, setting the DACL alone avoids needing restore
            # privileges while still removing every extra ACE.
            current_owner = _windows_owner_sid(path)
            if (
                current_owner
                and current_owner.strip().upper() == sid.strip().upper()
            ):
                result = advapi32.SetNamedSecurityInfoW(
                    str(path), 1, 0x00000004 | protection, None, None, dacl, None
                )
        if result == 0:
            _align_windows_token_owner(sid)
        return result == 0
    finally:
        if descriptor.value:
            kernel32.LocalFree(descriptor)


def _harden_windows_state_dir(path: Path, *, verify_first: bool = False) -> bool:
    """Best-effort owner-only DACL for one Windows state folder or file."""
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
    return tighten_windows_acl(path, verify_first=verify_first)


def _windows_is_hardened(path: Path) -> bool:
    key = _windows_path_key(path)
    if key is None:
        return False
    with _WINDOWS_LOCK:
        return key in _WINDOWS_HARDENED


def _harden_windows_tree(directory: Path) -> None:
    """Tighten every existing entry below a previously loose state folder."""
    if _is_windows_link(directory):
        return
    try:
        children = list(directory.iterdir())
    except OSError:
        return
    for child in children:
        if _is_windows_link(child):
            continue
        try:
            info = child.lstat()
        except OSError:
            continue
        if stat.S_ISDIR(info.st_mode):
            _harden_windows_state_dir(child, verify_first=True)
            _harden_windows_tree(child)
        elif stat.S_ISREG(info.st_mode):
            _harden_windows_state_dir(child, verify_first=True)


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
    root_was_hardened = _windows_is_hardened(state_root)
    # Create the state root first and protect it before any child exists, so
    # new children start from the protected owner-only parent.
    state_root.mkdir(parents=True, exist_ok=True)
    root_ok = False
    if state_root.is_dir():
        root_ok = _harden_windows_state_dir(state_root, verify_first=root_existed)
        if root_ok and root_existed and not root_was_hardened:
            # A folder that was loose before may already hold private files
            # with explicit or inherited grants.  Tighten them too.
            _harden_windows_tree(state_root)
    if path != state_root:
        path.mkdir(parents=True, exist_ok=True)
        for item in reversed(chain):
            if item == state_root:
                continue
            if item in pre_existing:
                if item.is_dir():
                    was_hardened = _windows_is_hardened(item)
                    if (
                        _harden_windows_state_dir(item, verify_first=True)
                        and not was_hardened
                    ):
                        _harden_windows_tree(item)
            elif item.is_dir():
                # Set the owner and ACL on every new folder explicitly.  Do
                # not depend on inheritance alone: the default owner of a new
                # object can be an administrator group on elevated accounts.
                _harden_windows_state_dir(item, verify_first=False)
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


_SDDL_SID_ALIASES = {
    "SY": "S-1-5-18",
    "LS": "S-1-5-19",
    "NS": "S-1-5-20",
    "BA": "S-1-5-32-544",
    "BU": "S-1-5-32-545",
    "WD": "S-1-1-0",
    "AU": "S-1-5-11",
}


def _sddl_trustee_is_account(trustee: str, sid: str) -> bool:
    """Return True when an SDDL trustee names the account *sid*."""
    trust = trustee.strip().upper()
    target = sid.strip().upper()
    if trust == target:
        return True
    if _SDDL_SID_ALIASES.get(trust) == target:
        return True
    # Windows renders the machine's built-in accounts with aliases LA/LG.
    if trust == "LA" and target.startswith("S-1-5-21-") and target.endswith("-500"):
        return True
    if trust == "LG" and target.startswith("S-1-5-21-") and target.endswith("-501"):
        return True
    return False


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
        if not _sddl_trustee_is_account(trustee, target):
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


def _windows_security_libraries() -> Optional[Tuple[Any, Any, Any, Any]]:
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
        advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(wintypes.ULONG),
        ]
        advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.ULONG),
        ]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        advapi32.GetSecurityDescriptorOwner.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.BOOL),
        ]
        advapi32.GetSecurityDescriptorOwner.restype = wintypes.BOOL
        advapi32.GetSecurityDescriptorDacl.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.BOOL),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.BOOL),
        ]
        advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
        advapi32.GetSecurityDescriptorControl.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.WORD),
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
        advapi32.SetNamedSecurityInfoW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
    except (AttributeError, OSError):
        return None
    return ctypes, wintypes, advapi32, kernel32


def validate_windows_acl_snapshot(value: Any) -> Optional[Dict[str, str]]:
    """Return a normalized owner/DACL snapshot, or None when malformed."""
    if not isinstance(value, Mapping):
        return None
    if set(value) != {"version", "owner", "sddl"}:
        return None
    if value.get("version") != WINDOWS_ACL_SNAPSHOT_VERSION:
        return None
    owner = value.get("owner")
    sddl = value.get("sddl")
    if not isinstance(owner, str) or not _SID_RE.match(owner):
        return None
    if not isinstance(sddl, str) or not sddl.startswith("O:") or "D:" not in sddl:
        return None
    if len(sddl) > _MAX_WINDOWS_SDDL_CHARS:
        return None
    if any(ord(ch) < 32 or ord(ch) > 126 for ch in sddl):
        return None
    return {"version": WINDOWS_ACL_SNAPSHOT_VERSION, "owner": owner, "sddl": sddl}


def windows_acl_snapshot(path: Path) -> Optional[Dict[str, Any]]:
    """Return the current owner SID and DACL SDDL for a Windows path.

    This is a read-only snapshot used to restore the exact previous ACL after
    a reversible permission action.  It returns None for links, missing or
    special paths, and when the security descriptor cannot be read.
    """
    if os.name != "nt":
        return None
    path = Path(path)
    if _is_windows_link(path):
        return None
    try:
        info = path.lstat()
    except OSError:
        return None
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        return None
    libraries = _windows_security_libraries()
    if libraries is None:
        return None
    ctypes, wintypes, advapi32, kernel32 = libraries
    info_flags = 0x00000001 | 0x00000004
    descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    group = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    sacl = ctypes.c_void_p()
    try:
        result = advapi32.GetNamedSecurityInfoW(
            str(path),
            1,
            info_flags,
            ctypes.byref(owner),
            ctypes.byref(group),
            ctypes.byref(dacl),
            ctypes.byref(sacl),
            ctypes.byref(descriptor),
        )
    except (OSError, ValueError):
        return None
    if result != 0:
        return None
    try:
        if not descriptor.value or not owner.value:
            return None
        owner_text = wintypes.LPWSTR()
        if not advapi32.ConvertSidToStringSidW(owner, ctypes.byref(owner_text)):
            return None
        try:
            owner_sid = ctypes.wstring_at(owner_text.value) if owner_text.value else ""
        finally:
            kernel32.LocalFree(owner_text)
        sddl_text = wintypes.LPWSTR()
        size_needed = wintypes.ULONG()
        if not advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor,
            1,
            info_flags,
            ctypes.byref(sddl_text),
            ctypes.byref(size_needed),
        ):
            return None
        try:
            sddl = ctypes.wstring_at(sddl_text.value) if sddl_text.value else ""
        finally:
            kernel32.LocalFree(sddl_text)
        return validate_windows_acl_snapshot(
            {
                "version": WINDOWS_ACL_SNAPSHOT_VERSION,
                "owner": owner_sid,
                "sddl": sddl,
            }
        )
    finally:
        if descriptor.value:
            kernel32.LocalFree(descriptor)


def restore_windows_acl(path: Path, snapshot: Mapping[str, Any]) -> bool:
    """Restore a saved owner and DACL on a Windows file or folder."""
    if os.name != "nt":
        return False
    data = validate_windows_acl_snapshot(snapshot)
    if data is None:
        return False
    path = Path(path)
    if _is_windows_link(path):
        return False
    try:
        info = path.lstat()
    except OSError:
        return False
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        return False
    libraries = _windows_security_libraries()
    if libraries is None:
        return False
    ctypes, wintypes, advapi32, kernel32 = libraries
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        data["sddl"], 1, ctypes.byref(descriptor), None
    ):
        return False
    try:
        if not descriptor.value:
            return False
        owner = ctypes.c_void_p()
        owner_defaulted = wintypes.BOOL()
        if not advapi32.GetSecurityDescriptorOwner(
            descriptor, ctypes.byref(owner), ctypes.byref(owner_defaulted)
        ):
            return False
        present = wintypes.BOOL()
        dacl = ctypes.c_void_p()
        dacl_defaulted = wintypes.BOOL()
        if not advapi32.GetSecurityDescriptorDacl(
            descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(dacl_defaulted)
        ):
            return False
        control = wintypes.WORD()
        revision = wintypes.DWORD()
        if not advapi32.GetSecurityDescriptorControl(
            descriptor, ctypes.byref(control), ctypes.byref(revision)
        ):
            return False
        protection = (
            0x80000000 if (int(control.value) & 0x1000) else 0x20000000
        )
        dacl_arg = dacl if present.value else None
        owner_arg = owner if owner.value else None
        flags = 0x00000001 | 0x00000004 | protection
        result = advapi32.SetNamedSecurityInfoW(
            str(path), 1, flags, owner_arg, None, dacl_arg, None
        )
        if result != 0:
            # A previous owner may be another account.  If this account already
            # owns the path, restoring the DACL alone avoids needing restore
            # privileges while still undoing every permission change.
            current_owner = _windows_owner_sid(path)
            if (
                current_owner
                and data["owner"]
                and current_owner.strip().upper() == data["owner"].strip().upper()
            ):
                result = advapi32.SetNamedSecurityInfoW(
                    str(path), 1, 0x00000004 | protection, None, None, dacl_arg, None
                )
        if result != 0:
            return False
        _forget_windows_private(path)
        return True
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

    On Windows, private files under ``.offgrid`` get an explicit owner-only
    owner and DACL instead of relying on inheritance alone.
    """
    if os.name == "nt":
        path = Path(path)
        if _state_root(path) is not None:
            try:
                if path.exists() and not _is_windows_link(path):
                    _harden_windows_state_dir(path, verify_first=False)
            except OSError:
                pass
        return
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
