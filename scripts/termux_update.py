#!/usr/bin/env python3
"""Verified local update helper for the OffGrid Termux hub.

The caller stages a signed portable ZIP before stopping the hub.  Staging
verifies the detached manifest signature with the pinned release key, checks
the install manifest, and extracts the release beside the current OffGrid
folder.  Activation then swaps the app files in place and moves the previous
app folder into a backup beside it.  Private state, models, logs, runtimes and
other files that are not part of the release stay in place.  If activation or
the later hub health check fails, ``rollback`` restores the previous folder.

This tool never fetches a key or runs anything from the ZIP while verifying it.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # pragma: no cover - exercised by the CLI
    sys.path.insert(0, str(ROOT))

from offgrid import install_manifest, install_transaction, portable, release  # noqa: E402
from offgrid.install_transaction import InstallError  # noqa: E402
from offgrid.portable import PortableError  # noqa: E402

TX_NAME = "transaction.json"
TX_SCHEMA = "offgrid.termux-update/1"
INCOMING = "incoming"
PREVIOUS = "previous"
FAILED = "failed"
REQUIRED_RELEASE_FILES = (
    "OffGrid.sh",
    "scripts/termux_hub.sh",
    "scripts/termux_update.py",
)
PROTECTED_TOP_LEVEL = frozenset(
    {
        ".offgrid",
        ".offgrid-install",
        ".downloads",
        "models",
        "runtime",
        "logs",
        "config.json",
        "MODEL.txt",
    }
)


class UpdateError(ValueError):
    """The update could not be verified, staged, activated, or rolled back."""


def _canonical_root(root: Path) -> Path:
    raw = Path(root).expanduser()
    try:
        if raw.is_symlink():
            raise UpdateError(f"OffGrid folder must not be a symlink: {raw}")
        resolved = raw.resolve(strict=True)
    except OSError as exc:
        raise UpdateError(f"could not find the OffGrid folder {raw}: {exc}") from exc
    except RuntimeError as exc:
        raise UpdateError(f"could not resolve the OffGrid folder {raw}: {exc}") from exc
    if not resolved.is_dir():
        raise UpdateError(f"OffGrid folder is not a directory: {resolved}")
    return resolved


def _workspace_path(root: Path, workspace: Path, *, create: bool) -> Path:
    raw = Path(workspace).expanduser()
    if not raw.name or raw.name in (".", ".."):
        raise UpdateError("update workspace must name a folder beside the OffGrid folder")
    try:
        if raw.is_symlink():
            raise UpdateError(f"update workspace must not be a symlink: {raw}")
        parent = raw.parent.resolve(strict=True)
    except OSError as exc:
        raise UpdateError(f"could not resolve the update workspace {raw}: {exc}") from exc
    except RuntimeError as exc:
        raise UpdateError(f"could not resolve the update workspace {raw}: {exc}") from exc
    if parent != root.parent:
        raise UpdateError("update workspace must be beside the OffGrid folder")
    candidate = parent / raw.name
    if candidate == root:
        raise UpdateError("update workspace must be different from the OffGrid folder")
    if create:
        try:
            candidate.mkdir(mode=0o700)
        except FileExistsError as exc:
            raise UpdateError(f"update workspace already exists: {candidate}") from exc
        except OSError as exc:
            raise UpdateError(f"could not create the update workspace: {exc}") from exc
        try:
            candidate.chmod(0o700)
        except OSError:
            pass
    elif candidate.is_symlink() or not candidate.is_dir():
        raise UpdateError(f"update workspace is missing: {candidate}")
    return candidate


def _fsync_dir(path: Path) -> None:
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        descriptor = os.open(str(path), flags)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    descriptor = -1
    temporary = ""
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = -1
            json.dump(dict(payload), handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, path)
    except BaseException:
        if descriptor >= 0:
            os.close(descriptor)
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise


def _save_transaction(workspace: Path, transaction: Mapping[str, Any]) -> None:
    _write_json(workspace / TX_NAME, transaction)


def _load_transaction(root: Path, workspace: Path) -> tuple:
    root_path = _canonical_root(root)
    ws = _workspace_path(root_path, workspace, create=False)
    tx_path = ws / TX_NAME
    try:
        if tx_path.is_symlink() or not tx_path.is_file():
            raise UpdateError("update workspace has no transaction")
        data = json.loads(tx_path.read_text(encoding="utf-8"))
    except UpdateError:
        raise
    except (OSError, ValueError) as exc:
        raise UpdateError(f"could not read the update transaction: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != TX_SCHEMA:
        raise UpdateError("update workspace has an unsupported transaction")
    if data.get("root") != str(root_path) or data.get("workspace") != str(ws):
        raise UpdateError("update workspace belongs to another OffGrid folder")
    return root_path, ws, data


def _top_level_names(manifest: Optional[Mapping[str, Any]]) -> set:
    names = {install_manifest.MANIFEST_NAME, "install-state.json"}
    if not manifest:
        return names
    for section in ("files", "user_state", "models", "runtimes"):
        for entry in manifest.get(section) or []:
            if not isinstance(entry, Mapping):
                continue
            parts = PurePosixPath(str(entry.get("path") or "")).parts
            if parts:
                names.add(parts[0])
    return names


def _old_manifest(root: Path) -> Optional[Mapping[str, Any]]:
    path = root / install_manifest.MANIFEST_NAME
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return install_manifest.load_manifest(path)
    except (OSError, install_manifest.ManifestError):
        return None


def _validate_release_contents(
    manifest: Mapping[str, Any], release_root: Path
) -> None:
    if manifest.get("user_state"):
        paths = ", ".join(
            str(entry.get("path") or "?")
            for entry in manifest.get("user_state") or []
            if isinstance(entry, Mapping)
        )
        raise UpdateError(
            "release must not include private user state: " + (paths or "user_state")
        )
    for section in ("files", "user_state", "models", "runtimes"):
        for entry in manifest.get(section) or []:
            if not isinstance(entry, Mapping):
                continue
            path = str(entry.get("path") or "")
            parts = PurePosixPath(path).parts
            if not parts:
                raise UpdateError(f"release contains an empty path in {section}")
            top = parts[0]
            if top in PROTECTED_TOP_LEVEL or top.startswith(".offgrid-update"):
                raise UpdateError(f"release must not replace protected path: {path}")
    for relative in REQUIRED_RELEASE_FILES:
        target = release_root.joinpath(*PurePosixPath(relative).parts)
        if target.is_symlink() or not target.is_file():
            raise UpdateError(f"release is missing {relative}")


def _extract_release(
    zip_path: Path, workspace: Path, report: release.ReleaseReport
) -> tuple:
    incoming = workspace / INCOMING
    incoming.mkdir(mode=0o700)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            roots = {
                PurePosixPath(info.filename).parts[0]
                for info in archive.infolist()
                if PurePosixPath(info.filename).parts
            }
            if len(roots) != 1:
                raise UpdateError("release ZIP must contain one top-level folder")
            root_name = next(iter(roots))
            if (
                root_name in (".", "..")
                or "/" in root_name
                or "\\" in root_name
                or root_name in PROTECTED_TOP_LEVEL
                or root_name.startswith(".offgrid-update")
            ):
                raise UpdateError(
                    f"release ZIP has an unsafe top-level folder: {root_name}"
                )
            portable._safe_extract(archive, incoming)
    except UpdateError:
        raise
    except zipfile.BadZipFile as exc:
        raise UpdateError(f"release ZIP is not a valid archive: {exc}") from exc
    except (PortableError, OSError, RuntimeError) as exc:
        raise UpdateError(f"could not extract the release ZIP: {exc}") from exc

    release_root = incoming / root_name
    if release_root.is_symlink() or not release_root.is_dir():
        raise UpdateError("release ZIP top-level entry is not a folder")
    try:
        staged = install_transaction.verify_staged_directory(release_root)
    except InstallError as exc:
        raise UpdateError(f"staged release did not verify: {exc}") from exc
    except install_manifest.ManifestError as exc:
        raise UpdateError(f"staged release did not verify: {exc}") from exc
    manifest = staged.manifest
    artifact = manifest.get("artifact") or {}
    if artifact.get("kind") != "portable":
        raise UpdateError("release is not a portable OffGrid bundle")
    if str(artifact.get("version") or "") != report.version:
        raise UpdateError("release version does not match the install manifest")
    _validate_release_contents(manifest, release_root)
    return root_name, manifest


def stage_release(
    root: Path,
    zip_path: Path,
    workspace: Path,
    *,
    public_keys: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Verify and extract a signed release without touching the hub folder."""
    root_path = _canonical_root(root)
    archive = Path(zip_path).expanduser()
    try:
        if archive.is_symlink():
            raise UpdateError(f"release ZIP must not be a symlink: {archive}")
        if not archive.is_file():
            raise UpdateError(f"release ZIP not found: {archive}")
        report = release.verify_release(archive, public_keys=public_keys)
    except release.ReleaseError as exc:
        raise UpdateError(str(exc)) from exc
    except OSError as exc:
        raise UpdateError(f"could not read release ZIP {archive}: {exc}") from exc

    ws = _workspace_path(root_path, workspace, create=True)
    try:
        root_name, manifest = _extract_release(archive, ws, report)
        transaction: Dict[str, Any] = {
            "schema": TX_SCHEMA,
            "status": "staged",
            "root": str(root_path),
            "workspace": str(ws),
            "version": report.version,
            "tag": report.tag,
            "artifact_sha256": report.artifact_sha256,
            "root_name": root_name,
            "release_root": f"{INCOMING}/{root_name}",
            "manifest_digest": install_manifest.manifest_digest(manifest),
            "preserved": [],
        }
        _save_transaction(ws, transaction)
        return transaction
    except BaseException:
        shutil.rmtree(ws, ignore_errors=True)
        raise


def _preserved_names(
    root: Path,
    old_manifest: Optional[Mapping[str, Any]],
    new_manifest: Mapping[str, Any],
) -> List[str]:
    owned = _top_level_names(old_manifest) | _top_level_names(new_manifest)
    names: List[str] = []
    for child in sorted(root.iterdir(), key=lambda path: path.name):
        name = child.name
        if name in PROTECTED_TOP_LEVEL:
            names.append(name)
        elif name.startswith(".offgrid-update"):
            continue
        elif name not in owned:
            names.append(name)
    return names


def _unique_failed_path(workspace: Path) -> Path:
    candidate = workspace / FAILED
    index = 1
    while os.path.lexists(str(candidate)):
        candidate = workspace / f"{FAILED}-{index}"
        index += 1
    return candidate


def _restore(
    root: Path,
    workspace: Path,
    previous: Path,
    preserved: List[str],
    transaction: Dict[str, Any],
) -> None:
    root_exists = os.path.lexists(str(root))
    previous_exists = os.path.lexists(str(previous))
    if not previous_exists:
        if transaction.get("status") == "activating" and root_exists:
            transaction["status"] = "rolled_back"
            _save_transaction(workspace, transaction)
            return
        raise UpdateError("previous version backup is missing")
    if root_exists:
        if root.is_symlink() or not root.is_dir():
            raise UpdateError("installed folder is not a directory during rollback")
        for name in preserved:
            source = root / name
            target = previous / name
            if os.path.lexists(str(source)) and not os.path.lexists(str(target)):
                os.replace(source, target)
                _fsync_dir(root)
        failed = _unique_failed_path(workspace)
        os.replace(root, failed)
        _fsync_dir(root.parent)
    if os.path.lexists(str(root)):
        raise UpdateError("could not clear the failed version before rollback")
    os.replace(previous, root)
    _fsync_dir(root.parent)
    for name in preserved:
        if not os.path.lexists(str(root / name)):
            raise UpdateError(f"preserved path is missing after rollback: {name}")
    transaction["status"] = "rolled_back"
    _save_transaction(workspace, transaction)


def activate_release(root: Path, workspace: Path) -> Dict[str, Any]:
    """Swap in the staged release, moving user data and keeping a backup."""
    root_path, ws, transaction = _load_transaction(root, workspace)
    if transaction.get("status") != "staged":
        raise UpdateError("update is not staged")
    release_root = ws / str(transaction.get("release_root") or "")
    try:
        release_root.resolve(strict=True).relative_to(ws.resolve(strict=True))
    except (OSError, RuntimeError, ValueError) as exc:
        raise UpdateError("staged release path escapes the update workspace") from exc
    if release_root.is_symlink() or not release_root.is_dir():
        raise UpdateError("staged release is missing")
    try:
        staged = install_transaction.verify_staged_directory(release_root)
    except InstallError as exc:
        raise UpdateError(f"staged release did not verify: {exc}") from exc
    manifest = staged.manifest
    if install_manifest.manifest_digest(manifest) != transaction.get("manifest_digest"):
        raise UpdateError("staged release changed after verification")
    _validate_release_contents(manifest, release_root)

    old_manifest = _old_manifest(root_path)
    preserved = _preserved_names(root_path, old_manifest, manifest)
    previous = ws / PREVIOUS
    if os.path.lexists(str(previous)):
        raise UpdateError("update backup already exists")
    transaction["preserved"] = preserved
    transaction["status"] = "activating"
    _save_transaction(ws, transaction)

    try:
        os.replace(root_path, previous)
        _fsync_dir(root_path.parent)
        try:
            os.replace(release_root, root_path)
        except BaseException:
            os.replace(previous, root_path)
            _fsync_dir(root_path.parent)
            raise
        _fsync_dir(root_path.parent)
        for name in preserved:
            source = previous / name
            target = root_path / name
            if os.path.lexists(str(target)):
                raise UpdateError(f"release conflicts with preserved path: {name}")
            os.replace(source, target)
            _fsync_dir(root_path)
        report = install_manifest.verify_manifest(
            root_path,
            manifest,
            check_assets=True,
            check_extra=False,
            check_required_assets=True,
        )
        if not report.ok:
            raise UpdateError(
                "activated release did not verify: " + "; ".join(report.errors)
            )
        for name in preserved:
            if not os.path.lexists(str(root_path / name)):
                raise UpdateError(
                    f"preserved path is missing after update: {name}"
                )
        transaction["status"] = "activated"
        _save_transaction(ws, transaction)
        return transaction
    except BaseException as exc:
        try:
            _restore(root_path, ws, previous, preserved, transaction)
        except Exception as restore_exc:
            raise UpdateError(
                f"could not activate update: {exc}; rollback failed: "
                f"{restore_exc}; backup kept at {ws}"
            ) from exc
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError(f"could not activate update: {exc}") from exc


def rollback_release(root: Path, workspace: Path) -> Dict[str, Any]:
    """Restore the previous app folder after a failed activation or start."""
    root_path, ws, transaction = _load_transaction(root, workspace)
    status = str(transaction.get("status") or "")
    if status == "rolled_back":
        return transaction
    if status == "staged":
        previous = ws / PREVIOUS
        if os.path.lexists(str(previous)):
            raise UpdateError("staged update has an unexpected backup folder")
        if not root_path.is_dir():
            raise UpdateError("OffGrid folder is missing")
        transaction["status"] = "rolled_back"
        _save_transaction(ws, transaction)
        return transaction
    if status not in ("activating", "activated"):
        raise UpdateError(f"update cannot be rolled back from status {status!r}")
    preserved = [str(name) for name in transaction.get("preserved") or []]
    _restore(root_path, ws, ws / PREVIOUS, preserved, transaction)
    return transaction


def commit_release(root: Path, workspace: Path) -> Dict[str, Any]:
    """Remove the previous-version backup after the new hub is healthy."""
    root_path, ws, transaction = _load_transaction(root, workspace)
    if transaction.get("status") != "activated":
        raise UpdateError("update is not active")
    manifest_path = root_path / install_manifest.MANIFEST_NAME
    try:
        manifest = install_manifest.load_manifest(manifest_path)
    except (OSError, install_manifest.ManifestError) as exc:
        raise UpdateError(f"active release manifest is invalid: {exc}") from exc
    if install_manifest.manifest_digest(manifest) != transaction.get("manifest_digest"):
        raise UpdateError("active release changed after activation")
    try:
        shutil.rmtree(ws)
    except OSError as exc:
        print(
            f"update: warning: could not remove the update backup {ws}: {exc}",
            file=sys.stderr,
        )
    return transaction


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    stage = sub.add_parser("stage", help="verify and extract a signed release")
    stage.add_argument("--root", required=True)
    stage.add_argument("--zip", required=True)
    stage.add_argument("--workspace", required=True)

    for name, help_text in (
        ("activate", "swap in the staged release and keep a backup"),
        ("rollback", "restore the previous release"),
        ("commit", "remove the previous release backup"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--root", required=True)
        command.add_argument("--workspace", required=True)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "stage":
            transaction = stage_release(
                Path(args.root), Path(args.zip), Path(args.workspace)
            )
            print(
                f"Verified OffGrid {transaction['version']} "
                f"({transaction['tag']})."
            )
        elif args.command == "activate":
            transaction = activate_release(Path(args.root), Path(args.workspace))
            print(f"Installed OffGrid {transaction['version']}.")
        elif args.command == "rollback":
            rollback_release(Path(args.root), Path(args.workspace))
            print("Restored the previous OffGrid version.")
        elif args.command == "commit":
            commit_release(Path(args.root), Path(args.workspace))
            print("Committed the update and removed the previous backup.")
        else:  # pragma: no cover - argparse enforces the choices
            raise UpdateError(f"unknown command: {args.command}")
    except (
        UpdateError,
        release.ReleaseError,
        InstallError,
        install_manifest.ManifestError,
        PortableError,
        OSError,
        zipfile.BadZipFile,
    ) as exc:
        print(f"update: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
