"""Verified USB field packs for offline OffGrid installs and updates.

A field pack carries the pieces a computer with no internet needs: the pinned
llama.cpp runtime, one or more chosen GGUF models, and selected files from the
offline library.  Built-in lessons ship in the OffGrid code and are not copied.

A pack is either a directory or a zip file with a ``field-pack.json`` manifest.
Every file is listed with its size and SHA-256.  Verification rejects missing,
extra, changed, symlinked, or unsafe paths before an install touches the
target.  Installation keeps ``.offgrid`` and other user state untouched, backs
up replaced runtime, model, and library files, and puts the old version back
when any step fails.  Updating an existing pack rebuilds only the requested
parts, reuses unchanged files, and leaves the old pack unchanged on failure.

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
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from . import __version__
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file

SCHEMA = "offgrid.field-pack/1"
INSTALL_SCHEMA = "offgrid.field-pack-install/1"
MANIFEST_NAME = "field-pack.json"
README_NAME = "README.txt"
DEFAULT_LIBRARY_DIR = "offgrid-library"
RUNTIME_PREFIX = "runtime/llama/"
MODELS_PREFIX = "models/"
LIBRARY_PREFIX = "library/"
KINDS = ("runtime", "model", "library", "document")
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_FILES = 10000
BACKUP_KEEP = 3
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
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

    def as_dict(self) -> Dict[str, Any]:
        return {
            "output": str(self.output),
            "version": self.manifest["version"],
            "platform": self.manifest["platform"],
            "files": self.files,
            "bytes": self.bytes,
            "zip": self.zip,
            "runtime_version": self.manifest["runtime_version"],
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
        }


@dataclass(frozen=True)
class PackReport:
    path: Path
    manifest: Dict[str, Any]
    files: int
    bytes: int
    platform: str
    version: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "path": str(self.path),
            "version": self.version,
            "platform": self.platform,
            "files": self.files,
            "bytes": self.bytes,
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
) -> PackBuildResult:
    """Build a verified field pack directory or zip.

    ``source_root`` is the OffGrid app folder with ``runtime/llama`` and
    ``models``.  ``workspace`` (default ``source_root``) holds the library
    folder.  ``models`` defaults to every ``.gguf`` under ``models/``; pass an
    empty list plus ``include_runtime=False`` for a library-only pack.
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
                manifest_info = zipfile.ZipInfo(MANIFEST_NAME, date_time=zip_time)
                manifest_info.compress_type = zipfile.ZIP_STORED
                manifest_info.external_attr = (0o600 & 0xFFFF) << 16
                archive.writestr(manifest_info, _manifest_bytes(manifest))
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
        _atomic_write_bytes(temporary_dir / MANIFEST_NAME, _manifest_bytes(manifest))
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
                    raise FieldPackError(f"{MANIFEST_NAME} is too large")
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


def _verify_zip(pack_path: Path, platform: Optional[str]) -> PackReport:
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
        data, _digest, _size = _read_zip_member_hash(archive, manifest_info, limit=MAX_MANIFEST_BYTES)
        manifest = _parse_manifest_bytes(data)
        expected = {entry["path"]: entry for entry in manifest["files"]}
        expected_with_manifest = set(expected) | {MANIFEST_NAME}
        extra_files = sorted(set(members) - expected_with_manifest)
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
            if not any(path.startswith(prefix) for path in expected_with_manifest):
                raise FieldPackError(f"unexpected folder: {directory}")
        if platform is not None and manifest["platform"] not in ("any", platform):
            raise FieldPackError(
                f"this pack is for {manifest['platform']}, not {platform}"
            )
        return PackReport(
            path=pack_path,
            manifest=manifest,
            files=manifest["totals"]["files"],
            bytes=manifest["totals"]["bytes"],
            platform=manifest["platform"],
            version=manifest["version"],
        )


def _verify_directory(pack_path: Path, platform: Optional[str]) -> PackReport:
    manifest_path = pack_path / MANIFEST_NAME
    if is_link_like(manifest_path):
        raise FieldPackError(f"{MANIFEST_NAME} must not be a symbolic link")
    if not manifest_path.is_file():
        raise FieldPackError(f"{MANIFEST_NAME} is missing from the pack folder")
    try:
        if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
            raise FieldPackError(f"{MANIFEST_NAME} is too large")
        manifest = _parse_manifest_bytes(manifest_path.read_bytes())
    except OSError as exc:
        raise FieldPackError(f"could not read {MANIFEST_NAME}: {exc}") from exc
    expected = {entry["path"]: entry for entry in manifest["files"]}
    expected_with_manifest = set(expected) | {MANIFEST_NAME}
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
    extra = sorted(set(actual) - expected_with_manifest)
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
    return PackReport(
        path=pack_path,
        manifest=manifest,
        files=manifest["totals"]["files"],
        bytes=manifest["totals"]["bytes"],
        platform=manifest["platform"],
        version=manifest["version"],
    )


def verify_pack(pack_path: Path, *, platform: Optional[str] = None) -> PackReport:
    """Verify a pack fully and return its manifest report.

    Raises :class:`FieldPackError` when a file is missing, extra, changed, or
    unsafe, or when the pack platform does not match *platform* (if given).
    """
    path = Path(pack_path).expanduser()
    if is_link_like(path):
        raise FieldPackError(f"pack path must not be a symbolic link: {path}")
    if path.is_dir():
        return _verify_directory(path, platform)
    if not path.is_file():
        raise FieldPackError(f"field pack was not found: {path}")
    return _verify_zip(path, platform)


def _manifest_from_pack(pack_path: Path) -> Dict[str, Any]:
    path = Path(pack_path).expanduser()
    if is_link_like(path):
        raise FieldPackError(f"pack path must not be a symbolic link: {path}")
    if path.is_dir():
        manifest_path = path / MANIFEST_NAME
        if is_link_like(manifest_path) or not manifest_path.is_file():
            raise FieldPackError(f"{MANIFEST_NAME} is missing from the pack folder")
        try:
            if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
                raise FieldPackError(f"{MANIFEST_NAME} is too large")
            return _parse_manifest_bytes(manifest_path.read_bytes())
        except OSError as exc:
            raise FieldPackError(f"could not read {MANIFEST_NAME}: {exc}") from exc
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
            data, _digest, _size = _read_zip_member_hash(archive, info, limit=MAX_MANIFEST_BYTES)
            return _parse_manifest_bytes(data)
    except FieldPackError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise FieldPackError(f"could not open field pack zip {path}: {exc}") from exc


def describe_pack(pack_path: Path, *, verify: bool = True, platform: Optional[str] = None) -> Dict[str, Any]:
    """Return a compact summary of one pack, verified by default."""
    if verify:
        report = verify_pack(pack_path, platform=platform)
        manifest = report.manifest
    else:
        manifest = _manifest_from_pack(Path(pack_path).expanduser())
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
        "models": [entry["path"][len(MODELS_PREFIX):] for entry in files if entry["kind"] == "model"],
        "library": [entry["path"][len(LIBRARY_PREFIX):] for entry in files if entry["kind"] == "library"],
    }


def list_packs(folder: Path, *, verify: bool = False) -> List[Dict[str, Any]]:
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
            results.append(describe_pack(child, verify=verify))
        except FieldPackError as exc:
            results.append(
                {
                    "path": str(child),
                    "name": child.name,
                    "valid": False,
                    "verified": False,
                    "error": str(exc),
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
) -> InstallReport:
    """Verify and install one pack into *app_root* (and workspace library).

    ``.offgrid`` state and other workspace files are never edited.  Existing
    runtime, model, and library files are backed up before replacement.  On
    any failure the previous files are put back and the error is raised as
    :class:`FieldPackError`.
    """
    pack_path = Path(pack_path).expanduser()
    app_root = Path(app_root).expanduser()
    if workspace is not None:
        workspace = Path(workspace).expanduser()

    platform_now = _platform_tag()
    report = verify_pack(pack_path)
    manifest = report.manifest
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


def _update_journal_bytes(
    pack_path: Path,
    state: str,
    new_paths: Sequence[str],
    backup_paths: Sequence[str],
) -> bytes:
    payload = {
        "schema": 1,
        "pack": pack_path.name,
        "state": state,
        "new_paths": list(new_paths),
        "backup_paths": list(backup_paths),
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
            _remove_committed_backup(backup)
        except OSError as exc:
            raise FieldPackError(
                "the field pack update was committed, but its backup folder could not "
                f"be removed: {backup}; {exc}"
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


def _update_directory_pack(
    pack_path: Path,
    manifest: Mapping[str, Any],
    write_items: Mapping[str, Mapping[str, Any]],
    changed: Sequence[str],
    removed: Sequence[str],
    old_by_path: Mapping[str, Mapping[str, Any]],
    hook: Callable[[str], None],
) -> None:
    """Update a folder pack in place without rewriting unchanged files.

    Files that stay the same are never touched, so this works on FAT/exFAT and
    other systems without hardlinks.  Replaced and removed files move into a
    private backup folder beside the pack.  A journal lets a later update roll
    back if the process stops partway through.
    """
    backup = _update_backup_dir(pack_path)
    if backup.exists() or is_link_like(backup):
        raise FieldPackError(f"an update backup already exists beside the pack: {backup}")
    backup_set = set(removed) | {p for p in changed if p in old_by_path} | {MANIFEST_NAME}
    backup_paths = sorted(backup_set)
    new_paths = sorted(set(changed) | {MANIFEST_NAME})
    ensure_private_dir(backup)
    files_dir = backup / "files"
    try:
        ensure_private_dir(files_dir)
        _atomic_write_bytes(
            backup / "journal.json",
            _update_journal_bytes(pack_path, "prepared", new_paths, backup_paths),
        )
    except BaseException:
        _remove_path(backup)
        raise
    manifest_by_path = {entry["path"]: entry for entry in manifest["files"]}
    try:
        for relative in backup_paths:
            source = pack_path.joinpath(*PurePosixPath(relative).parts)
            if not source.exists() and not is_link_like(source):
                if relative == MANIFEST_NAME or relative in old_by_path:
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
        hook("staged")
        verify_pack(pack_path)
        hook("before_commit")
        _atomic_write_bytes(
            backup / "journal.json",
            _update_journal_bytes(pack_path, "committed", new_paths, backup_paths),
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
        _remove_committed_backup(backup)
    except OSError as exc:
        raise FieldPackError(
            "field pack update was committed, but the backup folder could not be "
            f"removed: {backup}; the pack is updated. Remove the backup folder "
            f"before the next update ({exc})"
        ) from exc


def _stage_update_zip(
    pack_path: Path,
    temporary: Path,
    manifest: Mapping[str, Any],
    write_items: Mapping[str, Mapping[str, Any]],
    reused: Sequence[str],
    zip_time: Tuple[int, int, int, int, int, int],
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
            manifest_info = zipfile.ZipInfo(MANIFEST_NAME, date_time=zip_time)
            manifest_info.compress_type = zipfile.ZIP_STORED
            manifest_info.external_attr = (0o600 & 0xFFFF) << 16
            archive.writestr(manifest_info, _manifest_bytes(manifest))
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
    and swapped in with one atomic replace.  On any failure the existing pack
    at *pack_path* stays unchanged.
    """
    pack_path = Path(pack_path).expanduser()
    source_root = Path(source_root).expanduser()
    if workspace is not None:
        workspace = Path(workspace).expanduser()
    if is_link_like(pack_path):
        raise FieldPackError(f"pack path must not be a symbolic link: {pack_path}")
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

    def _execute() -> PackUpdateResult:
        if not is_zip and not dry_run:
            _recover_directory_update(pack_path)
        elif not is_zip and _update_backup_dir(pack_path).exists():
            raise FieldPackError(
                "an interrupted update was found beside the pack; run the update "
                "again without --dry-run to recover it"
            )
        report = verify_pack(pack_path)
        old_manifest = report.manifest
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
        )
        if dry_run:
            return result

        hook_fn = hook or (lambda _stage: None)
        if is_zip:
            zip_time = _zip_date_time(created_value)
            stage: Optional[Path] = None
            try:
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=f".{pack_path.name}.update-",
                    suffix=".tmp",
                    dir=str(pack_path.parent),
                )
                os.close(descriptor)
                stage = Path(temporary_name)
                harden_file(stage)
                _stage_update_zip(
                    pack_path, stage, manifest, write_items, reused, zip_time
                )
                _fsync_file(stage)
                verify_pack(stage)
                hook_fn("staged")
                hook_fn("before_commit")
                os.replace(stage, pack_path)
                stage = None
                return result
            except BaseException as exc:
                raise FieldPackError(
                    "field pack update failed; the previous pack was left unchanged: "
                    + str(exc)
                ) from exc
            finally:
                if stage is not None:
                    _remove_path(stage)
        _update_directory_pack(
            pack_path,
            manifest,
            write_items,
            changed,
            removed,
            old_by_path,
            hook_fn,
        )
        return result

    if dry_run:
        return _execute()
    lock_path = pack_path.parent / f".{pack_path.name}.field-pack-update.lock"
    descriptor = _acquire_install_lock(lock_path, label="update")
    try:
        harden_file(lock_path)
        return _execute()
    finally:
        _release_install_lock(lock_path, descriptor)
