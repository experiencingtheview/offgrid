import ctypes
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from offgrid import private as p


def show(label, path):
    owner = p._windows_owner_sid(path)
    read_owner, sddl = p._windows_acl_read(path)
    print(f"{label}: owner={owner} read_owner={read_owner} owner_only={p.windows_acl_owner_only(path)}")
    print(f"{label}: sddl={sddl}")
    result = subprocess.run(
        [str(p._windows_tool("icacls.exe")), str(path)],
        capture_output=True,
        text=True,
        errors="replace",
    )
    print(f"{label}: icacls rc={result.returncode} out={result.stdout!r} err={result.stderr!r}")


def main():
    print("python", sys.version)
    print("user", p._windows_identity())
    priv = subprocess.run(
        [str(p._windows_tool("whoami.exe")), "/priv"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    print("privs", priv.stdout)
    root = Path(tempfile.mkdtemp())
    state = root / ".offgrid"
    state.mkdir()
    show("before", state)
    p._enable_windows_privileges()
    print("tighten", p.tighten_windows_acl(state))
    show("after", state)

    libs = p._windows_security_libraries()
    ctypes_lib, wintypes, advapi32, kernel32 = libs
    _name, sid = p._windows_identity()
    sddl = f"O:{sid}D:P(A;OICI;FA;;;{sid})"
    descriptor = ctypes_lib.c_void_p()
    ok = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, 1, ctypes_lib.byref(descriptor), None
    )
    print("convert sddl", ok, "err", ctypes_lib.get_last_error())
    owner = ctypes_lib.c_void_p()
    owner_defaulted = wintypes.BOOL()
    dacl = ctypes_lib.c_void_p()
    present = wintypes.BOOL()
    defaulted = wintypes.BOOL()
    if descriptor.value:
        advapi32.GetSecurityDescriptorOwner(descriptor, ctypes_lib.byref(owner), ctypes_lib.byref(owner_defaulted))
        advapi32.GetSecurityDescriptorDacl(descriptor, ctypes_lib.byref(present), ctypes_lib.byref(dacl), ctypes_lib.byref(defaulted))
        second = root / ".offgrid-two"
        second.mkdir()
        print("second owner before", p._windows_owner_sid(second))
        ctypes_lib.set_last_error(0)
        r1 = advapi32.SetNamedSecurityInfoW(str(second), 1, 1, owner, None, None, None)
        print("owner set rc", r1, "err", ctypes_lib.get_last_error())
        print("second owner after", p._windows_owner_sid(second))
        ctypes_lib.set_last_error(0)
        r2 = advapi32.SetNamedSecurityInfoW(str(second), 1, 4 | 0x80000000, None, None, dacl, None)
        print("dacl set rc", r2, "err", ctypes_lib.get_last_error())
        show("second", second)


if __name__ == "__main__":
    main()
