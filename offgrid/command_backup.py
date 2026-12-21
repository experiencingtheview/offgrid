"""Encrypted backup, restore, and move for OffGrid Command Center state.

One passphrase-protected file holds the small, useful user state for the
Command Center:

* Command Center state files under ``.offgrid/command-center/`` (profile,
  learning progress, security events, drones, drone log, model proof, field
  mode, and similar safe state files);
* guides under ``.offgrid/guides/``;
* small project files under ``projects/``;
* own notes and imported manuals under the workspace library's ``notes/`` and
  ``manuals/`` folders.

Secrets, models, runtimes, downloads, TLS keys, pairing files, tokens, logs,
hidden files, and symlinks are deliberately left out.  The file can be written
to a USB stick and restored on the same or another workspace, which is how a
move works.

The container is pure Python (no OpenSSL requirement):

* magic ``OGCMDBCK`` and format version 1;
* PBKDF2-HMAC-SHA256 with a fresh 16-byte salt and 310,000 rounds, producing
  separate 32-byte encryption and authentication keys;
* ChaCha20 (RFC 8439) with a fresh 12-byte nonce and counter starting at 1;
* encrypt-then-MAC with HMAC-SHA256 over the header and ciphertext;
* a gzip-compressed tar payload with a small JSON manifest of paths, sizes,
  and SHA-256 hashes.

The construction is fixed and versioned, but it has not had an independent
security audit.  Keep the passphrase safe: it cannot be recovered from the
backup.  The passphrase is never stored in the archive, written to a log, or
printed by this module.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import io
import json
import os
import platform
import re
import shutil
import struct
import tarfile
import tempfile
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file

MAGIC = b"OGCMDBCK"
FORMAT_VERSION = 1
KDF_ID = 1  # PBKDF2-HMAC-SHA256
CIPHER_ID = 1  # ChaCha20
MAC_ID = 1  # HMAC-SHA256
SCHEMA = "offgrid.command-backup/1"

SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
TAG_LEN = 32
PBKDF2_ITERATIONS = 310_000
MIN_PBKDF2_ITERATIONS = 100_000
MAX_PBKDF2_ITERATIONS = 2_000_000
MIN_PASSPHRASE = 8
MAX_PASSPHRASE = 1024
_HEADER = struct.Struct(">8sBBBBI16s12s")
HEADER_SIZE = _HEADER.size

MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_ARCHIVE_BYTES = 192 * 1024 * 1024
MAX_FILES = 5000
MAX_SNAPSHOT_ENTRIES = 1000
MAX_MEMBER_NAME = 512
MAX_MANIFEST_BYTES = 4 * 1024 * 1024

SECTIONS = ("state", "guides", "projects", "library")
STATE_DIRECTORY = ".offgrid/command-center"
GUIDES_DIRECTORY = ".offgrid/guides"
PROJECTS_DIRECTORY = "projects"
DEFAULT_LIBRARY_DIR = "offgrid-library"
LIBRARY_STATE_DIRS = ("notes", "manuals")

# Only these known-safe Command Center files are included.  The pattern covers
# newer small state files from the same sections (model proof, field mode,
# security actions, coding workbench, peer routing and guard events) without
# opening the door to arbitrary files that may hold secrets.
ALLOWED_STATE_FILES = frozenset(
    {
        "profile.json",
        "learning.json",
        "security-events.json",
        "drones.json",
        "drone-log.jsonl",
        "model-proof.json",
        "model-proof.jsonl",
        "field-mode.json",
        "field-state.json",
        "field-mode-state.json",
        "field-reviews.json",
        "guard-events.jsonl",
        "security-actions.json",
        "security-actions.jsonl",
        "security-autofix.json",
        "security-autofix-history.json",
        "coding-state.json",
        "coding-pending.json",
        "coding-undo.json",
        "coding-workbench.json",
        "peer-state.json",
        "peer-router.json",
    }
)
_EXTRA_STATE_RE = re.compile(
    r"^(?:model-proof|field(?:-|_)?(?:mode|state|session)|guard-events|"
    r"security-actions|coding-|peer-|drone-)[a-z0-9._-]*\.(?:json|jsonl)$"
)
_SECRET_STATE_RE = re.compile(
    r"(?:^|[-_.])(?:token|tokens|secret|secrets|key|keys|password|passwd|"
    r"credential|credentials|auth|cookie|cookies|session|sessions)(?:[-_.]|$)"
)

EXCLUDED_PROJECT_DIRS = frozenset(
    {
        ".git",
        ".offgrid",
        ".hg",
        ".svn",
        ".downloads",
        ".venv",
        "__pycache__",
        "venv",
        "node_modules",
        "models",
        "runtime",
        "runtimes",
        "logs",
        "phone-tls",
        "studio-tls",
        "dist",
        "build",
    }
)
EXCLUDED_SUFFIXES = (
    ".log",
    ".pid",
    ".tmp",
    ".part",
    ".lock",
    ".pyc",
    ".pyo",
    ".gguf",
    ".ggml",
    ".bin",
    ".so",
    ".dll",
    ".exe",
    ".whl",
    ".img",
    ".iso",
    ".onnx",
    ".mp3",
    ".wav",
    ".mp4",
    ".mov",
    ".zip",
    ".gz",
    ".bz2",
    ".xz",
    ".7z",
    ".rar",
)
SECRET_NAMES = frozenset(
    {
        ".env",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".htpasswd",
        ".git-credentials",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "credentials",
        "credentials.json",
        "secrets",
        "secrets.json",
        "studio-key",
        "fleet-token",
        "sync-token",
        "access-key",
        "access.key",
        "hub-access.json",
        "wall-lock.json",
        "studio-sessions.json",
        "cookies",
        "cookies.json",
    }
)
SECRET_SUFFIXES = (
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".ppk",
    ".jks",
    ".keystore",
    ".kdbx",
    ".der",
    ".crt",
    ".cer",
)
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class BackupError(ValueError):
    """A backup, inspect, preview, or restore action failed with a reason."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_passphrase(passphrase: str) -> None:
    if not isinstance(passphrase, str) or not passphrase.strip():
        raise BackupError("a backup passphrase is required")
    if len(passphrase) < MIN_PASSPHRASE:
        raise BackupError(
            f"use a backup passphrase of at least {MIN_PASSPHRASE} characters"
        )
    if len(passphrase) > MAX_PASSPHRASE:
        raise BackupError("the backup passphrase is too long")


def _secret_name(name: str) -> bool:
    lowered = name.strip().lower()
    if not lowered:
        return True
    if lowered in SECRET_NAMES:
        return True
    if lowered.startswith(".env"):
        return True
    return any(lowered.endswith(suffix) for suffix in SECRET_SUFFIXES)


def _excluded_name(name: str) -> bool:
    lowered = name.lower()
    if name in (".DS_Store", "Thumbs.db") or lowered.startswith("."):
        return True
    if _secret_name(name):
        return True
    return any(lowered.endswith(suffix) for suffix in EXCLUDED_SUFFIXES)


def _state_allowed(name: str) -> bool:
    if name in ALLOWED_STATE_FILES:
        return True
    if not _EXTRA_STATE_RE.match(name):
        return False
    return not _secret_name(name) and not _SECRET_STATE_RE.search(name)


def _safe_relative(rel: str) -> str:
    """Return a clean POSIX relative path, or raise BackupError."""
    if not isinstance(rel, str) or not rel:
        raise BackupError("backup contains an empty file name")
    if len(rel) > MAX_MEMBER_NAME:
        raise BackupError("backup contains a file name that is too long")
    if "\x00" in rel or "\\" in rel:
        raise BackupError(f"backup contains an unsafe path: {rel!r}")
    if rel.startswith("/") or rel.startswith("./"):
        raise BackupError(
            f"backup contains an absolute or non-canonical path: {rel!r}"
        )
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise BackupError(f"backup contains an unsafe path: {rel!r}")
    if any(":" in part for part in parts):
        raise BackupError(f"backup contains an unsafe drive path: {rel!r}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in rel):
        raise BackupError("backup contains a control character in a path")
    return PurePosixPath(*parts).as_posix()


def _split_member_name(name: str) -> Tuple[str, str]:
    rel = _safe_relative(name)
    section, _, rest = rel.partition("/")
    if section not in SECTIONS or not rest:
        raise BackupError(f"backup contains an unsupported path: {name!r}")
    return section, rest


def _validate_logical_path(section: str, rel: str) -> None:
    """Check that a section path is safe and expected for that section."""
    if section not in SECTIONS:
        raise BackupError(f"backup contains an unsupported section: {section!r}")
    clean = _safe_relative(rel)
    if clean != rel:
        raise BackupError(f"backup contains a non-canonical path: {rel!r}")
    parts = rel.split("/")
    if section == "state":
        if len(parts) != 1 or not _state_allowed(parts[0]):
            raise BackupError(f"backup contains an unsupported state file: {rel!r}")
        return
    if section == "library":
        if len(parts) < 2 or parts[0] not in LIBRARY_STATE_DIRS:
            raise BackupError(
                f"backup contains an unsupported library path: {rel!r}"
            )
    for part in parts:
        if part in ("", ".", "..") or part.startswith("."):
            raise BackupError(f"backup contains an excluded hidden path: {rel!r}")
        if part.lower() in EXCLUDED_PROJECT_DIRS or _secret_name(part):
            raise BackupError(f"backup contains a secret or excluded path: {rel!r}")
    if _excluded_name(parts[-1]):
        raise BackupError(f"backup contains an excluded file: {rel!r}")


def _member_name(section: str, rel: str) -> str:
    return f"{section}/{rel}"


def _library_relative(
    root: Path, override: Optional[str] = None
) -> Optional[str]:
    """Return the workspace-relative library folder, or None if it escapes."""
    configured = ""
    if override is not None:
        configured = str(override or "").strip()
    if not configured:
        configured = os.environ.get("OFFGRID_LIBRARY", "").strip()
    if not configured:
        try:
            from .config import load_config

            configured = str(getattr(load_config(root), "library_dir", "") or "").strip()
        except Exception:
            configured = ""
    configured = configured or DEFAULT_LIBRARY_DIR
    try:
        clean = _safe_relative(configured.replace("\\", "/"))
    except BackupError:
        return None
    if any(part.startswith(".") for part in clean.split("/")):
        return None
    try:
        root_abs = root.resolve()
        candidate = (root / Path(*clean.split("/"))).resolve()
        candidate.relative_to(root_abs)
    except (OSError, ValueError):
        return None
    return clean


def _same_path(first: Path, second: Path) -> bool:
    try:
        return os.path.normcase(os.path.abspath(str(first))) == os.path.normcase(
            os.path.abspath(str(second))
        )
    except OSError:
        return False


# ---------------------------------------------------------------------------
# ChaCha20 (RFC 8439) and PBKDF2/HMAC container
# ---------------------------------------------------------------------------


def _rotl32(value: int, bits: int) -> int:
    return ((value << bits) & 0xFFFFFFFF) | (value >> (32 - bits))


def _chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    state = [
        0x61707865,
        0x3320646E,
        0x79622D32,
        0x6B206574,
    ]
    state.extend(struct.unpack("<8I", key))
    state.append(counter & 0xFFFFFFFF)
    state.extend(struct.unpack("<3I", nonce))
    working = state[:]

    def quarter_round(a: int, b: int, c: int, d: int) -> None:
        working[a] = (working[a] + working[b]) & 0xFFFFFFFF
        working[d] = _rotl32(working[d] ^ working[a], 16)
        working[c] = (working[c] + working[d]) & 0xFFFFFFFF
        working[b] = _rotl32(working[b] ^ working[c], 12)
        working[a] = (working[a] + working[b]) & 0xFFFFFFFF
        working[d] = _rotl32(working[d] ^ working[a], 8)
        working[c] = (working[c] + working[d]) & 0xFFFFFFFF
        working[b] = _rotl32(working[b] ^ working[c], 7)

    for _ in range(10):
        quarter_round(0, 4, 8, 12)
        quarter_round(1, 5, 9, 13)
        quarter_round(2, 6, 10, 14)
        quarter_round(3, 7, 11, 15)
        quarter_round(0, 5, 10, 15)
        quarter_round(1, 6, 11, 12)
        quarter_round(2, 7, 8, 13)
        quarter_round(3, 4, 9, 14)

    result = [(working[index] + state[index]) & 0xFFFFFFFF for index in range(16)]
    return struct.pack("<16I", *result)


def _xor_bytes(left: bytes, right: bytes) -> bytes:
    if not left:
        return b""
    return (
        int.from_bytes(left, "little") ^ int.from_bytes(right, "little")
    ).to_bytes(len(left), "little")


def _chacha20_xor(
    key: bytes, nonce: bytes, data: bytes, *, counter: int = 1
) -> bytes:
    if len(key) != KEY_LEN or len(nonce) != NONCE_LEN:
        raise BackupError("invalid encryption key or nonce length")
    if not data:
        return b""
    output = bytearray()
    block_counter = counter & 0xFFFFFFFF
    offset = 0
    total = len(data)
    while offset < total:
        block = _chacha20_block(key, block_counter, nonce)
        chunk = data[offset : offset + 64]
        output.extend(_xor_bytes(chunk, block[: len(chunk)]))
        offset += len(chunk)
        block_counter = (block_counter + 1) & 0xFFFFFFFF
    return bytes(output)


def _derive_keys(passphrase: str, salt: bytes, iterations: int) -> Tuple[bytes, bytes]:
    material = hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, iterations, dklen=KEY_LEN * 2
    )
    return material[:KEY_LEN], material[KEY_LEN:]


def _seal_payload(
    payload: bytes,
    passphrase: str,
    *,
    salt: Optional[bytes] = None,
    nonce: Optional[bytes] = None,
    iterations: int = PBKDF2_ITERATIONS,
) -> bytes:
    """Encrypt and authenticate one payload into the versioned container."""
    _validate_passphrase(passphrase)
    if iterations < MIN_PBKDF2_ITERATIONS or iterations > MAX_PBKDF2_ITERATIONS:
        raise BackupError("key derivation rounds are outside the allowed range")
    salt_value = os.urandom(SALT_LEN) if salt is None else salt
    nonce_value = os.urandom(NONCE_LEN) if nonce is None else nonce
    if len(salt_value) != SALT_LEN:
        raise BackupError("the encryption salt has the wrong length")
    if len(nonce_value) != NONCE_LEN:
        raise BackupError("the encryption nonce has the wrong length")
    encryption_key, mac_key = _derive_keys(passphrase, salt_value, iterations)
    header = _HEADER.pack(
        MAGIC,
        FORMAT_VERSION,
        KDF_ID,
        CIPHER_ID,
        MAC_ID,
        iterations,
        salt_value,
        nonce_value,
    )
    ciphertext = _chacha20_xor(encryption_key, nonce_value, payload, counter=1)
    tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
    return header + ciphertext + tag


def encrypt_bytes(payload: bytes, passphrase: str) -> bytes:
    """Encrypt and authenticate one small local blob (for the private lock)."""
    if not isinstance(payload, (bytes, bytearray)):
        raise BackupError("encrypted data must be bytes")
    return _seal_payload(bytes(payload), passphrase)


def decrypt_bytes(raw: bytes, passphrase: str) -> bytes:
    """Decrypt and authenticate bytes made by :func:`encrypt_bytes`."""
    if not isinstance(raw, (bytes, bytearray)):
        raise BackupError("encrypted data must be bytes")
    return _open_raw(bytes(raw), passphrase)


def _open_raw(raw: bytes, passphrase: str) -> bytes:
    _validate_passphrase(passphrase)
    if len(raw) < HEADER_SIZE + TAG_LEN:
        raise BackupError("not an OffGrid Command Center backup, or it is truncated")
    if len(raw) > MAX_ARCHIVE_BYTES:
        raise BackupError(
            f"backup file is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB"
        )
    try:
        magic, version, kdf_id, cipher_id, mac_id, iterations, salt, nonce = _HEADER.unpack(
            raw[:HEADER_SIZE]
        )
    except struct.error:
        raise BackupError("not an OffGrid Command Center backup (bad header)") from None
    if magic != MAGIC:
        raise BackupError("not an OffGrid Command Center backup (bad header)")
    if version != FORMAT_VERSION:
        raise BackupError(f"unsupported backup format version {version}")
    if kdf_id != KDF_ID or cipher_id != CIPHER_ID or mac_id != MAC_ID:
        raise BackupError("backup uses unsupported encryption settings")
    if iterations < MIN_PBKDF2_ITERATIONS or iterations > MAX_PBKDF2_ITERATIONS:
        raise BackupError("backup has invalid key derivation settings")
    ciphertext = raw[HEADER_SIZE:-TAG_LEN]
    tag = raw[-TAG_LEN:]
    encryption_key, mac_key = _derive_keys(passphrase, salt, iterations)
    expected = hmac.new(
        mac_key, raw[:HEADER_SIZE] + ciphertext, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(expected, tag):
        raise BackupError("wrong passphrase, or the backup was changed or damaged")
    return _chacha20_xor(encryption_key, nonce, ciphertext, counter=1)


def _open_container(path: Path, passphrase: str) -> bytes:
    _validate_passphrase(passphrase)
    source = Path(path).expanduser()
    if is_link_like(source):
        raise BackupError("the backup file is a symlink; choose the real file")
    if not source.is_file():
        raise BackupError(f"no such backup file: {source}")
    try:
        size = source.stat().st_size
    except OSError as exc:
        raise BackupError(f"could not read backup {source}: {exc}") from None
    if size < HEADER_SIZE + TAG_LEN:
        raise BackupError("not an OffGrid Command Center backup, or it is truncated")
    if size > MAX_ARCHIVE_BYTES:
        raise BackupError(
            f"backup file is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB"
        )
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise BackupError(f"could not read backup {source}: {exc}") from None
    return _open_raw(raw, passphrase)


# ---------------------------------------------------------------------------
# Collecting state
# ---------------------------------------------------------------------------


def _read_source(
    path: Path, rel: str, *, required: bool
) -> Optional[bytes]:
    try:
        if is_link_like(path) or not path.is_file():
            return None
        info = path.stat()
    except OSError as exc:
        raise BackupError(f"could not read {rel}: {exc}") from None
    if info.st_size > MAX_FILE_BYTES:
        if required:
            raise BackupError(
                f"{rel} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB; "
                "it is too large for a Command Center backup"
            )
        return None
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BackupError(f"could not read {rel}: {exc}") from None
    if len(data) > MAX_FILE_BYTES:
        if required:
            raise BackupError(
                f"{rel} grew larger than {MAX_FILE_BYTES // (1024 * 1024)} MB while being copied"
            )
        return None
    return data


def _add_entry(
    entries: Dict[str, bytes],
    total: List[int],
    section: str,
    rel: str,
    data: bytes,
) -> None:
    member = _member_name(section, rel)
    if len(entries) >= MAX_FILES:
        raise BackupError(
            f"backup has more than {MAX_FILES} files; remove old project files first"
        )
    if len(data) > MAX_FILE_BYTES:
        raise BackupError(
            f"{member} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB"
        )
    new_total = total[0] + len(data)
    if new_total > MAX_TOTAL_BYTES:
        raise BackupError(
            f"backup data is larger than {MAX_TOTAL_BYTES // (1024 * 1024)} MB; "
            "remove large project files or notes before making a backup"
        )
    entries[member] = data
    total[0] = new_total


def _walk_collect(
    base: Path,
    section: str,
    entries: Dict[str, bytes],
    total: List[int],
    *,
    skip_path: Optional[Path] = None,
    prefix: str = "",
) -> None:
    if is_link_like(base) or not base.is_dir():
        return
    for current, dirnames, filenames in os.walk(base, followlinks=False):
        current_path = Path(current)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(".")
            and name.lower() not in EXCLUDED_PROJECT_DIRS
            and not _secret_name(name)
            and not is_link_like(current_path / name)
        )
        for name in sorted(filenames):
            if _excluded_name(name):
                continue
            path = current_path / name
            if is_link_like(path) or not path.is_file():
                continue
            if skip_path is not None and _same_path(path, skip_path):
                continue
            try:
                inside = path.relative_to(base).as_posix()
            except ValueError:
                continue
            rel = f"{prefix}{inside}" if prefix else inside
            try:
                _safe_relative(rel)
                _validate_logical_path(section, rel)
            except BackupError:
                continue
            data = _read_source(path, rel, required=False)
            if data is None:
                continue
            _add_entry(entries, total, section, rel, data)


def _collect_state(
    root: Path,
    entries: Dict[str, bytes],
    total: List[int],
    *,
    skip_path: Optional[Path] = None,
) -> None:
    offgrid = root / ".offgrid"
    if is_link_like(offgrid):
        raise BackupError("the .offgrid folder is a symlink; remove it before a backup")
    state = offgrid / "command-center"
    if is_link_like(state):
        raise BackupError(
            "the Command Center state folder is a symlink; remove it before a backup"
        )
    if not state.is_dir():
        return
    try:
        children = sorted(state.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise BackupError(f"could not read Command Center state: {exc}") from None
    for child in children:
        name = child.name
        if not _state_allowed(name):
            continue
        if is_link_like(child) or not child.is_file():
            continue
        if skip_path is not None and _same_path(child, skip_path):
            continue
        _validate_logical_path("state", name)
        data = _read_source(child, f".offgrid/command-center/{name}", required=True)
        if data is None:
            continue
        _add_entry(entries, total, "state", name, data)


def _collect_guides(
    root: Path,
    entries: Dict[str, bytes],
    total: List[int],
    *,
    skip_path: Optional[Path] = None,
) -> None:
    offgrid = root / ".offgrid"
    if is_link_like(offgrid):
        return
    _walk_collect(
        offgrid / "guides",
        "guides",
        entries,
        total,
        skip_path=skip_path,
    )


def _collect_projects(
    root: Path,
    entries: Dict[str, bytes],
    total: List[int],
    *,
    skip_path: Optional[Path] = None,
) -> None:
    _walk_collect(
        root / PROJECTS_DIRECTORY,
        "projects",
        entries,
        total,
        skip_path=skip_path,
    )


def _collect_library(
    root: Path,
    entries: Dict[str, bytes],
    total: List[int],
    *,
    skip_path: Optional[Path] = None,
    library_dir: Optional[str] = None,
) -> None:
    library_rel = _library_relative(root, library_dir)
    if library_rel is None:
        return
    library_base = root.joinpath(*library_rel.split("/"))
    if is_link_like(library_base) or not library_base.is_dir():
        return
    for subdir in LIBRARY_STATE_DIRS:
        _walk_collect(
            library_base / subdir,
            "library",
            entries,
            total,
            skip_path=skip_path,
            prefix=subdir + "/",
        )


# ---------------------------------------------------------------------------
# Manifest and payload
# ---------------------------------------------------------------------------


def _make_manifest(entries: Dict[str, bytes]) -> Dict[str, Any]:
    files: List[Dict[str, Any]] = []
    sections: Dict[str, int] = {section: 0 for section in SECTIONS}
    for member in sorted(entries):
        section, rel = _split_member_name(member)
        _validate_logical_path(section, rel)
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


def _decode_payload(
    payload: bytes,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, bytes]]]:
    """Validate and authenticate the archive before any destination write."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz")
    except (tarfile.TarError, OSError, EOFError, ValueError):
        raise BackupError("backup payload is not a valid archive") from None
    members: Dict[str, bytes] = {}
    extracted_total = 0
    try:
        with archive:
            count = 0
            for member in archive:
                count += 1
                if count > MAX_FILES + 1:
                    raise BackupError("backup contains too many files")
                if not member.isfile():
                    raise BackupError(
                        f"backup contains a link or non-regular file: {member.name!r}"
                    )
                name = _safe_relative(member.name)
                if member.name != name:
                    raise BackupError(
                        f"backup contains a non-canonical path: {member.name!r}"
                    )
                if name in members:
                    raise BackupError(f"backup contains a duplicate file: {name}")
                if name == "manifest.json":
                    if member.size < 0 or member.size > MAX_MANIFEST_BYTES:
                        raise BackupError("backup manifest is too large")
                    read_limit = MAX_MANIFEST_BYTES
                else:
                    section, rel = _split_member_name(name)
                    _validate_logical_path(section, rel)
                    if member.size < 0 or member.size > MAX_FILE_BYTES:
                        raise BackupError(f"backup file is too large: {name}")
                    if extracted_total + member.size > MAX_TOTAL_BYTES:
                        raise BackupError("backup contains too much data")
                    read_limit = min(
                        MAX_FILE_BYTES, MAX_TOTAL_BYTES - extracted_total
                    )
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise BackupError(f"backup file could not be read: {name}")
                data = extracted.read(read_limit + 1)
                if len(data) != member.size:
                    raise BackupError(f"backup file size does not match: {name}")
                if name != "manifest.json":
                    extracted_total += len(data)
                members[name] = data
    except BackupError:
        raise
    except (tarfile.TarError, OSError, EOFError, ValueError):
        raise BackupError("backup payload is not a valid archive") from None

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
        _validate_logical_path(section, rel)
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise BackupError("backup manifest has an invalid file size")
        if size > MAX_FILE_BYTES:
            raise BackupError(f"backup manifest file is too large: {rel}")
        if not isinstance(digest, str) or not HEX64.match(digest):
            raise BackupError("backup manifest has an invalid file hash")
        name = _member_name(section, rel)
        if name in expected:
            raise BackupError(f"backup manifest lists a file twice: {name}")
        expected[name] = {
            "section": section,
            "path": rel,
            "size": size,
            "sha256": digest,
        }
        total += size
    if total > MAX_TOTAL_BYTES:
        raise BackupError("backup contents are larger than the allowed limit")
    actual_files = set(members) - {"manifest.json"}
    if set(expected) != actual_files:
        raise BackupError("backup files do not match its manifest")
    files_by_section: Dict[str, Dict[str, bytes]] = {
        section: {} for section in SECTIONS
    }
    for name, item in expected.items():
        data = members[name]
        if len(data) != item["size"] or _sha256(data) != item["sha256"]:
            raise BackupError(f"backup file failed its integrity check: {name}")
        files_by_section[item["section"]][item["path"]] = data
    return manifest, files_by_section


def _decode_archive(
    archive: Path, passphrase: str
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, bytes]]]:
    return _decode_payload(_open_container(Path(archive), passphrase))


# ---------------------------------------------------------------------------
# Public API: create, inspect, preview, restore
# ---------------------------------------------------------------------------


def create_backup(
    root: Path,
    out: Path,
    passphrase: str,
    *,
    overwrite: bool = False,
) -> Path:
    """Create one encrypted Command Center backup file and return its path."""
    _validate_passphrase(passphrase)
    root_path = Path(root).expanduser()
    if is_link_like(root_path):
        raise BackupError(f"backup root is a symlink; choose the real folder: {root_path}")
    if not root_path.is_dir():
        raise BackupError(f"backup root is not a folder: {root_path}")
    destination = Path(out).expanduser()
    if is_link_like(destination):
        raise BackupError(f"backup output is a symlink; choose a real file: {destination}")
    if destination.exists() and destination.is_dir():
        raise BackupError(f"backup output is a folder, not a file: {destination}")
    if destination.exists() and not overwrite:
        raise BackupError(
            f"{destination} already exists; choose another name or use overwrite=True"
        )

    entries: Dict[str, bytes] = {}
    total = [0]
    skip_path = destination
    _collect_state(root_path, entries, total, skip_path=skip_path)
    _collect_guides(root_path, entries, total, skip_path=skip_path)
    _collect_projects(root_path, entries, total, skip_path=skip_path)
    _collect_library(root_path, entries, total, skip_path=skip_path)
    if not entries:
        raise BackupError(
            "no Command Center state, guides, project files, or library notes/manuals "
            "were found to back up"
        )
    manifest = _make_manifest(entries)
    payload = _tar_payload(manifest, entries)
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise BackupError("backup payload is too large after compression")
    container = _seal_payload(payload, passphrase)
    if len(container) > MAX_ARCHIVE_BYTES:
        raise BackupError("backup file is too large after encryption")

    parent = destination.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"could not create backup folder {parent}: {exc}") from None
    if destination.exists() and destination.is_dir():
        raise BackupError(f"backup output is a folder, not a file: {destination}")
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


def inspect_backup(archive: Path, passphrase: str) -> Dict[str, Any]:
    """Decrypt, verify, and return backup metadata (no files are extracted)."""
    manifest, files = _decode_archive(Path(archive), passphrase)
    result = dict(manifest)
    result["file_count"] = len(manifest.get("files", []))
    result["total_bytes"] = sum(
        int(item.get("size", 0)) for item in manifest.get("files", [])
    )
    result["sections"] = {
        section: len(files.get(section, {})) for section in SECTIONS
    }
    return result


# A clearer name for callers that list backup contents.
list_backup = inspect_backup


def snapshot_entry_page(
    entries: Any, *, limit: int = MAX_SNAPSHOT_ENTRIES
) -> Tuple[List[Dict[str, Any]], bool]:
    """Copy at most ``limit`` snapshot entries and report if the list was capped.

    A snapshot can describe more files than backup status metadata stores.  The
    file count, byte count and digest still describe every file; only the
    stored entry list is capped.  Use this helper wherever snapshot entries are
    stored or read so the cap and the truncation flag stay together.
    """
    cap = limit
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
        cap = MAX_SNAPSHOT_ENTRIES
    if not isinstance(entries, list):
        return [], False
    copied: List[Dict[str, Any]] = []
    for item in entries[:cap]:
        if isinstance(item, Mapping):
            copied.append(copy.deepcopy(dict(item)))
    return copied, len(entries) > cap


def snapshot_metadata(
    snapshot: Any, *, limit: int = MAX_SNAPSHOT_ENTRIES
) -> Dict[str, Any]:
    """Normalize snapshot metadata for storage or comparison with one entry cap.

    Bad or missing counts fall back safely.  A snapshot already marked as
    truncated stays truncated after loading, even when only a short page was
    saved.
    """
    if not isinstance(snapshot, Mapping):
        return {}
    entries, capped = snapshot_entry_page(snapshot.get("entries"), limit=limit)
    raw_files = snapshot.get("files")
    try:
        if isinstance(raw_files, bool):
            raise ValueError
        files_count = int(raw_files or 0)
    except (TypeError, ValueError, OverflowError):
        files_count = len(entries)
    raw_bytes = snapshot.get("bytes")
    try:
        if isinstance(raw_bytes, bool):
            raise ValueError
        bytes_count = int(raw_bytes or 0)
    except (TypeError, ValueError, OverflowError):
        bytes_count = 0
    return {
        "digest": str(snapshot.get("digest") or "")[:64],
        "files": max(0, files_count),
        "bytes": max(0, bytes_count),
        "entries": entries,
        "truncated": bool(snapshot.get("truncated")) or capped,
    }


def _snapshot_entry_map(snapshot: Any) -> Optional[Dict[str, str]]:
    """Return logical-name -> sha256 for a valid snapshot, else None."""
    if not isinstance(snapshot, dict):
        return None
    entries = snapshot.get("entries")
    if not isinstance(entries, list):
        return None
    mapping: Dict[str, str] = {}
    for item in entries:
        if not isinstance(item, dict):
            return None
        section = item.get("section")
        rel = item.get("path")
        digest = item.get("sha256")
        if section not in SECTIONS or not isinstance(rel, str):
            return None
        if not isinstance(digest, str) or not HEX64.match(digest):
            return None
        name = f"{section}:{rel}"
        if name in mapping:
            return None
        mapping[name] = digest
    return mapping


def snapshot_state(
    root: Path, *, library_dir: Optional[str] = None
) -> Dict[str, Any]:
    """Hash the current backupable files without writing an archive."""
    root_path = Path(root).expanduser()
    if is_link_like(root_path):
        raise BackupError(f"backup root is a symlink; choose the real folder: {root_path}")
    if not root_path.is_dir():
        raise BackupError(f"backup root is not a folder: {root_path}")
    entries: Dict[str, bytes] = {}
    total = [0]
    _collect_state(root_path, entries, total)
    _collect_guides(root_path, entries, total)
    _collect_projects(root_path, entries, total)
    _collect_library(root_path, entries, total, library_dir=library_dir)
    manifest = _make_manifest(entries)
    rows: List[Dict[str, Any]] = []
    sections = {section: 0 for section in SECTIONS}
    for item in manifest["files"]:
        row = {
            "section": item["section"],
            "path": item["path"],
            "size": int(item["size"]),
            "sha256": item["sha256"],
        }
        rows.append(row)
        sections[row["section"]] = sections.get(row["section"], 0) + 1
    rows.sort(key=lambda item: (item["section"], item["path"]))
    canonical = [
        {
            "section": item["section"],
            "path": item["path"],
            "sha256": item["sha256"],
        }
        for item in rows
    ]
    digest = _sha256(
        json.dumps(
            canonical,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    )
    entry_page, capped = snapshot_entry_page(rows)
    return {
        "ok": True,
        "digest": digest,
        "files": len(rows),
        "bytes": sum(item["size"] for item in rows),
        "sections": sections,
        "entries": entry_page,
        "entry_limit": MAX_SNAPSHOT_ENTRIES,
        "truncated": capped,
    }


def diff_snapshots(
    previous: Optional[Dict[str, Any]], current: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """Compare two snapshot_state results by section, path and hash."""
    current_map = _snapshot_entry_map(current)
    unknown = current_map is None
    added: List[str] = []
    modified: List[str] = []
    removed: List[str] = []
    if previous is None:
        unknown = True
        added = sorted(current_map or {})
    else:
        previous_map = _snapshot_entry_map(previous)
        if previous_map is None or current_map is None:
            unknown = True
        else:
            added = sorted(set(current_map) - set(previous_map))
            removed = sorted(set(previous_map) - set(current_map))
            modified = sorted(
                name
                for name in set(previous_map) & set(current_map)
                if previous_map[name] != current_map[name]
            )
    total_changes = len(added) + len(modified) + len(removed)
    hidden_changes = False
    if not unknown and total_changes == 0:
        previous_truncated = isinstance(previous, Mapping) and bool(
            previous.get("truncated")
        )
        current_truncated = isinstance(current, Mapping) and bool(
            current.get("truncated")
        )
        if previous_truncated or current_truncated:
            previous_digest = (
                str(previous.get("digest") or "")
                if isinstance(previous, Mapping)
                else ""
            )
            current_digest = (
                str(current.get("digest") or "")
                if isinstance(current, Mapping)
                else ""
            )
            if (
                previous_digest
                and current_digest
                and previous_digest != current_digest
            ):
                # The visible entries match, but the full snapshot digest
                # differs.  The change is past the shared entry cap.
                unknown = True
                hidden_changes = True
    return {
        "ok": True,
        "known": not unknown,
        "changed": total_changes > 0 or hidden_changes,
        "added": added,
        "modified": modified,
        "removed": removed,
        "total_changes": total_changes,
        "truncated": hidden_changes,
    }


def verify_backup(archive: Path, passphrase: str) -> Dict[str, Any]:
    """Fully verify a backup container, manifest, sizes and every file hash."""
    _validate_passphrase(passphrase)
    path = Path(archive).expanduser()
    manifest, files = _decode_archive(path, passphrase)
    raw_files = manifest.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise BackupError("backup manifest has no files")
    # _decode_archive already validates hashes; keep an explicit check so this
    # public verification result never depends on a future decoder change.
    seen = set()
    for item in raw_files:
        if not isinstance(item, dict):
            raise BackupError("backup manifest has an invalid file entry")
        section = item.get("section")
        rel = item.get("path")
        digest = item.get("sha256")
        if section not in SECTIONS or not isinstance(rel, str):
            raise BackupError("backup manifest has an invalid section or path")
        key = (section, rel)
        if key in seen:
            raise BackupError(f"backup manifest lists a file twice: {section}:{rel}")
        seen.add(key)
        data = (files.get(section) or {}).get(rel)
        if not isinstance(data, bytes):
            raise BackupError(f"backup is missing a file: {section}:{rel}")
        if len(data) != item.get("size") or _sha256(data) != digest:
            raise BackupError(f"backup file failed its integrity check: {section}:{rel}")
    manifest_bytes = json.dumps(
        manifest, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    total_bytes = sum(int(item.get("size") or 0) for item in raw_files)
    return {
        "ok": True,
        "verified": True,
        "files": len(raw_files),
        "bytes": total_bytes,
        "sections": {
            section: len(files.get(section, {})) for section in SECTIONS
        },
        "created_at": str(manifest.get("created_at") or ""),
        "schema": str(manifest.get("schema") or SCHEMA),
        "format": int(manifest.get("format") or FORMAT_VERSION),
        "manifest_digest": _sha256(manifest_bytes),
        "message": "Backup verified: container, manifest, sizes and file hashes match.",
    }


def _check_destination_base(root: Path) -> None:
    if is_link_like(root):
        raise BackupError(f"restore destination is a symlink: {root}")
    if root.exists() and not root.is_dir():
        raise BackupError(f"restore destination is not a folder: {root}")
    if root.exists():
        return
    current = root
    while current != current.parent:
        if is_link_like(current):
            raise BackupError(f"restore destination has a symlink in its path: {current}")
        if current.exists():
            if not current.is_dir():
                raise BackupError(f"restore destination parent is not a folder: {current}")
            return
        current = current.parent


def _target_segments(
    section: str, rel: str, library_rel: Optional[str]
) -> Tuple[str, ...]:
    if section == "state":
        return (".offgrid", "command-center") + tuple(rel.split("/"))
    if section == "guides":
        return (".offgrid", "guides") + tuple(rel.split("/"))
    if section == "projects":
        return (PROJECTS_DIRECTORY,) + tuple(rel.split("/"))
    if section == "library":
        if not library_rel:
            raise BackupError(
                "the library folder must stay inside the chosen workspace"
            )
        return tuple(library_rel.split("/")) + tuple(rel.split("/"))
    raise BackupError(f"backup contains an unsupported section: {section!r}")


def _plan_restore(
    manifest: Dict[str, Any],
    files: Dict[str, Dict[str, bytes]],
    destination_root: Path,
    *,
    replace: bool,
    library_dir: Optional[str],
) -> Dict[str, Any]:
    root = Path(destination_root).expanduser()
    _check_destination_base(root)
    library_rel = _library_relative(root, library_dir)
    if files.get("library") and not library_rel:
        raise BackupError(
            "the library folder must stay inside the chosen workspace; "
            "check the library setting before restoring"
        )
    targets: List[Dict[str, Any]] = []
    conflicts: List[str] = []
    seen: Dict[str, str] = {}
    for section in SECTIONS:
        section_files = files.get(section) or {}
        for rel in sorted(section_files):
            _validate_logical_path(section, rel)
            segments = _target_segments(section, rel, library_rel)
            target = root.joinpath(*segments)
            current = root
            if is_link_like(current):
                raise BackupError(f"restore destination is a symlink: {current}")
            if current.exists() and not current.is_dir():
                raise BackupError(f"restore destination is not a folder: {current}")
            for index, part in enumerate(segments):
                current = current / part
                last = index == len(segments) - 1
                if is_link_like(current):
                    raise BackupError(
                        f"restore target has a symlink in the way: {current}"
                    )
                if not current.exists():
                    continue
                if last:
                    if current.is_dir():
                        raise BackupError(
                            f"restore target is a folder where a file belongs: {current}"
                        )
                    if not current.is_file():
                        raise BackupError(
                            f"restore target is not a regular file: {current}"
                        )
                elif not current.is_dir():
                    raise BackupError(
                        f"restore target parent is not a folder: {current}"
                    )
            key = os.path.normcase(os.path.abspath(str(target)))
            if key in seen:
                raise BackupError(
                    f"backup maps two files to the same target: {rel}"
                )
            seen[key] = rel
            display = "/".join(segments)
            exists = target.exists()
            if exists:
                conflicts.append(display)
            targets.append(
                {
                    "section": section,
                    "path": rel,
                    "display": display,
                    "target": target,
                    "size": len(section_files[rel]),
                    "data": section_files[rel],
                    "exists": exists,
                }
            )
    return {
        "root": root,
        "library": library_rel,
        "targets": targets,
        "conflicts": conflicts,
    }


def preview_restore(
    archive: Path,
    destination_root: Path,
    passphrase: str,
    *,
    replace: bool = False,
    library_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify a backup and describe what a restore would write, with no writes."""
    manifest, files = _decode_archive(Path(archive), passphrase)
    plan = _plan_restore(
        manifest,
        files,
        Path(destination_root),
        replace=replace,
        library_dir=library_dir,
    )
    entries = [
        {
            "section": item["section"],
            "path": item["path"],
            "target": item["display"],
            "size": item["size"],
            "exists": bool(item["exists"]),
            "action": "replace" if item["exists"] else "create",
        }
        for item in plan["targets"]
    ]
    conflicts = list(plan["conflicts"])
    existing_files = [item["target"] for item in entries if item["exists"]]
    new_files = [item["target"] for item in entries if not item["exists"]]
    return {
        "schema": manifest.get("schema", SCHEMA),
        "created_at": manifest.get("created_at", ""),
        "files": len(entries),
        "total_bytes": sum(item["size"] for item in entries),
        "sections": {section: len(files[section]) for section in SECTIONS},
        "destination": str(plan["root"]),
        "library": plan["library"] or "",
        "entries": entries,
        "conflicts": conflicts,
        "existing_files": existing_files,
        "new_files": new_files,
        "existing_file_count": len(existing_files),
        "new_file_count": len(new_files),
        "mixed": bool(existing_files and new_files),
        "needs_replace": bool(conflicts),
        "can_restore": (not conflicts) or bool(replace),
    }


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


def _rollback_restore(
    written: Sequence[Tuple[Path, Optional[bytes]]],
    created_dirs: Sequence[Path],
) -> List[str]:
    errors: List[str] = []
    for target, previous in reversed(written):
        try:
            if previous is None:
                try:
                    target.unlink()
                except FileNotFoundError:
                    pass
            else:
                _atomic_install(target, previous)
        except Exception as exc:
            errors.append(f"could not restore {target.name}: {exc}")
    for directory in reversed(created_dirs):
        try:
            directory.rmdir()
        except FileNotFoundError:
            continue
        except OSError as exc:
            if directory.exists():
                errors.append(f"could not remove {directory.name}: {exc}")
    return errors


def restore_backup(
    archive: Path,
    destination_root: Path,
    passphrase: str,
    *,
    replace: bool = False,
    library_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Decrypt, verify, and restore a Command Center backup into a workspace.

    Nothing is written until the passphrase, header, MAC, archive members,
    manifest, hashes, and destination checks all pass.  Existing target files
    need ``replace=True``.  If any write fails, files already written are put
    back, new files are removed, and new empty folders are cleaned up.
    """
    manifest, files = _decode_archive(Path(archive), passphrase)
    root = Path(destination_root).expanduser()
    plan = _plan_restore(
        manifest,
        files,
        root,
        replace=replace,
        library_dir=library_dir,
    )
    conflicts = plan["conflicts"]
    if conflicts and not replace:
        shown = ", ".join(conflicts[:4])
        more = " and more" if len(conflicts) > 4 else ""
        raise BackupError(
            f"restore would replace existing files ({shown}{more}); "
            "use replace=True or --replace to overwrite them"
        )
    targets = plan["targets"]
    created_dirs: List[Path] = []
    written: List[Tuple[Path, Optional[bytes]]] = []

    def ensure_dir(directory: Path) -> None:
        missing: List[Path] = []
        current = directory
        while not current.exists():
            if is_link_like(current):
                raise BackupError(f"refusing to restore through a symlink: {current}")
            missing.append(current)
            if current.parent == current:
                break
            current = current.parent
        if is_link_like(current):
            raise BackupError(f"refusing to restore through a symlink: {current}")
        if current.exists() and not current.is_dir():
            raise BackupError(f"restore destination parent is not a folder: {current}")
        for item in reversed(missing):
            if is_link_like(item):
                raise BackupError(f"refusing to restore through a symlink: {item}")
            if item.exists():
                continue
            try:
                ensure_private_dir(item)
            except OSError as exc:
                raise BackupError(f"could not create restore folder {item}: {exc}") from None
            created_dirs.append(item)

    try:
        for item in targets:
            target = item["target"]
            ensure_dir(target.parent)
            if is_link_like(target):
                raise BackupError(f"refusing to restore through a symlink: {target}")
            if target.exists() and target.is_dir():
                raise BackupError(
                    f"restore target is a folder where a file belongs: {target}"
                )
            previous: Optional[bytes] = None
            if target.exists():
                try:
                    with target.open("rb") as handle:
                        previous = handle.read(MAX_FILE_BYTES + 1)
                except OSError as exc:
                    raise BackupError(f"could not read existing {target}: {exc}") from None
                if len(previous) > MAX_FILE_BYTES:
                    raise BackupError(
                        f"existing {target} is too large to replace safely; move it first"
                    )
            _atomic_install(target, item["data"])
            written.append((target, previous))
    except BackupError as exc:
        errors = _rollback_restore(written, created_dirs)
        if errors:
            raise BackupError(
                f"{exc}; rollback incomplete: " + "; ".join(errors[:3])
            ) from None
        raise
    except OSError as exc:
        errors = _rollback_restore(written, created_dirs)
        message = f"restore failed: {exc}"
        if errors:
            message += "; rollback incomplete: " + "; ".join(errors[:3])
        raise BackupError(message) from None

    counts = {section: len(files.get(section, {})) for section in SECTIONS}
    total_bytes = sum(item["size"] for item in targets)
    return {
        "schema": manifest.get("schema", SCHEMA),
        "created_at": manifest.get("created_at", ""),
        "files": len(targets),
        "total_bytes": total_bytes,
        "bytes": total_bytes,
        "sections": counts,
        "state_files": counts["state"],
        "guide_files": counts["guides"],
        "project_files": counts["projects"],
        "library_files": counts["library"],
        "replaced": len(conflicts) if replace else 0,
        "workspace": str(root),
        "library": plan["library"] or "",
    }


def _path_is_within(child: Path, parent: Path) -> bool:
    """True when *child* is equal to or under *parent* on this platform."""
    try:
        child_text = os.path.normcase(os.path.abspath(str(child)))
        parent_text = os.path.normcase(os.path.abspath(str(parent)))
        return os.path.commonpath([child_text, parent_text]) == parent_text
    except (OSError, ValueError):
        return False


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _restored_path_is_secret_like(relative: str) -> bool:
    """Check a restored workspace path without relying on the backup plan."""
    parts = relative.split("/")
    if not parts:
        return True
    for index, part in enumerate(parts):
        if index == 0 and part == ".offgrid":
            continue
        if part.startswith("."):
            return True
        if part.lower() in EXCLUDED_PROJECT_DIRS:
            return True
        if _secret_name(part):
            return True
        if index == len(parts) - 1 and _excluded_name(part):
            return True
    return False


def restore_drill(
    archive: Path,
    passphrase: str,
    *,
    library_dir: Optional[str] = None,
    keep: bool = False,
    workspace_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Restore a backup into a fresh temporary folder and check the result.

    The caller's real workspace is never touched.  The drill verifies the
    container, restores through :func:`restore_backup` into a new temporary
    folder, then checks every restored path, size and SHA-256 against the
    manifest and looks for unexpected or secret-like files.  The temporary
    folder is removed unless ``keep=True``.  When ``workspace_root`` is given,
    the temporary folder must stay outside it.

    Failures are reported as ``ok=False`` with a failed check and a short
    error string; the passphrase and file contents are never put in the
    report.  The function does not raise for a missing, damaged or wrong-
    passphrase backup.
    """
    path = Path(archive).expanduser()

    def _check(ok: bool = False, detail: str = "not run") -> Dict[str, Any]:
        return {"ok": bool(ok), "detail": str(detail)}

    checks: Dict[str, Dict[str, Any]] = {
        "decrypt": _check(),
        "manifest": _check(),
        "restore": _check(),
        "hashes": _check(),
        "no_secrets": _check(),
        "no_unexpected": _check(),
        "cleanup": _check(),
    }
    errors: List[str] = []
    report: Dict[str, Any] = {
        "ok": False,
        "archive": str(path),
        "files": 0,
        "bytes": 0,
        "sections": {section: 0 for section in SECTIONS},
        "checks": checks,
        "errors": errors,
        "kept": False,
    }

    def _fail(name: str, detail: str) -> None:
        checks[name] = _check(False, detail)
        if detail not in errors:
            errors.append(detail)

    # 1. Decrypt the container, then validate the manifest and every stored
    # file hash before creating any temporary folder.
    try:
        payload = _open_container(path, passphrase)
    except BackupError as exc:
        message = str(exc) or "backup could not be opened"
        _fail("decrypt", message)
        checks["cleanup"] = _check(True, "no temporary folder was created")
        report["ok"] = False
        return report
    checks["decrypt"] = _check(True, "Container, passphrase, and authentication tag are valid.")

    try:
        manifest, files_by_section = _decode_payload(payload)
    except BackupError as exc:
        message = str(exc) or "backup manifest could not be verified"
        _fail("manifest", message)
        checks["cleanup"] = _check(True, "no temporary folder was created")
        report["ok"] = False
        return report
    manifest_bytes = json.dumps(
        manifest, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    report["schema"] = str(manifest.get("schema") or SCHEMA)
    report["created_at"] = str(manifest.get("created_at") or "")
    report["manifest_digest"] = _sha256(manifest_bytes)
    report["files"] = len(manifest.get("files") or [])
    report["bytes"] = sum(
        int(item.get("size") or 0) for item in (manifest.get("files") or [])
    )
    report["sections"] = {
        section: len(files_by_section.get(section, {})) for section in SECTIONS
    }
    checks["manifest"] = _check(
        True,
        f"Manifest, paths, sizes, and {report['files']} file hash(es) are valid.",
    )

    # 2. Choose a fresh temporary folder outside the real workspace.
    workspace: Optional[Path] = None
    if workspace_root is not None:
        workspace = Path(workspace_root).expanduser()
        try:
            workspace_resolved = workspace.resolve()
        except OSError:
            workspace_resolved = Path(os.path.abspath(str(workspace)))
        temp_base = Path(tempfile.gettempdir()).expanduser()
        try:
            temp_resolved = temp_base.resolve()
        except OSError:
            temp_resolved = Path(os.path.abspath(str(temp_base)))
        if _path_is_within(temp_resolved, workspace_resolved):
            _fail(
                "cleanup",
                "the system temporary folder is inside the workspace; set TMPDIR "
                "or TEMP to another folder before running the drill",
            )
            report["ok"] = False
            return report

    drill_root: Optional[Path] = None
    refused_inside_workspace = False
    try:
        try:
            drill_root = Path(tempfile.mkdtemp(prefix="offgrid-restore-drill-"))
        except OSError as exc:
            _fail("cleanup", f"could not create a temporary folder: {exc}")
            report["ok"] = False
            return report
        if workspace is not None and _path_is_within(drill_root, workspace):
            refused_inside_workspace = True
            _fail(
                "cleanup",
                "the temporary folder was created inside the workspace; choose "
                "another temporary folder",
            )
            report["ok"] = False
            return report

        # 3. Restore through the normal verified restore path.
        try:
            summary = restore_backup(
                path,
                drill_root,
                passphrase,
                replace=False,
                library_dir=library_dir,
            )
        except BackupError as exc:
            _fail("restore", str(exc) or "backup restore failed")
            summary = None
        except OSError as exc:
            _fail("restore", f"backup restore failed: {exc}")
            summary = None
        if summary is not None:
            checks["restore"] = _check(
                True,
                f"Restored {summary.get('files', 0)} file(s) into a temporary workspace.",
            )

            # 4. Independently check the restored tree against the manifest.
            library_rel = str(summary.get("library") or "") or None
            expected: Dict[str, Dict[str, Any]] = {}
            try:
                for item in manifest.get("files") or []:
                    section = str(item.get("section") or "")
                    rel = str(item.get("path") or "")
                    segments = _target_segments(section, rel, library_rel)
                    target = drill_root.joinpath(*segments)
                    key = os.path.normcase(os.path.abspath(str(target)))
                    expected[key] = {
                        "target": target,
                        "display": "/".join(segments),
                        "size": int(item.get("size") or 0),
                        "sha256": str(item.get("sha256") or ""),
                    }
            except (BackupError, OSError, ValueError) as exc:
                _fail("hashes", f"could not map restored paths: {exc}")
                expected = {}

            actual: Dict[str, str] = {}
            links: List[str] = []
            walk_errors: List[str] = []

            def _walk_error(exc: OSError) -> None:
                walk_errors.append(str(exc))

            try:
                for current, dirnames, filenames in os.walk(
                    str(drill_root), followlinks=False, onerror=_walk_error
                ):
                    current_path = Path(current)
                    dirnames[:] = sorted(dirnames)
                    for name in dirnames:
                        candidate = current_path / name
                        if is_link_like(candidate):
                            try:
                                links.append(
                                    candidate.relative_to(drill_root).as_posix()
                                )
                            except ValueError:
                                links.append(name)
                    for name in sorted(filenames):
                        candidate = current_path / name
                        try:
                            display = candidate.relative_to(drill_root).as_posix()
                        except ValueError:
                            display = name
                        if is_link_like(candidate) or not candidate.is_file():
                            links.append(display)
                            continue
                        key = os.path.normcase(os.path.abspath(str(candidate)))
                        actual[key] = display
            except OSError as exc:
                walk_errors.append(str(exc))

            missing: List[str] = []
            mismatched: List[str] = []
            if expected:
                for key, info in expected.items():
                    display = info["display"]
                    if key not in actual:
                        missing.append(display)
                        continue
                    target = info["target"]
                    try:
                        if is_link_like(target) or not target.is_file():
                            mismatched.append(display + " (not a regular file)")
                            continue
                        if target.stat().st_size != info["size"]:
                            mismatched.append(display + " (size mismatch)")
                            continue
                        if _file_sha256(target) != info["sha256"]:
                            mismatched.append(display + " (SHA-256 mismatch)")
                    except OSError as exc:
                        mismatched.append(f"{display} ({exc})")
            hashes_ok = bool(expected) and not missing and not mismatched and not walk_errors
            if hashes_ok:
                checks["hashes"] = _check(
                    True,
                    f"All {len(expected)} restored file(s) match the manifest size and SHA-256.",
                )
            else:
                details: List[str] = []
                if not expected:
                    details.append("no restored files were mapped")
                if missing:
                    details.append("missing: " + ", ".join(missing[:5]))
                if mismatched:
                    details.append("mismatched: " + ", ".join(mismatched[:5]))
                if walk_errors:
                    details.append("walk error: " + walk_errors[0])
                _fail("hashes", "; ".join(details) or "restored file check failed")

            extra = sorted(
                actual[key] for key in actual if key not in expected
            )
            if not extra and not links and not walk_errors:
                checks["no_unexpected"] = _check(
                    True, "No unexpected files or links were restored."
                )
            else:
                details = []
                if extra:
                    details.append("unexpected: " + ", ".join(extra[:5]))
                if links:
                    details.append("links or special files: " + ", ".join(links[:5]))
                if walk_errors:
                    details.append("walk error: " + walk_errors[0])
                _fail("no_unexpected", "; ".join(details))

            secret_like = sorted(
                display
                for display in list(actual.values()) + links
                if _restored_path_is_secret_like(display)
            )
            if not secret_like:
                checks["no_secrets"] = _check(
                    True, "No excluded or secret-like paths were restored."
                )
            else:
                _fail(
                    "no_secrets",
                    "secret-like or excluded paths were restored: "
                    + ", ".join(secret_like[:5]),
                )
    finally:
        if drill_root is not None:
            if keep and not refused_inside_workspace:
                report["kept"] = True
                report["temp_dir"] = str(drill_root)
                checks["cleanup"] = _check(
                    True, "Temporary workspace kept at " + str(drill_root) + "."
                )
            else:
                try:
                    shutil.rmtree(drill_root)
                except OSError as exc:
                    _fail(
                        "cleanup",
                        f"temporary workspace was not fully removed at {drill_root}: {exc}",
                    )
                else:
                    if not refused_inside_workspace:
                        checks["cleanup"] = _check(
                            True, "Temporary workspace removed."
                        )

    report["ok"] = all(item.get("ok") is True for item in checks.values())
    return report


DRILL_FOLDER_PREFIX = "offgrid-restore-drill-"
DRILL_CLEANUP_MAX_AGE_DAYS = 3650
DRILL_CLEANUP_MAX_KEEP = 1000


def _drill_tree_bytes(root: Path) -> int:
    """Measure a drill folder without following links or junctions."""
    total = 0
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    child = Path(entry.path)
                    try:
                        if is_link_like(child):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(child)
                        elif entry.is_file(follow_symlinks=False):
                            total += max(0, int(entry.stat(follow_symlinks=False).st_size))
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def cleanup_drill_folders(
    *,
    temp_root: Optional[Path] = None,
    max_age_days: int = 7,
    keep: int = 3,
    workspace_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Remove old ``offgrid-restore-drill-*`` folders from the temp folder.

    Only real folders with the drill prefix directly under *temp_root* (the
    system temporary folder by default) are considered.  Links and junctions
    are skipped and never followed.  The newest *keep* folders are kept unless
    they are older than *max_age_days*; all other drill folders are removed.
    A temporary folder inside *workspace_root* is refused so cleanup can never
    remove workspace data.  Failures are collected in ``errors`` instead of
    stopping at the first folder.
    """
    if (
        isinstance(max_age_days, bool)
        or not isinstance(max_age_days, int)
        or max_age_days < 1
        or max_age_days > DRILL_CLEANUP_MAX_AGE_DAYS
    ):
        raise BackupError(
            f"max_age_days must be a whole number between 1 and {DRILL_CLEANUP_MAX_AGE_DAYS}"
        )
    if (
        isinstance(keep, bool)
        or not isinstance(keep, int)
        or keep < 0
        or keep > DRILL_CLEANUP_MAX_KEEP
    ):
        raise BackupError(
            f"keep must be a whole number between 0 and {DRILL_CLEANUP_MAX_KEEP}"
        )
    base = (
        Path(tempfile.gettempdir()).expanduser()
        if temp_root is None
        else Path(temp_root).expanduser()
    )
    if is_link_like(base):
        raise BackupError("the temporary folder must not be a link or junction")
    if base.exists() and not base.is_dir():
        raise BackupError("the temporary folder path is not a folder")
    report: Dict[str, Any] = {
        "ok": True,
        "removed": [],
        "kept": [],
        "skipped": [],
        "freed_bytes": 0,
        "errors": [],
        "temp_root": str(base),
    }
    workspace: Optional[Path] = None
    workspace_resolved: Optional[Path] = None
    if workspace_root is not None:
        workspace = Path(workspace_root).expanduser()
        try:
            workspace_resolved = workspace.resolve()
        except OSError:
            workspace_resolved = Path(os.path.abspath(str(workspace)))
    if not base.exists():
        return report
    try:
        base_resolved = base.resolve()
    except OSError:
        base_resolved = Path(os.path.abspath(str(base)))
    if workspace_resolved is not None and _path_is_within(
        base_resolved, workspace_resolved
    ):
        message = (
            "the temporary folder is inside the workspace; refusing to clean "
            "drill folders there"
        )
        report["ok"] = False
        report["errors"].append(message)
        return report
    try:
        entries = list(os.scandir(base))
    except OSError as exc:
        report["ok"] = False
        report["errors"].append(f"could not read the temporary folder: {exc}")
        return report
    skipped: List[str] = []
    candidates: List[Tuple[int, str, Path, float]] = []
    for entry in entries:
        if not entry.name.startswith(DRILL_FOLDER_PREFIX):
            continue
        child = Path(entry.path)
        try:
            if is_link_like(child):
                skipped.append(str(child))
                continue
            if not entry.is_dir(follow_symlinks=False):
                skipped.append(str(child))
                continue
            info = child.lstat()
        except OSError:
            skipped.append(str(child))
            continue
        if workspace_resolved is not None and _path_is_within(
            child, workspace_resolved
        ):
            skipped.append(str(child))
            report["errors"].append(
                f"refused a drill folder inside the workspace: {child}"
            )
            continue
        candidates.append(
            (int(info.st_mtime_ns), entry.name, child, float(info.st_mtime))
        )
    candidates.sort(key=lambda row: (row[0], row[1]), reverse=True)
    now = time.time()
    removed_names = set()
    removed_paths: List[str] = []
    kept_paths: List[str] = []
    for index, (_mtime_ns, name, child, mtime) in enumerate(candidates):
        age_days = (now - mtime) / 86400.0
        if index < keep and age_days <= max_age_days:
            continue
        size = _drill_tree_bytes(child)
        try:
            if is_link_like(child):
                raise OSError("refused a link or junction")
            shutil.rmtree(child)
        except OSError as exc:
            report["errors"].append(f"could not remove {child}: {exc}")
            continue
        removed_names.add(name)
        removed_paths.append(str(child))
        report["freed_bytes"] += max(0, size)
    for _mtime_ns, name, child, _mtime in candidates:
        if name not in removed_names:
            kept_paths.append(str(child))
    report["removed"] = sorted(removed_paths)
    report["kept"] = sorted(kept_paths)
    report["skipped"] = sorted(skipped)
    report["ok"] = not report["errors"]
    return report
