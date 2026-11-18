"""Sign and verify the portable release manifest.

The release manifest is deliberately outside the ZIP.  A signature stored
inside the archive cannot authenticate the archive by itself: an attacker who
can replace the ZIP can replace its signature and any verifier code in it.  The
signature here is detached, and the public key used by the verifier is pinned
in :mod:`offgrid.release_keys`.

The signature covers the exact canonical JSON bytes of ``offgrid-release.json``.
That manifest binds the release version, artifact name, size and SHA-256, and
the digest of the install manifest inside the ZIP.  The artifact digest binds
every byte of the ZIP; the install manifest check catches a damaged or
inconsistently built archive.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Mapping, Optional, Tuple

from . import _ed25519, install_manifest
from .release_keys import PINNED_PUBLIC_KEYS

SCHEMA = "offgrid.release/1"
MANIFEST_NAME = "offgrid-release.json"
SIGNATURE_NAME = f"{MANIFEST_NAME}.sig"
SIGNATURE_MAGIC = "offgrid.release-signature/1"
SIGNATURE_ALGORITHM = "ed25519"
SIGNATURE_DOMAIN = b"offgrid-release-v1\n"
MAX_MANIFEST_BYTES = 128 * 1024
MAX_SIGNATURE_BYTES = 4096
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
SIGNATURE_RE = re.compile(r"^[0-9a-f]{128}$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+~-]{0,63}$")
TAG_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+~-]{0,63}$")
KEY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CREATED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class ReleaseError(ValueError):
    """A release manifest, signature, or artifact is invalid."""


@dataclass(frozen=True)
class ReleaseReport:
    """The result of verifying a signed portable release."""

    version: str
    tag: str
    key_id: str
    artifact: str
    artifact_size: int
    artifact_sha256: str
    install_manifest_sha256: str
    checked_files: int

    def as_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "tag": self.tag,
            "key_id": self.key_id,
            "artifact": self.artifact,
            "artifact_size": self.artifact_size,
            "artifact_sha256": self.artifact_sha256,
            "install_manifest_sha256": self.install_manifest_sha256,
            "checked_files": self.checked_files,
        }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ReleaseError(f"could not read {path}: {exc}") from exc
    return digest.hexdigest()


def _safe_file(path: Path, label: str) -> Path:
    path = Path(path)
    try:
        if path.is_symlink():
            raise ReleaseError(f"{label} must not be a symlink: {path}")
        if not path.is_file():
            raise ReleaseError(f"{label} is not a regular file: {path}")
    except OSError as exc:
        raise ReleaseError(f"could not inspect {label} {path}: {exc}") from exc
    return path


def _safe_basename(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ReleaseError(f"{label} must be a non-empty string")
    if "\\" in value or "/" in value or value in (".", ".."):
        raise ReleaseError(f"{label} must be a file name, not a path")
    if any(char in value for char in "\x00\r\n"):
        raise ReleaseError(f"{label} contains an unsafe character")
    return value


def _string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ReleaseError(f"{label} must be a non-empty string")
    return value


def _size(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ReleaseError(f"{label} must be a positive integer")
    return value


def _hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not HEX_RE.fullmatch(value):
        raise ReleaseError(f"{label} must be a lowercase SHA-256")
    return value


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ReleaseError(f"{label} must be an object")
    return value


def manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    """The exact canonical bytes that are signed and written."""
    return (
        json.dumps(dict(manifest), ensure_ascii=True, indent=2, sort_keys=True)
        + "\n"
    ).encode("utf-8")


def manifest_digest(manifest: Mapping[str, Any]) -> str:
    """Return the SHA-256 of the canonical release manifest bytes."""
    return _sha256(manifest_bytes(manifest))


def key_id_for_public_key(public_key: bytes) -> str:
    """Return the stable ID used to select a pinned Ed25519 public key."""
    if len(public_key) != 32:
        raise ReleaseError("an Ed25519 public key must be 32 bytes")
    return "ed25519-" + hashlib.sha256(public_key).hexdigest()[:32]


def public_key_bytes(value: Any) -> bytes:
    """Decode a 64-character hex Ed25519 public key."""
    if isinstance(value, bytes):
        try:
            value = value.decode("ascii", "strict")
        except UnicodeDecodeError as exc:
            raise ReleaseError(
                "a public key must be 64 hexadecimal characters"
            ) from exc
    if not isinstance(value, str):
        raise ReleaseError("a public key must be 64 hexadecimal characters")
    text = value.strip().lower()
    if not HEX_RE.fullmatch(text):
        raise ReleaseError("a public key must be 64 hexadecimal characters")
    return bytes.fromhex(text)


def public_key_hex(public_key: bytes) -> str:
    if len(public_key) != 32:
        raise ReleaseError("an Ed25519 public key must be 32 bytes")
    return public_key.hex()


def read_signing_seed(path: Path) -> bytes:
    """Read a release private seed from a small 0600 text file.

    The file contains exactly the 32-byte seed as 64 hexadecimal characters.
    Keeping the seed in a file makes it usable by the release workflow's secret
    handling without putting the secret in an argument or the repository.
    """
    path = _safe_file(Path(path), "release key")
    try:
        if os.name != "nt":
            mode = path.stat().st_mode & 0o777
            if mode & 0o077:
                raise ReleaseError(
                    f"release key {path} must not be readable by other users; "
                    "run chmod 600 on it"
                )
        data = path.read_bytes()
    except OSError as exc:
        raise ReleaseError(f"could not read release key {path}: {exc}") from exc
    if len(data) > 256:
        raise ReleaseError(f"release key file is too large: {path}")
    try:
        text = data.decode("ascii").strip()
    except UnicodeDecodeError as exc:
        raise ReleaseError(f"release key file is not ASCII: {path}") from exc
    if not HEX_RE.fullmatch(text):
        raise ReleaseError(
            f"release key {path} must contain exactly 64 hexadecimal characters"
        )
    return bytes.fromhex(text)


def signature_bytes(signature: bytes) -> bytes:
    """Serialize a detached signature in a readable, strict envelope."""
    if len(signature) != 64:
        raise ReleaseError("an Ed25519 signature must be 64 bytes")
    return f"{SIGNATURE_MAGIC}\n{SIGNATURE_ALGORITHM} {signature.hex()}\n".encode(
        "ascii"
    )


def parse_signature(data: bytes) -> bytes:
    """Parse and validate a detached signature envelope."""
    if not data or len(data) > MAX_SIGNATURE_BYTES:
        raise ReleaseError("release signature is empty or too large")
    try:
        lines = data.decode("ascii").splitlines()
    except UnicodeDecodeError as exc:
        raise ReleaseError("release signature is not ASCII") from exc
    if len(lines) != 2 or lines[0] != SIGNATURE_MAGIC:
        raise ReleaseError(f"bad release signature header; expected {SIGNATURE_MAGIC}")
    parts = lines[1].split(" ")
    if len(parts) != 2 or parts[0] != SIGNATURE_ALGORITHM:
        raise ReleaseError(
            f"unsupported release signature algorithm; expected {SIGNATURE_ALGORITHM}"
        )
    if not SIGNATURE_RE.fullmatch(parts[1]):
        raise ReleaseError("release signature must be 128 lowercase hexadecimal characters")
    return bytes.fromhex(parts[1])


def sign_bytes(seed: bytes, message: bytes) -> bytes:
    """Sign bytes with an Ed25519 seed; exposed for focused tests."""
    try:
        return _ed25519.sign(seed, SIGNATURE_DOMAIN + message)
    except ValueError as exc:
        raise ReleaseError(str(exc)) from exc


def verify_bytes(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify the release-domain Ed25519 signature over manifest bytes."""
    try:
        return _ed25519.verify(
            public_key, SIGNATURE_DOMAIN + message, signature
        )
    except (TypeError, ValueError):
        return False


def _validate_manifest(manifest: Mapping[str, Any]) -> None:
    expected = {
        "schema",
        "version",
        "tag",
        "created",
        "key_id",
        "artifact",
        "install_manifest",
    }
    if set(manifest) != expected:
        raise ReleaseError(
            "release manifest must contain exactly: " + ", ".join(sorted(expected))
        )
    if manifest.get("schema") != SCHEMA:
        raise ReleaseError(f"unsupported release manifest schema: {manifest.get('schema')!r}")
    version = _string(manifest.get("version"), "version")
    if not VERSION_RE.fullmatch(version):
        raise ReleaseError("version contains unsupported characters")
    tag = _string(manifest.get("tag"), "tag")
    if not TAG_RE.fullmatch(tag):
        raise ReleaseError("tag contains unsupported characters")
    if tag not in (version, f"v{version}"):
        raise ReleaseError("tag must be the version or the version prefixed with v")
    created = _string(manifest.get("created"), "created")
    if not CREATED_RE.fullmatch(created):
        raise ReleaseError("created must be an RFC 3339 UTC timestamp")
    key_id = _string(manifest.get("key_id"), "key_id")
    if not KEY_ID_RE.fullmatch(key_id):
        raise ReleaseError("key_id contains unsupported characters")

    artifact = _mapping(manifest.get("artifact"), "artifact")
    if set(artifact) != {"name", "size", "sha256"}:
        raise ReleaseError("artifact must contain exactly name, size and sha256")
    _safe_basename(artifact.get("name"), "artifact.name")
    _size(artifact.get("size"), "artifact.size")
    _hash(artifact.get("sha256"), "artifact.sha256")

    install = _mapping(manifest.get("install_manifest"), "install_manifest")
    if set(install) != {"name", "sha256"}:
        raise ReleaseError("install_manifest must contain exactly name and sha256")
    if install.get("name") != install_manifest.MANIFEST_NAME:
        raise ReleaseError(
            f"install_manifest.name must be {install_manifest.MANIFEST_NAME}"
        )
    _hash(install.get("sha256"), "install_manifest.sha256")


def validate_manifest(manifest: Mapping[str, Any]) -> None:
    """Validate a parsed release manifest without trusting any paths."""
    _validate_manifest(manifest)


def parse_manifest(data: bytes) -> Dict[str, Any]:
    """Parse and validate canonical or non-canonical manifest bytes."""
    if not data or len(data) > MAX_MANIFEST_BYTES:
        raise ReleaseError("release manifest is empty or too large")
    try:
        decoded = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"invalid release manifest JSON: {exc}") from exc
    manifest = _mapping(decoded, "manifest")
    validate_manifest(manifest)
    return dict(manifest)


def load_manifest(path: Path) -> Tuple[Dict[str, Any], bytes]:
    """Read and validate a release manifest, returning it and its exact bytes."""
    path = _safe_file(Path(path), "release manifest")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ReleaseError(f"could not read release manifest {path}: {exc}") from exc
    return parse_manifest(data), data


def _install_manifest_member(archive: zipfile.ZipFile) -> Tuple[zipfile.ZipInfo, bytes]:
    try:
        infos = archive.infolist()
    except (OSError, zipfile.BadZipFile) as exc:
        raise ReleaseError(f"could not inspect release ZIP: {exc}") from exc
    candidates = [
        info
        for info in infos
        if not info.is_dir()
        and PurePosixPath(info.filename).name == install_manifest.MANIFEST_NAME
        and len(PurePosixPath(info.filename).parts) <= 2
    ]
    if len(candidates) != 1:
        raise ReleaseError(
            f"release ZIP must contain exactly one {install_manifest.MANIFEST_NAME}"
        )
    info = candidates[0]
    if info.file_size > install_manifest.MAX_MANIFEST_BYTES:
        raise ReleaseError("install manifest in release ZIP is too large")
    try:
        return info, archive.read(info)
    except (OSError, KeyError, RuntimeError, zipfile.BadZipFile) as exc:
        raise ReleaseError(f"could not read install manifest from release ZIP: {exc}") from exc


def build_manifest(
    zip_path: Path,
    *,
    key_id: str,
    tag: Optional[str] = None,
    version: Optional[str] = None,
    created: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a release manifest for an already verified portable ZIP."""
    zip_path = _safe_file(Path(zip_path), "release artifact")
    if not KEY_ID_RE.fullmatch(key_id):
        raise ReleaseError("key_id contains unsupported characters")
    try:
        report = install_manifest.verify_zip(zip_path)
    except install_manifest.ManifestError as exc:
        raise ReleaseError(f"release artifact does not verify: {exc}") from exc
    if not report.ok:
        raise ReleaseError(
            "release artifact does not verify: " + "; ".join(report.errors)
        )

    try:
        with zipfile.ZipFile(zip_path) as archive:
            info, install_bytes = _install_manifest_member(archive)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ReleaseError(f"could not read release ZIP {zip_path}: {exc}") from exc
    install = install_manifest.parse_manifest(install_bytes)
    artifact = install["artifact"]
    if artifact["kind"] != "portable":
        raise ReleaseError("release manifest requires a portable artifact")
    artifact_version = str(artifact["version"])
    artifact_created = str(artifact["created"])
    if version is not None and version != artifact_version:
        raise ReleaseError(
            f"version {version!r} does not match the install manifest "
            f"version {artifact_version!r}"
        )
    if created is not None and created != artifact_created:
        raise ReleaseError(
            f"created {created!r} does not match the install manifest "
            f"created {artifact_created!r}"
        )
    manifest: Dict[str, Any] = {
        "schema": SCHEMA,
        "version": artifact_version,
        "tag": tag or f"v{artifact_version}",
        "created": artifact_created,
        "key_id": key_id,
        "artifact": {
            "name": zip_path.name,
            "size": zip_path.stat().st_size,
            "sha256": _sha256_file(zip_path),
        },
        "install_manifest": {
            "name": info.filename.rsplit("/", 1)[-1],
            "sha256": _sha256(install_bytes),
        },
    }
    validate_manifest(manifest)
    return manifest


def _write_bytes(path: Path, data: bytes, *, force: bool) -> Path:
    path = Path(path)
    if path.exists() and not force:
        raise ReleaseError(f"{path} already exists; pass --force to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = -1
    temporary = ""
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".part", dir=path.parent
        )
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, 0o644)
        except OSError:
            pass
        os.replace(temporary, path)
    except OSError as exc:
        if descriptor >= 0:
            os.close(descriptor)
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise ReleaseError(f"could not write {path}: {exc}") from exc
    return path


def write_manifest(
    manifest: Mapping[str, Any],
    path: Path,
    *,
    force: bool = False,
) -> Path:
    """Validate and atomically write a release manifest."""
    validate_manifest(manifest)
    return _write_bytes(Path(path), manifest_bytes(manifest), force=force)


def write_signature(signature: bytes, path: Path, *, force: bool = False) -> Path:
    """Validate and atomically write a detached signature envelope."""
    return _write_bytes(Path(path), signature_bytes(signature), force=force)


def sign_release(
    zip_path: Path,
    seed: bytes,
    *,
    output_dir: Optional[Path] = None,
    tag: Optional[str] = None,
    version: Optional[str] = None,
    created: Optional[str] = None,
    force: bool = False,
) -> Tuple[Path, Path]:
    """Build, sign and write ``offgrid-release.json`` and ``.sig``."""
    if len(seed) != 32:
        raise ReleaseError("an Ed25519 signing seed must be exactly 32 bytes")
    zip_path = _safe_file(Path(zip_path), "release artifact")
    public_key = _ed25519.public_key(seed)
    key_id = key_id_for_public_key(public_key)
    manifest = build_manifest(
        zip_path,
        key_id=key_id,
        tag=tag,
        version=version,
        created=created,
    )
    data = manifest_bytes(manifest)
    signature = sign_bytes(seed, data)
    target_dir = Path(output_dir) if output_dir is not None else zip_path.parent
    manifest_path = target_dir / MANIFEST_NAME
    signature_path = target_dir / SIGNATURE_NAME
    if not force:
        for path in (manifest_path, signature_path):
            if path.exists():
                raise ReleaseError(f"{path} already exists; pass --force to replace it")
    write_manifest(manifest, manifest_path, force=force)
    try:
        write_signature(signature, signature_path, force=force)
    except ReleaseError:
        # The manifest is not usable without its signature.  Do not leave a
        # newly written manifest behind when the second write fails.
        try:
            manifest_path.unlink()
        except OSError:
            pass
        raise
    return manifest_path, signature_path


def _keys(public_keys: Optional[Mapping[str, Any]]) -> Dict[str, bytes]:
    source = PINNED_PUBLIC_KEYS if public_keys is None else public_keys
    keys: Dict[str, bytes] = {}
    for raw_id, raw_key in source.items():
        key_id = str(raw_id)
        if not KEY_ID_RE.fullmatch(key_id):
            raise ReleaseError(f"invalid pinned key id: {key_id!r}")
        try:
            public_key = public_key_bytes(raw_key)
        except ReleaseError as exc:
            raise ReleaseError(f"invalid pinned key {key_id!r}: {exc}") from exc
        if key_id_for_public_key(public_key) != key_id:
            raise ReleaseError(
                f"pinned key id {key_id!r} does not match its public key"
            )
        keys[key_id] = public_key
    return keys


def verify_release(
    zip_path: Path,
    *,
    manifest_path: Optional[Path] = None,
    signature_path: Optional[Path] = None,
    public_keys: Optional[Mapping[str, Any]] = None,
) -> ReleaseReport:
    """Verify a detached release manifest and its portable ZIP.

    No key is fetched and nothing from the ZIP is executed.  The manifest
    signature is checked before any path, size or digest in it is used.
    """
    zip_path = _safe_file(Path(zip_path), "release artifact")
    manifest_path = (
        Path(manifest_path)
        if manifest_path is not None
        else zip_path.parent / MANIFEST_NAME
    )
    signature_path = (
        Path(signature_path)
        if signature_path is not None
        else manifest_path.with_name(manifest_path.name + ".sig")
    )
    manifest, data = load_manifest(manifest_path)
    signature_file = _safe_file(Path(signature_path), "release signature")
    try:
        signature_data = signature_file.read_bytes()
    except OSError as exc:
        raise ReleaseError(f"could not read release signature {signature_path}: {exc}") from exc
    signature = parse_signature(signature_data)

    keys = _keys(public_keys)
    key_id = str(manifest["key_id"])
    if key_id not in keys:
        raise ReleaseError(f"release key {key_id} is not pinned by this verifier")
    public_key = keys[key_id]
    if not verify_bytes(public_key, data, signature):
        raise ReleaseError(
            "release signature mismatch; the manifest or signature was modified"
        )

    artifact = manifest["artifact"]
    expected_size = int(artifact["size"])
    actual_size = zip_path.stat().st_size
    if actual_size != expected_size:
        raise ReleaseError(
            f"release artifact size mismatch: expected {expected_size}, "
            f"got {actual_size}"
        )
    actual_hash = _sha256_file(zip_path)
    expected_hash = str(artifact["sha256"])
    if actual_hash != expected_hash:
        raise ReleaseError(
            f"release artifact SHA-256 mismatch: expected {expected_hash}, "
            f"got {actual_hash}"
        )

    try:
        report = install_manifest.verify_zip(zip_path)
    except install_manifest.ManifestError as exc:
        raise ReleaseError(f"release install manifest does not verify: {exc}") from exc
    if not report.ok:
        raise ReleaseError(
            "release install manifest does not verify: "
            + "; ".join(report.errors)
        )

    try:
        with zipfile.ZipFile(zip_path) as archive:
            _info, install_bytes = _install_manifest_member(archive)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ReleaseError(f"could not reopen release ZIP {zip_path}: {exc}") from exc
    install = install_manifest.parse_manifest(install_bytes)
    expected_install_hash = str(manifest["install_manifest"]["sha256"])
    actual_install_hash = _sha256(install_bytes)
    if actual_install_hash != expected_install_hash:
        raise ReleaseError(
            "install manifest SHA-256 mismatch: expected "
            f"{expected_install_hash}, got {actual_install_hash}"
        )
    if install["artifact"]["kind"] != "portable":
        raise ReleaseError("release install manifest is not for a portable artifact")
    if str(install["artifact"]["version"]) != str(manifest["version"]):
        raise ReleaseError("release and install manifest versions differ")
    if str(install["artifact"]["created"]) != str(manifest["created"]):
        raise ReleaseError("release and install manifest creation times differ")
    return ReleaseReport(
        version=str(manifest["version"]),
        tag=str(manifest["tag"]),
        key_id=key_id,
        artifact=str(artifact["name"]),
        artifact_size=actual_size,
        artifact_sha256=actual_hash,
        install_manifest_sha256=actual_install_hash,
        checked_files=report.checked_files,
    )
