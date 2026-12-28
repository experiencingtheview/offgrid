"""Low-bandwidth update manager with consent, signature checks, and rollback.

It wraps the existing signed portable release verifier (``offgrid.release``)
and the transactional installer (``offgrid.install_transaction``):

  * check shows a plain status: You are current / Update available / Offline
    and the exact download size before anything is downloaded;
  * download fetches the signed manifest, signature, and ZIP only when asked,
    verifies the signature and SHA-256, and keeps the files pending;
  * apply is never automatic; it needs the pending verified release and an
    explicit command, and the installer keeps a recovery archive;
  * rollback restores the previous version from that recovery archive.

Offline use is never blocked: an offline check says so plainly and does not
change the installed app. No account, API key, or telemetry is used.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from . import __version__, downloads, install_manifest, install_transaction, release
from .private import ensure_private_dir, harden_file, write_private_text

STATE_DIR = Path(".offgrid") / "update-manager"
STATE_FILE = STATE_DIR / "state.json"
PENDING_DIR = STATE_DIR / "pending"
MANIFEST_NAME = release.MANIFEST_NAME
SIGNATURE_NAME = release.SIGNATURE_NAME
ZIP_NAME = "offgrid-portable.zip"
MAX_META_BYTES = release.MAX_MANIFEST_BYTES
MAX_SIG_BYTES = release.MAX_SIGNATURE_BYTES
HTTP_TIMEOUT = 15.0


class UpdateError(ValueError):
    """An update step could not be done, with a plain reason."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def size_human(value: int) -> str:
    amount = float(max(0, int(value)))
    for unit in ("bytes", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            if unit == "bytes":
                return f"{int(amount)} bytes"
            return f"{amount:.1f} {unit}"
        amount /= 1024.0
    return f"{amount:.1f} GB"


def _state_path(workspace: Any) -> Path:
    return Path(workspace).expanduser() / STATE_FILE


def _pending_dir(workspace: Any) -> Path:
    return Path(workspace).expanduser() / PENDING_DIR


def load_state(workspace: Any) -> Dict[str, Any]:
    path = _state_path(workspace)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return {"schema": 1}
    return data if isinstance(data, dict) else {"schema": 1}


def _save_state(workspace: Any, data: Mapping[str, Any]) -> None:
    path = _state_path(workspace)
    try:
        ensure_private_dir(path.parent)
        write_private_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        harden_file(path)
    except OSError as exc:
        raise UpdateError(f"could not save update state: {exc}") from None


def _raw_keys(public_keys: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    return dict(release.PINNED_PUBLIC_KEYS if public_keys is None else public_keys)


def _keys(public_keys: Optional[Mapping[str, Any]]) -> Dict[str, bytes]:
    source = _raw_keys(public_keys)
    try:
        return release._keys(source)
    except release.ReleaseError as exc:
        raise UpdateError(f"update signing keys are not usable: {exc}") from None


def _version_tuple(value: Any) -> Tuple[int, ...]:
    nums = [int(part) for part in re.findall(r"\d+", str(value or ""))[:4]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _compare_versions(latest: str, current: str) -> int:
    a, b = _version_tuple(latest), _version_tuple(current)
    return (a > b) - (a < b)


def _is_url(source: str) -> bool:
    return source.startswith("http://") or source.startswith("https://")


def _https_url(url: str) -> str:
    text = str(url or "")
    if not text.lower().startswith("https://"):
        raise UpdateError("update URLs must use https://; plain http is refused")
    return text


def _source_label(source: str) -> str:
    return "person's release folder" if not _is_url(source) else "release source"


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).lower().startswith("https://"):
            raise urllib.error.URLError("update redirect to a non-https address was refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _https_opener() -> urllib.request.OpenerDirector:
    """Build an opener that refuses any redirect away from https."""
    return urllib.request.build_opener(_HttpsOnlyRedirect)


def _default_fetch(url: str, max_bytes: int, timeout: float) -> bytes:
    request = urllib.request.Request(
        _https_url(url),
        headers={"user-agent": "offgrid-update-check/1", "accept": "application/json, application/octet-stream"},
    )
    try:
        with _https_opener().open(request, timeout=timeout) as response:
            data = response.read(max_bytes + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectionError(str(exc) or exc.__class__.__name__) from None
    if len(data) > max_bytes:
        raise UpdateError("update metadata from the source is too large")
    return data


def _read_meta(
    source: str,
    *,
    fetcher: Optional[Callable[[str, int, float], bytes]] = None,
    timeout: float = HTTP_TIMEOUT,
) -> Tuple[bytes, bytes]:
    name_m = MANIFEST_NAME
    name_s = SIGNATURE_NAME
    if _is_url(source):
        base = _https_url(source).rstrip("/") + "/"
        fetch = fetcher or _default_fetch
        manifest_data = fetch(base + name_m, MAX_META_BYTES, timeout)
        signature_data = fetch(base + name_s, MAX_SIG_BYTES, timeout)
        return manifest_data, signature_data
    root = Path(source).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"release folder not found: {root}")
    manifest_path = root / name_m
    signature_path = root / name_s
    try:
        manifest_data = manifest_path.read_bytes()
        signature_data = signature_path.read_bytes()
    except OSError as exc:
        raise FileNotFoundError(f"release manifest or signature not found in {root}: {exc}") from None
    if len(manifest_data) > MAX_META_BYTES or len(signature_data) > MAX_SIG_BYTES:
        raise UpdateError("release manifest or signature is too large")
    return manifest_data, signature_data


def _verify_manifest_signature(
    manifest_data: bytes, signature_data: bytes, public_keys: Mapping[str, bytes]
) -> Dict[str, Any]:
    try:
        manifest = release.parse_manifest(manifest_data)
        signature = release.parse_signature(signature_data)
    except release.ReleaseError as exc:
        raise UpdateError(f"release manifest is not valid: {exc}") from None
    key_id = str(manifest.get("key_id") or "")
    public_key = public_keys.get(key_id)
    if public_key is None:
        raise UpdateError(
            f"release is signed by key {key_id!r}, which is not trusted on this machine. "
            "Add that release key as --trust-key KEY_ID=PUBLIC_KEY_HEX only if you trust its owner."
        )
    if not release.verify_bytes(public_key, manifest_data, signature):
        raise UpdateError("release signature is invalid; the manifest or signature was changed")
    return manifest


def _result(
    *,
    status: str,
    headline: str,
    detail: str,
    next_step: str,
    current_version: str,
    latest_version: str = "",
    size_bytes: int = 0,
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "ok": status in ("current", "update_available", "offline"),
        "status": status,
        "headline": headline,
        "detail": detail,
        "next_step": next_step,
        "current_version": current_version,
        "latest_version": latest_version,
        "size_bytes": int(size_bytes),
        "size_human": size_human(int(size_bytes)) if size_bytes else "",
        "auto_update": False,
        "checked_at": _now_iso(),
    }
    if extra:
        data.update(extra)
    return data


def check_for_update(
    workspace: Any,
    *,
    current_version: str = __version__,
    source: str = "",
    offline: bool = False,
    public_keys: Optional[Mapping[str, Any]] = None,
    fetcher: Optional[Callable[[str, int, float], bytes]] = None,
    timeout: float = HTTP_TIMEOUT,
) -> Dict[str, Any]:
    """Check for an update without downloading the artifact or changing the app."""
    state = load_state(workspace)
    now = _now_iso()
    if offline or not str(source or "").strip():
        reason = "Offline check requested." if offline else "No update source is configured."
        result = _result(
            status="offline",
            headline="Offline - no update check was made.",
            detail=f"{reason} You are still running version {current_version}. Offline use is not changed.",
            next_step="When online, run: offgrid update check --source UPDATE_SOURCE (a release folder or https URL).",
            current_version=current_version,
        )
        _remember_check(workspace, state, result, now)
        return result
    source_text = str(source).strip()
    try:
        keys = _keys(public_keys)
        manifest_data, signature_data = _read_meta(source_text, fetcher=fetcher, timeout=timeout)
        manifest = _verify_manifest_signature(manifest_data, signature_data, keys)
    except ConnectionError as exc:
        result = _result(
            status="offline",
            headline="Offline - could not reach the update source.",
            detail=f"The check did not complete: {exc}. You are still running version {current_version}. Offline use is not changed.",
            next_step="Try again when online, or use a local release folder with --source FOLDER.",
            current_version=current_version,
        )
        _remember_check(workspace, state, result, now)
        return result
    except (UpdateError, FileNotFoundError, release.ReleaseError, OSError) as exc:
        result = _result(
            status="error",
            headline="Update check failed.",
            detail=str(exc),
            next_step="Check the update source, or add the release's trusted signing key with --trust-key.",
            current_version=current_version,
        )
        result["ok"] = False
        _remember_check(workspace, state, result, now)
        return result

    latest_version = str(manifest.get("version") or "")
    artifact = manifest.get("artifact") or {}
    size_bytes = int(artifact.get("size") or 0)
    artifact_name = str(artifact.get("name") or ZIP_NAME)
    sha256 = str(artifact.get("sha256") or "")
    comparison = _compare_versions(latest_version, current_version)
    if comparison > 0:
        result = _result(
            status="update_available",
            headline=f"Update available: {current_version} -> {latest_version}.",
            detail=(
                f"Release {latest_version} is available. Download size: {size_human(size_bytes)} "
                f"({size_bytes} bytes). Nothing is downloaded or installed until you choose."
            ),
            next_step=(
                f"Run: offgrid update download --source {source_text} "
                "then: offgrid update apply --install-dir APP_FOLDER"
            ),
            current_version=current_version,
            latest_version=latest_version,
            size_bytes=size_bytes,
            extra={
                "source": source_text,
                "artifact": artifact_name,
                "sha256": sha256,
                "key_id": manifest.get("key_id"),
                "signature_verified": True,
                "download_required": True,
                "downloaded": False,
            },
        )
    else:
        result = _result(
            status="current",
            headline="You are current.",
            detail=f"You are running version {current_version}. The newest release at this source is {latest_version or 'the same or older'}.",
            next_step="No update is needed. Run this check again when you want to look for a newer release.",
            current_version=current_version,
            latest_version=latest_version,
            size_bytes=size_bytes,
            extra={
                "source": source_text,
                "key_id": manifest.get("key_id"),
                "signature_verified": True,
                "download_required": False,
                "downloaded": False,
            },
        )
    _remember_check(workspace, state, result, now)
    return result


def _remember_check(workspace: Any, state: Dict[str, Any], result: Mapping[str, Any], now: str) -> None:
    history = state.get("history") if isinstance(state.get("history"), list) else []
    history.append(
        {
            "at": now,
            "status": result.get("status"),
            "current_version": result.get("current_version"),
            "latest_version": result.get("latest_version") or "",
            "detail": result.get("detail", ""),
        }
    )
    state.update(
        {
            "schema": 1,
            "current_version": result.get("current_version"),
            "last_check_at": now,
            "last_result": dict(result),
            "history": history[-20:],
        }
    )
    _save_state(workspace, state)


def download_update(
    workspace: Any,
    *,
    source: str,
    public_keys: Optional[Mapping[str, Any]] = None,
    fetcher: Optional[Callable[[str, int, float], bytes]] = None,
    timeout: float = HTTP_TIMEOUT,
    downloader: Optional[Callable[..., Path]] = None,
) -> Dict[str, Any]:
    """Download and verify a pending update only when the user asks."""
    source_text = str(source or "").strip()
    if not source_text:
        raise UpdateError("an update source is required (a release folder or https URL)")
    if _is_url(source_text):
        source_text = _https_url(source_text)
    target_downloader = downloads.download if downloader is None else downloader
    keys = _keys(public_keys)
    manifest_data, signature_data = _read_meta(source_text, fetcher=fetcher, timeout=timeout)
    manifest = _verify_manifest_signature(manifest_data, signature_data, keys)
    artifact = manifest.get("artifact") or {}
    name = str(artifact.get("name") or ZIP_NAME)
    expected_hash = str(artifact.get("sha256") or "")
    expected_size = int(artifact.get("size") or 0)
    pending = _pending_dir(workspace)
    try:
        ensure_private_dir(pending)
    except OSError as exc:
        raise UpdateError(f"could not create the pending update folder: {exc}") from None
    manifest_path = pending / MANIFEST_NAME
    signature_path = pending / SIGNATURE_NAME
    zip_path = pending / ZIP_NAME
    try:
        manifest_path.write_bytes(manifest_data)
        signature_path.write_bytes(signature_data)
    except OSError as exc:
        raise UpdateError(f"could not save pending update metadata: {exc}") from None
    harden_file(manifest_path)
    harden_file(signature_path)

    try:
        if pending.joinpath("pending.json").is_file():
            old = json.loads((pending / "pending.json").read_text(encoding="utf-8"))
        else:
            old = {}
    except (OSError, ValueError):
        old = {}
    reusable = (
        zip_path.is_file()
        and old.get("sha256") == expected_hash
        and old.get("version") == manifest.get("version")
        and old.get("verified") is True
    )
    if not reusable:
        if _is_url(source_text):
            url = source_text.rstrip("/") + "/" + name
            download_kwargs: Dict[str, Any] = {
                "expected_sha256": expected_hash,
                "timeout": 120,
                "user_agent": "offgrid-update-download/1",
            }
            if target_downloader is downloads.download:
                download_kwargs["opener"] = _https_opener()
            try:
                target_downloader(url, zip_path, **download_kwargs)
            except (downloads.DownloadError, OSError, ValueError) as exc:
                raise UpdateError(f"download failed: {exc}") from None
        else:
            source_zip = Path(source_text).expanduser() / name
            if not source_zip.is_file():
                raise UpdateError(f"release artifact not found in the source folder: {source_zip}")
            try:
                shutil.copy2(source_zip, zip_path)
            except OSError as exc:
                raise UpdateError(f"could not copy the release artifact: {exc}") from None
    try:
        report = release.verify_release(
            zip_path,
            manifest_path=manifest_path,
            signature_path=signature_path,
            public_keys=_raw_keys(public_keys),
        )
    except release.ReleaseError as exc:
        raise UpdateError(f"downloaded update did not verify: {exc}") from None
    if report.artifact_size != expected_size:
        raise UpdateError(
            f"downloaded size {report.artifact_size} does not match the signed size {expected_size}"
        )
    pending_data = {
        "schema": 1,
        "version": report.version,
        "tag": report.tag,
        "key_id": report.key_id,
        "size_bytes": report.artifact_size,
        "size_human": size_human(report.artifact_size),
        "sha256": report.artifact_sha256,
        "source": source_text,
        "downloaded_at": _now_iso(),
        "verified": True,
        "zip_path": str(zip_path),
        "manifest_path": str(manifest_path),
        "signature_path": str(signature_path),
    }
    try:
        write_private_text(pending / "pending.json", json.dumps(pending_data, indent=2, sort_keys=True) + "\n")
        harden_file(pending / "pending.json")
    except OSError as exc:
        raise UpdateError(f"could not save pending update state: {exc}") from None
    return {
        "ok": True,
        "status": "downloaded",
        "version": report.version,
        "size_bytes": report.artifact_size,
        "size_human": size_human(report.artifact_size),
        "sha256": report.artifact_sha256,
        "key_id": report.key_id,
        "signature_verified": True,
        "downloaded": True,
        "reused_existing": bool(reusable),
        "zip_path": str(zip_path),
        "plain": (
            f"Update {report.version} downloaded and verified ({size_human(report.artifact_size)}). "
            "Nothing is installed yet. Run offgrid update apply --install-dir APP_FOLDER when ready."
        ),
    }


def load_pending(workspace: Any) -> Optional[Dict[str, Any]]:
    path = _pending_dir(workspace) / "pending.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _extract_verified_zip(zip_path: Path, destination: Path) -> Path:
    """Extract an already verified portable ZIP into destination and find its root."""
    destination.mkdir(parents=True, exist_ok=True)
    base = destination.resolve()
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for info in archive.infolist():
                name = info.filename
                if not name or name.startswith(("/", "\\")) or ".." in Path(name).parts:
                    raise UpdateError(f"unsafe path in update archive: {name!r}")
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise UpdateError(f"symbolic link in update archive is not allowed: {name!r}")
                target = (base / name).resolve()
                try:
                    target.relative_to(base)
                except ValueError:
                    raise UpdateError(f"unsafe path in update archive: {name!r}") from None
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, target.open("wb") as handle:
                        shutil.copyfileobj(source, handle)
    except (OSError, zipfile.BadZipFile) as exc:
        raise UpdateError(f"could not extract the verified update: {exc}") from None
    if (base / install_manifest.MANIFEST_NAME).is_file():
        return base
    candidates = [path.parent for path in base.glob(f"*/{install_manifest.MANIFEST_NAME}") if path.is_file()]
    if len(candidates) == 1:
        return candidates[0]
    raise UpdateError("the update archive does not contain one install manifest folder")


def _install_version(root: Path) -> str:
    try:
        manifest = install_manifest.load_manifest(root / install_manifest.MANIFEST_NAME)
    except (OSError, install_manifest.ManifestError):
        return ""
    artifact = manifest.get("artifact") if isinstance(manifest.get("artifact"), Mapping) else {}
    return str(artifact.get("version") or "")


def apply_update(
    workspace: Any,
    install_dir: Any,
    *,
    public_keys: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Apply the pending verified update with the transactional installer."""
    install_root = Path(install_dir).expanduser()
    if not install_root.is_dir():
        raise UpdateError(f"app folder not found: {install_root}")
    pending = load_pending(workspace)
    if pending is None or pending.get("verified") is not True:
        raise UpdateError("no verified pending update found. Run: offgrid update download --source SOURCE")
    zip_path = Path(str(pending.get("zip_path") or ""))
    manifest_path = Path(str(pending.get("manifest_path") or ""))
    signature_path = Path(str(pending.get("signature_path") or ""))
    keys = _keys(public_keys)
    try:
        report = release.verify_release(
            zip_path,
            manifest_path=manifest_path,
            signature_path=signature_path,
            public_keys=_raw_keys(public_keys),
        )
    except release.ReleaseError as exc:
        raise UpdateError(f"pending update did not verify again: {exc}") from None
    if str(report.version) != str(pending.get("version") or ""):
        raise UpdateError("pending update state does not match the signed release")
    previous_version = _install_version(install_root)
    stage = Path(tempfile.mkdtemp(prefix="stage-", dir=str(_pending_dir(workspace))))
    try:
        candidate = _extract_verified_zip(zip_path, stage)
        try:
            install_report = install_transaction.install_directory(
                candidate,
                install_root,
                force=True,
                allow_missing_assets=True,
            )
        except install_transaction.InstallError as exc:
            raise UpdateError(f"update was not applied: {exc}") from None
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    recovery = str(getattr(install_report, "recovery_bundle", "") or "")
    if not recovery:
        archive = install_transaction.committed_recovery_archive(install_root)
        recovery = str(archive) if archive else ""
    installed_version = _install_version(install_root) or str(report.version)
    state = load_state(workspace)
    state.update(
        {
            "schema": 1,
            "current_version": installed_version,
            "last_applied_at": _now_iso(),
            "last_applied_version": installed_version,
            "previous_version": previous_version,
            "last_install_dir": str(install_root),
            "last_recovery_archive": recovery,
        }
    )
    _save_state(workspace, state)
    return {
        "ok": True,
        "status": "applied",
        "install_dir": str(install_root),
        "version": installed_version,
        "previous_version": previous_version,
        "recovery_archive": recovery,
        "rollback_available": bool(recovery),
        "rollback_hint": "Run: offgrid update rollback --install-dir APP_FOLDER",
        "plain": (
            f"Updated {install_root} from {previous_version or 'unknown'} to {installed_version}. "
            "The previous version is kept in a recovery archive for rollback."
        ),
    }


def rollback_update(workspace: Any, install_dir: Any) -> Dict[str, Any]:
    """Restore the previous version from the installer's latest recovery archive."""
    install_root = Path(install_dir).expanduser()
    if not install_root.is_dir():
        raise UpdateError(f"app folder not found: {install_root}")
    inventory = install_transaction.recovery_inventory(install_root)
    if inventory.latest_valid is None:
        raise UpdateError(
            "no valid recovery archive was found for this app folder, so rollback is not available."
        )
    try:
        restored = install_transaction.restore_latest_recovery_archive(
            install_root, force=True, confirm=True
        )
    except (install_transaction.InstallError, OSError, ValueError) as exc:
        raise UpdateError(f"rollback failed: {exc}") from None
    restored_version = _install_version(install_root)
    state = load_state(workspace)
    state.update(
        {
            "schema": 1,
            "current_version": restored_version,
            "last_rollback_at": _now_iso(),
            "last_rollback_version": restored_version,
        }
    )
    _save_state(workspace, state)
    data: Dict[str, Any] = {
        "ok": True,
        "status": "rolled_back",
        "install_dir": str(install_root),
        "version": restored_version,
        "restored_from": str(inventory.latest_valid),
        "plain": f"Rolled back {install_root} to version {restored_version or 'from the recovery archive'}.",
    }
    if hasattr(restored, "as_dict"):
        try:
            data["installer_report"] = restored.as_dict()
        except Exception:  # noqa: BLE001 - keep the rollback result plain
            pass
    return data


def format_check(result: Mapping[str, Any]) -> list:
    lines = [
        str(result.get("headline") or "Update check"),
        f"  {result.get('detail', '')}",
    ]
    if result.get("status") == "update_available":
        lines.append(
            f"  Before download: {result.get('size_human', 'size unknown')} "
            f"({result.get('size_bytes', 0)} bytes). Signature verified: yes."
        )
    lines.append(f"  Next step: {result.get('next_step', '')}")
    lines.append("  Consent: nothing is downloaded or installed without your command. This check never auto-updates.")
    return lines


def format_action(result: Mapping[str, Any]) -> list:
    plain = str(result.get("plain") or "").strip()
    lines = [plain or str(result.get("status") or "Done")]
    if result.get("rollback_available"):
        lines.append(f"  Previous version kept in: {result.get('recovery_archive', '')}")
    return lines
