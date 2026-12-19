"""Local storage and privacy dashboard for the Command Center.

This module only stats known local app folders.  It never reads file content,
never follows links or junctions, and never touches the network.  The result is
small JSON that the Command Center can show in a local privacy panel.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .path_safety import is_link_like

MAX_FILES = 5000
MAX_ENTRIES = 20000
SKIP_DIR_NAMES = frozenset({".git", "__pycache__", "node_modules"})
SKIP_FILE_NAMES = frozenset({".ds_store", "thumbs.db"})
_SECRET_NAME_RE = re.compile(
    r"(?:^|[-_.])(?:token|tokens|secret|secrets|key|keys|password|passwd|"
    r"credential|credentials|auth|cookie|cookies|session|sessions)(?:[-_.]|$)",
    re.IGNORECASE,
)
_SECRET_EXACT = frozenset(
    {
        ".env",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".htpasswd",
        ".git-credentials",
        "hub-access.json",
        "config.json",
        "credentials.json",
        "secrets.json",
        "studio.key",
        "fleet-token",
        "sync-token",
        "wall-lock.json",
    }
)
_SECRET_SUFFIXES = (
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".kdbx",
    ".ppk",
)


def _home_directories() -> List[str]:
    """Return likely home folder strings for this machine, longest first."""
    candidates: List[str] = []
    for key in ("HOME", "USERPROFILE"):
        value = str(os.environ.get(key) or "").strip()
        if value:
            candidates.append(value)
    drive = str(os.environ.get("HOMEDRIVE") or "").strip()
    tail = str(os.environ.get("HOMEPATH") or "").strip()
    if drive or tail:
        candidates.append(drive + tail)
    try:
        import pathlib

        candidates.append(str(pathlib.Path.home()))
    except Exception:  # noqa: BLE001 - home lookup can fail in odd environments
        pass
    cleaned: List[str] = []
    for item in candidates:
        value = item.rstrip("/\\")
        if not value or value in ("/", "\\") or len(value) <= 3 and value.endswith(":"):
            continue
        if value not in cleaned:
            cleaned.append(value)
    cleaned.sort(key=len, reverse=True)
    return cleaned


def _replace_path_literal(text: str, needle: str, replacement: str) -> str:
    value = needle.rstrip("/\\")
    if not value:
        return text
    pattern = re.compile(
        re.escape(value) + r"(?![A-Za-z0-9_-])", re.IGNORECASE
    )
    return pattern.sub(replacement, text)


def mask_private_text(value: Any, *, root: Any = None) -> str:
    """Hide home folders and user names in copied report text.

    A workspace root (when known) becomes ``<workspace>`` and the current
    home folder becomes ``~``.  Common Windows, Linux and macOS user-folder
    forms are also masked even when they name another account.
    """
    text = str(value or "")
    if not text:
        return text
    if isinstance(root, (str, Path)) and str(root).strip():
        try:
            root_path = Path(root).expanduser()
            roots = {
                str(root_path),
                os.path.abspath(str(root_path)),
            }
            for candidate in sorted(roots, key=len, reverse=True):
                trimmed = candidate.rstrip("/\\")
                if not trimmed or trimmed in ("/", "\\") or (
                    len(trimmed) <= 3 and trimmed.endswith(":")
                ):
                    continue
                text = _replace_path_literal(text, candidate, "<workspace>")
        except (OSError, ValueError):
            pass
    for home in _home_directories():
        text = _replace_path_literal(text, home, "~")
    text = re.sub(
        r"(?i)(?<![A-Za-z0-9])[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s:\"'<>|]+",
        "~",
        text,
    )
    text = re.sub(
        r"(?i)(?<![A-Za-z0-9_])/(?:home|Users)/[^/\s:\"'<>|]+",
        "~",
        text,
    )
    return text


def privacy_report_text(report: Any) -> str:
    """Render a masked plain-text privacy report for copying or support."""
    value = report if isinstance(report, dict) else {}
    lines = ["OffGrid local storage and privacy report"]
    generated = str(value.get("generated_at") or "").strip()
    if generated:
        lines.append("Generated: " + generated)
    lines.append(
        f"Total: {int(value.get('total_bytes') or 0)} bytes in "
        f"{int(value.get('total_files') or 0)} files"
    )
    for area in value.get("areas") or []:
        if not isinstance(area, dict):
            continue
        label = str(area.get("label") or area.get("key") or "Folder")
        path = area.get("report_path") or area.get("path") or ""
        row = (
            f"- {label}: {mask_private_text(path)} · "
            f"{int(area.get('files') or 0)} files · {int(area.get('bytes') or 0)} bytes"
        )
        lines.append(row)
        note = str(area.get("note") or "").strip()
        if note:
            lines.append("  " + mask_private_text(note))
    notes = [
        mask_private_text(line)
        for line in (value.get("privacy") or [])
        if str(line or "").strip()
    ]
    if notes:
        lines.append("Privacy notes:")
        for note in notes:
            lines.append("- " + note)
    return "\n".join(lines).strip() + "\n"


def _timestamp(clock: Optional[Callable[[], float]]) -> str:
    try:
        seconds = float(clock()) if clock is not None else time.time()
    except Exception:  # noqa: BLE001 - an odd clock must not break the report
        seconds = time.time()
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_secret_name(name: str) -> bool:
    lowered = name.strip().lower()
    if lowered in _SECRET_EXACT:
        return True
    if lowered.endswith(_SECRET_SUFFIXES):
        return True
    return bool(_SECRET_NAME_RE.search(lowered))


def _link_like(path: Path) -> bool:
    try:
        return bool(is_link_like(path))
    except OSError:
        return True


def _display_path(path: Path, root: Path) -> str:
    """Show a path relative to the workspace when it is inside it."""
    try:
        root_abs = Path(os.path.abspath(str(root)))
        target_abs = Path(os.path.abspath(str(path)))
        relative = target_abs.relative_to(root_abs)
    except (OSError, ValueError):
        return str(path)
    text = relative.as_posix()
    return text or "."


def _default_root(app: Any) -> Path:
    raw = getattr(app, "root", None)
    if isinstance(raw, (str, Path)) and str(raw).strip():
        return Path(raw).expanduser()
    return Path.cwd()


def _library_dir(root: Path, config: Any) -> Path:
    raw = getattr(config, "library_dir", "") if config is not None else ""
    text = str(raw or "").strip() or "offgrid-library"
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    return candidate


def _runtime_root(root: Path, runtime: Any) -> Path:
    raw = getattr(runtime, "app_root", None) if runtime is not None else None
    if isinstance(raw, (str, Path)) and str(raw).strip():
        return Path(raw).expanduser()
    return root


def _area_specs(app: Any, root: Path) -> List[Dict[str, Any]]:
    config = getattr(app, "config", None)
    runtime = getattr(app, "runtime", None)
    library = _library_dir(root, config)
    app_root = _runtime_root(root, runtime)
    return [
        {
            "key": "state",
            "label": "Command Center state",
            "kind": "state",
            "path": root / ".offgrid" / "command-center",
            "note": "Profile limits, learning progress, saved chats and settings.",
        },
        {
            "key": "guides",
            "label": "Saved guides",
            "kind": "guides",
            "path": root / ".offgrid" / "guides",
            "note": "Local guides you saved in your workspace.",
        },
        {
            "key": "notes",
            "label": "Library notes",
            "kind": "notes",
            "path": library / "notes",
            "note": "Private notes written in the Command Center.",
        },
        {
            "key": "manuals",
            "label": "Imported manuals",
            "kind": "manuals",
            "path": library / "manuals",
            "note": "Copies of manuals imported into your local library.",
        },
        {
            "key": "projects",
            "label": "Project files",
            "kind": "projects",
            "path": root / "projects",
            "note": "Small coding projects kept in the workspace.",
        },
        {
            "key": "models",
            "label": "Local models",
            "kind": "models",
            "path": app_root / "models",
            "note": "Downloaded GGUF model files. Not included in backups.",
        },
        {
            "key": "runtime",
            "label": "Local AI runtime",
            "kind": "runtime",
            "path": app_root / "runtime",
            "note": "The app-local llama.cpp engine. Not included in backups.",
        },
        {
            "key": "downloads",
            "label": "Download staging",
            "kind": "downloads",
            "path": app_root / "downloads",
            "note": "Temporary archives and partial downloads. Safe to clean up.",
        },
    ]


class _ScanState:
    def __init__(self) -> None:
        self.files = 0
        self.entries = 0
        self.secret_files = 0
        self.truncated = False


def _scan_area(
    path: Path,
    root: Path,
    state: _ScanState,
) -> Tuple[bool, int, int, str, bool]:
    """Return exists, bytes, files, note, area_truncated."""
    if _link_like(path):
        return False, 0, 0, "Skipped: links and junctions are not followed.", False
    try:
        exists = path.exists()
    except OSError:
        return False, 0, 0, "Could not check this folder.", False
    if not exists:
        return False, 0, 0, "No local folder yet.", False
    try:
        if not path.is_dir():
            return False, 0, 0, "This path is not a folder; it was skipped.", False
    except OSError:
        return False, 0, 0, "Could not check this folder.", False

    total_bytes = 0
    total_files = 0
    errors = 0
    area_truncated = False
    stack = [path]
    while stack:
        current = stack.pop()
        if state.entries >= MAX_ENTRIES or state.files >= MAX_FILES:
            state.truncated = True
            area_truncated = True
            break
        try:
            entries = list(os.scandir(current))
        except OSError:
            errors += 1
            continue
        entries.sort(key=lambda item: item.name.casefold())
        for entry in entries:
            state.entries += 1
            if state.entries > MAX_ENTRIES or state.files >= MAX_FILES:
                state.truncated = True
                area_truncated = True
                break
            entry_path = Path(entry.path)
            name = str(entry.name or "")
            if _link_like(entry_path):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if name in SKIP_DIR_NAMES:
                        continue
                    stack.append(entry_path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if name.lower() in SKIP_FILE_NAMES:
                    continue
                if _is_secret_name(name):
                    state.secret_files += 1
                    continue
                info = entry.stat(follow_symlinks=False)
                size = int(info.st_size)
            except OSError:
                errors += 1
                continue
            total_files += 1
            state.files += 1
            total_bytes += max(0, size)
        if area_truncated:
            break
    note = ""
    if errors:
        note = "Some files could not be read."
    if area_truncated:
        cap_note = f"Stopped at the {MAX_FILES}-file scan limit."
        note = (note + " " + cap_note).strip()
    return True, total_bytes, total_files, note, area_truncated


def build_storage_report(
    app: Any,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Build a read-only local storage and privacy report."""
    root = _default_root(app)
    scan = _ScanState()
    areas: List[Dict[str, Any]] = []
    total_bytes = 0
    total_files = 0
    for spec in _area_specs(app, root):
        target: Path = spec["path"]
        try:
            exists, size_bytes, files, scan_note, area_truncated = _scan_area(
                target, root, scan
            )
        except Exception:  # noqa: BLE001 - one area must not break the dashboard
            exists, size_bytes, files, scan_note, area_truncated = (
                False,
                0,
                0,
                "This folder could not be scanned.",
                False,
            )
        note = str(spec.get("note") or "")
        if scan_note:
            note = (note + " " + scan_note).strip()
        display_path = _display_path(target, root)
        row: Dict[str, Any] = {
            "key": str(spec["key"]),
            "label": str(spec["label"]),
            "kind": str(spec["kind"]),
            "path": display_path,
            "report_path": mask_private_text(display_path, root=root),
            "exists": bool(exists),
            "bytes": max(0, int(size_bytes)),
            "files": max(0, int(files)),
            "note": mask_private_text(note, root=root),
        }
        if area_truncated:
            row["truncated"] = True
        areas.append(row)
        total_bytes += row["bytes"]
        total_files += row["files"]
    privacy = [
        mask_private_text(line, root=root)
        for line in (
            "No cloud account, API key or telemetry is needed for the local Command Center.",
            "The Command Center server listens on a loopback address on this computer only.",
            "Saved chats, notes, manuals and learning progress stay in local folders.",
            "Encrypted Command Center backups cover small state, notes, manuals and guides only.",
            "Backups exclude models, runtimes, downloads, keys, tokens and logs.",
            "Secret-looking files are left out of these totals; check the folders yourself before sharing a disk image.",
        )
    ]
    report: Dict[str, Any] = {
        "ok": True,
        "generated_at": _timestamp(clock),
        "total_bytes": total_bytes,
        "total_files": total_files,
        "areas": areas,
        "privacy": privacy,
        "secret_files_excluded": scan.secret_files,
        "truncated": scan.truncated,
        "file_cap": MAX_FILES,
        "private_paths_masked": True,
    }
    report["report_text"] = privacy_report_text(report)
    return report
