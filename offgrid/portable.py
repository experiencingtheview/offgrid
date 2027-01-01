"""Build and install a portable OffGrid app.

The downloadable form is intentionally small: Python source, launch scripts and
a single-file ``.pyz``. It does not contain model weights or a Python runtime;
those belong in the full USB bundle made by ``scripts/setup_usb.py``.

Installing writes files into a *mounted* directory. It never opens a raw block
device, because writing an image there can destroy a disk and this project does
not make a bootable operating-system image.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import __version__, install_manifest, install_transaction
from ._bundle import assets_root, missing_assets, package_root

BUNDLE_PREFIX = f"offgrid-{__version__}"
PYZ_NAME = "offgrid.pyz"
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
ZIP_FILE_MODE = 0o644
ZIP_EXECUTABLE_MODE = 0o755
ZIP_CREATE_SYSTEM = 3
BUNDLE_EXECUTABLE_PATHS = frozenset(
    {
        "OffGrid.sh",
        "OffGrid.command",
        "launch/offgrid.sh",
        "launch/offgrid.command",
        "scripts/termux_setup.sh",
        "scripts/termux_hub.sh",
        "scripts/termux_update.py",
        "scripts/termux_battery.py",
        "scripts/termux_charge.py",
        "scripts/termux_backup.py",
        "scripts/termux_pair.py",
        "scripts/termux_selftest.py",
        "scripts/termux_real_check.sh",
        "scripts/termux_wall.sh",
        "scripts/termux_boot_open.sh",
        "scripts/termux_repair.sh",
        "scripts/termux_bench.py",
        "scripts/termux_voice.py",
        "scripts/termux_voice.sh",
        "scripts/termux_voice_setup.sh",
        "offgrid.pyz",
    }
)
DEFAULT_BUNDLE = Path("dist") / f"{BUNDLE_PREFIX}-portable.zip"
README_FIRST = f"""\
OffGrid — start here
===================

You do not need to install Python, Ollama or anything else.

1. Extract this whole zip into a normal folder. Do not run it from inside the
   zip window.

2. Double-click the right launcher:

   Windows   OffGrid.bat
   macOS     OffGrid.command
   Linux     OffGrid.sh

   (On Linux you can also double-click OffGrid.sh; if your file manager asks,
   choose "Run" or "Run in Terminal".)

3. Your browser opens an OffGrid page. Click the big download button (or
   choose “Skip model for now” to open the app first) and leave the black
   window open while it works.

That is the whole setup. The first run needs an internet connection.

What happens on the first run
-----------------------------
OffGrid downloads three things into its own folder:

  * a private Python runtime (about 65 MB), only if your computer does not
    already have a compatible Python;
  * a small local AI engine (about 20 MB);
  * the starter model, Qwen2.5-Coder 0.5B (about 0.4 GB) by default. The
    setup page also offers 3B (about 2 GB), can use an existing Ollama or
    LM Studio server, and can skip the model download for now.

Nothing is installed system-wide. No account, API key or cloud service is
needed. The model stays in the models folder and works fully offline after
setup. You can move the whole OffGrid folder to another drive or computer.

After that, OffGrid opens its Studio chat page. Use the buttons and text box;
there are no commands to memorise.

Laptop Command Center
---------------------
For a local control terminal with system limits, an on-demand embedded model,
interactive learning lessons, security and drone planning, the library and
coding, run `offgrid command` (or `python3 -m offgrid command`) from this
folder. It opens on a local loopback address and does not need Ollama. Full
notes are in docs/CONTROL_CENTER.md.

Android phones and tablets
--------------------------
Android needs Termux (install it from F-Droid), not the desktop Python or
engine downloads. In Termux, from this extracted folder, run:

  sh scripts/termux_setup.sh

The script installs Termux's Python and native llama.cpp packages, then opens
the same browser setup. Setup downloads the model into this folder and uses
Termux's llama-server. Keep Termux open while the model downloads. If the
browser does not open, copy the printed http://127.0.0.1 address into the
phone's browser.

To make the phone a keyed hub for other devices on the same Wi-Fi:

  sh scripts/termux_hub.sh

The launcher keeps a private key and state under
$HOME/.offgrid/termux-hub, serves a chat-only Studio hub (the hub and the AI)
on the LAN, asks Termux for a wake lock, restarts Studio if it exits, and
pauses it when the battery is low or hot. Set OFFGRID_HUB_CHAT_ONLY=0 to run
the full coding team on the phone. Use
--status and --stop to manage it. No root, wipe, Google account or Play Store is
needed. With a switched socket or relay, the hub can also stop charger power at
80% and restore it at 75%, so the phone can stay plugged in. An unrooted phone
cannot stop its own charger without that switch. Full setup notes, including
the battery guard and charge switch, are included at docs/TERMUX_HUB.md in this
folder. Wall mode, local push-to-talk speech, the phone-only hub and the repair
check are described in docs/WALL_PHONE.md. A failed phone needs
docs/PHONE_RECOVERY.md.
iOS does not support local models this way; use the Phone page to reach OffGrid
running on another computer on your LAN.

If something goes wrong
-----------------------
* Keep the black window open. It contains the full error if the browser page
  cannot explain something.
* If the browser does not open, copy the local address printed in that window
  into your browser.
* If Windows says "Windows protected your PC", click More info, then Run
  anyway. The launchers are not code-signed. If SmartScreen blocks the zip,
  right-click it, choose Properties, tick Unblock, then extract again.
* If setup does not open, run scripts\\windows_diagnostics.bat and attach the
  ZIP it prints. It needs no Python and uploads nothing.
* On macOS, if Gatekeeper refuses it, right-click OffGrid.command, choose Open,
  then Open again. You only need to do that once.
* Interrupted? Click "Try again" or run the launcher again. Completed
  downloads are kept.

If you already use Ollama or LM Studio
--------------------------------------
Start it before OffGrid. Setup finds it automatically and skips the model
download.

Advanced / terminal use
-----------------------
The launch/ scripts are the same entry points used by the top-level launchers.
The single-file app is offgrid.pyz. Useful commands:

  ./OffGrid.sh doctor
  ./OffGrid.sh studio
  ./OffGrid.sh chat

A larger, completely offline USB bundle (portable Python, llama.cpp and the
model) can be built with:

  python3 scripts/setup_usb.py --target /media/USB/offgrid --model 7b

OffGrid never writes to a raw block device. Install to the mounted filesystem,
then unmount it normally.
"""

SYSTEM_TARGETS = {
    "/",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib64",
    "/proc",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
}
WINDOWS_SYSTEM_TARGETS = {
    "c:",
    "c:/windows",
    "c:/program files",
    "c:/program files (x86)",
}
FAT_FILESYSTEMS = {"fat", "fat32", "vfat", "msdos"}
DRIVE_MARGIN_GB = 1.0


class PortableError(Exception):
    """A bundle could not be built or installed safely."""


@dataclass(frozen=True)
class Device:
    path: Path
    label: str

    def as_dict(self) -> dict:
        return {"path": str(self.path), "label": self.label}


@dataclass(frozen=True)
class DriveReport:
    target: Path
    bundle: Path
    filesystem: str
    free_gb: float
    required_gb: float
    bundle_gb: float
    model_files: Tuple[str, ...]

    @property
    def model_checked(self) -> bool:
        return bool(self.model_files)

    def as_dict(self) -> dict:
        return {
            "target": str(self.target),
            "bundle": str(self.bundle),
            "filesystem": self.filesystem,
            "free_gb": self.free_gb,
            "required_gb": self.required_gb,
            "bundle_gb": self.bundle_gb,
            "model_files": list(self.model_files),
            "model_checked": self.model_checked,
        }


def source_root() -> Path:
    """Return the directory that contains the importable package.

    A wheel installs it under site-packages; a source checkout is its parent.
    Assets such as launchers and scripts are located separately because a
    wheel stores them under ``share/offgrid``.
    """
    root = package_root()
    if root is None:
        raise PortableError(
            "run the builder from an OffGrid source tree, a wheel install, or an unpacked bundle"
        )
    return root


def bundle_assets_root() -> Path:
    """Return the directory holding launchers, scripts, README and licence."""
    root = assets_root()
    if root is None:
        raise PortableError(
            "bundle assets are missing from this installation; reinstall OffGrid "
            "from a wheel or run it from a source checkout"
        )
    return root


def _require_assets(assets: Path, with_tests_from: Path, with_tests: bool) -> None:
    missing = missing_assets(assets)
    if with_tests and not (with_tests_from / "tests").is_dir():
        missing.append("tests/")
    if missing:
        raise PortableError(
            "this installation is missing bundle files: "
            + ", ".join(missing)
            + "; reinstall OffGrid from a wheel or use a source checkout"
        )


def _make_executable(path: Path) -> None:
    try:
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def _manifest_created(created: Optional[str] = None) -> str:
    """Return the manifest timestamp, honoring SOURCE_DATE_EPOCH."""
    if created is not None:
        return created
    raw = os.environ.get("SOURCE_DATE_EPOCH")
    if raw is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        seconds = int(raw)
    except (TypeError, ValueError) as exc:
        raise PortableError(
            "SOURCE_DATE_EPOCH must be an integer number of seconds"
        ) from exc
    if seconds < 0:
        raise PortableError("SOURCE_DATE_EPOCH must not be negative")
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (OverflowError, OSError, ValueError) as exc:
        raise PortableError(
            f"SOURCE_DATE_EPOCH is out of range: {raw!r}"
        ) from exc


def _zip_info(name: str, mode: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=ZIP_TIMESTAMP)
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = ZIP_CREATE_SYSTEM
    info.external_attr = (stat.S_IFREG | mode) << 16
    info.internal_attr = 0
    return info


def _write_zip_member(
    archive: zipfile.ZipFile,
    path: Path,
    arcname: str,
    mode: int = ZIP_FILE_MODE,
) -> None:
    archive.writestr(_zip_info(arcname, mode), path.read_bytes())


def _write_pyz(destination: Path, staging: Path) -> None:
    with destination.open("wb") as output:
        output.write(b"#!/usr/bin/env python3\n")
        with zipfile.ZipFile(
            output, "w", compression=zipfile.ZIP_STORED
        ) as archive:
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    _write_zip_member(
                        archive,
                        path,
                        path.relative_to(staging).as_posix(),
                    )


def _ignore(directory: str, names: List[str]) -> Iterable[str]:
    ignored = {
        "__pycache__",
        ".DS_Store",
        ".offgrid",
        ".pytest_cache",
        "Thumbs.db",
    }
    return [
        name
        for name in names
        if name in ignored
        or name.endswith((".pyc", ".egg-info"))
    ]


def build_pyz(destination: Path, source: Optional[Path] = None, force: bool = False) -> Path:
    """Build the single-file application as a deterministic archive."""
    source = Path(source) if source is not None else source_root()
    destination = Path(destination).expanduser()
    if destination.exists() and not force:
        raise PortableError(f"{destination} already exists; pass --force to replace it")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()

    with tempfile.TemporaryDirectory(prefix="offgrid-pyz-") as tmp:
        staging = Path(tmp) / "app"
        shutil.copytree(source / "offgrid", staging / "offgrid", ignore=_ignore)
        (staging / "__main__.py").write_bytes(
            (
                "import sys\n\nfrom offgrid.cli import main\n\n"
                "if __name__ == \"__main__\":\n    sys.exit(main())\n"
            ).encode("utf-8")
        )
        _write_pyz(destination, staging)
    _make_executable(destination)
    return destination


def _copy_required(staging: Path, source: Path, name: str) -> None:
    source_item = source / name
    if not source_item.exists():
        raise PortableError(f"bundle asset missing: {source_item}")
    destination = staging / name
    if source_item.is_dir():
        shutil.copytree(source_item, destination, ignore=_ignore)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_item, destination)


def _normalize_shell_files(root: Path) -> None:
    """Make shell launchers portable across Windows checkouts and Android."""
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".sh", ".command"}:
            continue
        data = path.read_bytes()
        normalized = data.replace(b"\r\n", b"\n")
        if normalized != data:
            path.write_bytes(normalized)


def _write_bundle_zip(
    staging: Path,
    destination: Path,
    manifest: Mapping[str, Any],
) -> None:
    manifest_path = staging / install_manifest.MANIFEST_NAME
    modes = {
        str(entry["path"]): (
            ZIP_EXECUTABLE_MODE if entry["executable"] else ZIP_FILE_MODE
        )
        for entry in manifest["files"]
    }
    paths = [
        path
        for path in sorted(staging.rglob("*"))
        if path.is_file() and path != manifest_path
    ]
    if manifest_path.is_file():
        paths.append(manifest_path)
    with zipfile.ZipFile(
        destination, "w", compression=zipfile.ZIP_STORED
    ) as archive:
        for path in paths:
            relative = path.relative_to(staging).as_posix()
            mode = (
                ZIP_FILE_MODE
                if path == manifest_path
                else modes.get(relative, ZIP_FILE_MODE)
            )
            _write_zip_member(
                archive,
                path,
                path.relative_to(staging.parent).as_posix(),
                mode,
            )


def repackage_bundle(
    source: Path,
    destination: Path,
    force: bool = False,
) -> Path:
    """Rewrite a portable ZIP with deflate while preserving its entries.

    The portable builder stores members uncompressed so its output is byte
    identical across Python and zlib versions.  The site uploader limits a
    bundle to 10 MiB, so the release copies the same entries here with deflate
    before signing.  Names, order, modes, timestamps and the install manifest
    stay unchanged; only the compression method changes.
    """
    source = Path(source).expanduser()
    destination = Path(destination).expanduser()
    if not source.is_file():
        raise PortableError(f"portable ZIP does not exist: {source}")
    if destination.exists() and not force:
        raise PortableError(f"{destination} already exists; pass --force to replace it")
    if destination.resolve() == source.resolve() and not force:
        raise PortableError("destination must differ from the source without --force")
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_report = install_manifest.verify_zip(source)
    if not source_report.ok:
        raise PortableError(
            "source portable ZIP did not verify: "
            + "; ".join(source_report.errors)
        )
    fd, temporary_name = tempfile.mkstemp(
        prefix="offgrid-deflate-", suffix=".zip", dir=str(destination.parent)
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(source) as archive:
            with zipfile.ZipFile(
                temporary,
                "w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            ) as output:
                output.comment = archive.comment
                for member in archive.infolist():
                    info = zipfile.ZipInfo(
                        member.filename, date_time=member.date_time
                    )
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.create_system = member.create_system
                    info.create_version = member.create_version
                    info.extract_version = member.extract_version
                    info.external_attr = member.external_attr
                    info.internal_attr = member.internal_attr
                    info.extra = member.extra
                    info.comment = member.comment
                    data = b"" if member.is_dir() else archive.read(member)
                    output.writestr(
                        info,
                        data,
                        compress_type=zipfile.ZIP_DEFLATED,
                        compresslevel=9,
                    )
        with zipfile.ZipFile(source) as original, zipfile.ZipFile(
            temporary
        ) as repacked:
            before = original.infolist()
            after = repacked.infolist()
            if [info.filename for info in before] != [
                info.filename for info in after
            ]:
                raise PortableError("repackaging changed the ZIP member list")
            for old, new in zip(before, after):
                if (
                    old.date_time != new.date_time
                    or old.external_attr != new.external_attr
                    or old.create_system != new.create_system
                ):
                    raise PortableError(
                        f"repackaging changed metadata for {old.filename}"
                    )
                if old.is_dir() != new.is_dir():
                    raise PortableError(
                        f"repackaging changed entry type for {old.filename}"
                    )
        report = install_manifest.verify_zip(temporary)
        if not report.ok:
            raise PortableError(
                "repackaged portable ZIP did not verify: "
                + "; ".join(report.errors)
            )
        if destination.exists():
            destination.unlink()
        os.replace(temporary, destination)
    except (OSError, zipfile.BadZipFile) as exc:
        temporary.unlink(missing_ok=True)
        raise PortableError(f"could not repackage {source}: {exc}") from exc
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def build_bundle(
    destination: Path,
    source: Optional[Path] = None,
    with_tests: bool = False,
    force: bool = False,
    pyz_path: Optional[Path] = None,
    created: Optional[str] = None,
) -> Path:
    """Build a zip containing source, launchers and the single-file app."""
    created = _manifest_created(created)
    source = Path(source) if source is not None else source_root()
    assets = bundle_assets_root()
    _require_assets(assets, source, with_tests)
    destination = Path(destination).expanduser()
    if destination.exists() and not force:
        raise PortableError(f"{destination} already exists; pass --force to replace it")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()

    with tempfile.TemporaryDirectory(prefix="offgrid-bundle-") as tmp:
        staging = Path(tmp) / BUNDLE_PREFIX
        staging.mkdir()
        _copy_required(staging, source, "offgrid")
        for name in (
            "launch",
            "scripts",
            "OffGrid.sh",
            "OffGrid.command",
            "OffGrid.bat",
            "pyproject.toml",
            "README.md",
            "CHANGELOG.md",
            "LICENSE",
            "docs/CONTROL_CENTER.md",
            "docs/PHONE_FIELD_CHECKLIST.md",
            "docs/TRANSLATION.md",
            "docs/MODEL_PROOF.md",
            "docs/MODEL_KITS.md",
            "docs/FIELD_PACK.md",
            "docs/COMMAND_BACKUP.md",
            "docs/SAFETY_EVAL.md",
            "docs/REAL_DEVICE_PROOF.md",
            "docs/TERMUX_HUB.md",
            "docs/TERMUX_FEATURES.md",
            "docs/WALL_PHONE.md",
            "docs/PHONE_RECOVERY.md",
            "docs/RUNTIME_UPDATE.md",
            "docs/CODING_BENCHMARK.md",
            "docs/WHATS_NEW.md",
            "docs/PANIC.md",
        ):
            _copy_required(staging, assets, name)
        if (assets / "language-packs").is_dir():
            _copy_required(staging, assets, "language-packs")
        elif (source / "language-packs").is_dir():
            _copy_required(staging, source, "language-packs")
        if with_tests:
            _copy_required(staging, source, "tests")
        for launcher in BUNDLE_EXECUTABLE_PATHS:
            candidate = staging / launcher
            if candidate.is_file():
                _make_executable(candidate)
        if pyz_path and Path(pyz_path).is_file():
            shutil.copy2(pyz_path, staging / PYZ_NAME)
        else:
            build_pyz(staging / PYZ_NAME, source=source)
        _make_executable(staging / PYZ_NAME)
        (staging / "README-FIRST.txt").write_bytes(
            README_FIRST.encode("utf-8")
        )
        _normalize_shell_files(staging)
        manifest = install_manifest.build_manifest(
            staging,
            artifact_kind="portable",
            platform="any",
            created=created,
        )
        # Windows cannot represent execute bits on staging files, but these
        # paths are executable by contract and the ZIP carries their modes.
        for entry in manifest["files"]:
            if entry["path"] in BUNDLE_EXECUTABLE_PATHS:
                entry["executable"] = True
        install_manifest.write_manifest(staging, manifest)
        report = install_manifest.verify_manifest(
            staging, manifest, check_extra=True
        )
        if not report.ok:
            raise PortableError(
                "portable install manifest did not verify: "
                + "; ".join(report.errors)
            )
        _write_bundle_zip(staging, destination, manifest)
    try:
        archive_report = install_manifest.verify_zip(destination)
    except install_manifest.ManifestError as exc:
        destination.unlink(missing_ok=True)
        raise PortableError(f"built zip did not verify: {exc}") from exc
    if not archive_report.ok:
        destination.unlink(missing_ok=True)
        raise PortableError(
            "built zip install manifest did not verify: "
            + "; ".join(archive_report.errors)
        )
    return destination


def build_distribution(
    destination: Path,
    source: Optional[Path] = None,
    with_tests: bool = False,
    force: bool = False,
    created: Optional[str] = None,
) -> Tuple[Path, Path]:
    """Build both the portable zip and its standalone ``.pyz`` sibling."""
    created = _manifest_created(created)
    destination = Path(destination).expanduser()
    if destination.suffix.lower() != ".zip":
        destination = destination.with_suffix(".zip")
    pyz_path = destination.with_suffix(".pyz")
    source = Path(source) if source is not None else source_root()
    assets = bundle_assets_root()
    _require_assets(assets, source, with_tests)
    if not force:
        for path in (destination, pyz_path):
            if path.exists():
                raise PortableError(f"{path} already exists; pass --force to replace it")
    build_pyz(pyz_path, source=source, force=force)
    build_bundle(
        destination,
        source=source,
        with_tests=with_tests,
        force=force,
        pyz_path=pyz_path,
        created=created,
    )
    return destination, pyz_path


# ---------------------------------------------------------------------------
# connected, mounted devices
# ---------------------------------------------------------------------------
def _mount_roots() -> List[Path]:
    if os.name == "nt":
        if hasattr(os, "listdrives"):
            return [Path(drive) for drive in os.listdrives()]
        return [Path(f"{letter}:\\") for letter in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    if sys.platform == "darwin":
        return [Path("/Volumes")]
    user = os.environ.get("USER") or os.environ.get("USERNAME") or ""
    roots = [
        Path("/media") / user if user else Path("/media"),
        Path("/run/media") / user if user else Path("/run/media"),
        Path("/media"),
        Path("/mnt"),
    ]
    unique: List[Path] = []
    seen = set()
    for root in roots:
        key = str(root)
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def connected_devices(roots: Optional[Sequence[Path]] = None) -> List[Device]:
    """List mounted child directories that look like removable targets.

    This is a convenience list, not a promise that every path is removable.
    The caller still chooses the target explicitly.
    """
    devices: List[Device] = []
    seen = set()
    for root in roots if roots is not None else _mount_roots():
        root = Path(root)
        try:
            if not root.is_dir():
                continue
            children = sorted(root.iterdir(), key=lambda item: item.name.lower())
        except OSError:
            continue
        for child in children:
            try:
                if not child.is_dir() or child.name.startswith("."):
                    continue
                resolved = child.resolve()
            except OSError:
                continue
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            devices.append(Device(path=resolved, label=child.name))
    return devices


# ---------------------------------------------------------------------------
# install
# ---------------------------------------------------------------------------
def _validate_target(target: Path) -> Path:
    resolved = Path(target).expanduser().resolve()
    if not resolved.exists():
        raise PortableError(f"target does not exist: {resolved}")
    if not resolved.is_dir():
        raise PortableError(f"target is not a mounted directory: {resolved}")
    text = str(resolved).replace("\\", "/").lower().rstrip("/")
    if resolved == Path("/") or text in SYSTEM_TARGETS or text in WINDOWS_SYSTEM_TARGETS:
        raise PortableError(f"refusing a system location: {resolved}")
    if os.name == "nt":
        system_drive = (os.environ.get("SystemDrive") or "C:").rstrip("\\/").lower()
        if text == system_drive:
            raise PortableError(f"refusing a system location: {resolved}")
    if resolved == Path.home().resolve():
        raise PortableError("refusing to install into your home directory; choose the device root")
    return resolved


def is_mount_point(path: Path) -> bool:
    """Whether *path* is a mounted filesystem root, such as a USB drive."""
    try:
        return os.path.ismount(Path(path).expanduser().resolve())
    except OSError:
        return False


def _run_filesystem_command(args: Sequence[str]) -> str:
    try:
        proc = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _windows_filesystem(path: Path) -> str:
    try:
        import ctypes

        drive = os.path.splitdrive(str(Path(path).resolve()))[0]
        root = f"{drive}\\" if drive else "C:\\"
        name = ctypes.create_unicode_buffer(256)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), None, 0, None, None, None, name, len(name)
        )
        return name.value if ok else ""
    except Exception:
        return ""


def filesystem_type(path: Path) -> str:
    """Best-effort filesystem name without adding a dependency."""
    path = Path(path).expanduser()
    if os.name == "nt":
        return _windows_filesystem(path) or "unknown"
    if sys.platform == "darwin":
        command = ("stat", "-f", "%HT", str(path))
    else:
        command = ("stat", "-f", "-c", "%T", str(path))
    found = _run_filesystem_command(command)
    if found:
        return found
    # Linux fallback for stat implementations that do not support -f -c.
    if sys.platform != "darwin":
        output = _run_filesystem_command(("df", "-P", "-T", str(path)))
        lines = [line for line in output.splitlines() if line.strip()]
        if len(lines) > 1 and len(lines[1].split()) > 1:
            return lines[1].split()[1]
    return "unknown"


def _hash_stream(handle) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _known_model_hashes() -> Dict[str, str]:
    """Pinned hashes for the GGUF files shipped by the full-bundle builder."""
    from . import fullbundle

    return {
        str(spec["file"]): str(spec["sha256"])
        for spec in fullbundle.MODELS.values()
        if spec.get("file") and spec.get("sha256")
    }


def _verify_model_stream(name: str, handle) -> None:
    expected = _known_model_hashes().get(Path(name).name)
    if not expected:
        raise PortableError(
            f"cannot verify {Path(name).name}: no pinned SHA-256 for that model; "
            "use a bundled 3b/7b/12b/14b/35b/80b model or remove it"
        )
    actual = _hash_stream(handle)
    if actual.lower() != expected.lower():
        raise PortableError(
            f"SHA-256 mismatch for {Path(name).name}: expected {expected}, got {actual}; "
            "do not transfer this bundle"
        )


def _verify_bundle_models(bundle: Path) -> Tuple[str, ...]:
    if bundle.is_dir():
        paths = sorted(path for path in bundle.rglob("*.gguf") if path.is_file())
        for path in paths:
            try:
                with path.open("rb") as handle:
                    _verify_model_stream(path.name, handle)
            except OSError as exc:
                raise PortableError(f"could not read model {path}: {exc}") from exc
        return tuple(path.name for path in paths)

    if bundle.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(bundle) as archive:
                infos = [
                    info
                    for info in archive.infolist()
                    if info.filename.lower().endswith(".gguf") and not info.is_dir()
                ]
                for info in infos:
                    with archive.open(info) as handle:
                        _verify_model_stream(info.filename, handle)
                return tuple(Path(info.filename).name for info in infos)
        except (OSError, zipfile.BadZipFile) as exc:
            raise PortableError(f"could not read bundle {bundle}: {exc}") from exc
    return ()


def bundle_size_bytes(bundle: Path) -> int:
    if bundle.is_dir():
        try:
            return sum(path.stat().st_size for path in bundle.rglob("*") if path.is_file())
        except OSError as exc:
            raise PortableError(f"could not measure {bundle}: {exc}") from exc
    if bundle.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(bundle) as archive:
                return sum(info.file_size for info in archive.infolist() if not info.is_dir())
        except (OSError, zipfile.BadZipFile) as exc:
            raise PortableError(f"could not measure {bundle}: {exc}") from exc
    try:
        return bundle.stat().st_size
    except OSError as exc:
        raise PortableError(f"could not measure {bundle}: {exc}") from exc


def check_usb_drive(
    target: Path,
    bundle: Path,
    *,
    require_exfat: bool = True,
    margin_gb: float = DRIVE_MARGIN_GB,
) -> DriveReport:
    """Check a mounted target and bundle before copying anything."""
    target = _validate_target(target)
    bundle = Path(bundle).expanduser().resolve()
    if not bundle.exists():
        raise PortableError(f"bundle not found: {bundle}")
    if not os.access(target, os.W_OK):
        raise PortableError(f"target is not writable: {target}")

    filesystem = filesystem_type(target)
    name = filesystem.lower()
    if name in FAT_FILESYSTEMS:
        raise PortableError(
            f"{target} is {filesystem}, which cannot hold a 4 GB+ GGUF; "
            "format it as exFAT"
        )
    if require_exfat and name != "exfat":
        raise PortableError(
            f"{target} is {filesystem or 'unknown'}, not exFAT; "
            "format the drive as exFAT or choose another target"
        )

    size = bundle_size_bytes(bundle)
    bundle_gb = round(size / (1024 ** 3), 1)
    required_gb = round(bundle_gb + max(0.0, margin_gb), 1)
    try:
        free_gb = round(shutil.disk_usage(target).free / (1024 ** 3), 1)
    except OSError as exc:
        raise PortableError(f"could not measure free space on {target}: {exc}") from exc
    if free_gb < required_gb:
        raise PortableError(
            f"not enough free space on {target}: need about {required_gb:.1f} GB, "
            f"have {free_gb:.1f} GB"
        )

    model_files = _verify_bundle_models(bundle)
    return DriveReport(
        target=target,
        bundle=bundle,
        filesystem=filesystem,
        free_gb=free_gb,
        required_gb=required_gb,
        bundle_gb=bundle_gb,
        model_files=model_files,
    )


def _safe_extract(archive: zipfile.ZipFile, target: Path) -> None:
    base = target.resolve()
    for info in archive.infolist():
        relative = PurePosixPath(info.filename)
        if relative.is_absolute() or ".." in relative.parts:
            raise PortableError(f"unsafe path in bundle: {info.filename}")
        if relative.parts and relative.parts[0].endswith(":"):
            raise PortableError(f"unsafe drive path in bundle: {info.filename}")
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise PortableError(f"symlink in bundle: {info.filename}")
        destination = (base / Path(*relative.parts)).resolve()
        try:
            destination.relative_to(base)
        except ValueError:
            raise PortableError(f"path escapes target: {info.filename}") from None
        if info.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source, destination.open("wb") as output:
            shutil.copyfileobj(source, output)
        permissions = mode & 0o777
        if relative.name.lower() in ("offgrid.sh", "offgrid.command") or relative.suffix.lower() == ".pyz":
            permissions |= stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        if permissions:
            try:
                destination.chmod(permissions)
            except OSError:
                pass


def _validate_bundle_directory(bundle: Path) -> Path:
    """Check the shape and links of a full-bundle directory before copying.

    Runtime archives can contain harmless internal file links (for example a
    portable Python's ``bin/python3``). Those are copied as their target file,
    because a USB filesystem may not support symlinks. Links that escape the
    bundle, point at directories, or are broken are refused.
    """
    bundle = Path(bundle).expanduser().resolve()
    if not bundle.is_dir():
        raise PortableError(f"bundle directory not found: {bundle}")
    if not (bundle / "launch").is_dir():
        raise PortableError(f"full-bundle directory must contain launch/: {bundle}")
    if not (bundle / "offgrid").is_dir() and not (bundle / "offgrid.pyz").is_file():
        raise PortableError(
            f"full-bundle directory must contain offgrid/ or offgrid.pyz: {bundle}"
        )
    try:
        for path in bundle.rglob("*"):
            if not path.is_symlink():
                continue
            label = path.relative_to(bundle)
            try:
                target = path.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise PortableError(f"broken symlink in bundle: {label}") from exc
            try:
                target.relative_to(bundle)
            except ValueError:
                raise PortableError(
                    f"symlink in bundle points outside the bundle: {label}"
                ) from None
            if target.is_dir():
                raise PortableError(
                    f"symlinked directory in bundle: {label}; copy its contents into the bundle"
                )
    except OSError as exc:
        raise PortableError(f"could not read bundle directory {bundle}: {exc}") from exc
    return bundle


def _bundle_destination(bundle: Path, target: Path) -> Path:
    """Choose the installed folder and refuse a copy that would recurse."""
    if not bundle.name or bundle == bundle.parent:
        raise PortableError("choose a bundle directory, not a filesystem root")
    destination = target / bundle.name
    try:
        destination.resolve().relative_to(target)
    except ValueError:
        raise PortableError(f"bundle destination escapes target: {destination}") from None
    try:
        destination.resolve().relative_to(bundle)
    except ValueError:
        return destination
    raise PortableError(
        "bundle destination is inside the source bundle; choose another target"
    )


def _mark_launchers_executable(destination: Path) -> None:
    if not destination.is_dir():
        return
    for name in BUNDLE_EXECUTABLE_PATHS:
        candidate = destination / name
        if candidate.is_file():
            _make_executable(candidate)


def _install_bundle_directory(
    bundle: Path,
    target: Path,
    force: bool = False,
    dry_run: bool = False,
) -> Path:
    """Install a full-bundle directory through the shared transaction."""
    bundle = _validate_bundle_directory(bundle)
    destination = _bundle_destination(bundle, target)
    try:
        report = install_transaction.install_directory(
            bundle,
            destination,
            force=force,
            dry_run=dry_run,
        )
    except install_transaction.InstallError as exc:
        raise PortableError(str(exc)) from exc
    if not dry_run:
        _mark_launchers_executable(destination)
    return report.destination


def install_bundle(
    bundle: Path,
    target: Path,
    force: bool = False,
    dry_run: bool = False,
) -> Path:
    """Copy a ``.pyz``, unpack a portable zip, or install a full-bundle directory."""
    bundle = Path(bundle).expanduser().resolve()
    target = _validate_target(target)
    if not bundle.exists():
        raise PortableError(f"bundle not found: {bundle}")
    if bundle.is_dir():
        return _install_bundle_directory(bundle, target, force=force, dry_run=dry_run)
    if not bundle.is_file():
        raise PortableError("bundle must be a .zip, .pyz, or full-bundle directory")

    suffix = bundle.suffix.lower()
    if suffix == ".pyz":
        destination = target / bundle.name
        try:
            report = install_transaction.install_file(
                bundle,
                destination,
                force=force,
                dry_run=dry_run,
            )
        except install_transaction.InstallError as exc:
            raise PortableError(str(exc)) from exc
        return report.destination

    if suffix != ".zip":
        raise PortableError("bundle must be a .zip or .pyz file")

    try:
        verification = install_manifest.verify_zip(bundle)
    except install_manifest.ManifestError as exc:
        raise PortableError(str(exc)) from exc
    if not verification.ok:
        raise PortableError(
            "bundle manifest did not verify: " + "; ".join(verification.errors)
        )

    with zipfile.ZipFile(bundle) as archive:
        roots = {
            PurePosixPath(info.filename).parts[0]
            for info in archive.infolist()
            if PurePosixPath(info.filename).parts
        }
        if len(roots) != 1:
            raise PortableError("bundle must contain one top-level folder")
        root_name = next(iter(roots))
        destination = target / root_name
        if dry_run:
            try:
                install_transaction.preflight_destination(
                    destination, force=force, kind="directory"
                )
            except install_transaction.InstallError as exc:
                raise PortableError(str(exc)) from exc
            return destination

        with tempfile.TemporaryDirectory(prefix=".offgrid-extract-", dir=str(target)) as tmp:
            extract_root = Path(tmp)
            try:
                _safe_extract(archive, extract_root)
            except (OSError, zipfile.BadZipFile) as exc:
                raise PortableError(f"could not extract bundle: {exc}") from exc
            source = extract_root / root_name
            try:
                report = install_transaction.install_directory(
                    source,
                    destination,
                    force=force,
                )
            except install_transaction.InstallError as exc:
                raise PortableError(str(exc)) from exc
        _mark_launchers_executable(destination)
    return report.destination


def find_default_bundle() -> Optional[Path]:
    for candidate in (DEFAULT_BUNDLE, DEFAULT_BUNDLE.with_suffix(".pyz")):
        if candidate.is_file():
            return candidate
    if sys.argv:
        self_path = Path(sys.argv[0]).expanduser()
        if self_path.is_file() and self_path.suffix.lower() == ".pyz":
            return self_path
    return None
