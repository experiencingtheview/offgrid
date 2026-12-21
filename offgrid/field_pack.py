"""Verified USB field packs for offline OffGrid installs and updates.

A field pack carries the pieces a computer with no internet needs: the pinned
llama.cpp runtime, one or more chosen GGUF models, and selected files from the
offline library.  Built-in lessons ship in the OffGrid code and are not copied.

A pack is either a directory or a zip file with a ``field-pack.json`` manifest.
Every file is listed with its size and SHA-256.  Verification rejects missing,
extra, changed, symlinked, or unsafe paths before an install touches the
target.  A pack can also carry an optional detached Ed25519 signature in
``field-pack.json.sig``; a signature that is present must verify against a
trusted key (by default the pinned OffGrid release keys, plus caller-supplied
keys).  Installation keeps ``.offgrid`` and other user state untouched, backs
up replaced runtime, model, and library files, and puts the old version back
when any step fails.  Updating an existing pack rebuilds only the requested
parts, reuses unchanged files, and leaves the old pack unchanged on failure.
Updates keep one previous generation for :func:`rollback_pack` by default and
can keep a bounded history of older generations.

Nothing in this module uses the network, executes a packed file, or accepts
secret-looking files.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

from . import __version__, _ed25519, release
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file
from .release_keys import PINNED_PUBLIC_KEYS

SCHEMA = "offgrid.field-pack/1"
INSTALL_SCHEMA = "offgrid.field-pack-install/1"
MANIFEST_NAME = "field-pack.json"
SIGNATURE_NAME = "field-pack.json.sig"
SIGNATURE_SCHEMA = "offgrid.field-pack-signature/1"
SIGNATURE_ALGORITHM = "ed25519"
SIGNATURE_DOMAIN = b"offgrid-field-pack-v1\n"
MAX_SIGNATURE_BYTES = 4096
README_NAME = "README.txt"
DEFAULT_LIBRARY_DIR = "offgrid-library"
RUNTIME_PREFIX = "runtime/llama/"
MODELS_PREFIX = "models/"
LIBRARY_PREFIX = "library/"
KINDS = ("runtime", "model", "library", "document")
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_FILES = 10000
BACKUP_KEEP = 3
MAX_PREVIOUS_GENERATIONS = 5
SIGNATURE_STATUSES = ("unsigned", "trusted", "untrusted", "invalid", "unknown")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
SIGNATURE_RE = re.compile(r"^[0-9a-f]{128}$")
KEY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PLATFORM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,40}$")
CHUNK = 1024 * 1024
# Sentinel for update_pack: keep the existing pack entries of that kind.
KEEP_UNCHANGED = object()

EXCLUDED_PATTERNS = [
    ".offgrid/**",
    ".offgrid-install/**",
    ".git/**",
    "**/.env*",
    "**/*.key",
    "**/*.pem",
    "**/id_rsa*",
    "**/credentials*",
    "**/secrets*",
    "**/hub-access.json",
    "**/config.json",
    "models/** (only chosen models)",
]

SKIP_FILE_NAMES = {".ds_store", "thumbs.db"}
SKIP_DIR_NAMES = {"__pycache__", ".pytest_cache"}
SECRET_NAMES = {
    ".env",
    ".htpasswd",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".ssh",
    "config.json",
    "credentials.json",
    "fleet-token",
    "hub-access.json",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "id_rsa",
    "secrets.json",
    "studio.key",
    "sync-token",
    "wall-lock.json",
}
SECRET_SUFFIXES = (".key", ".pem", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ppk")
FORBIDDEN_DIRS = {".git", ".offgrid", ".offgrid-install", ".ssh"}


class FieldPackError(ValueError):
    """A field pack is invalid, unsafe, or could not be installed."""


@dataclass(frozen=True)
class PackBuildResult:
    output: Path
    manifest: Dict[str, Any]
    files: int
    bytes: int
    zip: bool
    signed: bool = False
    signature_key_id: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "output": str(self.output),
            "version": self.manifest["version"],
            "platform": self.manifest["platform"],
            "files": self.files,
            "bytes": self.bytes,
            "zip": self.zip,
            "runtime_version": self.manifest["runtime_version"],
            "signed": self.signed,
            "signature_key_id": self.signature_key_id,
        }


@dataclass(frozen=True)
class PackUpdateResult:
    pack: Path
    manifest: Dict[str, Any]
    files: int
    bytes: int
    zip: bool
    dry_run: bool = False
    changed: Tuple[str, ...] = ()
    reused: Tuple[str, ...] = ()
    removed: Tuple[str, ...] = ()
    bytes_written: int = 0
    bytes_reused: int = 0
    signed: bool = False
    signature_key_id: str = ""
    signature_verified: bool = False
    signature_status: str = "unsigned"
    signature_trusted: bool = False
    signature_required: bool = False
    signature_error: str = ""
    previous: str = ""
    previous_generations: Tuple[str, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "pack": str(self.pack),
            "version": self.manifest["version"],
            "platform": self.manifest["platform"],
            "files": self.files,
            "bytes": self.bytes,
            "zip": self.zip,
            "dry_run": self.dry_run,
            "changed": len(self.changed),
            "reused": len(self.reused),
            "removed": len(self.removed),
            "changed_paths": list(self.changed),
            "reused_paths": list(self.reused),
            "removed_paths": list(self.removed),
            "bytes_written": self.bytes_written,
            "bytes_reused": self.bytes_reused,
            "runtime_version": self.manifest["runtime_version"],
            "signed": self.signed,
            "signature_key_id": self.signature_key_id,
            "signature_verified": self.signature_verified,
            "signature_status": self.signature_status,
            "signature_trusted": self.signature_trusted,
            "signature_required": self.signature_required,
            "signature_error": self.signature_error,
            "previous": self.previous,
            "previous_generations": list(self.previous_generations),
        }


@dataclass(frozen=True)
class PackReport:
    path: Path
    manifest: Dict[str, Any]
    files: int
    bytes: int
    platform: str
    version: str
    signed: bool = False
    signature_key_id: str = ""
    signature_verified: bool = False
    signature_status: str = "unsigned"
    signature_trusted: bool = False
    signature_required: bool = False
    signature_error: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "path": str(self.path),
            "version": self.version,
            "platform": self.platform,
            "files": self.files,
            "bytes": self.bytes,
            "signed": self.signed,
            "signature_key_id": self.signature_key_id,
            "signature_verified": self.signature_verified,
            "signature_status": self.signature_status,
            "signature_trusted": self.signature_trusted,
            "signature_required": self.signature_required,
            "signature_error": self.signature_error,
        }


@dataclass(frozen=True)
class PackRollbackResult:
    pack: Path
    manifest: Dict[str, Any]
    files: int
    bytes: int
    zip: bool
    restored_from: str
    failed_copy: str
    signed: bool = False
    signature_key_id: str = ""
    signature_verified: bool = False
    signature_status: str = "unsigned"
    signature_trusted: bool = False
    signature_required: bool = False
    signature_error: str = ""
    generation: int = 1
    previous_generations: Tuple[str, ...] = ()

    @property
    def version(self) -> str:
        return str(self.manifest["version"])

    @property
    def platform(self) -> str:
        return str(self.manifest["platform"])

    def as_dict(self) -> Dict[str, Any]:
        return {
            "pack": str(self.pack),
            "version": self.manifest["version"],
            "platform": self.manifest["platform"],
            "files": self.files,
            "bytes": self.bytes,
            "zip": self.zip,
            "restored_from": self.restored_from,
            "failed_copy": self.failed_copy,
            "signed": self.signed,
            "signature_key_id": self.signature_key_id,
            "signature_verified": self.signature_verified,
            "signature_status": self.signature_status,
            "signature_trusted": self.signature_trusted,
            "signature_required": self.signature_required,
            "signature_error": self.signature_error,
            "generation": self.generation,
            "previous_generations": list(self.previous_generations),
        }


@dataclass(frozen=True)
class InstallReport:
    ok: bool
    app_root: Path
    version: str
    platform: str
    dry_run: bool = False
    runtime: bool = False
    models: Tuple[str, ...] = ()
    library: Tuple[str, ...] = ()
    files_written: int = 0
    bytes_written: int = 0
    backup_dir: str = ""
    receipt: str = ""
    signed: bool = False
    signature_key_id: str = ""
    signature_verified: bool = False
    signature_status: str = "unsigned"
    signature_trusted: bool = False
    signature_required: bool = False
    signature_error: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "app_root": str(self.app_root),
            "version": self.version,
            "platform": self.platform,
            "dry_run": self.dry_run,
            "runtime": self.runtime,
            "models": list(self.models),
            "library": list(self.library),
            "files_written": self.files_written,
            "bytes_written": self.bytes_written,
            "backup_dir": self.backup_dir,
            "receipt": self.receipt,
            "signed": self.signed,
            "signature_key_id": self.signature_key_id,
            "signature_verified": self.signature_verified,
            "signature_status": self.signature_status,
            "signature_trusted": self.signature_trusted,
            "signature_required": self.signature_required,
            "signature_error": self.signature_error,
        }


@dataclass(frozen=True)
class SigningKeyResult:
    """Public details of a newly generated field-pack signing key."""

    path: Path
    key_id: str
    public_key: str
    created: bool = True

    @property
    def trusted_key(self) -> str:
        return f"{self.key_id}={self.public_key}"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "path": str(self.path),
            "algorithm": SIGNATURE_ALGORITHM,
            "key_id": self.key_id,
            "public_key": self.public_key,
            "trusted_key": self.trusted_key,
            "created": self.created,
        }


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _clean_text(value: Any, label: str, *, limit: int = 120, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise FieldPackError(f"{label} must be text")
    text = value.strip()
    if not text and not allow_empty:
        raise FieldPackError(f"{label} cannot be empty")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise FieldPackError(f"{label} must not contain control characters")
    if len(text) > limit:
        raise FieldPackError(f"{label} is too long (maximum {limit} characters)")
    return text


def _as_items(value: Any, label: str) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, (str, os.PathLike)):
        return [value]
    if isinstance(value, (list, tuple)):
        return list(value)
    raise FieldPackError(f"{label} must be a list of file names or paths")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _human_size(value: int) -> str:
    number = float(max(0, int(value)))
    for unit in ("B", "KB", "MB", "GB"):
        if number < 1024 or unit == "GB":
            return f"{number:.1f} {unit}" if unit != "B" else f"{int(number)} B"
        number /= 1024
    return f"{number:.1f} GB"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _platform_tag() -> str:
    try:
        from .fullbundle import platform_key

        os_name, arch = platform_key()
        return f"{os_name}-{arch}"
    except Exception:
        system = sys.platform.lower()
        if system.startswith("win"):
            system = "windows"
        elif system.startswith("darwin"):
            system = "darwin"
        elif system.startswith("linux"):
            system = "linux"
        machine = os.environ.get("PROCESSOR_ARCHITECTURE", "").lower()
        if not machine:
            import platform as _platform

            machine = _platform.machine().lower()
        arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
        return f"{system}-{arch}" if system else "unknown-x64"


def _runtime_version(source_root: Path) -> str:
    fingerprint = source_root / "runtime" / "llama" / ".offgrid-runtime.json"
    try:
        if fingerprint.is_file() and not is_link_like(fingerprint):
            payload = json.loads(fingerprint.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                for key in ("version", "source_release", "tag"):
                    value = payload.get(key)
                    if isinstance(value, str) and value.strip():
                        return value.strip()[:120]
    except (OSError, ValueError, UnicodeError):
        pass
    try:
        from . import easy

        tag = getattr(easy, "_PINNED_LLAMA_TAG", "")
        if isinstance(tag, str) and tag.strip():
            return tag.strip()
    except Exception:
        pass
    return ""


def _fsync_file(path: Path) -> None:
    try:
        with Path(path).open("rb") as handle:
            os.fsync(handle.fileno())
    except OSError:
        pass


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path = Path(path)
    ensure_private_dir(path.parent)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        harden_file(temporary)
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    harden_file(path)


def _relative_path(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise FieldPackError(f"{label} must be a non-empty relative path")
    if "\x00" in value:
        raise FieldPackError(f"{label} contains a NUL byte")
    if "\\" in value:
        raise FieldPackError(f"{label} must use POSIX separators: {value!r}")
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        raise FieldPackError(f"{label} must be relative: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts:
        raise FieldPackError(f"{label} must be relative: {value!r}")
    if any(part in ("", ".", "..") for part in path.parts):
        raise FieldPackError(f"{label} contains an unsafe component: {value!r}")
    if str(path) != value:
        raise FieldPackError(f"{label} is not a canonical path: {value!r}")
    if path.parts[0].endswith(":"):
        raise FieldPackError(f"{label} must not name a drive: {value!r}")
    return value


def _classify_path(path: str, label: str = "path") -> str:
    path = _relative_path(path, label)
    if path == README_NAME:
        return "document"
    if path.startswith(RUNTIME_PREFIX) and len(PurePosixPath(path).parts) >= 3:
        return "runtime"
    if path.startswith(MODELS_PREFIX) and len(PurePosixPath(path).parts) >= 2:
        if not path.lower().endswith(".gguf"):
            raise FieldPackError(f"{label} under models/ must be a .gguf file: {path!r}")
        return "model"
    if path.startswith(LIBRARY_PREFIX) and len(PurePosixPath(path).parts) >= 2:
        return "library"
    raise FieldPackError(
        f"{label} is outside the allowed pack folders (runtime/llama/, models/, library/): {path!r}"
    )


def _secret_reason(parts: Sequence[str], *, allow_fingerprint: bool = False) -> str:
    if not parts:
        return ""
    if allow_fingerprint and tuple(parts) == (".offgrid-runtime.json",):
        return ""
    for part in parts:
        lowered = part.casefold()
        if lowered in SECRET_NAMES:
            return f"secret-looking file name {part!r}"
        if lowered.startswith(".env"):
            return f"secret-looking file name {part!r}"
        for suffix in SECRET_SUFFIXES:
            if lowered.endswith(suffix):
                return f"secret-looking file name {part!r}"
        if lowered in FORBIDDEN_DIRS:
            return f"forbidden folder {part!r}"
    for part in parts:
        if part.startswith("."):
            return f"hidden file or folder {part!r}"
    return ""


def _zip_date_time(value: Optional[str]) -> Tuple[int, int, int, int, int, int]:
    if value:
        try:
            parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            result = (parsed.year, parsed.month, parsed.day, parsed.hour, parsed.minute, parsed.second)
            if result[0] >= 1980:
                return result
        except ValueError:
            pass
    now = time.gmtime()
    return (max(1980, now.tm_year), now.tm_mon, now.tm_mday, now.tm_hour, now.tm_min, now.tm_sec)


# ---------------------------------------------------------------------------
# Manifest validation
# ---------------------------------------------------------------------------

def _validate_manifest(manifest: Any) -> None:
    if not isinstance(manifest, dict):
        raise FieldPackError("field pack manifest must be an object")
    expected_keys = {
        "schema",
        "generator_version",
        "version",
        "platform",
        "created",
        "app_version",
        "runtime_version",
        "files",
        "totals",
        "excluded",
    }
    if set(manifest) != expected_keys:
        raise FieldPackError("field pack manifest has unknown or missing fields")
    if manifest.get("schema") != SCHEMA:
        raise FieldPackError(f"unsupported field pack schema: {manifest.get('schema')!r}")
    _clean_text(manifest.get("generator_version"), "generator_version", limit=40)
    _clean_text(manifest.get("version"), "version", limit=120)
    platform = _clean_text(manifest.get("platform"), "platform", limit=60)
    if platform != "any" and not PLATFORM_RE.fullmatch(platform):
        raise FieldPackError("platform must look like linux-x64, windows-arm64, or any")
    _clean_text(manifest.get("created"), "created", limit=40)
    _clean_text(manifest.get("app_version"), "app_version", limit=40)
    _clean_text(manifest.get("runtime_version"), "runtime_version", limit=120, allow_empty=True)

    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise FieldPackError("files must be a non-empty list")
    if len(files) > MAX_FILES:
        raise FieldPackError(f"a field pack can hold at most {MAX_FILES} files")
    seen: Dict[str, str] = {}
    paths: List[str] = []
    counts = {"runtime": 0, "model": 0, "library": 0}
    total_bytes = 0
    for index, raw in enumerate(files):
        label = f"files[{index}]"
        if not isinstance(raw, dict):
            raise FieldPackError(f"{label} must be an object")
        if set(raw) != {"path", "kind", "size", "sha256", "executable", "required"}:
            raise FieldPackError(f"{label} has unknown or missing fields")
        path = _relative_path(raw.get("path"), f"{label}.path")
        if path == MANIFEST_NAME:
            raise FieldPackError("the manifest must not list itself")
        key = path.casefold()
        if key in seen:
            raise FieldPackError(
                f"case-folded path collision between {seen[key]!r} and {path!r}"
            )
        seen[key] = path
        kind = _classify_path(path, f"{label}.path")
        if raw.get("kind") != kind:
            raise FieldPackError(f"{label}.kind does not match its path: {raw.get('kind')!r}")
        if path != RUNTIME_PREFIX + ".offgrid-runtime.json":
            reason = _secret_reason(PurePosixPath(path).parts)
            if reason:
                raise FieldPackError(f"{label}.path is not allowed: {reason}")
        size = raw.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise FieldPackError(f"{label}.size must be a non-negative whole number")
        digest = raw.get("sha256")
        if not isinstance(digest, str) or not HASH_RE.fullmatch(digest):
            raise FieldPackError(f"{label}.sha256 must be a lowercase SHA-256")
        if not isinstance(raw.get("executable"), bool):
            raise FieldPackError(f"{label}.executable must be true or false")
        if raw.get("required") is not True:
            raise FieldPackError(f"{label}.required must be true")
        if kind in counts:
            counts[kind] += 1
        total_bytes += size
        paths.append(path)
    if counts["runtime"] and not any(
        item.startswith(RUNTIME_PREFIX)
        and PurePosixPath(item).name.lower() in ("llama-server", "llama-server.exe")
        for item in paths
    ):
        raise FieldPackError("a runtime pack must include the llama-server binary")
    if paths != sorted(paths):
        raise FieldPackError("files must be sorted by path")

    totals = manifest.get("totals")
    if not isinstance(totals, dict) or set(totals) != {
        "files",
        "bytes",
        "runtime",
        "models",
        "library",
    }:
        raise FieldPackError("totals must contain files, bytes, runtime, models, and library")
    wanted = {
        "files": len(files),
        "bytes": total_bytes,
        "runtime": counts["runtime"],
        "models": counts["model"],
        "library": counts["library"],
    }
    for key, value in wanted.items():
        actual = totals.get(key)
        if isinstance(actual, bool) or not isinstance(actual, int) or actual != value:
            raise FieldPackError(f"totals.{key} is {actual!r}, expected {value}")

    excluded = manifest.get("excluded")
    if not isinstance(excluded, list) or any(not isinstance(item, str) or not item for item in excluded):
        raise FieldPackError("excluded must be a list of non-empty strings")
    if len(set(excluded)) != len(excluded):
        raise FieldPackError("excluded entries must be unique")


def _manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(dict(manifest), ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _parse_manifest_bytes(data: bytes) -> Dict[str, Any]:
    if len(data) > MAX_MANIFEST_BYTES:
        raise FieldPackError(f"{MANIFEST_NAME} is too large")
    try:
        decoded = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FieldPackError(f"invalid {MANIFEST_NAME}: {exc}") from exc
    if not isinstance(decoded, dict):
        raise FieldPackError(f"{MANIFEST_NAME} must contain an object")
    _validate_manifest(decoded)
    return decoded


# ---------------------------------------------------------------------------
# Signing helpers
# ---------------------------------------------------------------------------

def _signing_seed(signing_key: Any) -> bytes:
    if signing_key is None:
        raise FieldPackError("a signing key is required")
    if isinstance(signing_key, (bytes, bytearray)):
        seed = bytes(signing_key)
    elif isinstance(signing_key, (str, os.PathLike)):
        try:
            seed = release.read_signing_seed(Path(signing_key))
        except release.ReleaseError as exc:
            raise FieldPackError(f"could not read signing key: {exc}") from None
    else:
        raise FieldPackError(
            "signing key must be a 32-byte Ed25519 seed or a key file path"
        )
    if len(seed) != 32:
        raise FieldPackError("an Ed25519 signing key must be a 32-byte seed")
    return seed


def _key_material(seed: bytes) -> Tuple[str, str]:
    try:
        public = _ed25519.public_key(seed)
    except ValueError as exc:
        raise FieldPackError(f"invalid Ed25519 signing key: {exc}") from None
    key_id = release.key_id_for_public_key(public)
    return key_id, public.hex()


def _trusted_public_keys(
    trusted_keys: Optional[Mapping[str, Any]] = None,
    *,
    signing_seed: Optional[bytes] = None,
) -> Dict[str, bytes]:
    """Merge trusted public keys over the pinned release keys.

    Passing ``trusted_keys`` only adds or overrides individual key IDs; it
    never removes the pinned keys.  Supplying a signing seed for an operation
    also trusts the matching public key for that operation's own verification.
    """
    sources: List[Mapping[str, Any]] = [PINNED_PUBLIC_KEYS]
    if trusted_keys is not None:
        if not isinstance(trusted_keys, Mapping):
            raise FieldPackError(
                "trusted_keys must be a mapping of key id to public key"
            )
        sources.append(trusted_keys)
    keys: Dict[str, bytes] = {}
    for source in sources:
        for raw_id, raw_key in source.items():
            key_id = str(raw_id)
            if not KEY_ID_RE.fullmatch(key_id):
                raise FieldPackError(f"invalid trusted key id: {key_id!r}")
            try:
                if isinstance(raw_key, (bytes, bytearray)) and len(raw_key) == 32:
                    public = bytes(raw_key)
                else:
                    public = release.public_key_bytes(raw_key)
            except release.ReleaseError as exc:
                raise FieldPackError(
                    f"invalid trusted key {key_id!r}: {exc}"
                ) from None
            if release.key_id_for_public_key(public) != key_id:
                raise FieldPackError(
                    f"trusted key id {key_id!r} does not match its public key"
                )
            keys[key_id] = public
    if signing_seed is not None:
        key_id, public_hex = _key_material(signing_seed)
        keys[key_id] = bytes.fromhex(public_hex)
    return keys


def key_id_for_signing_key(signing_key: Any) -> str:
    """Return the public key ID for a signing seed or key file."""
    key_id, _public_hex = _key_material(_signing_seed(signing_key))
    return key_id


def signing_key_info(signing_key: Any) -> Dict[str, str]:
    """Return the public key details for a seed or key file, never the seed."""
    key_id, public_hex = _key_material(_signing_seed(signing_key))
    return {
        "algorithm": SIGNATURE_ALGORITHM,
        "key_id": key_id,
        "public_key": public_hex,
        "trusted_key": f"{key_id}={public_hex}",
    }


def generate_signing_key(path: Path, *, force: bool = False) -> SigningKeyResult:
    """Generate a new Ed25519 field-pack signing key file.

    The file holds exactly 64 lowercase hexadecimal characters (the 32-byte
    seed) and is written atomically with owner-only permissions where the
    system supports them.  An existing file is refused unless ``force=True``.
    The returned result never contains the private seed.
    """
    target = Path(path).expanduser()
    if is_link_like(target):
        raise FieldPackError(
            f"signing key path must not be a symbolic link: {target}"
        )
    if target.exists() and target.is_dir():
        raise FieldPackError(f"signing key path is a folder: {target}")
    if target.exists() and not force:
        raise FieldPackError(
            f"signing key already exists: {target}; pass force=True to replace it"
        )
    parent = target.parent
    if is_link_like(parent):
        raise FieldPackError(
            f"signing key folder must not be a symbolic link: {parent}"
        )
    if parent.exists() and not parent.is_dir():
        raise FieldPackError(f"signing key folder is not a folder: {parent}")
    if not parent.exists():
        try:
            ensure_private_dir(parent)
        except OSError as exc:
            raise FieldPackError(
                f"could not create the signing key folder: {exc}"
            ) from None
    seed = os.urandom(32)
    key_id, public_hex = _key_material(seed)
    data = (seed.hex() + "\n").encode("ascii")
    temporary = ""
    descriptor = -1
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(parent)
        )
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        harden_file(Path(temporary), 0o600)
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        if not force and (target.exists() or is_link_like(target)):
            raise FieldPackError(
                f"signing key already exists: {target}; pass force=True to replace it"
            )
        if is_link_like(target):
            raise FieldPackError(
                f"signing key path must not be a symbolic link: {target}"
            )
        os.replace(temporary, target)
        temporary = ""
        harden_file(target, 0o600)
        if os.name == "nt":
            try:
                from .private import tighten_windows_acl

                tighten_windows_acl(target)
            except Exception:  # noqa: BLE001 - best effort on unsupported systems
                pass
    except FieldPackError:
        raise
    except OSError as exc:
        raise FieldPackError(f"could not write signing key {target}: {exc}") from None
    finally:
        if descriptor >= 0:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temporary:
            try:
                Path(temporary).unlink()
            except OSError:
                pass
    return SigningKeyResult(
        path=target, key_id=key_id, public_key=public_hex, created=True
    )


def _signature_bytes(seed: bytes, manifest_data: bytes) -> bytes:
    key_id, _public_hex = _key_material(seed)
    try:
        signature = _ed25519.sign(seed, SIGNATURE_DOMAIN + manifest_data)
    except (TypeError, ValueError) as exc:
        raise FieldPackError(f"could not sign field pack: {exc}") from None
    payload = {
        "schema": SIGNATURE_SCHEMA,
        "algorithm": SIGNATURE_ALGORITHM,
        "key_id": key_id,
        "manifest_sha256": hashlib.sha256(manifest_data).hexdigest(),
        "signature": signature.hex(),
    }
    return (
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    ).encode("ascii")


def _parse_signature_bytes(data: bytes) -> Dict[str, Any]:
    if not data or len(data) > MAX_SIGNATURE_BYTES:
        raise FieldPackError(
            f"invalid field-pack signature: {SIGNATURE_NAME} is empty or too large"
        )
    try:
        decoded = json.loads(data.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FieldPackError(f"invalid field-pack signature: {exc}") from None
    if not isinstance(decoded, dict):
        raise FieldPackError("invalid field-pack signature: expected an object")
    expected = {
        "schema",
        "algorithm",
        "key_id",
        "manifest_sha256",
        "signature",
    }
    if set(decoded) != expected:
        raise FieldPackError(
            "invalid field-pack signature: unknown or missing fields"
        )
    if decoded.get("schema") != SIGNATURE_SCHEMA:
        raise FieldPackError(
            f"invalid field-pack signature schema: {decoded.get('schema')!r}"
        )
    if decoded.get("algorithm") != SIGNATURE_ALGORITHM:
        raise FieldPackError(
            f"unsupported field-pack signature algorithm: {decoded.get('algorithm')!r}"
        )
    key_id = decoded.get("key_id")
    if not isinstance(key_id, str) or not KEY_ID_RE.fullmatch(key_id):
        raise FieldPackError("invalid field-pack signature: bad key_id")
    digest = decoded.get("manifest_sha256")
    if not isinstance(digest, str) or not HASH_RE.fullmatch(digest):
        raise FieldPackError("invalid field-pack signature: bad manifest_sha256")
    signature = decoded.get("signature")
    if not isinstance(signature, str) or not SIGNATURE_RE.fullmatch(signature):
        raise FieldPackError("invalid field-pack signature: bad signature value")
    return decoded


def _evaluate_signature(
    manifest_data: bytes,
    signature_data: Optional[bytes],
    trusted_keys: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    status: Dict[str, Any] = {
        "signed": False,
        "key_id": "",
        "verified": False,
        "signature_status": "unsigned",
        "error": "",
        "manifest_sha256": hashlib.sha256(manifest_data).hexdigest(),
    }
    if signature_data is None:
        return status
    status["signed"] = True
    try:
        payload = _parse_signature_bytes(signature_data)
        status["key_id"] = str(payload["key_id"])
        if payload["manifest_sha256"] != status["manifest_sha256"]:
            raise FieldPackError(
                "field-pack signature does not match the manifest"
            )
        keys = _trusted_public_keys(trusted_keys)
        key_id = str(payload["key_id"])
        if key_id not in keys:
            raise FieldPackError(
                f"field-pack signature key is not trusted: {key_id}"
            )
        try:
            signature = bytes.fromhex(str(payload["signature"]))
        except ValueError:
            signature = b""
        if not _ed25519.verify(
            keys[key_id], SIGNATURE_DOMAIN + manifest_data, signature
        ):
            raise FieldPackError(
                "field-pack signature mismatch; the manifest or signature was modified"
            )
        status["verified"] = True
        status["signature_status"] = "trusted"
    except FieldPackError as exc:
        message = str(exc)
        status["error"] = message
        status["signature_status"] = (
            "untrusted" if "not trusted" in message else "invalid"
        )
    return status


def _signature_status_fields(
    status: Mapping[str, Any], *, required: bool = False
) -> Dict[str, Any]:
    """Build the shared JSON-ready signature trust fields for a report."""
    signed = bool(status.get("signed"))
    verified = bool(status.get("verified"))
    error = str(status.get("error") or "")
    signature_status = str(status.get("signature_status") or "").strip()
    if signature_status not in SIGNATURE_STATUSES:
        if verified and signed:
            signature_status = "trusted"
        elif error:
            signature_status = "untrusted" if "not trusted" in error else "invalid"
        elif signed:
            signature_status = "invalid"
        else:
            signature_status = "unsigned"
    return {
        "signed": signed,
        "signature_key_id": str(status.get("key_id") or ""),
        "signature_verified": verified,
        "signature_status": signature_status,
        "signature_trusted": bool(signed and verified and signature_status == "trusted"),
        "signature_required": bool(required),
        "signature_error": error,
    }


def _report_signature_fields(
    report: PackReport, *, required: bool = False
) -> Dict[str, Any]:
    return _signature_status_fields(
        {
            "signed": report.signed,
            "key_id": report.signature_key_id,
            "verified": report.signature_verified,
            "signature_status": report.signature_status,
            "error": report.signature_error,
        },
        required=required,
    )


def _check_signature_status(
    status: Mapping[str, Any], *, require_signature: bool
) -> None:
    if status.get("error"):
        raise FieldPackError(str(status["error"]))
    if status.get("signed") and not status.get("verified"):
        raise FieldPackError(
            str(status.get("error") or "field-pack signature could not be verified")
        )
    if require_signature and not status.get("signed"):
        raise FieldPackError(
            "field pack is not signed (a signature is required)"
        )


def _make_manifest(
    *,
    version: str,
    platform: str,
    created: str,
    app_version: str,
    runtime_version: str,
    files: List[Dict[str, Any]],
) -> Dict[str, Any]:
    files = sorted(files, key=lambda entry: entry["path"])
    counts = {"runtime": 0, "model": 0, "library": 0}
    for entry in files:
        kind = entry["kind"]
        if kind in counts:
            counts[kind] += 1
    manifest: Dict[str, Any] = {
        "schema": SCHEMA,
        "generator_version": __version__,
        "version": version,
        "platform": platform,
        "created": created,
        "app_version": app_version,
        "runtime_version": runtime_version,
        "files": files,
        "totals": {
            "files": len(files),
            "bytes": sum(int(entry["size"]) for entry in files),
            "runtime": counts["runtime"],
            "models": counts["model"],
            "library": counts["library"],
        },
        "excluded": list(EXCLUDED_PATTERNS),
    }
    _validate_manifest(manifest)
    return manifest


# ---------------------------------------------------------------------------
# Source discovery
# ---------------------------------------------------------------------------

def _source_tree(
    root: Path,
    label: str,
    *,
    allow_fingerprint: bool = False,
) -> List[Tuple[str, Path]]:
    """Return ``(relative POSIX path, absolute path)`` for regular files."""
    if is_link_like(root):
        raise FieldPackError(f"{label} must not be a symbolic link: {root}")
    if not root.is_dir():
        raise FieldPackError(f"{label} was not found: {root}")
    root_abs = root.resolve()
    found: List[Tuple[str, Path]] = []
    for directory, dirnames, filenames in os.walk(root_abs, followlinks=False):
        current = Path(directory)
        kept: List[str] = []
        for name in sorted(dirnames):
            candidate = current / name
            if is_link_like(candidate):
                raise FieldPackError(f"symbolic links are not allowed in {label}: {name}")
            if name in SKIP_DIR_NAMES:
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            if name.casefold() in SKIP_FILE_NAMES:
                continue
            candidate = current / name
            if is_link_like(candidate):
                raise FieldPackError(f"symbolic links are not allowed in {label}: {name}")
            if not candidate.is_file():
                raise FieldPackError(f"special files are not allowed in {label}: {name}")
            relative = candidate.relative_to(root_abs)
            reason = _secret_reason(relative.parts, allow_fingerprint=allow_fingerprint)
            if reason:
                raise FieldPackError(f"refusing {label} file {relative.as_posix()!r}: {reason}")
            found.append((relative.as_posix(), candidate))
    return sorted(found)


def _resolve_source_selection(root: Path, value: Any, label: str) -> Tuple[str, Path]:
    if not isinstance(value, (str, os.PathLike)):
        raise FieldPackError(f"{label} must be a file name or path")
    root_abs = root.resolve()
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = root_abs / candidate
    try:
        resolved = candidate.resolve(strict=True)
    except OSError:
        raise FieldPackError(f"{label} was not found: {value}") from None
    try:
        relative = resolved.relative_to(root_abs)
    except ValueError:
        raise FieldPackError(f"{label} must stay inside {root}: {value}") from None
    current = root_abs
    for part in relative.parts:
        current = current / part
        if is_link_like(current):
            raise FieldPackError(f"symbolic links are not allowed in {label}: {relative.as_posix()}")
    if not resolved.exists():
        raise FieldPackError(f"{label} was not found: {value}")
    return relative.as_posix(), resolved


def _plan_add(
    plan: List[Dict[str, Any]],
    seen: Dict[str, str],
    *,
    pack_path: str,
    kind: str,
    source: Optional[Path] = None,
    content: Optional[bytes] = None,
    executable: bool = False,
) -> None:
    pack_path = _relative_path(pack_path, "pack path")
    actual_kind = _classify_path(pack_path, "pack path")
    if actual_kind != kind:
        raise FieldPackError(f"pack path {pack_path!r} does not match kind {kind!r}")
    key = pack_path.casefold()
    if key in seen:
        if seen[key] == pack_path and source is None and content is None:
            return
        raise FieldPackError(f"duplicate pack path: {pack_path!r}")
    seen[key] = pack_path
    if source is None and content is None:
        raise FieldPackError(f"pack item {pack_path!r} has no content")
    if len(plan) >= MAX_FILES:
        raise FieldPackError(f"a field pack can hold at most {MAX_FILES} files")
    plan.append(
        {
            "path": pack_path,
            "kind": kind,
            "source": source,
            "content": content,
            "executable": bool(executable),
        }
    )


def _default_readme(
    *,
    version: str,
    platform: str,
    created: str,
    runtime_version: str,
    plan: Sequence[Mapping[str, Any]],
) -> str:
    models = [item for item in plan if item["kind"] == "model"]
    library = [item for item in plan if item["kind"] == "library"]
    runtime = [item for item in plan if item["kind"] == "runtime"]
    lines = [
        "OffGrid USB field pack",
        "======================",
        "",
        f"Version: {version}",
        f"Platform: {platform}",
        f"Created: {created}",
        f"App version: {__version__}",
        f"Engine: llama.cpp {runtime_version}" if runtime_version else "Engine: llama.cpp (not included)",
        f"Runtime files: {len(runtime)}",
        "",
        f"Models ({len(models)}):",
    ]
    if models:
        for item in models:
            source = item.get("source")
            if source is not None:
                try:
                    size = source.stat().st_size
                except OSError:
                    size = 0
                lines.append(f"  - {item['path']} ({_human_size(size)})")
            elif item.get("size") is not None:
                lines.append(f"  - {item['path']} ({_human_size(int(item['size']))})")
            else:
                lines.append(f"  - {item['path']}")
    else:
        lines.append("  (none included)")
    lines.extend(["", f"Library files ({len(library)}):"])
    if library:
        for item in library:
            lines.append(f"  - {item['path']}")
    else:
        lines.append("  (none included)")
    lines.extend(
        [
            "",
            "Built-in lessons ship inside the OffGrid app and are not in this pack.",
            "Field-pack.json lists every file with its size and SHA-256.",
            "Verify the pack before install. Installation keeps .offgrid state and",
            "other workspace files untouched, and puts the old version back on failure.",
            "The pack contains no .offgrid state, keys, tokens, or account files.",
            "",
        ]
    )
    return "\n".join(lines)


def _build_plan(
    source_root: Path,
    *,
    workspace: Optional[Path],
    library_root: Optional[Path],
    library_dir: Optional[str],
    include_runtime: bool,
    models: Any,
    library_files: Any,
    include_readme: bool,
    readme: Optional[str],
    runtime_version: str,
) -> List[Dict[str, Any]]:
    plan: List[Dict[str, Any]] = []
    seen: Dict[str, str] = {}

    if include_runtime:
        runtime_root = source_root / "runtime" / "llama"
        runtime_files = _source_tree(runtime_root, "runtime", allow_fingerprint=True)
        if not runtime_files:
            raise FieldPackError(f"no llama.cpp runtime files were found in {runtime_root}")
        if not any(
            PurePosixPath(rel).name.lower() in ("llama-server", "llama-server.exe")
            for rel, _path in runtime_files
        ):
            raise FieldPackError(f"no llama-server binary was found in {runtime_root}")
        for relative, path in runtime_files:
            try:
                mode = path.stat().st_mode
            except OSError as exc:
                raise FieldPackError(f"could not read runtime file {relative}: {exc}") from None
            name = PurePosixPath(relative).name.lower()
            executable = bool(mode & 0o111) or name.startswith("llama-server")
            _plan_add(
                plan,
                seen,
                pack_path=RUNTIME_PREFIX + relative,
                kind="runtime",
                source=path,
                executable=executable,
            )

    models_root = source_root / "models"
    selected_models = _as_items(models, "models")
    if selected_models:
        if is_link_like(models_root) or not models_root.is_dir():
            raise FieldPackError(f"model folder was not found: {models_root}")
        catalog: Dict[str, Any] = {}
        try:
            from .fullbundle import MODELS

            catalog = MODELS if isinstance(MODELS, dict) else {}
        except Exception:
            catalog = {}
        model_paths: List[Tuple[str, Path]] = []
        for raw in selected_models:
            if not isinstance(raw, (str, os.PathLike)):
                raise FieldPackError("each model must be a file name or path")
            text = os.fspath(raw)
            relative = ""
            resolved: Optional[Path] = None
            choice = catalog.get(text)
            if isinstance(choice, dict) and choice.get("file"):
                candidate = models_root / str(choice["file"])
                if candidate.is_file() and not is_link_like(candidate):
                    relative = PurePosixPath(str(choice["file"])).as_posix()
                    resolved = candidate.resolve()
            if resolved is None:
                relative, resolved = _resolve_source_selection(models_root, raw, "model")
            if not resolved.is_file():
                raise FieldPackError(f"model must be a file: {raw}")
            relative = _relative_path(relative, "model path")
            if not relative.lower().endswith(".gguf"):
                raise FieldPackError(f"model must be a .gguf file: {raw}")
            reason = _secret_reason(PurePosixPath(relative).parts)
            if reason:
                raise FieldPackError(f"refusing model {relative!r}: {reason}")
            model_paths.append((relative, resolved))
        for relative, resolved in sorted(model_paths):
            _plan_add(
                plan,
                seen,
                pack_path=MODELS_PREFIX + relative,
                kind="model",
                source=resolved,
                executable=False,
            )
    elif models_root.is_dir() and not is_link_like(models_root):
        # No explicit models chosen: include every model file present in models/.
        if models is None:
            for relative, path in _source_tree(models_root, "models"):
                if not relative.lower().endswith(".gguf"):
                    continue
                _plan_add(
                    plan,
                    seen,
                    pack_path=MODELS_PREFIX + relative,
                    kind="model",
                    source=path,
                    executable=False,
                )

    selected_library = _as_items(library_files, "library_files")
    if selected_library:
        if library_root is None:
            base = Path(workspace).expanduser() if workspace is not None else source_root
            dir_name = library_dir or DEFAULT_LIBRARY_DIR
            library_root = base / dir_name
        library_root = Path(library_root).expanduser()
        if is_link_like(library_root):
            raise FieldPackError(f"library folder must not be a symbolic link: {library_root}")
        if not library_root.is_dir():
            raise FieldPackError(f"library folder was not found: {library_root}")
        library_root_abs = library_root.resolve()
        selected_items: Dict[str, Tuple[str, Path]] = {}
        for raw in selected_library:
            if not isinstance(raw, (str, os.PathLike)):
                raise FieldPackError("each library item must be a file or folder")
            relative, resolved = _resolve_source_selection(library_root_abs, raw, "library item")
            if resolved.is_dir():
                for inner_relative, inner_path in _source_tree(resolved, "library"):
                    full_relative = (PurePosixPath(relative) / inner_relative).as_posix()
                    key = full_relative.casefold()
                    if key in selected_items and selected_items[key][1] != inner_path:
                        raise FieldPackError(f"duplicate library item: {full_relative!r}")
                    selected_items[key] = (full_relative, inner_path)
            elif resolved.is_file():
                key = relative.casefold()
                if key in selected_items and selected_items[key][1] != resolved:
                    raise FieldPackError(f"duplicate library item: {relative!r}")
                selected_items[key] = (relative, resolved)
            else:
                raise FieldPackError(f"library item is not a file or folder: {raw}")
        for key in sorted(selected_items):
            relative, path = selected_items[key]
            reason = _secret_reason(PurePosixPath(relative).parts)
            if reason:
                raise FieldPackError(f"refusing library file {relative!r}: {reason}")
            _plan_add(
                plan,
                seen,
                pack_path=LIBRARY_PREFIX + relative,
                kind="library",
                source=path,
                executable=False,
            )

    if include_readme:
        if readme is not None and not isinstance(readme, str):
            raise FieldPackError("readme must be text")
        if readme is not None and any(ord(ch) < 32 and ch not in "\n\r\t" for ch in readme):
            raise FieldPackError("readme must not contain control characters")
        if readme is not None and len(readme.encode("utf-8")) > 256 * 1024:
            raise FieldPackError("readme is too long (maximum 256 KB)")
        text = readme if readme is not None else _default_readme(
            version="",
            platform="",
            created="",
            runtime_version=runtime_version,
            plan=plan,
        )
        # Fill placeholders once the metadata is known in build_pack.  A custom
        # readme is used exactly as supplied.
        if readme is None:
            plan.append(
                {
                    "path": README_NAME,
                    "kind": "document",
                    "source": None,
                    "content": text.encode("utf-8"),
                    "executable": False,
                    "_readme_template": True,
                }
            )
        else:
            _plan_add(
                plan,
                seen,
                pack_path=README_NAME,
                kind="document",
                content=text.encode("utf-8"),
                executable=False,
            )

    if not any(item["kind"] in ("runtime", "model", "library") for item in plan):
        raise FieldPackError("a field pack needs at least one runtime, model, or library file")
    return plan


def _finalize_plan(plan: List[Dict[str, Any]], *, version: str, platform: str, created: str, runtime_version: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in plan:
        if item.get("_readme_template"):
            text = _default_readme(
                version=version,
                platform=platform,
                created=created,
                runtime_version=runtime_version,
                plan=[entry for entry in plan if entry["kind"] != "document"],
            )
            item = {
                "path": README_NAME,
                "kind": "document",
                "source": None,
                "content": text.encode("utf-8"),
                "executable": False,
            }
        out.append(item)
    out.sort(key=lambda entry: entry["path"])
    return out


def build_pack(
    source_root: Path,
    output: Path,
    *,
    version: Optional[str] = None,
    platform: Optional[str] = None,
    created: Optional[str] = None,
    workspace: Optional[Path] = None,
    library_root: Optional[Path] = None,
    library_dir: Optional[str] = None,
    include_runtime: bool = True,
    models: Any = None,
    library_files: Any = None,
    include_readme: bool = True,
    readme: Optional[str] = None,
    force: bool = False,
    signing_key: Any = None,
) -> PackBuildResult:
    """Build a verified field pack directory or zip.

    ``source_root`` is the OffGrid app folder with ``runtime/llama`` and
    ``models``.  ``workspace`` (default ``source_root``) holds the library
    folder.  ``models`` defaults to every ``.gguf`` under ``models/``; pass an
    empty list plus ``include_runtime=False`` for a library-only pack.
    ``signing_key`` is an optional 32-byte Ed25519 seed or a key file path;
    when given, the pack gets a detached ``field-pack.json.sig`` signature.
    """
    source_root = Path(source_root).expanduser()
    if is_link_like(source_root):
        raise FieldPackError(f"source folder must not be a symbolic link: {source_root}")
    if not source_root.is_dir():
        raise FieldPackError(f"source folder was not found: {source_root}")
    if workspace is not None:
        workspace = Path(workspace).expanduser()
    if library_root is not None:
        library_root = Path(library_root).expanduser()
    if library_dir is not None:
        library_dir = _clean_text(library_dir, "library_dir", limit=120)
        if Path(library_dir).is_absolute() or ".." in PurePosixPath(library_dir.replace("\\", "/")).parts:
            raise FieldPackError("library_dir must be a relative folder name")

    version_value = _clean_text(version if version is not None else __version__, "version", limit=120)
    platform_value = _clean_text(platform if platform is not None else _platform_tag(), "platform", limit=60)
    if platform_value != "any" and not PLATFORM_RE.fullmatch(platform_value):
        raise FieldPackError("platform must look like linux-x64, windows-arm64, or any")
    created_value = _clean_text(created if created is not None else _now_iso(), "created", limit=40)
    runtime_version = _runtime_version(source_root)
    signing_seed = _signing_seed(signing_key) if signing_key is not None else None
    signature_key_id = _key_material(signing_seed)[0] if signing_seed is not None else ""

    plan = _build_plan(
        source_root,
        workspace=workspace,
        library_root=library_root,
        library_dir=library_dir,
        include_runtime=bool(include_runtime),
        models=models,
        library_files=library_files,
        include_readme=bool(include_readme),
        readme=readme,
        runtime_version=runtime_version,
    )
    plan = _finalize_plan(
        plan,
        version=version_value,
        platform=platform_value,
        created=created_value,
        runtime_version=runtime_version,
    )

    output = Path(output).expanduser()
    is_zip = output.suffix.lower() == ".zip"
    if is_link_like(output):
        raise FieldPackError(f"output must not be a symbolic link: {output}")
    if output.exists():
        if not force:
            raise FieldPackError(f"output already exists: {output}")
        if is_zip and not output.is_file():
            raise FieldPackError(f"output is not a file: {output}")
        if not is_zip and not output.is_dir():
            raise FieldPackError(f"output is not a folder: {output}")
    try:
        ensure_private_dir(output.parent)
    except OSError as exc:
        raise FieldPackError(f"could not create output folder {output.parent}: {exc}") from None

    zip_time = _zip_date_time(created_value)

    if is_zip:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{output.name}.", suffix=".tmp", dir=str(output.parent)
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        written: List[Dict[str, Any]] = []
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for item in plan:
                    path = str(item["path"])
                    source = item.get("source")
                    content = item.get("content")
                    executable = bool(item.get("executable"))
                    small = content is not None
                    info = zipfile.ZipInfo(path, date_time=zip_time)
                    info.compress_type = zipfile.ZIP_STORED
                    info.external_attr = ((0o700 if executable else 0o600) & 0xFFFF) << 16
                    digest = hashlib.sha256()
                    size = 0
                    force64 = False
                    if source is not None:
                        try:
                            force64 = source.stat().st_size >= 0x80000000
                        except OSError as exc:
                            raise FieldPackError(f"could not read {path}: {exc}") from None
                    with archive.open(info, "w", force_zip64=force64) as target:
                        if source is not None:
                            try:
                                with source.open("rb") as handle:
                                    for chunk in iter(lambda: handle.read(CHUNK), b""):
                                        digest.update(chunk)
                                        target.write(chunk)
                                        size += len(chunk)
                            except OSError as exc:
                                raise FieldPackError(f"could not read {path}: {exc}") from None
                        else:
                            data = content or b""
                            digest.update(data)
                            target.write(data)
                            size = len(data)
                    written.append(
                        {
                            "path": path,
                            "kind": item["kind"],
                            "size": size,
                            "sha256": digest.hexdigest(),
                            "executable": executable,
                            "required": True,
                        }
                    )
                manifest = _make_manifest(
                    version=version_value,
                    platform=platform_value,
                    created=created_value,
                    app_version=__version__,
                    runtime_version=runtime_version,
                    files=written,
                )
                manifest_bytes = _manifest_bytes(manifest)
                manifest_info = zipfile.ZipInfo(MANIFEST_NAME, date_time=zip_time)
                manifest_info.compress_type = zipfile.ZIP_STORED
                manifest_info.external_attr = (0o600 & 0xFFFF) << 16
                archive.writestr(manifest_info, manifest_bytes)
                if signing_seed is not None:
                    signature_info = zipfile.ZipInfo(
                        SIGNATURE_NAME, date_time=zip_time
                    )
                    signature_info.compress_type = zipfile.ZIP_STORED
                    signature_info.external_attr = (0o600 & 0xFFFF) << 16
                    archive.writestr(
                        signature_info,
                        _signature_bytes(signing_seed, manifest_bytes),
                    )
            _fsync_file(temporary)
            if output.exists() and force:
                if output.is_dir():
                    raise FieldPackError(f"output is not a file: {output}")
            os.replace(temporary, output)
        except BaseException:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise
        return PackBuildResult(
            output=output,
            manifest=manifest,
            files=manifest["totals"]["files"],
            bytes=manifest["totals"]["bytes"],
            zip=True,
            signed=signing_seed is not None,
            signature_key_id=signature_key_id,
        )

    temporary_dir = Path(
        tempfile.mkdtemp(prefix=f".{output.name}.", suffix=".tmp", dir=str(output.parent))
    )
    written = []
    try:
        for item in plan:
            path = str(item["path"])
            source = item.get("source")
            content = item.get("content")
            executable = bool(item.get("executable"))
            destination = temporary_dir.joinpath(*PurePosixPath(path).parts)
            ensure_private_dir(destination.parent)
            digest = hashlib.sha256()
            size = 0
            try:
                with destination.open("wb") as target:
                    if source is not None:
                        with source.open("rb") as handle:
                            for chunk in iter(lambda: handle.read(CHUNK), b""):
                                digest.update(chunk)
                                target.write(chunk)
                                size += len(chunk)
                    else:
                        data = content or b""
                        digest.update(data)
                        target.write(data)
                        size = len(data)
            except OSError as exc:
                raise FieldPackError(f"could not write {path}: {exc}") from None
            try:
                os.chmod(destination, 0o700 if executable else 0o600)
            except OSError:
                pass
            harden_file(destination, 0o700 if executable else 0o600)
            written.append(
                {
                    "path": path,
                    "kind": item["kind"],
                    "size": size,
                    "sha256": digest.hexdigest(),
                    "executable": executable,
                    "required": True,
                }
            )
        manifest = _make_manifest(
            version=version_value,
            platform=platform_value,
            created=created_value,
            app_version=__version__,
            runtime_version=runtime_version,
            files=written,
        )
        manifest_bytes = _manifest_bytes(manifest)
        _atomic_write_bytes(temporary_dir / MANIFEST_NAME, manifest_bytes)
        if signing_seed is not None:
            _atomic_write_bytes(
                temporary_dir / SIGNATURE_NAME,
                _signature_bytes(signing_seed, manifest_bytes),
            )
        old_name = ""
        if output.exists() and force:
            old_path = output.parent / f".{output.name}.old.{uuid.uuid4().hex}"
            os.replace(output, old_path)
            old_name = str(old_path)
        try:
            os.replace(temporary_dir, output)
        except BaseException:
            if old_name and Path(old_name).exists() and not output.exists():
                try:
                    os.replace(old_name, output)
                except OSError:
                    pass
            raise
        if old_name:
            shutil.rmtree(old_name, ignore_errors=True)
    except BaseException:
        shutil.rmtree(temporary_dir, ignore_errors=True)
        raise
    return PackBuildResult(
        output=output,
        manifest=manifest,
        files=manifest["totals"]["files"],
        bytes=manifest["totals"]["bytes"],
        zip=False,
        signed=signing_seed is not None,
        signature_key_id=signature_key_id,
    )


# ---------------------------------------------------------------------------
# Verification and description
# ---------------------------------------------------------------------------

def _safe_zip_rel(name: str) -> str:
    if not name or "\x00" in name or "\\" in name:
        raise FieldPackError(f"unsafe zip member name: {name!r}")
    return _relative_path(name, "zip member")


def _check_zip_members(archive: zipfile.ZipFile) -> Tuple[Dict[str, zipfile.ZipInfo], Dict[str, zipfile.ZipInfo], List[str]]:
    files: Dict[str, zipfile.ZipInfo] = {}
    dirs: Dict[str, zipfile.ZipInfo] = {}
    seen: Dict[str, str] = {}
    for info in archive.infolist():
        raw_name = info.orig_filename or info.filename
        if not raw_name:
            raise FieldPackError("zip member has an empty name")
        if info.flag_bits & 0x1:
            raise FieldPackError(f"encrypted zip member is not allowed: {raw_name}")
        clean = raw_name[:-1] if raw_name.endswith("/") else raw_name
        if not clean:
            raise FieldPackError(f"unsafe zip member name: {raw_name!r}")
        relative = _safe_zip_rel(clean)
        key = relative.casefold()
        if key in seen:
            raise FieldPackError(f"duplicate zip member: {raw_name!r}")
        seen[key] = raw_name
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise FieldPackError(f"special files or symlinks are not allowed in a zip pack: {raw_name}")
        if info.is_dir():
            dirs[relative] = info
        else:
            if file_type == stat.S_IFDIR:
                raise FieldPackError(f"invalid zip member type: {raw_name}")
            files[relative] = info
    return files, dirs, list(seen)


def _read_zip_member_hash(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    limit: Optional[int] = None,
    max_size: Optional[int] = None,
    limit_label: str = MANIFEST_NAME,
) -> Tuple[bytes, str, int]:
    """Hash one zip member without loading large files into memory.

    ``limit`` collects at most that many bytes (used for the manifest); for
    ordinary files leave it ``None`` and pass ``max_size`` to reject growth.
    """
    digest = hashlib.sha256()
    chunks: Optional[List[bytes]] = [] if limit is not None else None
    size = 0
    try:
        with archive.open(info) as handle:
            while True:
                chunk = handle.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if limit is not None and size > limit:
                    raise FieldPackError(f"{limit_label} is too large")
                if max_size is not None and size > max_size:
                    raise FieldPackError(f"zip member is larger than expected: {info.filename}")
                digest.update(chunk)
                if chunks is not None:
                    chunks.append(chunk)
    except FieldPackError:
        raise
    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise FieldPackError(f"could not read {info.filename}: {exc}") from exc
    return (b"".join(chunks) if chunks is not None else b""), digest.hexdigest(), size


def _pack_report(
    pack_path: Path,
    manifest: Mapping[str, Any],
    status: Mapping[str, Any],
    *,
    require_signature: bool = False,
) -> PackReport:
    fields = _signature_status_fields(status, required=require_signature)
    return PackReport(
        path=pack_path,
        manifest=dict(manifest),
        files=manifest["totals"]["files"],
        bytes=manifest["totals"]["bytes"],
        platform=manifest["platform"],
        version=manifest["version"],
        signed=fields["signed"],
        signature_key_id=fields["signature_key_id"],
        signature_verified=fields["signature_verified"],
        signature_status=fields["signature_status"],
        signature_trusted=fields["signature_trusted"],
        signature_required=fields["signature_required"],
        signature_error=fields["signature_error"],
    )


def _verify_zip(
    pack_path: Path,
    platform: Optional[str],
    *,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
    ignore_signature: bool = False,
) -> PackReport:
    try:
        archive = zipfile.ZipFile(pack_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise FieldPackError(f"could not open field pack zip {pack_path}: {exc}") from exc
    with archive:
        members, dirs, _names = _check_zip_members(archive)
        manifest_info = members.get(MANIFEST_NAME)
        if manifest_info is None:
            raise FieldPackError(f"{MANIFEST_NAME} is missing from the root of the zip pack")
        if manifest_info.file_size > MAX_MANIFEST_BYTES:
            raise FieldPackError(f"{MANIFEST_NAME} is too large")
        data, _digest, _size = _read_zip_member_hash(
            archive, manifest_info, limit=MAX_MANIFEST_BYTES
        )
        manifest = _parse_manifest_bytes(data)
        signature_info = members.get(SIGNATURE_NAME)
        signature_data: Optional[bytes] = None
        if signature_info is not None:
            if signature_info.file_size > MAX_SIGNATURE_BYTES:
                raise FieldPackError(f"{SIGNATURE_NAME} is too large")
            signature_data, _sig_digest, _sig_size = _read_zip_member_hash(
                archive,
                signature_info,
                limit=MAX_SIGNATURE_BYTES,
                limit_label=SIGNATURE_NAME,
            )
        if ignore_signature:
            status = _evaluate_signature(data, None, None)
        else:
            status = _evaluate_signature(data, signature_data, trusted_keys)
            _check_signature_status(status, require_signature=require_signature)
        expected = {entry["path"]: entry for entry in manifest["files"]}
        allowed = set(expected) | {MANIFEST_NAME, SIGNATURE_NAME}
        extra_files = sorted(set(members) - allowed)
        if extra_files:
            raise FieldPackError(f"unexpected file: {extra_files[0]}")
        missing = sorted(set(expected) - set(members))
        if missing:
            raise FieldPackError(f"missing file: {missing[0]}")
        for relative, entry in expected.items():
            info = members.get(relative)
            if info is None:
                raise FieldPackError(f"missing file: {relative}")
            if info.file_size != int(entry["size"]):
                raise FieldPackError(
                    f"size mismatch: {relative} expected {entry['size']} got {info.file_size}"
                )
            _content, digest, size = _read_zip_member_hash(
                archive, info, max_size=int(entry["size"])
            )
            if size != int(entry["size"]) or digest != entry["sha256"]:
                raise FieldPackError(f"SHA-256 mismatch: {relative}")
        for directory in dirs:
            prefix = directory + "/"
            if not any(path.startswith(prefix) for path in allowed):
                raise FieldPackError(f"unexpected folder: {directory}")
        if platform is not None and manifest["platform"] not in ("any", platform):
            raise FieldPackError(
                f"this pack is for {manifest['platform']}, not {platform}"
            )
        return _pack_report(
            pack_path, manifest, status, require_signature=require_signature
        )


def _verify_directory(
    pack_path: Path,
    platform: Optional[str],
    *,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
    ignore_signature: bool = False,
) -> PackReport:
    manifest_path = pack_path / MANIFEST_NAME
    if is_link_like(manifest_path):
        raise FieldPackError(f"{MANIFEST_NAME} must not be a symbolic link")
    if not manifest_path.is_file():
        raise FieldPackError(f"{MANIFEST_NAME} is missing from the pack folder")
    signature_path = pack_path / SIGNATURE_NAME
    if is_link_like(signature_path):
        raise FieldPackError(f"{SIGNATURE_NAME} must not be a symbolic link")
    try:
        if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
            raise FieldPackError(f"{MANIFEST_NAME} is too large")
        manifest_data = manifest_path.read_bytes()
        manifest = _parse_manifest_bytes(manifest_data)
        signature_data: Optional[bytes] = None
        if signature_path.exists():
            if not signature_path.is_file():
                raise FieldPackError(f"{SIGNATURE_NAME} must be a regular file")
            if signature_path.stat().st_size > MAX_SIGNATURE_BYTES:
                raise FieldPackError(f"{SIGNATURE_NAME} is too large")
            signature_data = signature_path.read_bytes()
    except FieldPackError:
        raise
    except OSError as exc:
        raise FieldPackError(f"could not read {MANIFEST_NAME}: {exc}") from exc
    if ignore_signature:
        status = _evaluate_signature(manifest_data, None, None)
    else:
        status = _evaluate_signature(manifest_data, signature_data, trusted_keys)
        _check_signature_status(status, require_signature=require_signature)
    expected = {entry["path"]: entry for entry in manifest["files"]}
    allowed = set(expected) | {MANIFEST_NAME, SIGNATURE_NAME}
    actual: Dict[str, Path] = {}
    for directory, dirnames, filenames in os.walk(pack_path, followlinks=False):
        current = Path(directory)
        for name in list(dirnames):
            candidate = current / name
            if is_link_like(candidate):
                raise FieldPackError(
                    f"symbolic links are not allowed in a pack: {candidate.relative_to(pack_path).as_posix()}"
                )
        for name in filenames:
            candidate = current / name
            relative = candidate.relative_to(pack_path).as_posix()
            if is_link_like(candidate):
                raise FieldPackError(f"symbolic links are not allowed in a pack: {relative}")
            try:
                mode = candidate.lstat().st_mode
            except OSError as exc:
                raise FieldPackError(f"could not inspect pack file {relative}: {exc}") from exc
            if not stat.S_ISREG(mode):
                raise FieldPackError(f"special files are not allowed in a pack: {relative}")
            actual[relative] = candidate
    extra = sorted(set(actual) - allowed)
    if extra:
        raise FieldPackError(f"unexpected file: {extra[0]}")
    missing = sorted(set(expected) - set(actual))
    if missing:
        raise FieldPackError(f"missing file: {missing[0]}")
    for relative, entry in expected.items():
        path = actual[relative]
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise FieldPackError(f"could not read pack file {relative}: {exc}") from exc
        if size != int(entry["size"]):
            raise FieldPackError(
                f"size mismatch: {relative} expected {entry['size']} got {size}"
            )
        if _sha256_file(path) != entry["sha256"]:
            raise FieldPackError(f"SHA-256 mismatch: {relative}")
    if platform is not None and manifest["platform"] not in ("any", platform):
        raise FieldPackError(f"this pack is for {manifest['platform']}, not {platform}")
    return _pack_report(
        pack_path, manifest, status, require_signature=require_signature
    )


def verify_pack(
    pack_path: Path,
    *,
    platform: Optional[str] = None,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
    _ignore_signature: bool = False,
) -> PackReport:
    """Verify a pack fully and return its manifest report.

    Raises :class:`FieldPackError` when a file is missing, extra, changed, or
    unsafe, when the platform does not match *platform* (if given), or when a
    signature is present but invalid or signed by an untrusted key.  Unsigned
    packs remain valid unless *require_signature* is true.  ``trusted_keys``
    adds or overrides key IDs over the pinned release keys.
    """
    path = Path(pack_path).expanduser()
    if is_link_like(path):
        raise FieldPackError(f"pack path must not be a symbolic link: {path}")
    if trusted_keys is not None:
        _trusted_public_keys(trusted_keys)
    if path.is_dir():
        return _verify_directory(
            path,
            platform,
            trusted_keys=trusted_keys,
            require_signature=require_signature,
            ignore_signature=_ignore_signature,
        )
    if not path.is_file():
        raise FieldPackError(f"field pack was not found: {path}")
    return _verify_zip(
        path,
        platform,
        trusted_keys=trusted_keys,
        require_signature=require_signature,
        ignore_signature=_ignore_signature,
    )


def _read_manifest_bundle(pack_path: Path) -> Tuple[Dict[str, Any], bytes, Optional[bytes]]:
    path = Path(pack_path).expanduser()
    if is_link_like(path):
        raise FieldPackError(f"pack path must not be a symbolic link: {path}")
    if path.is_dir():
        manifest_path = path / MANIFEST_NAME
        if is_link_like(manifest_path):
            raise FieldPackError(f"{MANIFEST_NAME} must not be a symbolic link")
        if not manifest_path.is_file():
            raise FieldPackError(f"{MANIFEST_NAME} is missing from the pack folder")
        signature_path = path / SIGNATURE_NAME
        if is_link_like(signature_path):
            raise FieldPackError(f"{SIGNATURE_NAME} must not be a symbolic link")
        try:
            if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
                raise FieldPackError(f"{MANIFEST_NAME} is too large")
            data = manifest_path.read_bytes()
            signature_data: Optional[bytes] = None
            if signature_path.exists():
                if not signature_path.is_file():
                    raise FieldPackError(f"{SIGNATURE_NAME} must be a regular file")
                if signature_path.stat().st_size > MAX_SIGNATURE_BYTES:
                    raise FieldPackError(f"{SIGNATURE_NAME} is too large")
                signature_data = signature_path.read_bytes()
        except FieldPackError:
            raise
        except OSError as exc:
            raise FieldPackError(f"could not read {MANIFEST_NAME}: {exc}") from exc
        return _parse_manifest_bytes(data), data, signature_data
    if not path.is_file():
        raise FieldPackError(f"field pack was not found: {path}")
    try:
        with zipfile.ZipFile(path) as archive:
            members, _dirs, _names = _check_zip_members(archive)
            info = members.get(MANIFEST_NAME)
            if info is None:
                raise FieldPackError(f"{MANIFEST_NAME} is missing from the root of the zip pack")
            if info.file_size > MAX_MANIFEST_BYTES:
                raise FieldPackError(f"{MANIFEST_NAME} is too large")
            data, _digest, _size = _read_zip_member_hash(
                archive, info, limit=MAX_MANIFEST_BYTES
            )
            sig_info = members.get(SIGNATURE_NAME)
            signature_data = None
            if sig_info is not None:
                if sig_info.file_size > MAX_SIGNATURE_BYTES:
                    raise FieldPackError(f"{SIGNATURE_NAME} is too large")
                signature_data, _sig_digest, _sig_size = _read_zip_member_hash(
                    archive,
                    sig_info,
                    limit=MAX_SIGNATURE_BYTES,
                    limit_label=SIGNATURE_NAME,
                )
            return _parse_manifest_bytes(data), data, signature_data
    except FieldPackError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise FieldPackError(f"could not open field pack zip {path}: {exc}") from exc


def _manifest_from_pack(pack_path: Path) -> Dict[str, Any]:
    manifest, _data, _signature = _read_manifest_bundle(pack_path)
    return manifest


def verify_pack_signature(
    pack_path: Path,
    *,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
) -> Dict[str, Any]:
    """Verify only the manifest signature and return its status."""
    manifest, data, signature_data = _read_manifest_bundle(Path(pack_path))
    if trusted_keys is not None:
        _trusted_public_keys(trusted_keys)
    status = _evaluate_signature(data, signature_data, trusted_keys)
    _check_signature_status(status, require_signature=require_signature)
    fields = _signature_status_fields(status, required=require_signature)
    return {
        "signed": fields["signed"],
        "key_id": fields["signature_key_id"],
        "verified": fields["signature_verified"],
        "signature_key_id": fields["signature_key_id"],
        "signature_verified": fields["signature_verified"],
        "signature_status": fields["signature_status"],
        "signature_trusted": fields["signature_trusted"],
        "signature_required": fields["signature_required"],
        "signature_error": fields["signature_error"],
        "manifest_sha256": str(status["manifest_sha256"]),
        "version": manifest["version"],
        "platform": manifest["platform"],
    }


def _write_signature_to_pack(pack_path: Path, signature_data: bytes) -> None:
    path = Path(pack_path)
    if path.is_dir():
        _atomic_write_bytes(path / SIGNATURE_NAME, signature_data)
        return
    manifest, _data, _old_signature = _read_manifest_bundle(path)
    date_time = _zip_date_time(str(manifest.get("created") or ""))
    stage: Optional[Path] = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.sign-", suffix=".tmp", dir=str(path.parent)
        )
        os.close(descriptor)
        stage = Path(temporary_name)
        harden_file(stage)
        try:
            with zipfile.ZipFile(path, "r") as old_archive, zipfile.ZipFile(
                stage, "w", compression=zipfile.ZIP_STORED, allowZip64=True
            ) as archive:
                for info in old_archive.infolist():
                    raw_name = info.orig_filename or info.filename
                    if raw_name.rstrip("/") == SIGNATURE_NAME:
                        continue
                    if info.is_dir():
                        continue
                    relative = _safe_zip_rel(raw_name)
                    new_info = zipfile.ZipInfo(relative, date_time=date_time)
                    new_info.compress_type = zipfile.ZIP_STORED
                    new_info.external_attr = info.external_attr
                    force64 = info.file_size >= 0x80000000
                    with old_archive.open(info) as reader, archive.open(
                        new_info, "w", force_zip64=force64
                    ) as target:
                        shutil.copyfileobj(reader, target, CHUNK)
                signature_info = zipfile.ZipInfo(SIGNATURE_NAME, date_time=date_time)
                signature_info.compress_type = zipfile.ZIP_STORED
                signature_info.external_attr = (0o600 & 0xFFFF) << 16
                archive.writestr(signature_info, signature_data)
        except FieldPackError:
            raise
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            raise FieldPackError(f"could not write field pack signature: {exc}") from exc
        _fsync_file(stage)
        os.replace(stage, path)
        stage = None
    finally:
        if stage is not None:
            _remove_path(stage)


def sign_pack(
    pack_path: Path,
    signing_key: Any,
    *,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    replace: bool = False,
) -> PackReport:
    """Sign an existing pack's manifest with an Ed25519 key.

    ``signing_key`` is a 32-byte seed or a key file path.  The pack files and
    manifest are verified before the detached signature is written.
    """
    path = Path(pack_path).expanduser()
    if is_link_like(path):
        raise FieldPackError(f"pack path must not be a symbolic link: {path}")
    if not path.exists():
        raise FieldPackError(f"field pack was not found: {path}")
    seed = _signing_seed(signing_key)
    manifest, manifest_data, old_signature = _read_manifest_bundle(path)
    if old_signature is not None and not replace:
        raise FieldPackError(
            "field pack is already signed; pass replace=True to replace the signature"
        )
    if old_signature is None:
        verify_pack(path, trusted_keys=trusted_keys)
    else:
        verify_pack(path, trusted_keys=trusted_keys, _ignore_signature=True)
    canonical = _manifest_bytes(manifest)
    if manifest_data != canonical:
        raise FieldPackError(
            f"{MANIFEST_NAME} is not canonical JSON; rebuild or update the pack before signing"
        )
    merged_trust = _trusted_public_keys(trusted_keys, signing_seed=seed)
    _write_signature_to_pack(path, _signature_bytes(seed, canonical))
    return verify_pack(path, trusted_keys=merged_trust, require_signature=True)


def describe_pack(
    pack_path: Path,
    *,
    verify: bool = True,
    platform: Optional[str] = None,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
) -> Dict[str, Any]:
    """Return a compact summary of one pack, verified by default."""
    if verify:
        report = verify_pack(
            pack_path,
            platform=platform,
            trusted_keys=trusted_keys,
            require_signature=require_signature,
        )
        manifest = report.manifest
        status = {
            "signed": report.signed,
            "key_id": report.signature_key_id,
            "verified": report.signature_verified,
            "signature_status": report.signature_status,
            "error": report.signature_error,
        }
    else:
        manifest, manifest_data, signature_data = _read_manifest_bundle(
            Path(pack_path).expanduser()
        )
        if trusted_keys is not None:
            _trusted_public_keys(trusted_keys)
        status = _evaluate_signature(
            manifest_data, signature_data, trusted_keys
        )
        if require_signature:
            _check_signature_status(status, require_signature=True)
    signature_fields = _signature_status_fields(
        status, required=require_signature
    )
    files = manifest["files"]
    return {
        "path": str(Path(pack_path).expanduser()),
        "name": Path(pack_path).name,
        "valid": True,
        "verified": bool(verify),
        "version": manifest["version"],
        "platform": manifest["platform"],
        "created": manifest["created"],
        "app_version": manifest["app_version"],
        "runtime_version": manifest["runtime_version"],
        "files": manifest["totals"]["files"],
        "bytes": manifest["totals"]["bytes"],
        "runtime_files": manifest["totals"]["runtime"],
        "library_files": manifest["totals"]["library"],
        "has_runtime": manifest["totals"]["runtime"] > 0,
        "has_readme": any(entry["path"] == README_NAME for entry in files),
        "signed": signature_fields["signed"],
        "signature_key_id": signature_fields["signature_key_id"],
        "signature_verified": signature_fields["signature_verified"],
        "signature_status": signature_fields["signature_status"],
        "signature_trusted": signature_fields["signature_trusted"],
        "signature_required": signature_fields["signature_required"],
        "signature_error": signature_fields["signature_error"],
        "previous_generations": [
            str(path)
            for path in _previous_generation_paths(Path(pack_path).expanduser())
        ],
        "models": [entry["path"][len(MODELS_PREFIX):] for entry in files if entry["kind"] == "model"],
        "library": [entry["path"][len(LIBRARY_PREFIX):] for entry in files if entry["kind"] == "library"],
    }


def list_packs(
    folder: Path,
    *,
    verify: bool = False,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
) -> List[Dict[str, Any]]:
    """List pack zips and pack folders directly inside *folder*.

    Invalid packs are included with ``valid: False`` and an ``error`` message
    so a USB stick with a damaged pack is easy to spot.
    """
    root = Path(folder).expanduser()
    if is_link_like(root):
        raise FieldPackError(f"pack folder must not be a symbolic link: {root}")
    if not root.is_dir():
        raise FieldPackError(f"pack folder was not found: {root}")
    results: List[Dict[str, Any]] = []
    for child in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
        if is_link_like(child):
            continue
        candidate = False
        if child.is_file() and child.suffix.lower() == ".zip":
            candidate = True
        elif child.is_dir() and (child / MANIFEST_NAME).exists():
            candidate = True
        if not candidate:
            continue
        try:
            results.append(
                describe_pack(
                    child,
                    verify=verify,
                    trusted_keys=trusted_keys,
                    require_signature=require_signature,
                )
            )
        except FieldPackError as exc:
            results.append(
                {
                    "path": str(child),
                    "name": child.name,
                    "valid": False,
                    "verified": False,
                    "error": str(exc),
                    "signed": False,
                    "signature_key_id": "",
                    "signature_verified": False,
                    "signature_status": "unknown",
                    "signature_trusted": False,
                    "signature_required": bool(require_signature),
                    "signature_error": "",
                    "previous_generations": [],
                }
            )
    return results


# ---------------------------------------------------------------------------
# Install / update
# ---------------------------------------------------------------------------

def _move_path(source: Path, destination: Path) -> None:
    """Move a file or tree, falling back to copy across filesystems."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() or is_link_like(destination):
        raise FieldPackError(f"refusing to overwrite during move: {destination}")
    try:
        os.replace(source, destination)
        return
    except OSError:
        pass
    if source.is_dir() and not is_link_like(source):
        try:
            shutil.copytree(source, destination, symlinks=True)
            shutil.rmtree(source)
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True)
            raise
    else:
        try:
            shutil.copy2(source, destination)
            source.unlink()
        except BaseException:
            try:
                destination.unlink()
            except OSError:
                pass
            raise


def _remove_path(path: Path) -> None:
    try:
        if is_link_like(path) or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    except OSError:
        pass


def _remove_committed_backup(backup: Path) -> None:
    """Remove a committed update backup, deleting the journal last.

    If a file cannot be removed, the committed journal stays in place so the
    next update can retry cleanup instead of seeing an unknown folder.
    """
    journal = backup / "journal.json"
    try:
        entries = list(backup.iterdir())
    except OSError as exc:
        raise OSError(f"could not read the backup folder: {exc}") from None
    for entry in entries:
        if entry == journal:
            continue
        _remove_path(entry)
    if any(
        entry != journal and (entry.exists() or is_link_like(entry))
        for entry in entries
    ):
        raise OSError("some backup files could not be removed")
    if journal.exists() or is_link_like(journal):
        _remove_path(journal)
    if journal.exists() or is_link_like(journal):
        raise OSError("the committed update journal could not be removed")
    if backup.exists() or is_link_like(backup):
        try:
            backup.rmdir()
        except OSError as exc:
            raise OSError(f"the backup folder could not be removed: {exc}") from None


def _harden_tree(path: Path) -> None:
    if os.name != "posix" or not path.exists() or is_link_like(path):
        return
    if path.is_file():
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
            harden_file(path, 0o700 if mode & 0o111 else 0o600)
        except OSError:
            pass
        return
    for directory, dirnames, filenames in os.walk(path, followlinks=False):
        current = Path(directory)
        try:
            os.chmod(current, 0o700)
        except OSError:
            pass
        for name in filenames:
            child = current / name
            if is_link_like(child):
                continue
            try:
                mode = stat.S_IMODE(child.stat().st_mode)
                os.chmod(child, 0o700 if mode & 0o111 else 0o600)
            except OSError:
                pass
        for name in list(dirnames):
            child = current / name
            if is_link_like(child):
                dirnames.remove(name)


def _check_target_path(
    root: Path, relative: str, label: str, *, final_is_dir: bool = False
) -> None:
    """Preflight a destination path for symlinks and wrong file types."""
    if is_link_like(root):
        raise FieldPackError(f"{label} must not be a symbolic link: {root}")
    if root.exists() and not root.is_dir():
        raise FieldPackError(f"{label} is not a folder: {root}")
    current = root
    parts = PurePosixPath(relative).parts
    for index, part in enumerate(parts):
        current = current / part
        if is_link_like(current):
            raise FieldPackError(f"refusing symbolic link in target path: {relative}")
        if current.exists():
            if index < len(parts) - 1 or final_is_dir:
                if not current.is_dir():
                    raise FieldPackError(f"target path is not a folder: {relative}")
            else:
                if not current.is_file():
                    raise FieldPackError(f"target path is not a file: {relative}")


def _make_dirs(path: Path, base: Path, created: List[Path]) -> None:
    path = Path(path)
    missing: List[Path] = []
    current = path
    while True:
        try:
            current.relative_to(base)
        except ValueError:
            break
        if current == base:
            break
        if not current.exists():
            missing.append(current)
        current = current.parent
    ensure_private_dir(path)
    for item in reversed(missing):
        if item not in created:
            created.append(item)


def _install_file(staged: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(staged.stat().st_mode)
    except OSError:
        mode = 0o600
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".tmp", dir=str(target.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output, staged.open("rb") as source:
            shutil.copyfileobj(source, output, CHUNK)
            output.flush()
            os.fsync(output.fileno())
        harden_file(temporary, 0o700 if mode & 0o111 else 0o600)
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    harden_file(target, 0o700 if mode & 0o111 else 0o600)


def _acquire_install_lock(lock_path: Path, *, label: str = "install") -> int:
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        descriptor = os.open(str(lock_path), flags, 0o600)
    except OSError:
        raise FieldPackError(f"another field-pack {label} is already running") from None
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"\0")
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                unsupported = {
                    getattr(errno, name)
                    for name in ("ENOSYS", "EOPNOTSUPP", "ENOTSUP", "EINVAL")
                    if hasattr(errno, name)
                }
                if exc.errno not in unsupported:
                    raise
                fcntl.lockf(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held = os.fstat(descriptor)
            current = os.stat(str(lock_path))
            if (held.st_dev, held.st_ino) != (current.st_dev, current.st_ino):
                raise OSError(errno.EAGAIN, "install lock changed")
        os.lseek(descriptor, 0, os.SEEK_SET)
        os.ftruncate(descriptor, 0)
        os.write(
            descriptor,
            f"pid={os.getpid()}\nstarted={int(time.time())}\n".encode("utf-8"),
        )
    except OSError:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise FieldPackError(f"another field-pack {label} is already running") from None
    return descriptor


def _release_install_lock(lock_path: Path, descriptor: int) -> None:
    if os.name == "nt":
        try:
            import msvcrt

            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            lock_path.unlink()
        except OSError:
            pass
        return
    try:
        # Unlink while the lock is held. A process that opened this inode
        # earlier cannot pass the descriptor/path check after we release it.
        lock_path.unlink()
    except OSError:
        pass
    try:
        os.close(descriptor)
    except OSError:
        pass


@contextmanager
def _install_lock(lock_path: Path) -> Iterator[None]:
    ensure_private_dir(lock_path.parent)
    descriptor = _acquire_install_lock(lock_path)
    try:
        harden_file(lock_path)
        yield
    finally:
        _release_install_lock(lock_path, descriptor)


def _extract_to_stage(
    pack_path: Path,
    manifest: Mapping[str, Any],
    stage: Path,
    hook: Callable[[str], None],
) -> Dict[str, Path]:
    """Copy runtime, model, and library entries into *stage* with hash checks."""
    staged: Dict[str, Path] = {}
    source_is_dir = pack_path.is_dir()
    if source_is_dir:
        for entry in manifest["files"]:
            if entry["kind"] == "document":
                continue
            relative = entry["path"]
            source = pack_path.joinpath(*PurePosixPath(relative).parts)
            if is_link_like(source) or not source.is_file():
                raise FieldPackError(f"pack file changed during install: {relative}")
            destination = stage.joinpath(*PurePosixPath(relative).parts)
            ensure_private_dir(destination.parent)
            digest = hashlib.sha256()
            size = 0
            try:
                with source.open("rb") as reader, destination.open("wb") as writer:
                    for chunk in iter(lambda: reader.read(CHUNK), b""):
                        digest.update(chunk)
                        writer.write(chunk)
                        size += len(chunk)
            except OSError as exc:
                raise FieldPackError(f"could not stage {relative}: {exc}") from None
            if size != int(entry["size"]) or digest.hexdigest() != entry["sha256"]:
                raise FieldPackError(f"pack file changed during install: {relative}")
            try:
                os.chmod(destination, 0o700 if entry["executable"] else 0o600)
            except OSError:
                pass
            harden_file(destination, 0o700 if entry["executable"] else 0o600)
            staged[relative] = destination
        hook("staged")
        return staged

    try:
        with zipfile.ZipFile(pack_path) as archive:
            for entry in manifest["files"]:
                if entry["kind"] == "document":
                    continue
                relative = entry["path"]
                try:
                    info = archive.getinfo(relative)
                except KeyError:
                    raise FieldPackError(f"pack file changed during install: {relative}") from None
                destination = stage.joinpath(*PurePosixPath(relative).parts)
                ensure_private_dir(destination.parent)
                digest = hashlib.sha256()
                size = 0
                try:
                    with archive.open(info) as reader, destination.open("wb") as writer:
                        for chunk in iter(lambda: reader.read(CHUNK), b""):
                            digest.update(chunk)
                            writer.write(chunk)
                            size += len(chunk)
                except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                    raise FieldPackError(f"could not stage {relative}: {exc}") from None
                if size != int(entry["size"]) or digest.hexdigest() != entry["sha256"]:
                    raise FieldPackError(f"pack file changed during install: {relative}")
                try:
                    os.chmod(destination, 0o700 if entry["executable"] else 0o600)
                except OSError:
                    pass
                harden_file(destination, 0o700 if entry["executable"] else 0o600)
                staged[relative] = destination
    except zipfile.BadZipFile as exc:
        raise FieldPackError(f"could not open field pack zip {pack_path}: {exc}") from exc
    hook("staged")
    return staged


def _resolve_library_target(
    app_root: Path,
    workspace: Optional[Path],
    library_dir: Optional[str],
) -> Tuple[Path, Path]:
    raw = library_dir if library_dir is not None else DEFAULT_LIBRARY_DIR
    if not isinstance(raw, str) or not raw.strip():
        raise FieldPackError("library_dir cannot be empty")
    raw = raw.strip()
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in PurePosixPath(raw.replace("\\", "/")).parts:
        raise FieldPackError("library_dir must be a relative folder inside the workspace")
    parts = PurePosixPath(raw.replace("\\", "/")).parts
    if any(part in ("", ".", "..") for part in parts) or any(part.startswith(".") for part in parts):
        raise FieldPackError("library_dir must not use hidden or unsafe folder names")
    base = workspace if workspace is not None else app_root
    return base, base / Path(*parts)


def _prune_backups(backup_dir: Path) -> None:
    try:
        dirs = [
            child
            for child in backup_dir.iterdir()
            if child.is_dir() and not is_link_like(child)
        ]
    except OSError:
        return
    if len(dirs) <= BACKUP_KEEP:
        return
    dirs.sort(key=lambda item: item.stat().st_mtime)
    for old in dirs[:-BACKUP_KEEP]:
        _remove_path(old)


def install_pack(
    pack_path: Path,
    app_root: Path,
    *,
    workspace: Optional[Path] = None,
    library_dir: Optional[str] = None,
    backup_dir: Optional[Path] = None,
    dry_run: bool = False,
    allow_platform_mismatch: bool = False,
    hook: Optional[Callable[[str], None]] = None,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
) -> InstallReport:
    """Verify and install one pack into *app_root* (and workspace library).

    ``.offgrid`` state and other workspace files are never edited.  Existing
    runtime, model, and library files are backed up before replacement.  On
    any failure the previous files are put back and the error is raised as
    :class:`FieldPackError`.  Signed packs are verified against the pinned
    release keys plus *trusted_keys*; set *require_signature* to refuse
    unsigned packs.
    """
    pack_path = Path(pack_path).expanduser()
    app_root = Path(app_root).expanduser()
    if workspace is not None:
        workspace = Path(workspace).expanduser()

    platform_now = _platform_tag()
    report = verify_pack(
        pack_path,
        trusted_keys=trusted_keys,
        require_signature=require_signature,
    )
    manifest = report.manifest
    signature_fields = _report_signature_fields(
        report, required=require_signature
    )
    if not allow_platform_mismatch and manifest["platform"] not in ("any", platform_now):
        raise FieldPackError(
            f"this pack is for {manifest['platform']}, but this computer is {platform_now}. "
            "Use allow_platform_mismatch only when you know the files are compatible."
        )
    if is_link_like(app_root):
        raise FieldPackError(f"target app folder must not be a symbolic link: {app_root}")
    if not app_root.is_dir():
        raise FieldPackError(f"target app folder was not found: {app_root}")
    if workspace is not None:
        if is_link_like(workspace):
            raise FieldPackError(f"workspace must not be a symbolic link: {workspace}")
        if not workspace.is_dir():
            raise FieldPackError(f"workspace was not found: {workspace}")
    app_root = app_root.resolve()
    if workspace is not None:
        workspace = workspace.resolve()

    runtime_entries = [entry for entry in manifest["files"] if entry["kind"] == "runtime"]
    model_entries = [entry for entry in manifest["files"] if entry["kind"] == "model"]
    library_entries = [entry for entry in manifest["files"] if entry["kind"] == "library"]
    library_base: Optional[Path] = None
    library_target: Optional[Path] = None
    if library_entries:
        library_base, library_target = _resolve_library_target(app_root, workspace, library_dir)
        if is_link_like(library_base) or not library_base.is_dir():
            raise FieldPackError(f"library base folder is not usable: {library_base}")
        if is_link_like(library_target):
            raise FieldPackError(f"library target must not be a symbolic link: {library_target}")
        if library_target.exists() and not library_target.is_dir():
            raise FieldPackError(f"library target is not a folder: {library_target}")
        try:
            library_target.relative_to(library_base / ".offgrid")
        except ValueError:
            pass
        else:
            raise FieldPackError("library target must not be inside .offgrid state")

    if dry_run:
        return InstallReport(
            ok=True,
            app_root=app_root,
            version=manifest["version"],
            platform=manifest["platform"],
            dry_run=True,
            runtime=bool(runtime_entries),
            models=tuple(entry["path"][len(MODELS_PREFIX):] for entry in model_entries),
            library=tuple(entry["path"][len(LIBRARY_PREFIX):] for entry in library_entries),
            files_written=len(runtime_entries) + len(model_entries) + len(library_entries),
            bytes_written=sum(
                int(entry["size"])
                for entry in runtime_entries + model_entries + library_entries
            ),
            signed=signature_fields["signed"],
            signature_key_id=signature_fields["signature_key_id"],
            signature_verified=signature_fields["signature_verified"],
            signature_status=signature_fields["signature_status"],
            signature_trusted=signature_fields["signature_trusted"],
            signature_required=signature_fields["signature_required"],
            signature_error=signature_fields["signature_error"],
        )

    default_backup = app_root.parent / f".{app_root.name}-field-pack-backups"
    backup_root_dir = Path(backup_dir).expanduser() if backup_dir is not None else default_backup
    if is_link_like(backup_root_dir):
        raise FieldPackError(f"backup folder must not be a symbolic link: {backup_root_dir}")
    try:
        backup_root_dir.resolve().relative_to((app_root / ".offgrid").resolve())
    except ValueError:
        pass
    else:
        raise FieldPackError("backup folder must not be inside .offgrid state")

    hook_fn = hook or (lambda _stage: None)

    # Preflight all destination paths before changing anything.
    if runtime_entries:
        _check_target_path(app_root, "runtime", "target runtime folder", final_is_dir=True)
        _check_target_path(app_root, "runtime/llama", "target runtime folder", final_is_dir=True)
    for entry in model_entries:
        relative = entry["path"]
        _check_target_path(app_root, "models", "target models folder", final_is_dir=True)
        _check_target_path(app_root, relative, "target model")
    for entry in library_entries:
        assert library_base is not None and library_target is not None
        relative = entry["path"][len(LIBRARY_PREFIX):]
        _check_target_path(library_base, (library_target.relative_to(library_base) / Path(*PurePosixPath(relative).parts)).as_posix(), "target library file")

    ensure_private_dir(backup_root_dir)
    lock_path = backup_root_dir / ".install.lock"

    stage_parent = app_root.parent
    try:
        stage = Path(tempfile.mkdtemp(prefix=f".{app_root.name}-field-pack-stage-", dir=str(stage_parent)))
    except OSError as exc:
        raise FieldPackError(f"could not create a staging folder beside {app_root}: {exc}") from None
    ensure_private_dir(stage)

    applied_files: List[Tuple[Path, Optional[Path], List[Path]]] = []
    created_dirs: List[Path] = []
    runtime_installed = False
    runtime_backup: Optional[Path] = None
    runtime_old_existed = False
    runtime_parent_created = False
    backup_root: Optional[Path] = None
    try:
        staged = _extract_to_stage(pack_path, manifest, stage, hook_fn)

        with _install_lock(lock_path):
            backup_root = backup_root_dir / (
                time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:8]
            )
            backup_ready = False

            def _backup_path_for(relative: str) -> Path:
                nonlocal backup_ready
                if not backup_ready:
                    ensure_private_dir(backup_root)
                    backup_ready = True
                target = backup_root.joinpath(*PurePosixPath(relative).parts)
                ensure_private_dir(target.parent)
                return target

            def _backup_existing(target: Path, relative: str) -> Optional[Path]:
                if not target.exists():
                    return None
                backup_path = _backup_path_for(relative)
                _move_path(target, backup_path)
                return backup_path

            # Runtime tree: swap the whole runtime/llama folder so old DLLs or
            # shared libraries cannot mix with a new engine.
            if runtime_entries:
                runtime_parent = app_root / "runtime"
                if not runtime_parent.exists():
                    ensure_private_dir(runtime_parent)
                    runtime_parent_created = True
                target_runtime = runtime_parent / "llama"
                if target_runtime.exists():
                    runtime_backup = _backup_path_for("runtime/llama")
                    _move_path(target_runtime, runtime_backup)
                    runtime_old_existed = True
                    _harden_tree(runtime_backup)
                staged_runtime = stage / "runtime" / "llama"
                if not staged_runtime.is_dir():
                    raise FieldPackError("the staged pack has no runtime folder")
                _move_path(staged_runtime, target_runtime)
                runtime_installed = True
                hook_fn("runtime_replaced")

            for entry in model_entries:
                relative = entry["path"]
                target_relative = relative[len(MODELS_PREFIX):]
                models_parent = app_root / "models"
                if not models_parent.exists():
                    _make_dirs(models_parent, app_root, created_dirs)
                target = models_parent.joinpath(*PurePosixPath(target_relative).parts)
                _make_dirs(target.parent, app_root, created_dirs)
                backup_path = _backup_existing(target, relative)
                if backup_path is not None:
                    _harden_tree(backup_path)
                applied_files.append((target, backup_path, list(created_dirs)))
                _install_file(staged[relative], target)
            if model_entries:
                hook_fn("models_written")

            if library_entries:
                assert library_base is not None and library_target is not None
                if not library_target.exists():
                    _make_dirs(library_target, library_base, created_dirs)
                for entry in library_entries:
                    relative = entry["path"]
                    target_relative = relative[len(LIBRARY_PREFIX):]
                    target = library_target.joinpath(*PurePosixPath(target_relative).parts)
                    _make_dirs(target.parent, library_base, created_dirs)
                    backup_path = _backup_existing(target, relative)
                    if backup_path is not None:
                        _harden_tree(backup_path)
                    applied_files.append((target, backup_path, list(created_dirs)))
                    _install_file(staged[relative], target)
                hook_fn("library_written")

            hook_fn("before_commit")

            files_written = len(runtime_entries) + len(model_entries) + len(library_entries)
            bytes_written = sum(
                int(entry["size"])
                for entry in runtime_entries + model_entries + library_entries
            )
            receipt_path = backup_root_dir / "latest.json"
            receipt = {
                "schema": INSTALL_SCHEMA,
                "installed_at": _now_iso(),
                "version": manifest["version"],
                "platform": manifest["platform"],
                "pack": pack_path.name,
                "files_written": files_written,
                "bytes_written": bytes_written,
                "runtime": bool(runtime_entries),
                "models": [entry["path"][len(MODELS_PREFIX):] for entry in model_entries],
                "library": [entry["path"][len(LIBRARY_PREFIX):] for entry in library_entries],
                "backup": backup_root.name if backup_root.exists() else "",
                "signed": signature_fields["signed"],
                "signature_key_id": signature_fields["signature_key_id"],
                "signature_verified": signature_fields["signature_verified"],
                "signature_status": signature_fields["signature_status"],
                "signature_trusted": signature_fields["signature_trusted"],
                "signature_required": signature_fields["signature_required"],
            }
            _atomic_write_bytes(
                receipt_path,
                (json.dumps(receipt, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8"),
            )
            report_result = InstallReport(
                ok=True,
                app_root=app_root,
                version=manifest["version"],
                platform=manifest["platform"],
                dry_run=False,
                runtime=bool(runtime_entries),
                models=tuple(entry["path"][len(MODELS_PREFIX):] for entry in model_entries),
                library=tuple(entry["path"][len(LIBRARY_PREFIX):] for entry in library_entries),
                files_written=files_written,
                bytes_written=bytes_written,
                backup_dir=str(backup_root) if backup_root.exists() else "",
                receipt=str(receipt_path),
                signed=signature_fields["signed"],
                signature_key_id=signature_fields["signature_key_id"],
                signature_verified=signature_fields["signature_verified"],
                signature_status=signature_fields["signature_status"],
                signature_trusted=signature_fields["signature_trusted"],
                signature_required=signature_fields["signature_required"],
                signature_error=signature_fields["signature_error"],
            )
            try:
                _prune_backups(backup_root_dir)
            except Exception:
                pass
            return report_result
    except BaseException as exc:
        rollback_errors: List[str] = []
        if applied_files:
            for target, backup_path, created in reversed(applied_files):
                try:
                    _remove_path(target)
                    if backup_path is not None and backup_path.exists():
                        _move_path(backup_path, target)
                    for directory in reversed(created):
                        try:
                            if directory.is_dir() and not any(directory.iterdir()):
                                directory.rmdir()
                        except OSError:
                            pass
                except BaseException as rollback_exc:  # noqa: BLE001
                    rollback_errors.append(str(rollback_exc))
        if runtime_installed or (runtime_old_existed and runtime_backup is not None):
            target_runtime = app_root / "runtime" / "llama"
            try:
                if runtime_old_existed and runtime_backup is not None and runtime_backup.exists():
                    _remove_path(target_runtime)
                    ensure_private_dir(target_runtime.parent)
                    _move_path(runtime_backup, target_runtime)
                else:
                    _remove_path(target_runtime)
                    if runtime_parent_created:
                        try:
                            (app_root / "runtime").rmdir()
                        except OSError:
                            pass
            except BaseException as rollback_exc:  # noqa: BLE001
                rollback_errors.append(str(rollback_exc))
        if runtime_backup is not None and runtime_backup.exists():
            rollback_errors.append(
                "the old runtime was not restored and remains in the backup folder"
            )
        if backup_root is not None and backup_root.exists() and not rollback_errors:
            shutil.rmtree(backup_root, ignore_errors=True)
        if rollback_errors:
            raise FieldPackError(
                "install failed and rollback was incomplete: "
                + "; ".join(rollback_errors)
                + f" (backup kept at {backup_root})"
            ) from exc
        raise FieldPackError(f"install failed; the previous files were restored: {exc}") from exc
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        try:
            if backup_root_dir.is_dir() and not any(backup_root_dir.iterdir()):
                backup_root_dir.rmdir()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Update a pack in place
# ---------------------------------------------------------------------------

def _hash_source_entry(path: Path, label: str) -> Tuple[int, str]:
    try:
        size = path.stat().st_size
        digest = _sha256_file(path)
    except OSError as exc:
        raise FieldPackError(f"could not read {label}: {exc}") from None
    return size, digest


def _write_update_entry(
    source: Optional[Path],
    content: Optional[bytes],
    destination: Path,
    entry: Mapping[str, Any],
) -> None:
    """Write one changed source/content entry and check it against the plan."""
    ensure_private_dir(destination.parent)
    digest = hashlib.sha256()
    size = 0
    try:
        with destination.open("wb") as target:
            if source is not None:
                with Path(source).open("rb") as reader:
                    for chunk in iter(lambda: reader.read(CHUNK), b""):
                        digest.update(chunk)
                        target.write(chunk)
                        size += len(chunk)
            elif content is not None:
                digest.update(content)
                target.write(content)
                size = len(content)
            else:
                raise FieldPackError(f"pack item {entry['path']!r} has no content")
            target.flush()
            os.fsync(target.fileno())
        mode = 0o700 if entry["executable"] else 0o600
        try:
            os.chmod(destination, mode)
        except OSError:
            pass
        harden_file(destination, mode)
    except FieldPackError:
        raise
    except OSError as exc:
        raise FieldPackError(f"could not write {entry['path']}: {exc}") from None
    if size != int(entry["size"]) or digest.hexdigest() != entry["sha256"]:
        raise FieldPackError(f"source file changed during update: {entry['path']}")


def _update_backup_dir(pack_path: Path) -> Path:
    return pack_path.parent / f".{pack_path.name}.field-pack-update-backup"


def _previous_path(pack_path: Path) -> Path:
    """The newest retained previous generation (folder or file)."""
    return pack_path.parent / f".{pack_path.name}.field-pack-previous"


def _previous_generation_path(pack_path: Path, generation: int) -> Path:
    """Return the path for one retained generation; 1 is the legacy slot."""
    if generation == 1:
        return _previous_path(pack_path)
    if not 1 <= generation <= MAX_PREVIOUS_GENERATIONS:
        raise FieldPackError(
            "previous generation must be between 1 and "
            f"{MAX_PREVIOUS_GENERATIONS}"
        )
    return pack_path.parent / f".{pack_path.name}.field-pack-previous-{generation}"


def _path_present(path: Path) -> bool:
    return path.exists() or is_link_like(path)


def _previous_generation_paths(pack_path: Path) -> List[Path]:
    """List retained generation paths in order, newest first."""
    return [
        _previous_generation_path(pack_path, generation)
        for generation in range(1, MAX_PREVIOUS_GENERATIONS + 1)
        if _path_present(_previous_generation_path(pack_path, generation))
    ]


def _normalize_previous_count(
    keep_previous: Any, keep_previous_count: Optional[Any] = None
) -> int:
    """Accept the legacy bool or a bounded whole-number generation count."""
    raw = keep_previous_count if keep_previous_count is not None else keep_previous
    if isinstance(raw, bool):
        count = 1 if raw else 0
    elif isinstance(raw, int):
        count = raw
    else:
        raise FieldPackError(
            "keep_previous must be true, false, or a whole number of generations"
        )
    if count < 0 or count > MAX_PREVIOUS_GENERATIONS:
        raise FieldPackError(
            "keep_previous must be between 0 and "
            f"{MAX_PREVIOUS_GENERATIONS} generations"
        )
    return count


def _journal_keep_count(journal: Mapping[str, Any]) -> int:
    raw = journal.get("keep_previous")
    if raw is None or raw is False:
        return 0
    if raw is True:
        return 1
    if isinstance(raw, int) and not isinstance(raw, bool):
        return max(0, min(MAX_PREVIOUS_GENERATIONS, raw))
    raise FieldPackError("the update journal has an invalid keep_previous value")


def _compact_previous_slots(pack_path: Path) -> None:
    """Close gaps left by an interrupted history rotation."""
    for generation in range(1, MAX_PREVIOUS_GENERATIONS + 1):
        target = _previous_generation_path(pack_path, generation)
        if _path_present(target):
            continue
        for higher in range(generation + 1, MAX_PREVIOUS_GENERATIONS + 1):
            source = _previous_generation_path(pack_path, higher)
            if not _path_present(source):
                continue
            try:
                os.replace(source, target)
            except OSError as exc:
                raise FieldPackError(
                    f"could not repair previous pack history: {exc}"
                ) from exc
            break


def _rotate_previous_slots(pack_path: Path, keep_count: int) -> None:
    """Make room for a new previous generation and drop the overflow."""
    if keep_count <= 0:
        for generation in range(1, MAX_PREVIOUS_GENERATIONS + 1):
            path = _previous_generation_path(pack_path, generation)
            if _path_present(path):
                _remove_path(path)
        return
    for generation in range(keep_count, MAX_PREVIOUS_GENERATIONS + 1):
        path = _previous_generation_path(pack_path, generation)
        if _path_present(path):
            _remove_path(path)
    for generation in range(keep_count - 1, 0, -1):
        source = _previous_generation_path(pack_path, generation)
        if not _path_present(source):
            continue
        destination = _previous_generation_path(pack_path, generation + 1)
        if _path_present(destination):
            _remove_path(destination)
        try:
            os.replace(source, destination)
        except OSError as exc:
            raise FieldPackError(
                f"could not rotate previous pack generations: {exc}"
            ) from exc


def _consume_previous_generations(pack_path: Path, generation: int) -> None:
    """Remove generations up to *generation* and renumber older ones."""
    for slot in range(1, generation + 1):
        path = _previous_generation_path(pack_path, slot)
        if _path_present(path):
            _remove_path(path)
    for slot in range(generation + 1, MAX_PREVIOUS_GENERATIONS + 1):
        source = _previous_generation_path(pack_path, slot)
        if not _path_present(source):
            continue
        target_slot = slot - generation
        target = _previous_generation_path(pack_path, target_slot)
        if _path_present(target):
            _remove_path(target)
        try:
            os.replace(source, target)
        except OSError as exc:
            raise FieldPackError(
                f"could not renumber previous pack generations: {exc}"
            ) from exc


def _failed_path(pack_path: Path) -> Path:
    """The packed copy of the failed current pack kept by rollback."""
    return pack_path.parent / f".{pack_path.name}.field-pack-failed"


def _zip_update_stage_path(pack_path: Path) -> Path:
    return pack_path.parent / f".{pack_path.name}.field-pack-update-stage"


def _rollback_stage_path(pack_path: Path) -> Path:
    return pack_path.parent / f".{pack_path.name}.field-pack-rollback-stage"


def _update_journal_bytes(
    pack_path: Path,
    state: str,
    new_paths: Sequence[str],
    backup_paths: Sequence[str],
    *,
    keep_previous: int = 0,
    old_signed: bool = False,
) -> bytes:
    payload = {
        "schema": 1,
        "pack": pack_path.name,
        "state": state,
        "new_paths": list(new_paths),
        "backup_paths": list(backup_paths),
        "keep_previous": int(keep_previous),
        "old_signed": bool(old_signed),
    }
    return (json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode(
        "utf-8"
    )


def _prune_empty_dirs(root: Path) -> None:
    if not root.is_dir() or is_link_like(root):
        return
    for directory, _dirnames, _filenames in os.walk(root, topdown=False, followlinks=False):
        current = Path(directory)
        if current == root or is_link_like(current):
            continue
        try:
            current.rmdir()
        except OSError:
            pass


def _clean_manifest_temps(pack_path: Path) -> None:
    for leftover in pack_path.glob(MANIFEST_NAME + ".*.tmp"):
        if leftover.is_file() and not is_link_like(leftover):
            try:
                leftover.unlink()
            except OSError:
                pass


def _journal_path_list(journal: Mapping[str, Any], key: str) -> List[str]:
    raw = journal.get(key)
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise FieldPackError(f"the interrupted update journal has invalid {key}")
    return [_relative_path(item, f"journal {key}") for item in raw]


def _restore_update_backup(pack_path: Path, backup: Path, files_dir: Path) -> None:
    if not files_dir.is_dir():
        return
    for source in sorted(files_dir.rglob("*")):
        if not source.is_file() or is_link_like(source):
            continue
        relative = source.relative_to(files_dir).as_posix()
        target = pack_path.joinpath(*PurePosixPath(relative).parts)
        ensure_private_dir(target.parent)
        if target.exists() or is_link_like(target):
            _remove_path(target)
        _move_path(source, target)
    _clean_manifest_temps(pack_path)


def _discard_journal_less_backup(backup: Path) -> None:
    """Remove a backup folder left before its journal was written.

    A crash before the journal exists leaves only an empty ``files`` folder
    and possibly a journal temp file.  Refuse anything else, so a folder that
    happens to share the backup name is not deleted.
    """
    for entry in backup.iterdir():
        if is_link_like(entry):
            break
        if entry.name == "files" and entry.is_dir():
            try:
                if next(entry.iterdir(), None) is None:
                    continue
            except OSError:
                pass
            break
        if (
            entry.name.startswith("journal.json.")
            and entry.name.endswith(".tmp")
            and entry.is_file()
        ):
            continue
        break
    else:
        _remove_path(backup)
        if backup.exists() or is_link_like(backup):
            raise FieldPackError(
                f"could not remove the abandoned update backup folder: {backup}"
            )
        return
    raise FieldPackError(
        "the update backup folder has no journal and holds unknown data: "
        f"{backup}; move it away before the update"
    )


def _recover_directory_update(pack_path: Path) -> None:
    """Roll back an interrupted folder-pack update, or clean a finished one."""
    backup = _update_backup_dir(pack_path)
    if not backup.exists() and not is_link_like(backup):
        return
    if is_link_like(backup) or not backup.is_dir():
        raise FieldPackError(f"field pack update backup is not a folder: {backup}")
    journal_path = backup / "journal.json"
    if not journal_path.exists():
        _discard_journal_less_backup(backup)
        return
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise FieldPackError(
            f"could not read the interrupted update journal at {journal_path}: {exc}"
        ) from None
    if (
        not isinstance(journal, dict)
        or journal.get("schema") != 1
        or journal.get("pack") != pack_path.name
    ):
        raise FieldPackError("the interrupted update journal does not match this pack")
    state = journal.get("state")
    if state == "committed":
        try:
            keep_count = _journal_keep_count(journal)
            if keep_count > 0:
                _promote_directory_backup(pack_path, backup, keep_count)
            else:
                _remove_committed_backup(backup)
        except OSError as exc:
            raise FieldPackError(
                "the field pack update was committed, but its backup folder could not "
                f"be finalized: {backup}; {exc}"
            ) from None
        return
    if state != "prepared":
        raise FieldPackError("the interrupted update journal has an unknown state")
    new_paths = _journal_path_list(journal, "new_paths")
    backup_paths = _journal_path_list(journal, "backup_paths")
    files_dir = backup / "files"
    try:
        _restore_update_backup(pack_path, backup, files_dir)
        backup_set = set(backup_paths)
        for relative in new_paths:
            if relative in backup_set:
                continue
            target = pack_path.joinpath(*PurePosixPath(relative).parts)
            if is_link_like(target) or target.is_file():
                target.unlink()
    except FieldPackError:
        raise
    except OSError as exc:
        raise FieldPackError(
            f"could not recover the interrupted update; backup kept at {backup}: {exc}"
        ) from None
    _clean_manifest_temps(pack_path)
    _prune_empty_dirs(pack_path)
    _remove_path(backup)


def _promote_directory_backup(
    pack_path: Path, backup: Path, keep_count: int = 1
) -> None:
    previous = _previous_path(pack_path)
    _compact_previous_slots(pack_path)
    _rotate_previous_slots(pack_path, keep_count)
    if _path_present(previous):
        _remove_path(previous)
        if _path_present(previous):
            raise OSError(f"could not remove the old previous pack: {previous}")
    try:
        os.replace(backup, previous)
    except OSError as exc:
        raise OSError(
            f"could not keep the previous pack at {previous}: {exc}"
        ) from exc


def _finalize_committed_directory_backup(
    pack_path: Path, backup: Path, journal: Mapping[str, Any]
) -> None:
    keep_count = _journal_keep_count(journal)
    if keep_count > 0:
        _promote_directory_backup(pack_path, backup, keep_count)
    else:
        _remove_committed_backup(backup)


def _update_directory_pack(
    pack_path: Path,
    manifest: Mapping[str, Any],
    write_items: Mapping[str, Mapping[str, Any]],
    changed: Sequence[str],
    removed: Sequence[str],
    old_by_path: Mapping[str, Mapping[str, Any]],
    hook: Callable[[str], None],
    *,
    old_has_signature: bool = False,
    signature_bytes: Optional[bytes] = None,
    keep_previous: int = 0,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
) -> None:
    """Update a folder pack in place without rewriting unchanged files.

    Files that stay the same are never touched, so this works on FAT/exFAT and
    other systems without hardlinks.  Replaced and removed files move into a
    private backup folder beside the pack.  A journal lets a later update roll
    back if the process stops partway through.  *keep_previous* is the number
    of older generations to retain; the committed backup becomes generation 1.
    """
    backup = _update_backup_dir(pack_path)
    if backup.exists() or is_link_like(backup):
        raise FieldPackError(f"an update backup already exists beside the pack: {backup}")
    backup_set = (
        set(removed)
        | {p for p in changed if p in old_by_path}
        | {MANIFEST_NAME}
    )
    if old_has_signature:
        backup_set.add(SIGNATURE_NAME)
    backup_paths = sorted(backup_set)
    new_path_set = set(changed) | {MANIFEST_NAME}
    if signature_bytes is not None:
        new_path_set.add(SIGNATURE_NAME)
    new_paths = sorted(new_path_set)
    ensure_private_dir(backup)
    files_dir = backup / "files"
    try:
        ensure_private_dir(files_dir)
        _atomic_write_bytes(
            backup / "journal.json",
            _update_journal_bytes(
                pack_path,
                "prepared",
                new_paths,
                backup_paths,
                keep_previous=keep_previous,
                old_signed=old_has_signature,
            ),
        )
    except BaseException:
        _remove_path(backup)
        raise
    manifest_by_path = {entry["path"]: entry for entry in manifest["files"]}
    try:
        for relative in backup_paths:
            source = pack_path.joinpath(*PurePosixPath(relative).parts)
            if not source.exists() and not is_link_like(source):
                if (
                    relative in (MANIFEST_NAME, SIGNATURE_NAME)
                    or relative in old_by_path
                ):
                    raise FieldPackError(f"old pack file is missing: {relative}")
                continue
            if is_link_like(source) or not source.is_file():
                raise FieldPackError(f"old pack file is unsafe: {relative}")
            destination = files_dir.joinpath(*PurePosixPath(relative).parts)
            ensure_private_dir(destination.parent)
            _move_path(source, destination)
        for relative in changed:
            item = write_items[relative]
            entry = manifest_by_path[relative]
            destination = pack_path.joinpath(*PurePosixPath(relative).parts)
            _write_update_entry(item.get("source"), item.get("content"), destination, entry)
        _prune_empty_dirs(pack_path)
        _atomic_write_bytes(pack_path / MANIFEST_NAME, _manifest_bytes(manifest))
        if signature_bytes is not None:
            _atomic_write_bytes(pack_path / SIGNATURE_NAME, signature_bytes)
        hook("staged")
        verify_pack(
            pack_path,
            trusted_keys=trusted_keys,
            require_signature=bool(require_signature or signature_bytes is not None),
        )
        hook("before_commit")
        _atomic_write_bytes(
            backup / "journal.json",
            _update_journal_bytes(
                pack_path,
                "committed",
                new_paths,
                backup_paths,
                keep_previous=keep_previous,
                old_signed=old_has_signature,
            ),
        )
    except BaseException as exc:
        rollback_errors: List[str] = []
        try:
            _restore_update_backup(pack_path, backup, files_dir)
            for relative in new_paths:
                if relative in backup_set:
                    continue
                target = pack_path.joinpath(*PurePosixPath(relative).parts)
                if is_link_like(target) or target.is_file():
                    target.unlink()
            _clean_manifest_temps(pack_path)
            _prune_empty_dirs(pack_path)
        except BaseException as rollback_exc:
            rollback_errors.append(str(rollback_exc))
        if rollback_errors:
            raise FieldPackError(
                "field pack update failed and rollback was incomplete: "
                + "; ".join(rollback_errors)
                + f" (backup kept at {backup})"
            ) from exc
        _remove_path(backup)
        raise FieldPackError(
            "field pack update failed; the previous pack was left unchanged: "
            + str(exc)
        ) from exc
    try:
        _finalize_committed_directory_backup(
            pack_path, backup, {"keep_previous": int(keep_previous)}
        )
        if int(keep_previous) <= 0:
            for generation in range(1, MAX_PREVIOUS_GENERATIONS + 1):
                previous = _previous_generation_path(pack_path, generation)
                if _path_present(previous):
                    _remove_path(previous)
    except OSError as exc:
        raise FieldPackError(
            "field pack update was committed, but the backup folder could not be "
            f"kept or removed: {backup}; the pack is updated. Remove the backup "
            f"folder before the next update ({exc})"
        ) from exc


def _clean_stale_stage(path: Path, *, expect_dir: bool) -> None:
    if not path.exists() and not is_link_like(path):
        return
    if is_link_like(path):
        _remove_path(path)
        return
    if expect_dir:
        if not path.is_dir():
            raise FieldPackError(f"update staging path is not a folder: {path}")
        _remove_path(path)
    else:
        if not path.is_file():
            raise FieldPackError(f"update staging path is not a file: {path}")
        _remove_path(path)
    if path.exists() or is_link_like(path):
        raise FieldPackError(f"could not remove stale update staging path: {path}")


def _remove_stale_failed(failed: Path) -> None:
    if is_link_like(failed):
        _remove_path(failed)
    elif failed.exists():
        _remove_path(failed)
    if failed.exists() or is_link_like(failed):
        raise FieldPackError(
            f"could not remove the old failed pack copy: {failed}"
        )


def _recover_missing_pack_state(pack_path: Path) -> None:
    """Finish or undo an interrupted commit/rollback that left no pack."""
    previous = _previous_path(pack_path)
    failed = _failed_path(pack_path)
    rollback_stage = _rollback_stage_path(pack_path)
    zip_stage = _zip_update_stage_path(pack_path)
    if is_link_like(previous):
        raise FieldPackError(
            f"the previous pack path is a symbolic link: {previous}"
        )
    if is_link_like(failed):
        raise FieldPackError(f"the failed pack path is a symbolic link: {failed}")
    if (
        rollback_stage.is_dir()
        and not is_link_like(rollback_stage)
        and failed.is_dir()
        and not is_link_like(failed)
    ):
        # A folder rollback stopped after moving the current pack aside and
        # before activating the verified rollback stage.
        try:
            os.replace(rollback_stage, pack_path)
        except OSError as exc:
            raise FieldPackError(
                f"could not finish the interrupted rollback: {exc}"
            ) from None
        _consume_previous_generations(pack_path, 1)
        return
    if failed.is_file() or failed.is_dir():
        # An update or rollback stopped after moving the current pack aside.
        # Restoring the failed copy first is safest: it is the exact previous
        # current pack, and the retained generations stay untouched.
        try:
            os.replace(failed, pack_path)
        except OSError as exc:
            raise FieldPackError(
                f"could not restore the pack after an interrupted rollback: {exc}"
            ) from None
        if zip_stage.exists() or is_link_like(zip_stage):
            _clean_stale_stage(zip_stage, expect_dir=False)
        return
    if previous.is_file():
        # A zip update stopped after moving the pack to generation 1 and
        # before activating the new stage.  Restore it and shift the older
        # history back down to its earlier slots.
        try:
            os.replace(previous, pack_path)
        except OSError as exc:
            raise FieldPackError(
                f"could not restore the pack after an interrupted update: {exc}"
            ) from None
        _compact_previous_slots(pack_path)
        if zip_stage.exists() or is_link_like(zip_stage):
            _clean_stale_stage(zip_stage, expect_dir=False)
        return
    if previous.is_dir():
        raise FieldPackError(
            "the field pack is missing and only a partial previous generation remains; "
            f"restore the folder from {failed} or the previous backup {previous}"
        )


def _recover_before_change(pack_path: Path) -> None:
    """Recover interrupted update or rollback state before changing a pack."""
    if is_link_like(pack_path):
        raise FieldPackError(f"pack path must not be a symbolic link: {pack_path}")
    if not pack_path.exists():
        _recover_missing_pack_state(pack_path)
    if not pack_path.exists():
        return
    if pack_path.is_dir():
        rollback_stage = _rollback_stage_path(pack_path)
        if rollback_stage.exists() or is_link_like(rollback_stage):
            _clean_stale_stage(rollback_stage, expect_dir=True)
        _recover_directory_update(pack_path)
        _compact_previous_slots(pack_path)
        return
    if pack_path.is_file():
        zip_stage = _zip_update_stage_path(pack_path)
        if zip_stage.exists() or is_link_like(zip_stage):
            _clean_stale_stage(zip_stage, expect_dir=False)
        rollback_stage = _rollback_stage_path(pack_path)
        if rollback_stage.exists() or is_link_like(rollback_stage):
            if is_link_like(rollback_stage) or rollback_stage.is_file():
                _remove_path(rollback_stage)
            else:
                raise FieldPackError(
                    f"unexpected rollback staging folder beside a zip pack: {rollback_stage}"
                )
        _compact_previous_slots(pack_path)
        return
    raise FieldPackError(f"field pack must be a zip file or folder: {pack_path}")


def _previous_generation_source(
    pack_path: Path, backups: Sequence[Path], relative: str
) -> Path:
    """Resolve one file for an older folder generation from a backup chain."""
    parts = PurePosixPath(relative).parts
    for backup in backups:
        if is_link_like(backup):
            raise FieldPackError(
                f"previous pack generation must not be a symbolic link: {backup}"
            )
        if not backup.is_dir():
            continue
        files_dir = backup / "files"
        if is_link_like(files_dir):
            raise FieldPackError(
                f"previous pack files must not be a symbolic link: {files_dir}"
            )
        if not files_dir.is_dir():
            continue
        candidate = files_dir
        for part in parts:
            candidate = candidate / part
            if is_link_like(candidate):
                raise FieldPackError(
                    f"previous pack file path is a symbolic link: {relative}"
                )
        if candidate.exists():
            if not candidate.is_file():
                raise FieldPackError(
                    f"previous pack generation is incomplete: {relative}"
                )
            return candidate
    source = pack_path
    for part in parts:
        source = source / part
        if is_link_like(source):
            raise FieldPackError(
                f"previous pack file path is a symbolic link: {relative}"
            )
    if not source.is_file():
        raise FieldPackError(
            f"previous pack generation is incomplete: {relative}"
        )
    return source


def _verify_previous_directory_generation(
    pack_path: Path,
    previous: Path,
    *,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
    fallback_backups: Sequence[Path] = (),
) -> Tuple[Dict[str, Any], bytes, Optional[bytes], Dict[str, Any]]:
    """Verify a folder pack's retained previous generation without writing."""
    if is_link_like(previous) or not previous.is_dir():
        raise FieldPackError(
            f"previous pack generation is not a folder: {previous}"
        )
    journal_path = previous / "journal.json"
    if is_link_like(journal_path) or not journal_path.is_file():
        raise FieldPackError(
            f"previous pack generation has no valid journal: {previous}"
        )
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise FieldPackError(
            f"could not read the previous pack journal: {exc}"
        ) from None
    if (
        not isinstance(journal, dict)
        or journal.get("schema") != 1
        or journal.get("pack") != pack_path.name
        or journal.get("state") != "committed"
    ):
        raise FieldPackError(
            "the previous pack generation metadata is damaged or not committed"
        )
    files_dir = previous / "files"
    if is_link_like(files_dir) or not files_dir.is_dir():
        raise FieldPackError(
            f"previous pack generation files are missing: {files_dir}"
        )
    manifest_path = files_dir / MANIFEST_NAME
    if is_link_like(manifest_path) or not manifest_path.is_file():
        raise FieldPackError(
            f"previous pack generation has no {MANIFEST_NAME}"
        )
    try:
        if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
            raise FieldPackError(f"{MANIFEST_NAME} is too large")
        manifest_data = manifest_path.read_bytes()
    except OSError as exc:
        raise FieldPackError(
            f"could not read the previous pack manifest: {exc}"
        ) from None
    manifest = _parse_manifest_bytes(manifest_data)
    old_signed_raw = journal.get("old_signed")
    if old_signed_raw is not None and not isinstance(old_signed_raw, bool):
        raise FieldPackError("the previous pack journal has an invalid old_signed field")
    old_signed = (
        bool(old_signed_raw) if old_signed_raw is not None else (files_dir / SIGNATURE_NAME).exists()
    )
    signature_path = files_dir / SIGNATURE_NAME
    if is_link_like(signature_path):
        raise FieldPackError(f"{SIGNATURE_NAME} in the previous pack must not be a symbolic link")
    signature_data: Optional[bytes] = None
    if old_signed:
        if not signature_path.is_file():
            raise FieldPackError(
                "the previous signed pack generation is missing its signature"
            )
        try:
            if signature_path.stat().st_size > MAX_SIGNATURE_BYTES:
                raise FieldPackError(f"{SIGNATURE_NAME} is too large")
            signature_data = signature_path.read_bytes()
        except OSError as exc:
            raise FieldPackError(
                f"could not read the previous pack signature: {exc}"
            ) from None
    elif signature_path.exists():
        raise FieldPackError(
            "the previous pack backup has an unexpected signature file"
        )
    status = _evaluate_signature(manifest_data, signature_data, trusted_keys)
    _check_signature_status(status, require_signature=require_signature)

    expected = {entry["path"]: entry for entry in manifest["files"]}
    allowed = set(expected) | {MANIFEST_NAME}
    if old_signed:
        allowed.add(SIGNATURE_NAME)
    actual: Dict[str, Path] = {}
    for directory, dirnames, filenames in os.walk(files_dir, followlinks=False):
        current = Path(directory)
        for name in list(dirnames):
            candidate = current / name
            if is_link_like(candidate):
                raise FieldPackError(
                    f"symbolic links are not allowed in the previous pack: "
                    f"{candidate.relative_to(files_dir).as_posix()}"
                )
        for name in filenames:
            candidate = current / name
            relative = candidate.relative_to(files_dir).as_posix()
            if is_link_like(candidate):
                raise FieldPackError(
                    f"symbolic links are not allowed in the previous pack: {relative}"
                )
            try:
                mode = candidate.lstat().st_mode
            except OSError as exc:
                raise FieldPackError(
                    f"could not inspect the previous pack file {relative}: {exc}"
                ) from exc
            if not stat.S_ISREG(mode):
                raise FieldPackError(
                    f"special files are not allowed in the previous pack: {relative}"
                )
            actual[relative] = candidate
    extra = sorted(set(actual) - allowed)
    if extra:
        raise FieldPackError(
            f"previous pack backup has an unexpected file: {extra[0]}"
        )
    if MANIFEST_NAME not in actual:
        raise FieldPackError(f"previous pack generation has no {MANIFEST_NAME}")
    for relative, entry in expected.items():
        source = _previous_generation_source(
            pack_path, [previous, *fallback_backups], relative
        )
        try:
            size = source.stat().st_size
        except OSError as exc:
            raise FieldPackError(
                f"could not read previous pack file {relative}: {exc}"
            ) from exc
        if size != int(entry["size"]) or _sha256_file(source) != entry["sha256"]:
            raise FieldPackError(
                f"previous pack generation is damaged: {relative}"
            )
    return manifest, manifest_data, signature_data, status


def rollback_pack(
    pack_path: Path,
    *,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
    generation: int = 1,
) -> PackRollbackResult:
    """Restore one retained previous generation of a field pack.

    Generation 1 is the newest previous generation.  Up to
    :data:`MAX_PREVIOUS_GENERATIONS` older generations can be selected with
    *generation*.  The selected generation is verified (files, manifest, and
    signature when present) before anything changes.  The failed current pack
    is kept beside the pack as ``.<name>.field-pack-failed`` for diagnosis.
    Signed packs restore the selected manifest and signature exactly.
    """
    if isinstance(generation, bool) or not isinstance(generation, int):
        raise FieldPackError("rollback generation must be a whole number")
    if generation < 1 or generation > MAX_PREVIOUS_GENERATIONS:
        raise FieldPackError(
            "rollback generation must be between 1 and "
            f"{MAX_PREVIOUS_GENERATIONS}"
        )
    pack_path = Path(pack_path).expanduser()
    if is_link_like(pack_path):
        raise FieldPackError(f"pack path must not be a symbolic link: {pack_path}")
    if not pack_path.parent.is_dir():
        raise FieldPackError(
            f"field pack folder was not found: {pack_path.parent}"
        )
    lock_path = pack_path.parent / f".{pack_path.name}.field-pack-update.lock"
    descriptor = _acquire_install_lock(lock_path, label="rollback")
    try:
        harden_file(lock_path)
        _recover_before_change(pack_path)
        if is_link_like(pack_path):
            raise FieldPackError(
                f"pack path must not be a symbolic link: {pack_path}"
            )
        if not pack_path.exists():
            raise FieldPackError(f"field pack was not found: {pack_path}")
        if not pack_path.is_dir() and not pack_path.is_file():
            raise FieldPackError(
                f"field pack must be a zip file or folder: {pack_path}"
            )
        is_zip = not pack_path.is_dir()
        previous = _previous_generation_path(pack_path, generation)
        if is_link_like(previous):
            raise FieldPackError(
                f"previous pack generation must not be a symbolic link: {previous}"
            )
        if not previous.exists():
            detail = "" if generation == 1 else f" at generation {generation}"
            raise FieldPackError(
                "no previous field pack generation is available to roll back to"
                + detail
            )
        failed = _failed_path(pack_path)
        if is_zip:
            if not previous.is_file():
                raise FieldPackError(
                    f"previous pack generation is not a zip file: {previous}"
                )
            report = verify_pack(
                previous,
                trusted_keys=trusted_keys,
                require_signature=require_signature,
            )
            _remove_stale_failed(failed)
            try:
                os.replace(pack_path, failed)
            except OSError as exc:
                raise FieldPackError(
                    f"could not quarantine the current pack: {exc}"
                ) from exc
            try:
                os.replace(previous, pack_path)
            except BaseException as exc:
                if failed.exists() and not pack_path.exists():
                    try:
                        os.replace(failed, pack_path)
                    except OSError:
                        pass
                if not pack_path.exists() and failed.exists():
                    raise FieldPackError(
                        "rollback failed and the current pack could not be restored; "
                        f"kept at {failed}"
                    ) from exc
                raise FieldPackError(
                    "rollback failed; the current pack was restored: " + str(exc)
                ) from exc
            try:
                _consume_previous_generations(pack_path, generation)
            except FieldPackError as exc:
                raise FieldPackError(
                    "field pack was rolled back, but older previous generations "
                    f"could not be cleaned up: {exc}"
                ) from exc
            signature_fields = _report_signature_fields(
                report, required=require_signature
            )
            return PackRollbackResult(
                pack=pack_path,
                manifest=report.manifest,
                files=report.files,
                bytes=report.bytes,
                zip=True,
                restored_from=str(previous),
                failed_copy=str(failed),
                signed=signature_fields["signed"],
                signature_key_id=signature_fields["signature_key_id"],
                signature_verified=signature_fields["signature_verified"],
                signature_status=signature_fields["signature_status"],
                signature_trusted=signature_fields["signature_trusted"],
                signature_required=signature_fields["signature_required"],
                signature_error=signature_fields["signature_error"],
                generation=generation,
                previous_generations=tuple(
                    str(path) for path in _previous_generation_paths(pack_path)
                ),
            )

        if not previous.is_dir():
            raise FieldPackError(
                f"previous pack generation is not a folder: {previous}"
            )
        fallback_backups = [
            _previous_generation_path(pack_path, slot)
            for slot in range(generation - 1, 0, -1)
            if _path_present(_previous_generation_path(pack_path, slot))
        ]
        manifest, manifest_data, signature_data, status = (
            _verify_previous_directory_generation(
                pack_path,
                previous,
                trusted_keys=trusted_keys,
                require_signature=require_signature,
                fallback_backups=fallback_backups,
            )
        )
        stage = _rollback_stage_path(pack_path)
        if stage.exists() or is_link_like(stage):
            raise FieldPackError(
                f"rollback staging path already exists: {stage}"
            )
        ensure_private_dir(stage)
        stage_ready = False
        failed_created = False
        try:
            for entry in manifest["files"]:
                relative = entry["path"]
                source = _previous_generation_source(
                    pack_path, [previous, *fallback_backups], relative
                )
                if not source.is_file() or is_link_like(source):
                    raise FieldPackError(
                        f"previous pack file is missing or unsafe: {relative}"
                    )
                destination = stage.joinpath(*PurePosixPath(relative).parts)
                ensure_private_dir(destination.parent)
                try:
                    os.link(source, destination)
                except OSError:
                    try:
                        shutil.copyfile(source, destination)
                    except OSError as exc:
                        raise FieldPackError(
                            f"could not restore previous pack file {relative}: {exc}"
                        ) from None
                mode = 0o700 if entry["executable"] else 0o600
                try:
                    os.chmod(destination, mode)
                except OSError:
                    pass
                harden_file(destination, mode)
            _atomic_write_bytes(stage / MANIFEST_NAME, manifest_data)
            if signature_data is not None:
                _atomic_write_bytes(stage / SIGNATURE_NAME, signature_data)
            verify_pack(
                stage,
                trusted_keys=trusted_keys,
                require_signature=bool(require_signature or status["signed"]),
            )
            stage_ready = True
            _remove_stale_failed(failed)
            os.replace(pack_path, failed)
            failed_created = True
            try:
                os.replace(stage, pack_path)
            except BaseException as exc:
                if failed.exists() and not pack_path.exists():
                    try:
                        os.replace(failed, pack_path)
                        failed_created = False
                    except OSError as restore_exc:
                        raise FieldPackError(
                            "rollback failed and the current pack could not be restored; "
                            f"kept at {failed}; verified rollback stage kept at {stage}: "
                            f"{restore_exc}"
                        ) from exc
                raise FieldPackError(
                    "rollback failed; the current pack was restored: " + str(exc)
                ) from exc
        except FieldPackError:
            if not failed_created:
                _remove_path(stage)
            raise
        except BaseException as exc:
            if not failed_created:
                _remove_path(stage)
            raise FieldPackError(
                "rollback failed; the current pack was restored: " + str(exc)
            ) from exc
        if not stage_ready:
            _remove_path(stage)
        try:
            _consume_previous_generations(pack_path, generation)
        except FieldPackError as exc:
            raise FieldPackError(
                "field pack was rolled back, but older previous generations "
                f"could not be cleaned up: {exc}"
            ) from exc
        signature_fields = _signature_status_fields(
            status, required=require_signature
        )
        return PackRollbackResult(
            pack=pack_path,
            manifest=manifest,
            files=manifest["totals"]["files"],
            bytes=manifest["totals"]["bytes"],
            zip=False,
            restored_from=str(previous),
            failed_copy=str(failed),
            signed=signature_fields["signed"],
            signature_key_id=signature_fields["signature_key_id"],
            signature_verified=signature_fields["signature_verified"],
            signature_status=signature_fields["signature_status"],
            signature_trusted=signature_fields["signature_trusted"],
            signature_required=signature_fields["signature_required"],
            signature_error=signature_fields["signature_error"],
            generation=generation,
            previous_generations=tuple(
                str(path) for path in _previous_generation_paths(pack_path)
            ),
        )
    finally:
        _release_install_lock(lock_path, descriptor)


def _stage_update_zip(
    pack_path: Path,
    temporary: Path,
    manifest: Mapping[str, Any],
    write_items: Mapping[str, Mapping[str, Any]],
    reused: Sequence[str],
    zip_time: Tuple[int, int, int, int, int, int],
    *,
    signature_bytes: Optional[bytes] = None,
) -> None:
    reused_set = set(reused)
    try:
        with zipfile.ZipFile(pack_path, "r") as old_archive, zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_STORED, allowZip64=True
        ) as archive:
            for entry in manifest["files"]:
                relative = entry["path"]
                executable = bool(entry["executable"])
                info = zipfile.ZipInfo(relative, date_time=zip_time)
                info.compress_type = zipfile.ZIP_STORED
                info.external_attr = ((0o700 if executable else 0o600) & 0xFFFF) << 16
                force64 = int(entry["size"]) >= 0x80000000
                with archive.open(info, "w", force_zip64=force64) as target:
                    if relative in reused_set:
                        try:
                            old_info = old_archive.getinfo(relative)
                        except KeyError:
                            raise FieldPackError(
                                f"old pack file is missing: {relative}"
                            ) from None
                        try:
                            with old_archive.open(old_info) as reader:
                                shutil.copyfileobj(reader, target, CHUNK)
                        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                            raise FieldPackError(
                                f"could not reuse {relative}: {exc}"
                            ) from None
                    else:
                        item = write_items.get(relative)
                        if item is None:
                            raise FieldPackError(f"pack item {relative!r} has no content")
                        source = item.get("source")
                        content = item.get("content")
                        digest = hashlib.sha256()
                        size = 0
                        if source is not None:
                            try:
                                with Path(source).open("rb") as reader:
                                    for chunk in iter(lambda: reader.read(CHUNK), b""):
                                        digest.update(chunk)
                                        target.write(chunk)
                                        size += len(chunk)
                            except OSError as exc:
                                raise FieldPackError(
                                    f"could not read {relative}: {exc}"
                                ) from None
                        elif content is not None:
                            digest.update(content)
                            target.write(content)
                            size = len(content)
                        else:
                            raise FieldPackError(f"pack item {relative!r} has no content")
                        if size != int(entry["size"]) or digest.hexdigest() != entry["sha256"]:
                            raise FieldPackError(
                                f"source file changed during update: {relative}"
                            )
            manifest_bytes = _manifest_bytes(manifest)
            manifest_info = zipfile.ZipInfo(MANIFEST_NAME, date_time=zip_time)
            manifest_info.compress_type = zipfile.ZIP_STORED
            manifest_info.external_attr = (0o600 & 0xFFFF) << 16
            archive.writestr(manifest_info, manifest_bytes)
            if signature_bytes is not None:
                signature_info = zipfile.ZipInfo(
                    SIGNATURE_NAME, date_time=zip_time
                )
                signature_info.compress_type = zipfile.ZIP_STORED
                signature_info.external_attr = (0o600 & 0xFFFF) << 16
                archive.writestr(signature_info, signature_bytes)
    except FieldPackError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise FieldPackError(f"could not write updated field pack zip: {exc}") from exc


def update_pack(
    pack_path: Path,
    source_root: Path,
    *,
    version: Optional[str] = None,
    platform: Optional[str] = None,
    created: Optional[str] = None,
    workspace: Optional[Path] = None,
    library_dir: Optional[str] = None,
    include_runtime: bool = True,
    models: Any = KEEP_UNCHANGED,
    library_files: Any = KEEP_UNCHANGED,
    include_readme: bool = True,
    readme: Optional[str] = None,
    dry_run: bool = False,
    hook: Optional[Callable[[str], None]] = None,
    trusted_keys: Optional[Mapping[str, Any]] = None,
    require_signature: bool = False,
    signing_key: Any = None,
    allow_unsigned: bool = False,
    keep_previous: Union[bool, int] = True,
    keep_previous_count: Optional[int] = None,
) -> PackUpdateResult:
    """Refresh an existing verified field pack in place.

    By default the runtime and README are rebuilt from *source_root*; existing
    model and library entries stay in the pack unchanged.  Pass ``models`` or
    ``library_files`` to replace that part (``models=None`` includes every
    ``.gguf`` from the source, an empty list removes that kind), or
    ``include_runtime=False`` / ``include_readme=False`` to keep the old
    entries.  ``version`` defaults to this app version and ``platform`` keeps
    the old pack platform.

    Unchanged files (same path, size, SHA-256, and executable flag) are reused.
    A folder pack is updated in place: unchanged files stay where they are,
    changed and removed files move to a private backup folder beside the pack,
    and a journal restores the old pack if the update stops partway through.
    A zip pack is rebuilt in a temporary file with the stored bytes, verified,
    and swapped in.  On any failure the existing pack at *pack_path* stays
    unchanged.

    By default one previous generation is retained beside the pack for
    :func:`rollback_pack`; pass ``keep_previous=False`` to remove all retained
    generations.  Pass a whole number (or ``keep_previous_count``) to retain
    that many generations, up to :data:`MAX_PREVIOUS_GENERATIONS`.  A signed
    pack is re-signed when *signing_key* is given.  Without a signing key, an
    update that changes a signed manifest is refused unless *allow_unsigned* is
    true, which drops the signature.
    """
    pack_path = Path(pack_path).expanduser()
    source_root = Path(source_root).expanduser()
    if workspace is not None:
        workspace = Path(workspace).expanduser()
    if is_link_like(pack_path):
        raise FieldPackError(f"pack path must not be a symbolic link: {pack_path}")
    if (
        not pack_path.exists()
        and not dry_run
        and pack_path.parent.is_dir()
        and not is_link_like(pack_path.parent)
    ):
        lock_path = pack_path.parent / f".{pack_path.name}.field-pack-update.lock"
        descriptor = _acquire_install_lock(lock_path, label="update")
        try:
            harden_file(lock_path)
            _recover_before_change(pack_path)
        finally:
            _release_install_lock(lock_path, descriptor)
    if not pack_path.exists():
        raise FieldPackError(f"field pack was not found: {pack_path}")
    if not pack_path.is_dir() and not pack_path.is_file():
        raise FieldPackError(f"field pack must be a zip file or folder: {pack_path}")
    is_zip = not pack_path.is_dir()
    if is_link_like(source_root):
        raise FieldPackError(f"source folder must not be a symbolic link: {source_root}")
    if not source_root.is_dir():
        raise FieldPackError(f"source folder was not found: {source_root}")
    if library_dir is not None:
        library_dir = _clean_text(library_dir, "library_dir", limit=120)
        if Path(library_dir).is_absolute() or ".." in PurePosixPath(
            library_dir.replace("\\", "/")
        ).parts:
            raise FieldPackError("library_dir must be a relative folder name")
    if readme is not None and not isinstance(readme, str):
        raise FieldPackError("readme must be text")
    if readme is not None and any(ord(ch) < 32 and ch not in "\n\r\t" for ch in readme):
        raise FieldPackError("readme must not contain control characters")
    if readme is not None and len(readme.encode("utf-8")) > 256 * 1024:
        raise FieldPackError("readme is too long (maximum 256 KB)")
    keep_count = _normalize_previous_count(keep_previous, keep_previous_count)
    signing_seed = _signing_seed(signing_key) if signing_key is not None else None
    operation_trusted = _trusted_public_keys(
        trusted_keys, signing_seed=signing_seed
    )

    def _execute() -> PackUpdateResult:
        if not dry_run:
            _recover_before_change(pack_path)
        elif not is_zip and _update_backup_dir(pack_path).exists():
            raise FieldPackError(
                "an interrupted update was found beside the pack; run the update "
                "again without --dry-run to recover it"
            )
        report = verify_pack(
            pack_path,
            trusted_keys=operation_trusted,
            require_signature=require_signature,
        )
        old_manifest = report.manifest
        _bundle_manifest, old_manifest_bytes, old_signature_bytes = (
            _read_manifest_bundle(pack_path)
        )
        runtime_version = (
            _runtime_version(source_root)
            if include_runtime
            else old_manifest["runtime_version"]
        )
        version_value = _clean_text(
            version if version is not None else __version__, "version", limit=120
        )
        platform_value = _clean_text(
            platform if platform is not None else old_manifest["platform"],
            "platform",
            limit=60,
        )
        if platform_value != "any" and not PLATFORM_RE.fullmatch(platform_value):
            raise FieldPackError("platform must look like linux-x64, windows-arm64, or any")
        created_value = _clean_text(
            created if created is not None else _now_iso(), "created", limit=40
        )

        old_files: List[Dict[str, Any]] = list(old_manifest["files"])
        old_by_path = {entry["path"]: entry for entry in old_files}
        old_by_kind: Dict[str, List[Dict[str, Any]]] = {
            "runtime": [],
            "model": [],
            "library": [],
            "document": [],
        }
        for entry in old_files:
            old_by_kind.setdefault(entry["kind"], []).append(entry)

        models_replaced = models is not KEEP_UNCHANGED
        if not models_replaced:
            models_for_plan: Any = []
        elif models is None:
            models_for_plan = None
        else:
            models_for_plan = _as_items(models, "models")
        library_replaced = library_files is not KEEP_UNCHANGED
        library_for_plan: List[Any] = (
            _as_items(library_files, "library_files") if library_replaced else []
        )
        need_source = (
            include_runtime
            or (
                models_replaced
                and (models_for_plan is None or len(models_for_plan) > 0)
            )
            or (library_replaced and len(library_for_plan) > 0)
        )
        source_plan: List[Dict[str, Any]] = []
        if need_source:
            source_plan = _build_plan(
                source_root,
                workspace=workspace,
                library_root=None,
                library_dir=library_dir,
                include_runtime=bool(include_runtime),
                models=models_for_plan,
                library_files=library_for_plan,
                include_readme=False,
                readme=None,
                runtime_version=runtime_version,
            )

        combined: Dict[str, Dict[str, Any]] = {}

        def _add(item: Dict[str, Any]) -> None:
            key = str(item["path"]).casefold()
            if key in combined:
                raise FieldPackError(f"duplicate pack path: {item['path']!r}")
            combined[key] = item

        for item in source_plan:
            path_text = str(item["path"])
            source = item.get("source")
            content = item.get("content")
            if source is not None:
                size, digest = _hash_source_entry(Path(source), path_text)
            elif content is not None:
                size, digest = len(content), _sha256_bytes(content)
            else:
                raise FieldPackError(f"pack item {path_text!r} has no content")
            new_item = dict(item)
            new_item["size"] = size
            new_item["sha256"] = digest
            new_item["carried"] = False
            _add(new_item)

        carried_entries: List[Dict[str, Any]] = []
        if not include_runtime:
            carried_entries.extend(old_by_kind.get("runtime", []))
        if not models_replaced:
            carried_entries.extend(old_by_kind.get("model", []))
        if not library_replaced:
            carried_entries.extend(old_by_kind.get("library", []))
        if not include_readme:
            carried_entries.extend(old_by_kind.get("document", []))
        for entry in carried_entries:
            _add(
                {
                    "path": entry["path"],
                    "kind": entry["kind"],
                    "source": None,
                    "content": None,
                    "executable": bool(entry["executable"]),
                    "size": int(entry["size"]),
                    "sha256": entry["sha256"],
                    "carried": True,
                }
            )

        if include_readme:
            if readme is not None:
                text_bytes = readme.encode("utf-8")
            else:
                plan_for_readme = sorted(
                    combined.values(), key=lambda item: str(item["path"])
                )
                text_bytes = _default_readme(
                    version=version_value,
                    platform=platform_value,
                    created=created_value,
                    runtime_version=runtime_version,
                    plan=plan_for_readme,
                ).encode("utf-8")
            _add(
                {
                    "path": README_NAME,
                    "kind": "document",
                    "source": None,
                    "content": text_bytes,
                    "executable": False,
                    "size": len(text_bytes),
                    "sha256": _sha256_bytes(text_bytes),
                    "carried": False,
                }
            )

        if not any(
            item["kind"] in ("runtime", "model", "library")
            for item in combined.values()
        ):
            raise FieldPackError(
                "a field pack needs at least one runtime, model, or library file"
            )

        manifest_files = [
            {
                "path": item["path"],
                "kind": item["kind"],
                "size": int(item["size"]),
                "sha256": item["sha256"],
                "executable": bool(item["executable"]),
                "required": True,
            }
            for item in sorted(combined.values(), key=lambda entry: str(entry["path"]))
        ]
        manifest = _make_manifest(
            version=version_value,
            platform=platform_value,
            created=created_value,
            app_version=__version__,
            runtime_version=runtime_version,
            files=manifest_files,
        )
        manifest_by_path = {entry["path"]: entry for entry in manifest["files"]}
        reused: List[str] = []
        changed: List[str] = []
        write_items: Dict[str, Dict[str, Any]] = {}
        for entry in manifest["files"]:
            path_text = entry["path"]
            item = combined[path_text.casefold()]
            old_entry = old_by_path.get(path_text)
            can_reuse = (
                old_entry is not None
                and old_entry["kind"] == entry["kind"]
                and int(old_entry["size"]) == int(entry["size"])
                and old_entry["sha256"] == entry["sha256"]
                and bool(old_entry["executable"]) == bool(entry["executable"])
            )
            if can_reuse:
                reused.append(path_text)
            else:
                if item.get("carried"):
                    raise FieldPackError(
                        f"old pack entry {path_text!r} could not be reused safely"
                    )
                changed.append(path_text)
                write_items[path_text] = item
        removed = sorted(set(old_by_path) - set(manifest_by_path))
        bytes_written = sum(int(manifest_by_path[p]["size"]) for p in changed)
        bytes_reused = sum(int(manifest_by_path[p]["size"]) for p in reused)
        manifest_data = _manifest_bytes(manifest)
        signing_key_id = (
            _key_material(signing_seed)[0] if signing_seed is not None else ""
        )
        result_signed = False
        result_verified = False
        result_trusted = False
        result_status = "unsigned"
        result_error = ""
        if signing_seed is not None:
            new_signature_bytes: Optional[bytes] = _signature_bytes(
                signing_seed, manifest_data
            )
            result_signed = True
            result_verified = True
            result_trusted = True
            result_status = "trusted"
        elif report.signed:
            if manifest_data == old_manifest_bytes and old_signature_bytes is not None:
                new_signature_bytes = old_signature_bytes
                result_signed = True
                signing_key_id = report.signature_key_id
                kept_fields = _report_signature_fields(
                    report, required=require_signature
                )
                result_verified = kept_fields["signature_verified"]
                result_status = kept_fields["signature_status"]
                result_trusted = kept_fields["signature_trusted"]
                result_error = kept_fields["signature_error"]
            elif allow_unsigned:
                new_signature_bytes = None
            else:
                raise FieldPackError(
                    "this field pack is signed; pass a signing key to re-sign the "
                    "update, or allow_unsigned=True to drop the signature"
                )
        else:
            new_signature_bytes = None
        result = PackUpdateResult(
            pack=pack_path,
            manifest=manifest,
            files=manifest["totals"]["files"],
            bytes=manifest["totals"]["bytes"],
            zip=is_zip,
            dry_run=bool(dry_run),
            changed=tuple(changed),
            reused=tuple(reused),
            removed=tuple(removed),
            bytes_written=bytes_written,
            bytes_reused=bytes_reused,
            signed=result_signed,
            signature_key_id=signing_key_id,
            signature_verified=result_verified,
            signature_status=result_status,
            signature_trusted=result_trusted,
            signature_required=require_signature,
            signature_error=result_error,
        )
        if dry_run:
            return result

        hook_fn = hook or (lambda _stage: None)
        if is_zip:
            zip_time = _zip_date_time(created_value)
            stage = _zip_update_stage_path(pack_path)
            stage_created: Optional[Path] = None
            try:
                if stage.exists() or is_link_like(stage):
                    _clean_stale_stage(stage, expect_dir=False)
                flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                if hasattr(os, "O_BINARY"):
                    flags |= os.O_BINARY
                descriptor = os.open(str(stage), flags, 0o600)
                os.close(descriptor)
                stage_created = stage
                harden_file(stage)
                _stage_update_zip(
                    pack_path,
                    stage,
                    manifest,
                    write_items,
                    reused,
                    zip_time,
                    signature_bytes=new_signature_bytes,
                )
                _fsync_file(stage)
                verify_pack(
                    stage,
                    trusted_keys=operation_trusted,
                    require_signature=bool(require_signature or result_signed),
                )
                hook_fn("staged")
                hook_fn("before_commit")
                previous = _previous_path(pack_path)
                if keep_count > 0:
                    _rotate_previous_slots(pack_path, keep_count)
                    try:
                        os.replace(pack_path, previous)
                        try:
                            os.replace(stage, pack_path)
                        except BaseException:
                            if _path_present(previous) and not pack_path.exists():
                                try:
                                    os.replace(previous, pack_path)
                                except OSError:
                                    pass
                            if pack_path.exists():
                                _compact_previous_slots(pack_path)
                            raise
                        stage_created = None
                        result = replace(
                            result,
                            previous=str(previous),
                            previous_generations=tuple(
                                str(path)
                                for path in _previous_generation_paths(pack_path)
                            ),
                        )
                    except BaseException:
                        if pack_path.exists():
                            try:
                                _compact_previous_slots(pack_path)
                            except FieldPackError:
                                pass
                        raise
                else:
                    os.replace(stage, pack_path)
                    stage_created = None
                    _rotate_previous_slots(pack_path, 0)
                    result = replace(result, previous="", previous_generations=())
                return result
            except BaseException as exc:
                if pack_path.exists():
                    try:
                        _compact_previous_slots(pack_path)
                    except FieldPackError:
                        pass
                raise FieldPackError(
                    "field pack update failed; the previous pack was left unchanged: "
                    + str(exc)
                ) from exc
            finally:
                if stage_created is not None:
                    _remove_path(stage_created)
        _update_directory_pack(
            pack_path,
            manifest,
            write_items,
            changed,
            removed,
            old_by_path,
            hook_fn,
            old_has_signature=bool(old_signature_bytes is not None),
            signature_bytes=new_signature_bytes,
            keep_previous=keep_count,
            trusted_keys=operation_trusted,
            require_signature=require_signature,
        )
        previous_kept = _previous_generation_paths(pack_path)
        return replace(
            result,
            previous=str(previous_kept[0]) if previous_kept else "",
            previous_generations=tuple(str(path) for path in previous_kept),
        )

    if dry_run:
        return _execute()
    lock_path = pack_path.parent / f".{pack_path.name}.field-pack-update.lock"
    descriptor = _acquire_install_lock(lock_path, label="update")
    try:
        harden_file(lock_path)
        return _execute()
    finally:
        _release_install_lock(lock_path, descriptor)
