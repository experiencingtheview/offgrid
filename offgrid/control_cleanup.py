"""Safe local cleanup helpers for the OffGrid Command Center.

These helpers back the privacy panel cleanup buttons.  They remove only
recognized partial downloads (regular ``.part`` files inside known download
staging folders) and expired trash items.  Links, junctions and paths outside
the known staging folders are never followed or removed.  Both actions require
an explicit ``confirm=True`` from the caller.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .path_safety import find_link_in_path, is_link_like

MAX_SCAN_ENTRIES = 500


class CleanupError(ValueError):
    """A cleanup request was not confirmed or could not run safely."""


def _require_confirm(confirm: Any, action: str) -> None:
    if confirm is not True:
        raise CleanupError(f"confirm=true is required to {action}")


def _path(value: Any) -> Optional[Path]:
    if isinstance(value, (str, Path)) and str(value).strip():
        return Path(value).expanduser()
    return None


def _workspace_paths(app_or_root: Any) -> Tuple[Path, Path, Any]:
    if isinstance(app_or_root, (str, Path)):
        root = Path(app_or_root).expanduser()
        return root, root, None
    root = _path(getattr(app_or_root, "root", None)) or Path.cwd()
    runtime = getattr(app_or_root, "runtime", None)
    if runtime is None:
        for attr in ("models_dir", "private_models_dir", "downloads_dir", "runtime_dir"):
            if getattr(app_or_root, attr, None) is not None:
                runtime = app_or_root
                break
    app_root = _path(getattr(runtime, "app_root", None)) if runtime is not None else None
    if app_root is None:
        app_root = _path(getattr(app_or_root, "app_root", None))
    return root, app_root or root, runtime


def _staging_candidates(app_or_root: Any) -> List[Tuple[Path, Path]]:
    root, app_root, runtime = _workspace_paths(app_or_root)
    candidates: List[Tuple[Path, Path]] = []
    if runtime is not None:
        for attr, stop in (
            ("models_dir", app_root),
            ("private_models_dir", root),
            ("downloads_dir", app_root),
        ):
            directory = _path(getattr(runtime, attr, None))
            if directory is not None:
                candidates.append((directory, stop))
    for base in (app_root, root):
        for name in (".downloads", "downloads", "models"):
            candidates.append((base / name, base))
        state = base / ".offgrid" / "command-center"
        candidates.append((state / "models", base))
        candidates.append((state / "runtime-root" / "models", base))
    seen = set()
    unique: List[Tuple[Path, Path]] = []
    for directory, stop in candidates:
        key = (
            os.path.normcase(os.path.abspath(str(directory))),
            os.path.normcase(os.path.abspath(str(stop))),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append((directory, stop))
    return unique


def _display(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except (OSError, ValueError):
        return path.name or "item"


def _provision_active(runtime: Any) -> bool:
    if runtime is None:
        return False
    status_fn = getattr(runtime, "provision_status", None)
    if not callable(status_fn):
        return False
    try:
        status = status_fn()
    except Exception:  # noqa: BLE001 - keep cleanup available if status fails
        return False
    if not isinstance(status, Mapping):
        return False
    return bool(status.get("active"))


def _collect_part_files(
    directory: Path,
    stop: Path,
    base: Path,
    skipped: List[str],
    budget: List[int],
) -> List[Path]:
    shown_dir = _display(directory, base)
    try:
        linked = find_link_in_path(directory, stop, include_stop=True)
    except OSError:
        linked = directory
    if linked is not None:
        skipped.append(f"{shown_dir}: unsafe link in path")
        return []
    try:
        if is_link_like(directory):
            skipped.append(f"{shown_dir}: folder is a link or junction")
            return []
        if not directory.exists():
            return []
        if not directory.is_dir():
            skipped.append(f"{shown_dir}: not a folder")
            return []
        root_resolved = directory.resolve()
    except OSError:
        skipped.append(f"{shown_dir}: could not be checked")
        return []

    found: List[Path] = []
    stack: List[Path] = [directory]
    while stack:
        current = stack.pop()
        if budget[0] <= 0:
            skipped.append(f"{shown_dir}: stopped at the scan limit")
            break
        try:
            children = sorted(os.scandir(current), key=lambda item: item.name)
        except OSError:
            skipped.append(f"{_display(current, base)}: could not be read")
            continue
        for entry in children:
            if budget[0] <= 0:
                skipped.append(f"{shown_dir}: stopped at the scan limit")
                break
            budget[0] -= 1
            child = Path(entry.path)
            shown = _display(child, base)
            try:
                if is_link_like(child):
                    skipped.append(f"{shown}: link or junction")
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(child)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if not entry.name.endswith(".part"):
                    continue
                child.resolve().relative_to(root_resolved)
            except (OSError, ValueError):
                skipped.append(f"{shown}: could not be checked")
                continue
            found.append(child)
    return found


def cleanup_partial_downloads(
    app_or_root: Any,
    *,
    confirm: Any = False,
) -> Dict[str, Any]:
    """Remove only regular ``.part`` files from known download staging.

    The caller must pass ``confirm=True``.  Active model provisioning blocks
    cleanup so a running download is never damaged.
    """
    _require_confirm(confirm, "clear partial downloads")
    _root, _app_root, runtime = _workspace_paths(app_or_root)
    if _provision_active(runtime):
        raise CleanupError(
            "a model download is running; wait for it to finish or cancel it before cleanup"
        )
    removed_files: List[str] = []
    skipped: List[str] = []
    freed = 0
    budget = [MAX_SCAN_ENTRIES]
    for directory, stop in _staging_candidates(app_or_root):
        files = _collect_part_files(directory, stop, stop, skipped, budget)
        for candidate in files:
            shown = _display(candidate, stop)
            try:
                if is_link_like(candidate):
                    skipped.append(f"{shown}: link or junction")
                    continue
                info = candidate.stat()
                if not candidate.is_file():
                    continue
                size = max(0, int(info.st_size))
                candidate.unlink()
            except OSError:
                skipped.append(f"{shown}: could not be removed")
                continue
            removed_files.append(shown)
            freed += size
    # The shared cleanup also owns stale runtime staging folders created by
    # an interrupted engine install.  Links and paths outside the runtime
    # parent are never followed or removed.
    _root_now, app_root_now, runtime_now = _workspace_paths(app_or_root)
    runtime_dir = _path(getattr(runtime_now, "runtime_dir", None)) if runtime_now is not None else None
    if runtime_dir is not None:
        runtime_parent = runtime_dir.parent
        try:
            linked = find_link_in_path(runtime_parent, app_root_now, include_stop=True)
        except OSError:
            linked = runtime_parent
        if linked is not None or is_link_like(runtime_parent):
            skipped.append(f"{runtime_parent}: unsafe link in path")
        elif runtime_parent.is_dir():
            parent_resolved = runtime_parent.resolve()
            for suffix in (".provision", ".old"):
                stale = runtime_dir.with_name(runtime_dir.name + suffix)
                try:
                    if is_link_like(stale):
                        skipped.append(f"{stale}: link or junction")
                        continue
                    if not stale.exists():
                        continue
                    if not stale.is_dir():
                        skipped.append(f"{stale}: not a staging folder")
                        continue
                    stale.resolve().relative_to(parent_resolved)
                    size = 0
                    for item in stale.rglob("*"):
                        if is_link_like(item):
                            raise ValueError("link in staging folder")
                        if item.is_file():
                            try:
                                size += int(item.stat().st_size)
                            except OSError:
                                pass
                    shutil.rmtree(stale)
                except (OSError, ValueError) as exc:
                    skipped.append(f"{stale}: {exc}")
                    continue
                removed_files.append(str(stale))
                freed += size
    return {
        "ok": True,
        "removed_files": removed_files,
        "removed": len(removed_files),
        "freed_bytes": freed,
        "skipped": skipped,
    }


def _resolve_trash(app_or_trash: Any) -> Any:
    purger = getattr(app_or_trash, "purge_expired", None)
    if callable(purger):
        return app_or_trash
    getter = getattr(app_or_trash, "_trash_store", None)
    if callable(getter):
        return getter()
    for name in ("trash", "trash_store", "_trash_instance"):
        candidate = getattr(app_or_trash, name, None)
        if candidate is not None and callable(getattr(candidate, "purge_expired", None)):
            return candidate
    raise CleanupError("the trash is not available")


def cleanup_old_trash(
    app_or_trash: Any,
    *,
    confirm: Any = False,
) -> Dict[str, Any]:
    """Remove expired trash items after an explicit confirmation."""
    _require_confirm(confirm, "clear old trash items")
    trash = _resolve_trash(app_or_trash)
    removed = int(trash.purge_expired() or 0)
    try:
        remaining = int(trash.count())
    except Exception:  # noqa: BLE001 - the removal count is what matters
        remaining = 0
    return {
        "ok": True,
        "removed": max(0, removed),
        "count": max(0, remaining),
    }
