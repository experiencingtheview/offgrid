"""Encrypted backup, restore, and phone migration for OffGrid hub state.

The backup is one file that starts with the ``OGBACKUP1`` marker and a format
version byte, followed by an ``offgrid.vault`` sealed payload.  The payload is
a tar.gz archive with a small JSON manifest and only the user state files that
are safe and useful to move to a new phone:

* workspace settings and state under ``.offgrid`` (chats, memory, lessons,
  peer list, guides, lock/pairing settings, battery state files);
* selected hub state files from the Termux hub state folder.

Models, runtimes, downloads, logs, caches, TLS keys, the Studio access key,
server tokens, and transient pid/pause files are deliberately left out.  The
new phone can download models again and will create a fresh access key.

Encryption uses the existing OpenSSL-backed vault (AES-256-CBC with a fresh
PBKDF2 salt and an HMAC-SHA256 tag).  OffGrid does not hand-roll a cipher.  If
OpenSSL is missing the command stops with an actionable error.  The passphrase
is never stored in the archive, written to a log, or printed.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import vault
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file

MAGIC = b"OGBACKUP1"
FORMAT_VERSION = 1
HEADER = MAGIC + bytes([FORMAT_VERSION])
SCHEMA = "offgrid.phone-backup/1"
MIN_PASSPHRASE = 8
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_FILES = 5000
MAX_MEMBER_NAME = 512

SECTIONS = ("workspace", "hub-state")
DEFAULT_STATE_DIR = ".offgrid/termux-hub"
ROOT_FILES = ("config.json", ".offgrid.json", "offgrid.json", "MODEL.txt")
CORE_STATE_FILES = {
    "memory.db",
    "studio-chats.json",
    "studio-history.json",
    "hub-history.json",
    "fleet.json",
}
EXCLUDED_NAMES = {
    ".DS_Store",
    "Thumbs.db",
    "studio-key",
    "fleet-token",
    "sync-token",
    "wakelock",
    "battery-pause",
    "user-stopped",
    "charge-state",
    "charge-switch.log",
    "studio-sessions.json",
}
EXCLUDED_PATTERNS = (
    ".log",
    ".pid",
    ".tmp",
    ".lock",
    ".key",
    ".pem",
    ".pyc",
    ".pyo",
    ".onnx",
    ".gguf",
    ".ggml",
    ".bin",
    ".dat",
    ".zip",
    ".gz",
    ".bz2",
    ".xz",
    ".7z",
    ".rar",
    ".so",
    ".dll",
    ".exe",
    ".whl",
    ".img",
    ".iso",
    ".mp3",
    ".wav",
    ".mp4",
    "-wal",
    "-shm",
)
EXCLUDED_DIR_NAMES = {
    ".git",
    ".downloads",
    "__pycache__",
    "logs",
    "models",
    "phone-tls",
    "research-cache",
    "runtime",
    "runtimes",
    "studio-tls",
    "voice",
}
SQLITE_SUFFIXES = (".db", ".sqlite", ".sqlite3")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class BackupError(ValueError):
    """A backup or restore could not be completed, with a useful reason."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _require_openssl() -> None:
    if not vault.available():
        raise BackupError(
            "encrypted backup needs OpenSSL, but the openssl command was not found. "
            "Install OpenSSL (Termux: pkg install openssl) and try again. "
            "OffGrid will not store personal state without authenticated encryption."
        )


def _validate_passphrase(passphrase: str) -> None:
    if not isinstance(passphrase, str) or not passphrase.strip():
        raise BackupError("a backup passphrase is required")
    if len(passphrase) < MIN_PASSPHRASE:
        raise BackupError(f"use a backup passphrase of at least {MIN_PASSPHRASE} characters")


def _is_excluded_name(name: str) -> bool:
    if name in EXCLUDED_NAMES:
        return True
    lowered = name.lower()
    if lowered in EXCLUDED_NAMES:
        return True
    return any(lowered.endswith(pattern) for pattern in EXCLUDED_PATTERNS)


def _safe_relative(rel: str) -> str:
    """Return a clean POSIX relative path, or raise BackupError."""
    if not isinstance(rel, str) or not rel:
        raise BackupError("backup contains an empty file name")
    if len(rel) > MAX_MEMBER_NAME:
        raise BackupError("backup contains a file name that is too long")
    if "\x00" in rel or "\\" in rel:
        raise BackupError(f"backup contains an unsafe path: {rel!r}")
    if rel.startswith("/") or rel.startswith("./"):
        raise BackupError(f"backup contains an absolute or non-canonical path: {rel!r}")
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise BackupError(f"backup contains an unsafe path: {rel!r}")
    if any(":" in part for part in parts):
        raise BackupError(f"backup contains an unsafe drive path: {rel!r}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in rel):
        raise BackupError("backup contains a control character in a path")
    return PurePosixPath(*parts).as_posix()


def _member_name(section: str, rel: str) -> str:
    return f"{section}/{_safe_relative(rel)}"


def _split_section_name(name: str) -> Tuple[str, str]:
    """Split ``section/relative`` and validate the section."""
    rel = _safe_relative(name)
    section, _, rest = rel.partition("/")
    if section not in SECTIONS or not rest:
        raise BackupError(f"backup contains an unsupported path: {name!r}")
    return section, rest


def _snapshot_sqlite(path: Path) -> bytes:
    """Copy a live SQLite database into a consistent standalone file.

    Files with a database suffix that are not real SQLite databases (for
    example a test fixture or a plain text note) fall back to a byte copy.
    """
    temporary: Optional[Path] = None
    try:
        with tempfile.TemporaryDirectory(prefix="offgrid-backup-sqlite-") as tmp:
            temporary = Path(tmp) / "snapshot.db"
            source = sqlite3.connect(str(path), timeout=10)
            try:
                source.execute("PRAGMA query_only = ON")
                target = sqlite3.connect(str(temporary))
                try:
                    source.backup(target)
                finally:
                    target.close()
            finally:
                source.close()
            return temporary.read_bytes()
    except (sqlite3.Error, OSError):
        return path.read_bytes()


def _is_core_workspace_file(rel: str) -> bool:
    if rel in ROOT_FILES:
        return True
    if rel.startswith(".offgrid/guides/"):
        return True
    if rel.startswith(".offgrid/") and rel.count("/") == 1:
        return rel.split("/", 1)[1] in CORE_STATE_FILES
    return False


def _read_backup_file(path: Path, rel: str, *, core: bool) -> Optional[bytes]:
    """Read one regular file with size limits, or skip optional large junk."""
    try:
        info = path.stat()
    except OSError as exc:
        raise BackupError(f"could not read {rel}: {exc}") from None
    if not path.is_file():
        return None
    if info.st_size > MAX_FILE_BYTES:
        if core:
            raise BackupError(
                f"{rel} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB; "
                "it is too large for a phone backup. Remove old history or split "
                "the backup, then try again."
            )
        return None
    try:
        if path.suffix.lower() in SQLITE_SUFFIXES:
            return _snapshot_sqlite(path)
        return path.read_bytes()
    except OSError as exc:
        raise BackupError(f"could not read {rel}: {exc}") from None


def _add_file(
    entries: Dict[str, bytes],
    total: List[int],
    member: str,
    data: Optional[bytes],
) -> None:
    if data is None:
        return
    if len(entries) >= MAX_FILES:
        raise BackupError(f"backup has more than {MAX_FILES} files; split the state")
    if len(data) > MAX_FILE_BYTES:
        raise BackupError(
            f"{member} grew larger than {MAX_FILE_BYTES // (1024 * 1024)} MB while being copied"
        )
    total[0] += len(data)
    if total[0] > MAX_TOTAL_BYTES:
        raise BackupError(
            f"user state is larger than {MAX_TOTAL_BYTES // (1024 * 1024)} MB; "
            "remove old files before making a phone backup"
        )
    entries[member] = data


def _walk_directory(
    directory: Path,
    root: Path,
    entries: Dict[str, bytes],
    total: List[int],
    section: str,
    *,
    core: bool = False,
) -> None:
    if is_link_like(directory):
        return
    if not directory.is_dir():
        return
    for current, dirnames, filenames in os.walk(directory, followlinks=False):
        current_path = Path(current)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in EXCLUDED_DIR_NAMES
            and not _is_excluded_name(name)
            and not is_link_like(current_path / name)
            and not name.startswith(".")
        )
        for name in sorted(filenames):
            if _is_excluded_name(name):
                continue
            path = current_path / name
            if is_link_like(path) or not path.is_file():
                continue
            try:
                rel = path.relative_to(root).as_posix()
            except ValueError:
                continue
            data = _read_backup_file(path, rel, core=core)
            _add_file(entries, total, _member_name(section, rel), data)


def _collect_workspace(
    root: Path,
    entries: Dict[str, bytes],
    total: List[int],
    extra_paths: Optional[Sequence[Path]] = None,
) -> None:
    root = root.resolve()
    if not root.is_dir():
        raise BackupError(f"backup root is not a folder: {root}")

    for name in ROOT_FILES:
        path = root / name
        if is_link_like(path):
            continue
        if path.is_file():
            data = _read_backup_file(path, name, core=True)
            _add_file(entries, total, _member_name("workspace", name), data)

    state = root / ".offgrid"
    if is_link_like(state):
        raise BackupError(
            "the .offgrid state folder is a symlink; remove it before making a backup"
        )
    if state.is_dir():
        for child in sorted(state.iterdir()):
            if is_link_like(child):
                continue
            if child.is_file():
                if _is_excluded_name(child.name):
                    continue
                rel = child.relative_to(root).as_posix()
                data = _read_backup_file(
                    child, rel, core=child.name in CORE_STATE_FILES
                )
                _add_file(entries, total, _member_name("workspace", rel), data)
            elif child.is_dir() and child.name == "guides":
                _walk_directory(
                    child, root, entries, total, "workspace", core=True
                )

    for extra in extra_paths or []:
        candidate = Path(extra).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        if is_link_like(candidate):
            raise BackupError(f"extra backup path is a symlink: {candidate}")
        try:
            candidate_resolved = candidate.resolve()
            candidate_rel = candidate_resolved.relative_to(root).as_posix()
        except (OSError, ValueError):
            raise BackupError(
                f"extra backup path must be inside the backup root: {candidate}"
            ) from None
        if any(part in EXCLUDED_DIR_NAMES for part in candidate_rel.split("/")):
            raise BackupError(
                f"extra backup path points at excluded state (models, runtimes, "
                f"logs or caches): {candidate}"
            )
        if not candidate_resolved.exists():
            raise BackupError(f"extra backup path does not exist: {candidate}")
        if candidate_resolved.is_file():
            rel = candidate_resolved.relative_to(root).as_posix()
            data = _read_backup_file(candidate_resolved, rel, core=False)
            _add_file(entries, total, _member_name("workspace", rel), data)
        elif candidate_resolved.is_dir():
            _walk_directory(candidate_resolved, root, entries, total, "workspace")
        else:
            raise BackupError(f"extra backup path is not a regular file or folder: {candidate}")


def _resolve_backup_state_dir(
    root: Path, state_dir: Optional[Path]
) -> Optional[Path]:
    if state_dir is not None:
        candidate = Path(state_dir).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        if is_link_like(candidate):
            raise BackupError(f"hub state folder is a symlink: {candidate}")
        if candidate.exists() and not candidate.is_dir():
            raise BackupError(f"hub state path is not a folder: {candidate}")
        return candidate if candidate.is_dir() else None
    env = os.environ.get("OFFGRID_HUB_STATE_DIR", "").strip()
    if env:
        candidate = Path(env).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        if candidate.is_dir() and not is_link_like(candidate):
            return candidate
        return None
    candidate = root / DEFAULT_STATE_DIR
    if is_link_like(candidate):
        raise BackupError(f"hub state folder is a symlink: {candidate}")
    return candidate if candidate.is_dir() else None


def _collect_hub_state(
    state_dir: Path, entries: Dict[str, bytes], total: List[int]
) -> None:
    if is_link_like(state_dir) or not state_dir.is_dir():
        return
    for child in sorted(state_dir.iterdir()):
        if is_link_like(child) or not child.is_file():
            continue
        if _is_excluded_name(child.name):
            continue
        # Known transient runtime markers are not user settings.
        if child.name in {
            "supervisor.pid",
            "studio.pid",
            "llama.pid",
            "fleet-model-start.pid",
            "fleet-watch.pid",
            "hub-mode.tmp",
        }:
            continue
        data = _read_backup_file(child, child.name, core=False)
        _add_file(entries, total, _member_name("hub-state", child.name), data)


def _make_manifest(entries: Dict[str, bytes]) -> Dict[str, Any]:
    files: List[Dict[str, Any]] = []
    sections: Dict[str, int] = {}
    for member in sorted(entries):
        section, rel = _split_section_name(member)
        data = entries[member]
        files.append(
            {
                "section": section,
                "path": rel,
                "size": len(data),
                "sha256": _sha256(data),
            }
        )
        sections[section] = sections.get(section, 0) + 1
    return {
        "schema": SCHEMA,
        "format": FORMAT_VERSION,
        "created_at": _now(),
        "source_platform": (platform.system() or "unknown").lower(),
        "sections": sections,
        "files": files,
    }


def _add_tar_bytes(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(data)
    info.mode = 0o600
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    archive.addfile(info, io.BytesIO(data))


def _tar_payload(manifest: Dict[str, Any], entries: Dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    manifest_bytes = json.dumps(
        manifest, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        _add_tar_bytes(archive, "manifest.json", manifest_bytes)
        for member in sorted(entries):
            _add_tar_bytes(archive, member, entries[member])
    return buffer.getvalue()


def _container_bytes(payload: bytes, passphrase: str) -> bytes:
    _require_openssl()
    try:
        sealed = vault.seal(payload, passphrase)
    except vault.VaultError as exc:
        raise BackupError(f"could not encrypt the backup: {exc}") from None
    return HEADER + sealed


def create_backup(
    root: Path,
    out: Path,
    passphrase: str,
    *,
    state_dir: Optional[Path] = None,
    extra_paths: Optional[Sequence[Path]] = None,
    overwrite: bool = False,
) -> Path:
    """Create one encrypted backup file and return its path."""
    _validate_passphrase(passphrase)
    _require_openssl()
    root_path = Path(root).expanduser()
    if not root_path.is_dir():
        raise BackupError(f"backup root is not a folder: {root_path}")
    if is_link_like(root_path):
        raise BackupError(f"backup root is a symlink; choose the real folder: {root_path}")

    entries: Dict[str, bytes] = {}
    total = [0]
    _collect_workspace(root_path, entries, total, extra_paths=extra_paths)
    resolved_state = _resolve_backup_state_dir(root_path, state_dir)
    if resolved_state is not None:
        _collect_hub_state(resolved_state, entries, total)
    if not entries:
        raise BackupError("no user state files were found to back up")
    manifest = _make_manifest(entries)
    payload = _tar_payload(manifest, entries)
    if len(payload) > MAX_TOTAL_BYTES * 2:
        raise BackupError("backup payload is too large after compression")
    container = _container_bytes(payload, passphrase)

    destination = Path(out).expanduser()
    if destination.exists() and destination.is_dir():
        raise BackupError(f"backup output is a folder, not a file: {destination}")
    if destination.exists() and not overwrite:
        raise BackupError(f"{destination} already exists; choose another name or use --force")
    if is_link_like(destination):
        raise BackupError(f"backup output is a symlink; choose a real file: {destination}")
    parent = destination.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"could not create backup folder {parent}: {exc}") from None
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".tmp", dir=str(parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(container)
            handle.flush()
            os.fsync(handle.fileno())
        harden_file(temporary)
        os.replace(temporary, destination)
        harden_file(destination)
    except OSError as exc:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise BackupError(f"could not write backup {destination}: {exc}") from None
    return destination


def _read_container(path: Path, passphrase: str) -> bytes:
    _validate_passphrase(passphrase)
    _require_openssl()
    source = Path(path).expanduser()
    if not source.is_file():
        raise BackupError(f"no such backup file: {source}")
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise BackupError(f"could not read backup {source}: {exc}") from None
    if len(raw) < len(HEADER) or not raw.startswith(MAGIC):
        raise BackupError("not an OffGrid phone backup (bad header)")
    version = raw[len(MAGIC)]
    if version != FORMAT_VERSION:
        raise BackupError(f"unsupported backup format version {version}")
    try:
        return vault.unseal(raw[len(HEADER) :], passphrase)
    except vault.VaultError as exc:
        message = str(exc)
        if "wrong passphrase" in message:
            raise BackupError("wrong passphrase, or the backup was modified") from None
        raise BackupError(f"could not open backup: {message}") from None


def _decode_payload(payload: bytes) -> Tuple[Dict[str, Any], Dict[str, Dict[str, bytes]]]:
    """Authenticate and validate the archive before any destination write."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz")
    except (tarfile.TarError, OSError, EOFError, ValueError):
        raise BackupError("backup payload is not a valid archive") from None
    members: Dict[str, bytes] = {}
    with archive:
        raw_members = archive.getmembers()
        if len(raw_members) > MAX_FILES + 1:
            raise BackupError("backup contains too many files")
        for member in raw_members:
            if not member.isfile():
                raise BackupError(
                    f"backup contains a link or non-regular file: {member.name!r}"
                )
            name = _safe_relative(member.name)
            if member.name != name:
                raise BackupError(f"backup contains a non-canonical path: {member.name!r}")
            if name in members:
                raise BackupError(f"backup contains a duplicate file: {name}")
            if member.size < 0 or member.size > MAX_FILE_BYTES:
                raise BackupError(f"backup file is too large: {name}")
            extracted = archive.extractfile(member)
            if extracted is None:
                raise BackupError(f"backup file could not be read: {name}")
            data = extracted.read(MAX_FILE_BYTES + 1)
            if len(data) != member.size or len(data) > MAX_FILE_BYTES:
                raise BackupError(f"backup file size does not match: {name}")
            members[name] = data

    if "manifest.json" not in members:
        raise BackupError("backup is missing its manifest")
    try:
        manifest = json.loads(members["manifest.json"].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise BackupError("backup manifest is not valid JSON") from None
    if not isinstance(manifest, dict):
        raise BackupError("backup manifest is not an object")
    if manifest.get("schema") != SCHEMA or manifest.get("format") != FORMAT_VERSION:
        raise BackupError("backup manifest has an unsupported format")
    raw_files = manifest.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise BackupError("backup manifest has no files")
    if len(raw_files) > MAX_FILES:
        raise BackupError("backup manifest lists too many files")

    expected: Dict[str, Dict[str, Any]] = {}
    total = 0
    for item in raw_files:
        if not isinstance(item, dict):
            raise BackupError("backup manifest has an invalid file entry")
        section = item.get("section")
        rel = item.get("path")
        size = item.get("size")
        digest = item.get("sha256")
        if section not in SECTIONS or not isinstance(rel, str):
            raise BackupError("backup manifest has an invalid section or path")
        try:
            clean_rel = _safe_relative(rel)
        except BackupError:
            raise BackupError(f"backup manifest has an unsafe path: {rel!r}") from None
        if clean_rel != rel:
            raise BackupError(f"backup manifest path is not canonical: {rel!r}")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise BackupError("backup manifest has an invalid file size")
        if size > MAX_FILE_BYTES:
            raise BackupError(f"backup manifest file is too large: {rel}")
        if not isinstance(digest, str) or not HEX64.match(digest):
            raise BackupError("backup manifest has an invalid file hash")
        name = _member_name(section, rel)
        if name in expected:
            raise BackupError(f"backup manifest lists a file twice: {name}")
        expected[name] = {"section": section, "path": rel, "size": size, "sha256": digest}
        total += size
    if total > MAX_TOTAL_BYTES:
        raise BackupError("backup contents are larger than the allowed limit")
    if set(expected) != set(members) - {"manifest.json"}:
        raise BackupError("backup files do not match its manifest")
    files_by_section: Dict[str, Dict[str, bytes]] = {section: {} for section in SECTIONS}
    for name, item in expected.items():
        data = members[name]
        if len(data) != item["size"] or _sha256(data) != item["sha256"]:
            raise BackupError(f"backup file failed its integrity check: {name}")
        files_by_section[item["section"]][item["path"]] = data
    return manifest, files_by_section


def inspect_backup(archive: Path, passphrase: str) -> Dict[str, Any]:
    """Decrypt, verify, and return the manifest (no extraction)."""
    manifest, _ = _decode_payload(_read_container(Path(archive), passphrase))
    result = dict(manifest)
    result["file_count"] = len(manifest.get("files", []))
    result["total_bytes"] = sum(
        int(item.get("size", 0)) for item in manifest.get("files", [])
    )
    return result


def _resolve_restore_state_dir(
    root: Path, state_dir: Optional[Path], has_hub_state: bool
) -> Optional[Path]:
    if state_dir is not None:
        candidate = Path(state_dir).expanduser()
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        return candidate
    if not has_hub_state:
        return None
    return root / DEFAULT_STATE_DIR


def _check_target_base(base: Path, label: str) -> None:
    if is_link_like(base):
        raise BackupError(f"{label} is a symlink; remove it and try again: {base}")
    if base.exists() and not base.is_dir():
        raise BackupError(f"{label} is not a folder: {base}")
    # A symlink in an existing parent could redirect the whole restore.
    current = base
    while current != current.parent:
        if is_link_like(current):
            raise BackupError(f"{label} has a symlink in its path: {current}")
        if current.exists():
            break
        current = current.parent


def _target_non_empty(path: Path) -> bool:
    if not path.exists():
        return False
    if not path.is_dir():
        return True
    try:
        next(path.iterdir())
        return True
    except StopIteration:
        return False
    except OSError:
        return True


def _safe_target(base: Path, rel: str, *, make_parents: bool) -> Path:
    parts = _safe_relative(rel).split("/")
    if make_parents:
        if is_link_like(base):
            raise BackupError(f"refusing to restore through a symlink: {base}")
        if base.exists() and not base.is_dir():
            raise BackupError(f"restore destination is not a folder: {base}")
        if not base.exists():
            try:
                base.mkdir(mode=0o700, parents=True)
                harden_file(base, 0o700)
            except OSError as exc:
                raise BackupError(f"could not create restore folder {base}: {exc}") from None
    current = base
    for part in parts[:-1]:
        current = current / part
        if is_link_like(current):
            raise BackupError(f"restore target has a symlink in the way: {current}")
        if current.exists() and not current.is_dir():
            raise BackupError(f"restore target parent is not a folder: {current}")
        if not current.exists() and make_parents:
            try:
                current.mkdir(mode=0o700)
                harden_file(current, 0o700)
            except OSError as exc:
                raise BackupError(f"could not create folder {current}: {exc}") from None
    target = current / parts[-1]
    if is_link_like(target):
        raise BackupError(f"refusing to restore through a symlink: {target}")
    if target.exists():
        if target.is_dir():
            raise BackupError(f"restore target is a folder where a file belongs: {target}")
        if not target.is_file():
            raise BackupError(f"restore target is not a regular file: {target}")
    return target


def _snapshot_existing(
    base: Path,
    conflicts: Sequence[str],
    stamp: str,
) -> Optional[Path]:
    if not conflicts:
        return None
    parent = base.parent
    candidate = parent / f".{base.name}.pre-restore-{stamp}"
    counter = 1
    while candidate.exists() or is_link_like(candidate):
        candidate = parent / f".{base.name}.pre-restore-{stamp}-{counter}"
        counter += 1
    ensure_private_dir(candidate)
    for rel in conflicts:
        source = base / Path(*rel.split("/"))
        relative = Path(*rel.split("/"))
        target = candidate / relative
        ensure_private_dir(target.parent)
        try:
            shutil.copyfile(source, target)
        except OSError as exc:
            raise BackupError(f"could not save a pre-restore copy of {rel}: {exc}") from None
        harden_file(target)
    return candidate


def _atomic_install(target: Path, data: bytes) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix="." + target.name + ".", suffix=".tmp", dir=str(target.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        harden_file(temporary)
        os.replace(temporary, target)
        harden_file(target)
    except OSError as exc:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise BackupError(f"could not write {target}: {exc}") from None


def restore_backup(
    archive: Path,
    destination_root: Path,
    passphrase: str,
    *,
    state_dir: Optional[Path] = None,
    replace: bool = False,
) -> Dict[str, Any]:
    """Decrypt and restore a backup into a workspace root and hub state folder.

    Nothing is written until the passphrase, frame, manifest, hashes, member
    paths, and destination checks all pass.  Existing files are only replaced
    with ``replace=True``, and a timestamped copy of each replaced file is
    saved beside the destination first.
    """
    manifests, files_by_section = _decode_payload(
        _read_container(Path(archive), passphrase)
    )
    root = Path(destination_root).expanduser()
    if is_link_like(root):
        raise BackupError(f"restore destination is a symlink: {root}")
    if root.exists() and not root.is_dir():
        raise BackupError(f"restore destination is not a folder: {root}")
    has_hub_state = bool(files_by_section.get("hub-state"))
    resolved_state = _resolve_restore_state_dir(root, state_dir, has_hub_state)
    if resolved_state is not None:
        if is_link_like(resolved_state):
            raise BackupError(f"hub state destination is a symlink: {resolved_state}")
        if resolved_state.exists() and not resolved_state.is_dir():
            raise BackupError(f"hub state destination is not a folder: {resolved_state}")
        if resolved_state == root:
            raise BackupError("hub state destination must differ from the workspace root")
    _check_target_base(root, "restore destination")
    if resolved_state is not None:
        _check_target_base(resolved_state, "hub state destination")

    targets: List[Tuple[Path, str, bytes]] = []
    for rel, data in sorted(files_by_section.get("workspace", {}).items()):
        targets.append((root, rel, data))
    if resolved_state is not None:
        for rel, data in sorted(files_by_section.get("hub-state", {}).items()):
            targets.append((resolved_state, rel, data))

    # Detect two archive sections that resolve to the same real target.
    final_paths: Dict[str, Tuple[Path, str, str]] = {}
    for base, rel, _data in targets:
        key = os.path.normcase(str(base.absolute() / Path(*rel.split("/"))))
        if key in final_paths:
            raise BackupError(f"backup maps two files to the same path: {rel}")
        final_paths[key] = (base, rel, "")

    if not replace:
        if _target_non_empty(root) or (
            resolved_state is not None and _target_non_empty(resolved_state)
        ):
            raise BackupError(
                "restore destination is not empty; choose an empty folder or use --replace"
            )

    conflicts_by_base: Dict[Path, List[str]] = {}
    for base, rel, _data in targets:
        target = _safe_target(base, rel, make_parents=False)
        if target.exists():
            conflicts_by_base.setdefault(base, []).append(rel)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snapshots: List[Path] = []
    if replace:
        for base in (root, resolved_state):
            if base is None:
                continue
            conflicts = conflicts_by_base.get(base, [])
            snapshot = _snapshot_existing(base, conflicts, stamp)
            if snapshot is not None:
                snapshots.append(snapshot)

    written: List[Tuple[Path, Optional[bytes]]] = []
    try:
        for base, rel, data in targets:
            target = _safe_target(base, rel, make_parents=True)
            previous = target.read_bytes() if target.is_file() else None
            _atomic_install(target, data)
            written.append((target, previous))
    except BackupError:
        # Put back anything that was overwritten and remove new files.
        for target, previous in reversed(written):
            try:
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    _atomic_install(target, previous)
            except (OSError, BackupError):
                pass
        for snapshot in snapshots:
            shutil.rmtree(snapshot, ignore_errors=True)
        raise

    workspace_count = len(files_by_section.get("workspace", {}))
    state_count = len(files_by_section.get("hub-state", {}))
    return {
        "schema": manifests.get("schema", SCHEMA),
        "created_at": manifests.get("created_at", ""),
        "files": workspace_count + state_count,
        "workspace_files": workspace_count,
        "hub_state_files": state_count,
        "bytes": sum(len(data) for _base, _rel, data in targets),
        "workspace": str(root),
        "state_dir": str(resolved_state) if resolved_state is not None else "",
        "pre_restore_backups": [str(path) for path in snapshots],
    }
