"""Offline map pack manager: fetch when online, verify integrity, use offline.

Map packs are local zip files (``.ogmap``) under ``offgrid-maps/`` in the
workspace. Each pack has a ``map-manifest.json`` that lists the region name,
geographic bounds, zoom range, and the SHA-256 hash and size of every map file.
An optional Ed25519 detached signature (``map-manifest.json.sig``) can be
verified with a trusted key.

Nothing here tracks which areas a user downloads. There is no download
history, no remote logging, and no phone-home. Downloads require https and
refuse any redirect away from https. After a pack is saved, listing, verifying,
and reading it work with no network. No code here deletes a pack.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlsplit

from . import _ed25519, release
from .https_only import https_opener as _https_opener
from .private import ensure_private_dir, harden_file, write_private_text

MAPS_DIR = "offgrid-maps"
MANIFEST_NAME = "map-manifest.json"
SIGNATURE_NAME = "map-manifest.json.sig"
SCHEMA = "offgrid.map-pack/1"
MAX_MANIFEST_BYTES = 512 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024
MAX_FILES = 20000
HTTP_TIMEOUT = 120.0


class MapPackError(ValueError):
    """A map pack request or file is invalid, with a plain reason."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _maps_root(workspace: Any) -> Path:
    return Path(workspace).expanduser() / MAPS_DIR


def _is_url(source: str) -> bool:
    lower = str(source or "").lower()
    return lower.startswith("http://") or lower.startswith("https://")


def _https_url(url: str) -> str:
    text = str(url or "")
    if not text.lower().startswith("https://"):
        raise MapPackError("map pack URLs must use https://; plain http is refused")
    try:
        host = urlsplit(text).hostname
    except ValueError as exc:
        raise MapPackError(f"map pack download URL is not valid: {exc}") from None
    if not host:
        raise MapPackError("map pack download URL is not valid: missing host")
    return text


def _safe_region_id(region_id: Any) -> str:
    text = str(region_id or "").strip()
    if not text or len(text) > 80 or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for ch in text):
        raise MapPackError("region id may use letters, numbers, dot, dash, and underscore only")
    return text


def _validate_bounds(bounds: Any) -> List[float]:
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        raise MapPackError("bounds must be [south, west, north, east]")
    try:
        values = [float(item) for item in bounds]
    except (TypeError, ValueError):
        raise MapPackError("bounds must be numbers") from None
    south, west, north, east = values
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise MapPackError("bounds are out of range or reversed")
    return values


def _validate_manifest(manifest: Any) -> Dict[str, Any]:
    if not isinstance(manifest, Mapping):
        raise MapPackError("map manifest must be a JSON object")
    if manifest.get("schema") != SCHEMA:
        raise MapPackError(f"unsupported map manifest schema: {manifest.get('schema')!r}")
    region_id = _safe_region_id(manifest.get("region_id"))
    name = str(manifest.get("name") or "").strip()
    if not name or len(name) > 120:
        raise MapPackError("map region name is required and must be 120 characters or fewer")
    bounds = _validate_bounds(manifest.get("bounds"))
    zoom = manifest.get("zoom")
    if not isinstance(zoom, Mapping):
        raise MapPackError("zoom must be an object with min and max")
    try:
        zmin, zmax = int(zoom.get("min")), int(zoom.get("max"))
    except (TypeError, ValueError):
        raise MapPackError("zoom min and max must be whole numbers") from None
    if not (0 <= zmin <= zmax <= 22):
        raise MapPackError("zoom range must be 0-22 with min <= max")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise MapPackError("map manifest must list at least one map file")
    if len(files) > MAX_FILES:
        raise MapPackError("map manifest has too many files")
    seen = set()
    clean_files = []
    for item in files:
        if not isinstance(item, Mapping):
            raise MapPackError("each map file entry must be an object")
        raw_name = str(item.get("name") or "")
        pure = PurePosixPath(raw_name)
        if (
            not raw_name
            or raw_name.startswith(("/", "\\"))
            or ".." in pure.parts
            or any(part in ("", ".") for part in pure.parts)
            or len(raw_name) > 240
        ):
            raise MapPackError(f"unsafe map file name: {raw_name!r}")
        key = raw_name.casefold()
        if key in seen:
            raise MapPackError(f"duplicate map file name: {raw_name!r}")
        seen.add(key)
        try:
            size = int(item.get("size"))
        except (TypeError, ValueError):
            raise MapPackError(f"invalid size for map file {raw_name!r}") from None
        sha = str(item.get("sha256") or "").lower()
        if size < 0 or size > MAX_FILE_BYTES or len(sha) != 64 or any(ch not in "0123456789abcdef" for ch in sha):
            raise MapPackError(f"invalid size or SHA-256 for map file {raw_name!r}")
        clean_files.append({"name": raw_name, "size": size, "sha256": sha})
    return {
        "schema": SCHEMA,
        "region_id": region_id,
        "name": name,
        "bounds": bounds,
        "zoom": {"min": zmin, "max": zmax},
        "files": clean_files,
        "created_at": str(manifest.get("created_at") or ""),
        "source_note": str(manifest.get("source_note") or "")[:200],
    }


def _key_id(public_hex: str) -> str:
    return release.key_id_for_public_key(release.public_key_bytes(public_hex))


def _manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    return (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def build_map_pack(
    region_id: str,
    name: str,
    bounds: Sequence[float],
    zoom: Mapping[str, Any],
    files: Mapping[str, Any],
    output: Any,
    *,
    source_note: str = "",
    signing_seed: Optional[bytes] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Build a local map pack from files. ``files`` maps archive name to path bytes."""
    region = _safe_region_id(region_id)
    clean_bounds = _validate_bounds(bounds)
    entries = []
    blobs: Dict[str, bytes] = {}
    for raw_name, source in files.items():
        name_text = str(raw_name)
        pure = PurePosixPath(name_text)
        if not name_text or name_text.startswith(("/", "\\")) or ".." in pure.parts:
            raise MapPackError(f"unsafe map file name: {name_text!r}")
        if isinstance(source, (str, os.PathLike)):
            data = Path(source).read_bytes()
        elif isinstance(source, (bytes, bytearray)):
            data = bytes(source)
        else:
            raise MapPackError(f"unsupported map file value for {name_text!r}")
        if not data:
            raise MapPackError(f"map file is empty: {name_text!r}")
        entries.append({"name": name_text, "size": len(data), "sha256": _sha256_bytes(data)})
        blobs[name_text] = data
    manifest = _validate_manifest(
        {
            "schema": SCHEMA,
            "region_id": region,
            "name": name,
            "bounds": clean_bounds,
            "zoom": zoom,
            "files": entries,
            "created_at": _now_iso(),
            "source_note": source_note,
        }
    )
    manifest_data = _manifest_bytes(manifest)
    out = Path(output).expanduser()
    if out.exists() and not force:
        raise MapPackError(f"output already exists: {out}. Choose a new name or pass --force.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST_NAME, manifest_data)
        for entry in manifest["files"]:
            archive.writestr(entry["name"], blobs[entry["name"]])
        if signing_seed is not None:
            if len(signing_seed) != 32:
                raise MapPackError("signing seed must be 32 bytes")
            signature = _ed25519.sign(signing_seed, manifest_data).hex()
            envelope = (
                json.dumps(
                    {
                        "schema": "offgrid.map-signature/1",
                        "key_id": _key_id(_ed25519.public_key(signing_seed).hex()),
                        "signature": signature,
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            ).encode("utf-8")
            archive.writestr(SIGNATURE_NAME, envelope)
    return {
        "ok": True,
        "output": str(out),
        "region_id": region,
        "name": name,
        "bounds": clean_bounds,
        "zoom": manifest["zoom"],
        "files": len(entries),
        "bytes": out.stat().st_size,
        "signed": signing_seed is not None,
    }


def _read_zip_member(archive: zipfile.ZipFile, name: str, limit: int) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError:
        raise MapPackError(f"map pack is missing {name}") from None
    if info.file_size > limit:
        raise MapPackError(f"map pack member is too large: {name}")
    try:
        return archive.read(info)
    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise MapPackError(f"could not read map pack member {name}: {exc}") from None


def verify_map_pack(
    pack_path: Any,
    *,
    trusted_keys: Optional[Mapping[str, str]] = None,
    require_signature: bool = False,
) -> Dict[str, Any]:
    """Verify every map file hash and the optional Ed25519 signature."""
    path = Path(pack_path).expanduser()
    if path.is_symlink() or not path.is_file():
        raise MapPackError("map pack must be a regular local file")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise MapPackError("map pack file is too large")
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)):
                raise MapPackError("map pack has duplicate zip members")
            for info in infos:
                if info.filename.startswith(("/", "\\")) or ".." in PurePosixPath(info.filename).parts:
                    raise MapPackError(f"unsafe path in map pack: {info.filename!r}")
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise MapPackError("symbolic links are not allowed in a map pack")
            manifest_data = _read_zip_member(archive, MANIFEST_NAME, MAX_MANIFEST_BYTES)
            try:
                manifest = _validate_manifest(json.loads(manifest_data.decode("utf-8")))
            except (UnicodeDecodeError, ValueError) as exc:
                if isinstance(exc, MapPackError):
                    raise
                raise MapPackError(f"map manifest is not valid JSON: {exc}") from None
            expected = {entry["name"]: entry for entry in manifest["files"]}
            allowed_members = set(expected) | {MANIFEST_NAME, SIGNATURE_NAME}
            extra = sorted(set(names) - allowed_members)
            if extra:
                raise MapPackError("map pack has unlisted files: " + ", ".join(extra[:5]))
            for entry in manifest["files"]:
                data = _read_zip_member(archive, entry["name"], MAX_FILE_BYTES)
                if len(data) != entry["size"]:
                    raise MapPackError(f"size mismatch for map file {entry['name']!r}")
                if _sha256_bytes(data) != entry["sha256"]:
                    raise MapPackError(f"SHA-256 mismatch for map file {entry['name']!r}")
            signature_status = "unsigned"
            key_id = ""
            signature_error = ""
            signature_ok = False
            if SIGNATURE_NAME in names:
                sig_data = _read_zip_member(archive, SIGNATURE_NAME, 8192)
                try:
                    envelope = json.loads(sig_data.decode("utf-8"))
                    key_id = str(envelope.get("key_id") or "")
                    signature = bytes.fromhex(str(envelope.get("signature") or ""))
                except (UnicodeDecodeError, ValueError, AttributeError) as exc:
                    raise MapPackError(f"map signature is not valid: {exc}") from None
                keys = dict(trusted_keys or {})
                public_hex = keys.get(key_id)
                if public_hex is None:
                    signature_status = "untrusted"
                    signature_error = "signed by a key that is not trusted on this machine"
                else:
                    try:
                        public = release.public_key_bytes(public_hex)
                    except release.ReleaseError as exc:
                        raise MapPackError(f"trusted key is not valid: {exc}") from None
                    if release.key_id_for_public_key(public) != key_id:
                        raise MapPackError("trusted key id does not match its public key")
                    if _ed25519.verify(public, manifest_data, signature):
                        signature_status = "trusted"
                        signature_ok = True
                    else:
                        signature_status = "invalid"
                        signature_error = "map manifest signature is invalid"
            if require_signature and signature_status != "trusted":
                raise MapPackError(
                    "map pack is not signed by a trusted key"
                    + (f": {signature_error}" if signature_error else "")
                )
    except zipfile.BadZipFile as exc:
        raise MapPackError(f"not a valid map pack zip: {exc}") from None
    except OSError as exc:
        raise MapPackError(f"could not read map pack: {exc}") from None
    return {
        "ok": True,
        "path": str(path),
        "region_id": manifest["region_id"],
        "name": manifest["name"],
        "bounds": manifest["bounds"],
        "zoom": manifest["zoom"],
        "files": len(manifest["files"]),
        "file_bytes": sum(entry["size"] for entry in manifest["files"]),
        "pack_bytes": path.stat().st_size,
        "created_at": manifest["created_at"],
        "source_note": manifest["source_note"],
        "signature_status": signature_status,
        "signature_key_id": key_id,
        "signature_trusted": signature_ok,
        "signature_error": signature_error,
    }


def _download_to_file(
    source: str,
    target: Path,
    timeout: float = HTTP_TIMEOUT,
    opener: Optional[Any] = None,
) -> None:
    url = _https_url(source)
    try:
        request = urllib.request.Request(
            url,
            headers={"user-agent": "offgrid-map-pack/1"},
        )
    except ValueError as exc:
        raise MapPackError(f"map pack download URL is not valid: {exc}") from None
    active_opener = opener if opener is not None else _https_opener()
    try:
        with active_opener.open(request, timeout=timeout) as response:
            with target.open("wb") as handle:
                total = 0
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_FILE_BYTES:
                        raise MapPackError("map pack download is too large")
                    handle.write(chunk)
    except MapPackError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MapPackError(f"could not download the map pack: {exc}") from None


def fetch_map_pack(
    workspace: Any,
    source: Any,
    *,
    trusted_keys: Optional[Mapping[str, str]] = None,
    require_signature: bool = False,
    expected_sha256: str = "",
    timeout: float = HTTP_TIMEOUT,
    fetcher: Optional[Any] = None,
) -> Dict[str, Any]:
    """Fetch one map pack from an https URL or local file, verify, and save it offline."""
    source_text = str(source or "").strip()
    if not source_text:
        raise MapPackError("give a map pack file path or https URL")
    root = _maps_root(workspace)
    try:
        ensure_private_dir(root)
    except OSError as exc:
        raise MapPackError(f"could not create the local map folder: {exc}") from None
    temp_path = root / f".download-{os.getpid()}.ogmap.tmp"
    try:
        if _is_url(source_text):
            _https_url(source_text)
            if fetcher is not None:
                fetcher(source_text, temp_path)
            else:
                _download_to_file(source_text, temp_path, timeout=timeout)
        else:
            local = Path(source_text).expanduser()
            if local.is_symlink() or not local.is_file():
                raise MapPackError("local map pack must be a regular file")
            temp_path.write_bytes(local.read_bytes())
        if expected_sha256:
            actual = hashlib.sha256(temp_path.read_bytes()).hexdigest()
            if actual != expected_sha256.strip().lower():
                raise MapPackError("map pack download SHA-256 does not match the expected hash")
        report = verify_map_pack(
            temp_path,
            trusted_keys=trusted_keys,
            require_signature=require_signature,
        )
        region = report["region_id"]
        target = root / f"{region}.ogmap"
        if target.exists():
            same = target.read_bytes() == temp_path.read_bytes()
            if same:
                temp_path.unlink(missing_ok=True)
                report.update({"saved": str(target), "reused_existing": True})
                return report
            raise MapPackError(
                f"a different map pack for region {region!r} is already saved. "
                "Move or rename the old pack before fetching a new one; nothing was deleted."
            )
        os.replace(temp_path, target)
        harden_file(target)
        report.update({"saved": str(target), "reused_existing": False})
        return report
    except OSError as exc:
        raise MapPackError(f"could not save the map pack: {exc}") from None
    finally:
        try:
            if temp_path.exists():
                temp_path.unlink()
        except OSError:
            pass


def list_map_packs(workspace: Any) -> Dict[str, Any]:
    """List saved local map packs. No network, no download history, no tracking."""
    root = _maps_root(workspace)
    packs: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    if root.is_dir():
        for path in sorted(root.glob("*.ogmap")):
            try:
                row = verify_map_pack(path)
                row["verified"] = True
                packs.append(row)
            except MapPackError as exc:
                packs.append(
                    {
                        "ok": False,
                        "path": str(path),
                        "name": path.stem,
                        "verified": False,
                        "error": str(exc),
                    }
                )
                errors.append({"path": str(path), "error": str(exc)})
    total = sum(int(item.get("pack_bytes") or 0) for item in packs)
    countries: Dict[str, Any] = {}
    for item in packs:
        bounds = item.get("bounds")
        if bounds:
            south, west, north, east = bounds
            key = item.get("region_id", "")
            countries[key] = {
                "region_id": key,
                "name": item.get("name", ""),
                "bounds": bounds,
                "zoom": item.get("zoom", {}),
                "coverage": f"{south:.3f},{west:.3f} to {north:.3f},{east:.3f}",
            }
    return {
        "ok": True,
        "maps_folder": str(root),
        "packs": packs,
        "pack_count": len(packs),
        "verified_count": sum(1 for item in packs if item.get("verified")),
        "errors": errors,
        "storage_bytes": total,
        "coverage": list(countries.values()),
        "offline_ready": bool(packs) and not errors,
        "tracking": "none: packs and metadata stay in this local folder; no download history is kept",
        "network_used": False,
    }


def format_list(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "Offline map packs",
        f"  Local folder: {report.get('maps_folder', '')}",
        f"  Packs: {report.get('pack_count', 0)}  Verified: {report.get('verified_count', 0)}  "
        f"Storage: {int(report.get('storage_bytes') or 0) / (1024 * 1024):.1f} MB",
        "  Tracking: none. Packs stay on this computer; no download history is kept.",
    ]
    if not report.get("packs"):
        lines.append("  No map packs saved yet. When online, run: offgrid map-pack fetch https://.../region.ogmap")
    for item in report.get("packs") or []:
        if item.get("verified"):
            zoom = item.get("zoom") or {}
            lines.append(
                f"  - {item.get('name')} ({item.get('region_id')}): coverage {item.get('bounds')}, "
                f"zoom {zoom.get('min')}-{zoom.get('max')}, {item.get('files')} files, "
                f"{int(item.get('pack_bytes') or 0) / (1024 * 1024):.1f} MB, signature {item.get('signature_status')}"
            )
        else:
            lines.append(f"  - {item.get('name')}: NOT VERIFIED - {item.get('error')}")
    lines.append(
        "  Offline use: listing, verifying, and reading saved packs need no network."
    )
    return lines


def format_fetch(report: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Map pack saved offline: {report.get('saved', '')}",
        f"  Region: {report.get('name')} ({report.get('region_id')})",
        f"  Coverage: south,west,north,east = {report.get('bounds')}",
        f"  Zoom: {report.get('zoom')}",
        f"  Files: {report.get('files')}  Pack size: {int(report.get('pack_bytes') or 0) / (1024 * 1024):.1f} MB",
        f"  Integrity: every file SHA-256 matched. Signature: {report.get('signature_status')}",
    ]
    if report.get("reused_existing"):
        lines.append("  The same pack was already saved; it was verified again and kept.")
    lines.append("  Stored locally only. No tracking or download history was created.")
    return lines


def format_verify(report: Mapping[str, Any]) -> List[str]:
    return [
        f"Map pack verified: {report.get('path', '')}",
        f"  Region: {report.get('name')} ({report.get('region_id')})",
        f"  Coverage: {report.get('bounds')}  Zoom: {report.get('zoom')}",
        f"  Files: {report.get('files')}  All SHA-256 hashes matched.",
        f"  Signature: {report.get('signature_status')}"
        + (f" ({report.get('signature_key_id')})" if report.get("signature_key_id") else ""),
    ]
