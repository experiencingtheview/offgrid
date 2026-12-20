"""Section services for the OffGrid laptop command center.

This module wraps the existing library, coding workspace and hub state in
small, token-free APIs.  The HTTP server in ``offgrid.control_center`` calls
these wrappers so each section can be tested without starting a browser or
opening a network socket.

Nothing here talks to the internet.  Text written through the wrappers stays
inside the selected workspace, private state uses the existing private-file
helpers, and peer tokens, device tokens and key material are never returned.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .config import Config, load_config
from .control_drafts import (
    NEW_NOTE_DRAFT_KEY,
    NoteDraftStore,
    NoteStateError,
    NoteUndoStore,
)
from .fleet import Fleet, FleetError
from .guard_events import GuardEventError, GuardEventStore
from .hub_access import HubAccessError, HubAccessStore
from .library_paths import is_library_path, library_prefix_parts
from .library import COLLECTIONS, Library
from .manuals import ManualError, SUPPORTED_SUFFIXES, pdftotext_available
from .path_safety import is_link_like
from .private import harden_file
from .session import SessionLog
from .wall_lock import WallLockError, WallLockStore
from .workspace import MAX_FILE_BYTES, Workspace, WorkspaceError

MAX_PROJECT_NAME = 40
MAX_READ_CHARS = 2_000_000
MAX_WRITE_BYTES = 2_000_000
MAX_NOTE_CHARS = 500_000
MAX_NOTE_TAGS = 12
MAX_TAG_CHARS = 32
MAX_NOTE_PREVIEW = 200
MAX_BATCH_MANUAL_FILES = 50
MAX_TASK_CHARS = 8_000

_SECRET_NAMES = frozenset(
    {
        "credentials",
        "credentials.json",
        "secrets",
        "secrets.json",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".htpasswd",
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
    ".der",
    ".crt",
    ".cer",
)
_IGNORED_CODE_DIRS = frozenset(
    {
        ".git",
        ".offgrid",
        ".hg",
        ".svn",
        "__pycache__",
        "node_modules",
        "venv",
        ".venv",
        "runtime",
        "runtimes",
        "models",
        "downloads",
        "offgrid-library",
        "offline-library",
    }
)
_PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9]+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_SECRET_TEXT_RE = re.compile(
    r"(?i)\b(?:bearer|token|secret|password|passwd|api[_-]?key|access[_-]?key)\b\s*[=:]\s*\S+"
)


class LibraryError(ValueError):
    """A library request could not be completed with a useful reason."""


class CodingError(Exception):
    """A coding section request could not be completed."""


class HubSectionError(Exception):
    """A hub section request could not be completed."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = int(status or 400)


def _clean_text(value: Any, limit: int) -> str:
    text = _CONTROL_RE.sub(" ", str(value or ""))
    return text.strip()[:limit]


def _clean_meta_text(value: Any, limit: int = 300) -> str:
    text = _clean_text(value, limit)
    return _SECRET_TEXT_RE.sub("[redacted]", text)


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _clean_tags(value: Any, *, strict: bool = True) -> List[str]:
    """Normalize note tags: short text values, deduplicated case-insensitively."""
    if value is None:
        return []
    if isinstance(value, str):
        raw: Sequence[Any] = value.split(",")
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        if strict:
            raise LibraryError("tags must be a list of short text values")
        return []
    tags: List[str] = []
    seen = set()
    for item in raw:
        if not isinstance(item, str):
            if strict:
                raise LibraryError("each tag must be text")
            continue
        text = _CONTROL_RE.sub(" ", item).replace(",", " ")
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if strict and len(text) > MAX_TAG_CHARS:
            raise LibraryError(
                f"each tag must be {MAX_TAG_CHARS} characters or fewer"
            )
        text = text[:MAX_TAG_CHARS]
        folded = text.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        if strict and len(tags) >= MAX_NOTE_TAGS:
            raise LibraryError(f"use at most {MAX_NOTE_TAGS} tags per note")
        if not strict and len(tags) >= MAX_NOTE_TAGS:
            break
        tags.append(text)
    return tags


def _note_frontmatter(raw: str) -> Tuple[Dict[str, Any], str]:
    """Parse a note's small JSON-valued front matter without trusting it."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, text
    meta: Dict[str, Any] = {}
    for line in text[4:end].splitlines():
        key, separator, value = line.partition(":")
        key = key.strip()
        if not separator or not key:
            continue
        clean_value = value.strip()
        try:
            meta[key] = json.loads(clean_value)
        except ValueError:
            meta[key] = clean_value.strip('"')
    return meta, text[end + 5 :]


def _note_document(title: str, text: str, tags: Optional[List[str]] = None) -> str:
    """Build the stored note format: simple front matter plus a heading."""
    body = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = ["---", f"title: {title}", "source: OffGrid command center note"]
    if tags:
        lines.append("tags: " + json.dumps(tags, ensure_ascii=False))
    lines.extend(["---", "", f"# {title}"])
    document = "\n".join(lines) + "\n"
    if body.strip():
        document += "\n" + body.rstrip() + "\n"
    return document


def _note_body_text(title: str, body: str) -> str:
    """Return editable note text without the generated front matter or heading."""
    text = body.lstrip("\n")
    lines = text.split("\n")
    if lines and lines[0].strip() == f"# {title}":
        text = "\n".join(lines[1:]).lstrip("\n")
    return text.rstrip("\n")


def _iso_mtime(path: Path) -> str:
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return ""
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec="seconds")


def _workspace_config(root: Path, config: Optional[Config]) -> Config:
    if config is None:
        try:
            loaded = load_config(root)
        except Exception:  # noqa: BLE001 - callers still get a usable default
            loaded = Config(workspace=str(root))
        loaded.workspace = str(root)
        return loaded
    copied = copy.copy(config)
    copied.workspace = str(root)
    return copied


class ControlLibrary:
    """Browse, search and add notes in the local offline library."""

    def __init__(self, root: Path, config: Optional[Config] = None) -> None:
        self.root = Path(root).expanduser()
        self.config = _workspace_config(self.root, config)
        library_dir = str(getattr(self.config, "library_dir", "") or "offgrid-library").strip()
        if not library_dir:
            library_dir = "offgrid-library"
        normalized = library_dir.replace("\\", "/")
        parts = PurePosixPath(normalized).parts
        if (
            Path(library_dir).is_absolute()
            or not parts
            or any(part in ("", ".", "..") for part in parts)
            or any(part.startswith(".") for part in parts)
        ):
            raise LibraryError(
                "library_dir must be a relative folder outside hidden or private folders"
            )
        candidate = self.root.joinpath(*parts)
        try:
            resolved = candidate.resolve()
            resolved.relative_to(self.root.resolve())
        except (OSError, ValueError):
            raise LibraryError(
                "library_dir must stay inside the workspace"
            ) from None
        if is_link_like(candidate):
            raise LibraryError("the library folder must not be a link or junction")
        self.library_root = candidate
        self.library = Library(self.library_root)
        self._note_undo = NoteUndoStore(self.root)
        self._note_drafts = NoteDraftStore(self.root)

    def _collections(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": entry.id,
                "title": entry.title,
                "category": entry.category,
                "description": entry.description,
                "license": entry.license,
                "approx_gb": entry.approx_gb,
                "kind": entry.kind,
            }
            for entry in COLLECTIONS
        ]

    def overview(self) -> Dict[str, Any]:
        """Return collections and downloaded documents without any network."""
        if not self.library_root.is_dir():
            stats: Dict[str, Any] = {
                "files": 0,
                "bytes": 0,
                "categories": {},
                "root": str(self.library_root),
            }
            downloaded: List[Dict[str, Any]] = []
        else:
            try:
                stats = self.library.stats()
                downloaded = self.library.downloaded()
            except (OSError, ValueError) as exc:
                raise LibraryError(f"the library could not be read: {exc}") from None
        manuals: List[Dict[str, Any]] = []
        manual_error = ""
        try:
            manuals = self.list_manuals()
        except LibraryError as exc:
            manual_error = str(exc)
        out: Dict[str, Any] = {
            "root": str(self.library_root),
            "stats": stats,
            "entries": self._collections(),
            "downloaded": downloaded,
            "manuals": manuals,
            "pdf_import_available": self.pdf_import_available(),
        }
        if manual_error:
            out["manual_error"] = _clean_meta_text(manual_error, 200)
        return out

    def list_downloaded(self) -> List[Dict[str, Any]]:
        try:
            if not self.library_root.is_dir():
                return []
            return self.library.downloaded()
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the library could not be read: {exc}") from None

    def search(self, query: str, limit: int = 8) -> List[str]:
        text = _clean_text(query, 500)
        if not text:
            return []
        count = _bounded_int(limit, 8, 1, 50)
        try:
            return list(self.library.search(text, limit=count))
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the library search failed: {exc}") from None

    def read(self, path: str, offset: int = 1, limit: int = 200) -> str:
        rel = _clean_text(path, 500)
        if not rel or rel.startswith(("/", "\\")) or ".." in rel.replace("\\", "/").split("/"):
            raise LibraryError("choose a library file inside the library folder")
        start = _bounded_int(offset, 1, 1, 10_000_000)
        count = _bounded_int(limit, 200, 1, 2000)
        try:
            return self.library.read(rel, offset=start, limit=count)
        except (OSError, ValueError) as exc:
            raise LibraryError(str(exc)) from None

    def save_text(
        self,
        title: str,
        text: str,
        overwrite: bool = False,
        tags: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Save a private note in ``notes/`` inside the library folder."""
        if not isinstance(title, str) or not title.strip():
            raise LibraryError("a note title is required")
        if not isinstance(text, str):
            raise LibraryError("note text must be text")
        clean_title = _clean_text(title, 80)
        if not clean_title:
            raise LibraryError("a note title is required")
        body = text.replace("\r\n", "\n").replace("\r", "\n")
        if len(body) > MAX_NOTE_CHARS:
            raise LibraryError(
                f"the note is too long (maximum {MAX_NOTE_CHARS} characters)"
            )
        clean_tags = _clean_tags(tags)
        slug = _SAFE_SLUG_RE.sub("-", clean_title.casefold()).strip("-") or "note"
        relative = f"notes/{slug}.md"
        document = _note_document(clean_title, body, clean_tags)
        try:
            self.library.save_text(relative, document, overwrite=bool(overwrite))
        except FileExistsError:
            raise LibraryError(
                f"a note named {slug!r} already exists; tick overwrite to replace it"
            ) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the note could not be saved: {exc}") from None
        return {
            "ok": True,
            "path": relative,
            "title": clean_title,
            "bytes": len(document.encode("utf-8")),
            "tags": clean_tags,
            "updated_at": _iso_mtime(self.library_root / relative),
        }

    def _note_path(self, path: Any) -> Tuple[str, Path]:
        """Validate a note id and return its relative id plus filesystem path."""
        if not isinstance(path, str):
            raise LibraryError("a note path is required")
        raw = path.strip()
        if (
            not raw
            or len(raw) > 240
            or "\\" in raw
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)
        ):
            raise LibraryError("choose a note inside notes/")
        parts = raw.split("/")
        if len(parts) != 2 or parts[0] != "notes":
            raise LibraryError("choose a note inside notes/")
        name = parts[1]
        if not name.endswith(".md") or name.startswith(".") or name in (".md", ".."):
            raise LibraryError("choose a note inside notes/")
        if is_link_like(self.library_root):
            raise LibraryError("the library folder must not be a link or junction")
        notes_dir = self.library_root / "notes"
        if is_link_like(notes_dir):
            raise LibraryError("the notes folder must not be a link or junction")
        target = notes_dir / name
        if is_link_like(target):
            raise LibraryError("notes must not be links or junctions")
        if notes_dir.is_dir():
            try:
                target.resolve().relative_to(notes_dir.resolve())
            except (OSError, ValueError):
                raise LibraryError("choose a note inside notes/") from None
        return f"notes/{name}", target

    def _note_from_file(self, relative: str, target: Path) -> Dict[str, Any]:
        try:
            info = target.stat()
            raw = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise LibraryError(f"the note could not be read: {exc}") from None
        meta, body = _note_frontmatter(raw)
        title = _clean_text(meta.get("title"), 80)
        if not title:
            heading = re.search(r"(?m)^#\s+(.+?)\s*$", body)
            title = _clean_text(heading.group(1), 80) if heading else ""
        if not title:
            title = _clean_text(target.stem.replace("-", " "), 80) or "Note"
        tags = _clean_tags(meta.get("tags"), strict=False) if meta.get("tags") is not None else []
        text = _note_body_text(title, body)
        return {
            "path": relative,
            "title": title,
            "tags": tags,
            "text": text,
            "updated_at": _iso_mtime(target),
            "bytes": int(info.st_size),
            "version": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        }

    def list_notes(self) -> List[Dict[str, Any]]:
        """List private notes with tags and short previews, newest first."""
        if is_link_like(self.library_root):
            raise LibraryError("the library folder must not be a link or junction")
        notes_dir = self.library_root / "notes"
        if is_link_like(notes_dir):
            raise LibraryError("the notes folder must not be a link or junction")
        if not notes_dir.is_dir():
            return []
        try:
            children = sorted(notes_dir.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise LibraryError(f"the notes could not be read: {exc}") from None
        items: List[Dict[str, Any]] = []
        for child in children:
            if (
                child.name.startswith(".")
                or child.suffix.lower() != ".md"
                or is_link_like(child)
                or not child.is_file()
            ):
                continue
            try:
                payload = self._note_from_file(f"notes/{child.name}", child)
            except LibraryError:
                continue
            preview = re.sub(r"\s+", " ", payload["text"]).strip()[:MAX_NOTE_PREVIEW]
            items.append(
                {
                    "path": payload["path"],
                    "title": payload["title"],
                    "tags": payload["tags"],
                    "updated_at": payload["updated_at"],
                    "bytes": payload["bytes"],
                    "preview": preview,
                }
            )
        items.sort(key=lambda item: item["title"].casefold())
        items.sort(key=lambda item: item["updated_at"], reverse=True)
        return items

    def read_note(self, path: str) -> Dict[str, Any]:
        """Read one private note for editing, without its front matter."""
        relative, target = self._note_path(path)
        if not target.is_file():
            raise LibraryError(f"no such note: {relative}")
        return self._note_from_file(relative, target)

    def update_note(
        self,
        path: str,
        title: Optional[str] = None,
        text: Optional[str] = None,
        tags: Optional[Any] = None,
        expected_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Edit a note, moving it to a new note id when the title changes."""
        relative, target = self._note_path(path)
        if not target.is_file():
            raise LibraryError(f"no such note: {relative}")
        current = self._note_from_file(relative, target)
        if expected_version is not None:
            if not isinstance(expected_version, str) or len(expected_version) > 128:
                raise LibraryError("the note version is not valid")
            if expected_version.strip() and expected_version.strip() != current["version"]:
                raise LibraryError(
                    "the note changed since it was opened; reload it before saving"
                )
        if title is None:
            clean_title = current["title"]
        else:
            if not isinstance(title, str) or not title.strip():
                raise LibraryError("a note title is required")
            clean_title = _clean_text(title, 80)
            if not clean_title:
                raise LibraryError("a note title is required")
        if text is None:
            clean_text = current["text"]
        else:
            if not isinstance(text, str):
                raise LibraryError("note text must be text")
            clean_text = text.replace("\r\n", "\n").replace("\r", "\n")
            if len(clean_text) > MAX_NOTE_CHARS:
                raise LibraryError(
                    f"the note is too long (maximum {MAX_NOTE_CHARS} characters)"
                )
        clean_tags = current["tags"] if tags is None else _clean_tags(tags)
        slug = _SAFE_SLUG_RE.sub("-", clean_title.casefold()).strip("-") or "note"
        new_relative = f"notes/{slug}.md"
        _, new_target = self._note_path(new_relative)
        if new_relative != relative and (new_target.exists() or is_link_like(new_target)):
            raise LibraryError(
                f"a note named {slug!r} already exists; choose another title"
            )
        document = _note_document(clean_title, clean_text, clean_tags)
        try:
            self.library.save_text(
                new_relative, document, overwrite=(new_relative == relative)
            )
        except FileExistsError:
            raise LibraryError(
                f"a note named {slug!r} already exists; choose another title"
            ) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the note could not be updated: {exc}") from None
        if new_relative != relative:
            try:
                target.unlink()
            except OSError as exc:
                try:
                    new_target.unlink()
                except OSError:
                    pass
                try:
                    self.library.index()
                except Exception:  # noqa: BLE001 - rollback index is best effort
                    pass
                raise LibraryError(
                    f"the note could not be renamed: {exc}"
                ) from None
            try:
                self.library.index()
            except Exception:  # noqa: BLE001 - index refresh is best effort
                pass
        updated = self._note_from_file(new_relative, new_target)
        undo_available = False
        try:
            self._note_undo.record(
                new_relative,
                {
                    "path": relative,
                    "title": current["title"],
                    "text": current["text"],
                    "tags": current["tags"],
                    "version": current["version"],
                },
                updated_version=updated["version"],
            )
            undo_available = True
        except (NoteStateError, OSError):
            # An undo record is a convenience; a failed note save stays saved.
            undo_available = False
        return {"ok": True, **updated, "undo_available": undo_available}

    def get_note_undo(self, path: str) -> Dict[str, Any]:
        """Describe the last saved edit for a note, if one can be undone."""
        relative, _target = self._note_path(path)
        try:
            entry = self._note_undo.get(relative)
        except NoteStateError as exc:
            raise LibraryError(str(exc)) from None
        if not isinstance(entry, dict):
            return {"ok": True, "available": False, "path": relative}
        previous = entry.get("previous") or {}
        previous_path = str(previous.get("path") or "")
        conflict = False
        if previous_path and previous_path != relative:
            try:
                _prev_relative, prev_target = self._note_path(previous_path)
                conflict = bool(prev_target.exists() or is_link_like(prev_target))
            except LibraryError:
                conflict = True
        return {
            "ok": True,
            "available": True,
            "path": relative,
            "previous_path": previous_path,
            "previous_title": str(previous.get("title") or ""),
            "previous_version": str(previous.get("version") or ""),
            "current_version": str(entry.get("updated_version") or ""),
            "saved_at": str(entry.get("saved_at") or ""),
            "conflict": conflict,
            "previous_preview": re.sub(
                r"\s+", " ", str(previous.get("text") or "")
            ).strip()[:MAX_NOTE_PREVIEW],
        }

    def undo_note_update(
        self,
        path: str,
        expected_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Restore the note text from just before its last saved edit."""
        relative, target = self._note_path(path)
        if not target.is_file():
            raise LibraryError(f"no such note: {relative}")
        if expected_version is not None:
            if not isinstance(expected_version, str) or len(expected_version) > 128:
                raise LibraryError("the note version is not valid")
        current = self._note_from_file(relative, target)
        if (
            expected_version is not None
            and expected_version.strip()
            and expected_version.strip() != current["version"]
        ):
            raise LibraryError(
                "the note changed since it was opened; reload it before saving"
            )
        try:
            entry = self._note_undo.get(relative)
        except NoteStateError as exc:
            raise LibraryError(str(exc)) from None
        if not isinstance(entry, dict):
            raise LibraryError("there is no saved edit to undo for this note")
        if entry.get("updated_version") != current["version"]:
            raise LibraryError(
                "the note changed again since the last save; reload it before undoing"
            )
        previous = entry.get("previous") or {}
        prev_relative, prev_target = self._note_path(previous.get("path"))
        prev_title = str(previous.get("title") or "")
        prev_text = str(previous.get("text") or "")
        prev_tags = list(previous.get("tags") or [])
        if prev_relative != relative and (
            prev_target.exists() or is_link_like(prev_target)
        ):
            raise LibraryError(
                f"a note named {prev_target.stem!r} already exists; "
                "move it before undoing"
            )
        document = _note_document(prev_title, prev_text, prev_tags)
        try:
            self.library.save_text(
                prev_relative,
                document,
                overwrite=(prev_relative == relative),
            )
        except FileExistsError:
            raise LibraryError(
                f"a note named {prev_target.stem!r} already exists; "
                "move it before undoing"
            ) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the note could not be restored: {exc}") from None
        if prev_relative != relative:
            try:
                target.unlink()
            except OSError as exc:
                try:
                    prev_target.unlink()
                except OSError:
                    pass
                try:
                    self.library.index()
                except Exception:  # noqa: BLE001 - rollback index is best effort
                    pass
                raise LibraryError(
                    f"the note could not be renamed: {exc}"
                ) from None
        try:
            self.library.index()
        except Exception:  # noqa: BLE001 - index refresh is best effort
            pass
        try:
            self._note_undo.pop(relative)
        except NoteStateError:
            pass
        restored = self._note_from_file(prev_relative, prev_target)
        return {
            "ok": True,
            **restored,
            "undone": True,
            "restored_from": relative,
        }

    def _note_draft_key(self, key: Any) -> str:
        """Validate a draft key: a note path or the new-note draft key."""
        if isinstance(key, str) and key.strip() == NEW_NOTE_DRAFT_KEY:
            return NEW_NOTE_DRAFT_KEY
        relative, _target = self._note_path(key)
        return relative

    def list_note_drafts(self) -> List[Dict[str, Any]]:
        """List saved note drafts as summaries, newest first."""
        try:
            return self._note_drafts.list()
        except NoteStateError as exc:
            raise LibraryError(str(exc)) from None

    def get_note_draft(self, key: str) -> Optional[Dict[str, Any]]:
        """Return one full saved note draft, or None when it is absent."""
        clean = self._note_draft_key(key)
        try:
            return self._note_drafts.get(clean)
        except NoteStateError as exc:
            raise LibraryError(str(exc)) from None

    def save_note_draft(
        self,
        key: str,
        title: str = "",
        text: str = "",
        tags: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Save one bounded local draft for a note path or a new note."""
        clean = self._note_draft_key(key)
        try:
            item = self._note_drafts.save(clean, title, text, tags)
        except NoteStateError as exc:
            raise LibraryError(str(exc)) from None
        return {"ok": True, **item}

    def delete_note_draft(self, key: str) -> Dict[str, Any]:
        """Delete one saved note draft; absent drafts are not an error."""
        clean = self._note_draft_key(key)
        try:
            return self._note_drafts.delete(clean)
        except NoteStateError as exc:
            raise LibraryError(str(exc)) from None

    def delete_note(self, path: str, confirm: bool = False) -> Dict[str, Any]:
        """Delete one private note after explicit confirmation."""
        if confirm is not True:
            raise LibraryError("confirm=true is required before deleting a note")
        relative, target = self._note_path(path)
        if not target.is_file():
            raise LibraryError(f"no such note: {relative}")
        try:
            target.unlink()
        except OSError as exc:
            raise LibraryError(f"the note could not be deleted: {exc}") from None
        try:
            self.library.index()
        except Exception:  # noqa: BLE001 - index refresh is best effort
            pass
        return {"ok": True, "path": relative}

    def import_manuals(self, paths: Any) -> Dict[str, Any]:
        """Import several local manuals, expanding folders and continuing on errors."""
        if isinstance(paths, str):
            raw_paths: List[Any] = [paths]
        elif isinstance(paths, (list, tuple)):
            raw_paths = list(paths)
        else:
            raise LibraryError("paths must be a list of manual files or folders")
        if not raw_paths:
            raise LibraryError("one or more manual paths are required")
        candidates: List[Tuple[Path, str]] = []
        errors: List[Dict[str, str]] = []
        seen = set()
        cap_reported = False

        def add_candidate(actual: Path, shown: str) -> None:
            nonlocal cap_reported
            try:
                key = os.path.normcase(str(actual.resolve()))
            except OSError:
                key = os.path.normcase(str(actual))
            if key in seen:
                return
            if len(candidates) >= MAX_BATCH_MANUAL_FILES:
                if not cap_reported:
                    errors.append(
                        {
                            "path": shown,
                            "error": (
                                f"batch limit is {MAX_BATCH_MANUAL_FILES} files; "
                                "extra files were skipped"
                            ),
                        }
                    )
                    cap_reported = True
                return
            seen.add(key)
            candidates.append((actual, shown))

        for raw in raw_paths:
            if not isinstance(raw, str):
                errors.append({"path": "", "error": "each manual path must be text"})
                continue
            clean = raw.strip()
            if not clean:
                errors.append({"path": "", "error": "a manual file path is required"})
                continue
            if len(clean) > 1000 or any(
                ord(ch) < 32 or ord(ch) == 127 for ch in clean
            ):
                errors.append({"path": clean[:100], "error": "the manual path is not valid"})
                continue
            source = Path(clean).expanduser()
            try:
                exists = source.exists()
            except OSError:
                exists = False
            if not exists:
                errors.append({"path": clean, "error": "no such file or folder"})
                continue
            if is_link_like(source):
                errors.append({"path": clean, "error": "links and junctions are not allowed"})
                continue
            if source.is_dir():
                found = 0
                walk_errors: List[str] = []

                def on_walk_error(exc: OSError) -> None:
                    walk_errors.append(str(exc))

                try:
                    for dirpath, dirnames, filenames in os.walk(
                        source, topdown=True, onerror=on_walk_error, followlinks=False
                    ):
                        current = Path(dirpath)
                        dirnames[:] = sorted(
                            name
                            for name in dirnames
                            if not name.startswith(".")
                            and not is_link_like(current / name)
                        )
                        for name in sorted(filenames):
                            if name.startswith("."):
                                continue
                            file_path = current / name
                            if (
                                file_path.suffix.lower() not in SUPPORTED_SUFFIXES
                                or is_link_like(file_path)
                                or not file_path.is_file()
                            ):
                                continue
                            found += 1
                            add_candidate(file_path, str(file_path))
                except OSError as exc:
                    walk_errors.append(str(exc))
                if found == 0:
                    errors.append(
                        {
                            "path": clean,
                            "error": "no supported manual files were found in the folder",
                        }
                    )
                if walk_errors:
                    errors.append(
                        {"path": clean, "error": "the folder could not be read: " + walk_errors[0][:200]}
                    )
                continue
            if source.is_file():
                add_candidate(source, clean)
            else:
                errors.append({"path": clean, "error": "the path is not a file or folder"})

        imported: List[Dict[str, Any]] = []
        for actual, shown in candidates:
            try:
                result = self.import_manual(str(actual))
            except LibraryError as exc:
                errors.append({"path": shown, "error": str(exc)[:300]})
                continue
            item = copy.deepcopy(result)
            item["path"] = shown
            imported.append(item)
        return {
            "ok": not errors,
            "imported": imported,
            "errors": errors,
            "total": len(imported) + len(errors),
        }

    def pdf_import_available(self) -> bool:
        """Report whether a local PDF text helper is installed."""
        try:
            return bool(pdftotext_available())
        except Exception:  # noqa: BLE001 - optional helper
            return False

    def import_manual(self, path: str, title: Optional[str] = None) -> Dict[str, Any]:
        """Import one local manual or book into the private manuals store."""
        if not isinstance(path, str) or not path.strip():
            raise LibraryError("a manual file path is required")
        clean_path = path.strip()
        if len(clean_path) > 1000 or any(ord(ch) < 32 or ord(ch) == 127 for ch in clean_path):
            raise LibraryError("the manual path is not valid")
        clean_title: Optional[str] = None
        if title is not None:
            if not isinstance(title, str):
                raise LibraryError("manual title must be text")
            clean_title = title.strip() or None
            if clean_title is not None and len(clean_title) > 160:
                raise LibraryError("the manual title is too long")
        try:
            result = self.library.import_manual(clean_path, title=clean_title)
        except ManualError as exc:
            raise LibraryError(str(exc)) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the manual could not be imported: {exc}") from None
        if not isinstance(result, dict):
            raise LibraryError("the manual import returned no details")
        return copy.deepcopy(result)

    def list_manuals(self) -> List[Dict[str, Any]]:
        """List imported manuals without printing file contents."""
        try:
            items = self.library.list_manuals()
        except ManualError as exc:
            raise LibraryError(str(exc)) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the manuals could not be read: {exc}") from None
        return copy.deepcopy(list(items)) if isinstance(items, list) else []

    def search_manuals(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Search imported manuals and return results with source citations."""
        text = _clean_text(query, 500)
        if not text:
            return []
        count = _bounded_int(limit, 8, 1, 50)
        try:
            results = self.library.search_manuals(text, limit=count)
        except ManualError as exc:
            raise LibraryError(str(exc)) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the manual search failed: {exc}") from None
        return copy.deepcopy(list(results)) if isinstance(results, list) else []

    def read_manual(
        self, identifier: str, offset: int = 1, limit: int = 200
    ) -> Dict[str, Any]:
        """Read numbered lines from one imported manual by id."""
        if not isinstance(identifier, str) or not identifier.strip():
            raise LibraryError("a manual id is required")
        ident = identifier.strip()
        if len(ident) > 80 or any(ord(ch) < 32 or ord(ch) == 127 for ch in ident):
            raise LibraryError("the manual id is not valid")
        start = _bounded_int(offset, 1, 1, 10_000_000)
        count = _bounded_int(limit, 200, 1, 2000)
        try:
            result = self.library.read_manual(ident, offset=start, limit=count)
        except ManualError as exc:
            raise LibraryError(str(exc)) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the manual could not be read: {exc}") from None
        if not isinstance(result, dict):
            raise LibraryError("the manual reader returned no text")
        return copy.deepcopy(result)

    def remove_manual(self, manual_id: str) -> Dict[str, Any]:
        """Remove one imported manual from the private manuals store."""
        if not isinstance(manual_id, str) or not manual_id.strip():
            raise LibraryError("a manual id is required")
        ident = manual_id.strip()
        if len(ident) > 80 or any(ord(ch) < 32 or ord(ch) == 127 for ch in ident):
            raise LibraryError("the manual id is not valid")
        try:
            result = self.library.remove_manual(ident)
        except ManualError as exc:
            raise LibraryError(str(exc)) from None
        except (OSError, ValueError) as exc:
            raise LibraryError(f"the manual could not be removed: {exc}") from None
        return copy.deepcopy(result) if isinstance(result, dict) else {"ok": True, "id": ident}


def _is_secret_name(name: str) -> bool:
    lowered = name.strip().lower()
    if not lowered:
        return True
    if lowered in _SECRET_NAMES:
        return True
    if lowered == ".env" or lowered.startswith(".env."):
        return True
    if lowered.startswith(("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")):
        return True
    if any(lowered.endswith(suffix) for suffix in _SECRET_SUFFIXES):
        return True
    return "secret" in lowered or "credential" in lowered


def _relative_code_path(
    workspace: Workspace,
    raw: Any,
    library_prefix: Sequence[str] = (),
) -> str:
    """Validate a workspace-relative path, refusing hidden/secret targets."""
    if not isinstance(raw, str) or not raw.strip():
        raise CodingError("a file path is required")
    text = raw.strip().replace("\\", "/")
    if text.startswith("/") or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise CodingError("use a relative path inside the coding workspace")
    parts = text.split("/")
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise CodingError("use a relative path inside the coding workspace")
    for part in parts:
        if part in _IGNORED_CODE_DIRS or part.startswith("."):
            raise CodingError(f"hidden or system path is not available: {part}")
        if _is_secret_name(part):
            raise CodingError(f"secret-like file is not available: {part}")
    if is_library_path(parts, library_prefix):
        raise CodingError("the library folder is not available in the coding section")
    candidate = workspace.root.joinpath(*parts)
    current = workspace.root
    for part in parts:
        current = current / part
        if is_link_like(current):
            raise CodingError("links or junctions are not available in the coding section")
    try:
        resolved = workspace.resolve(text)
    except WorkspaceError as exc:
        raise CodingError(str(exc)) from None
    try:
        resolved.relative_to(workspace.root)
    except ValueError:
        raise CodingError("path is outside the coding workspace") from None
    return "/".join(parts)


class ControlCoding:
    """Small coding workspace service for the command center."""

    TEMPLATES = ("blank", "python", "web")

    def __init__(
        self,
        root: Path,
        config: Optional[Config] = None,
        runner_factory: Optional[Any] = None,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.config = _workspace_config(self.root, config)
        self.workspace = Workspace(str(self.root))
        self.runner_factory = runner_factory
        self.session_dir = str(getattr(self.config, "session_dir", ".offgrid") or ".offgrid")
        self._library_prefix = library_prefix_parts(
            getattr(self.config, "library_dir", "") or "offgrid-library"
        )

    def _projects_root(self) -> Path:
        return self.root / "projects"

    def _safe_code_path(self, raw: Any) -> str:
        return _relative_code_path(self.workspace, raw, self._library_prefix)

    def list_files(self, limit: int = 200) -> List[str]:
        count = _bounded_int(limit, 200, 1, 1000)
        paths: List[str] = []

        def allowed(path: Path) -> bool:
            if is_link_like(path):
                return False
            try:
                rel = path.relative_to(self.root).as_posix()
            except ValueError:
                return False
            if is_library_path(rel.split("/"), self._library_prefix):
                return False
            return not any(
                part in _IGNORED_CODE_DIRS
                or part.startswith(".")
                or _is_secret_name(part)
                for part in rel.split("/")
            )

        try:
            for path in self.workspace.iter_files(".", limit=count, accept=allowed):
                try:
                    paths.append(path.relative_to(self.root).as_posix())
                except ValueError:
                    continue
        except (OSError, WorkspaceError):
            return paths
        return paths

    def _list_projects(self) -> List[str]:
        projects = self._projects_root()
        if not projects.is_dir() or is_link_like(projects):
            return []
        names: List[str] = []
        try:
            for child in sorted(projects.iterdir(), key=lambda item: item.name):
                if len(names) >= 100:
                    break
                if (
                    child.is_dir()
                    and not is_link_like(child)
                    and not child.name.startswith(".")
                    and not _is_secret_name(child.name)
                ):
                    names.append(child.name)
        except OSError:
            return names
        return names

    def overview(self) -> Dict[str, Any]:
        recent_runs: List[Dict[str, Any]] = []
        try:
            latest = SessionLog.latest(self.root, self.session_dir)
            if latest is not None:
                runs = SessionLog.load_runs(latest)
                for item in reversed(runs[-20:]):
                    if not isinstance(item, dict):
                        continue
                    changed = item.get("changed_files") or item.get("changed") or []
                    if not isinstance(changed, list):
                        changed = []
                    recent_runs.append(
                        {
                            "task": _clean_meta_text(item.get("task"), 160),
                            "summary": _clean_meta_text(item.get("summary"), 200),
                            "changed": [
                                _clean_text(name, 200) for name in changed[:12]
                            ],
                        }
                    )
                    if len(recent_runs) >= 10:
                        break
        except Exception:  # noqa: BLE001 - optional history must not break the page
            recent_runs = []
        files = self.list_files(limit=200)
        rows: List[str] = []
        seen_dirs = set()
        for rel in files:
            parts = rel.split("/")
            for depth in range(len(parts) - 1):
                folder = "/".join(parts[: depth + 1])
                if folder not in seen_dirs:
                    seen_dirs.add(folder)
                    rows.append("  " * depth + parts[depth] + "/")
            rows.append("  " * (len(parts) - 1) + parts[-1])
            if len(rows) >= 120:
                break
        if len(rows) >= 120:
            rows = rows[:120]
            rows.append("... listing capped at 120 entries")
        tree = "\n".join(rows) or "(empty workspace)"
        return {
            "root": str(self.root),
            "tree": tree,
            "files": files,
            "projects": self._list_projects(),
            "templates": list(self.TEMPLATES),
            "recent_runs": recent_runs,
        }

    def create_project(self, name: str, template: str = "blank") -> Dict[str, Any]:
        if not isinstance(name, str) or not name.strip():
            raise CodingError("a project name is required")
        clean = name.strip()
        if not _PROJECT_NAME_RE.match(clean):
            raise CodingError(
                "use 1 to 40 letters, numbers, dashes or underscores for the project name"
            )
        template_key = str(template or "blank").strip().lower()
        if template_key not in self.TEMPLATES:
            raise CodingError(
                "template must be one of: " + ", ".join(self.TEMPLATES)
            )
        projects = self._projects_root()
        if is_link_like(projects):
            raise CodingError("the projects folder must not be a link or junction")
        try:
            projects.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise CodingError(f"the projects folder could not be created: {exc}") from None
        target = projects / clean
        if target.exists() or is_link_like(target):
            raise CodingError(f"a project named {clean!r} already exists")
        files: Dict[str, str] = {}
        if template_key == "python":
            files["README.md"] = (
                f"# {clean}\n\nA local Python project.\n\nRun it with:\n\n"
                "```console\npython3 main.py\n```\n"
            )
            files["main.py"] = (
                "#!/usr/bin/env python3\n"
                '"""Small starter project for OffGrid."""\n\n\n'
                "def main() -> None:\n"
                f'    print("Hello from {clean}")\n\n\n'
                'if __name__ == "__main__":\n'
                "    main()\n"
            )
            files["test_main.py"] = (
                "import unittest\n\n\n"
                "class StarterTests(unittest.TestCase):\n"
                "    def test_starter(self):\n"
                "        self.assertTrue(True)\n\n\n"
                'if __name__ == "__main__":\n'
                "    unittest.main()\n"
            )
        elif template_key == "web":
            files["README.md"] = (
                f"# {clean}\n\nA local static web project. Open `index.html` in a browser.\n"
            )
            files["index.html"] = (
                "<!doctype html>\n"
                '<html lang="en">\n<head>\n'
                '  <meta charset="utf-8">\n'
                '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
                f"  <title>{clean}</title>\n"
                '  <link rel="stylesheet" href="style.css">\n'
                "</head>\n<body>\n"
                "  <main>\n"
                f"    <h1>{clean}</h1>\n"
                "    <p>This page works offline.</p>\n"
                "  </main>\n"
                "</body>\n</html>\n"
            )
            files["style.css"] = (
                ":root { color-scheme: dark; }\n"
                "body { font-family: system-ui, sans-serif; margin: 2rem; background: #111; color: #eee; }\n"
                "main { max-width: 48rem; margin: auto; }\n"
            )
        else:
            files["README.md"] = f"# {clean}\n\nStart notes for this local project.\n"
        staging: Optional[Path] = None
        try:
            staging = Path(tempfile.mkdtemp(prefix=f".{clean}.", dir=str(projects)))
            for relative, content in files.items():
                path = staging / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            if target.exists() or is_link_like(target):
                raise CodingError(f"a project named {clean!r} already exists")
            staging.rename(target)
            staging = None
        except OSError as exc:
            raise CodingError(f"the project could not be created: {exc}") from None
        finally:
            if staging is not None:
                shutil.rmtree(staging, ignore_errors=True)
        base = f"projects/{clean}"
        return {
            "ok": True,
            "name": clean,
            "template": template_key,
            "path": base,
            "files": [f"{base}/{relative}" for relative in sorted(files)],
        }

    def read_file(self, rel: str, max_bytes: int = 1_000_000) -> Dict[str, Any]:
        path = self._safe_code_path(rel)
        target = self.workspace.resolve(path)
        if is_link_like(target):
            raise CodingError("links or junctions are not available in the coding section")
        if not target.is_file():
            raise CodingError(f"no such file: {path}")
        limit = _bounded_int(max_bytes, 1_000_000, 1, MAX_FILE_BYTES)
        try:
            size = target.stat().st_size
        except OSError as exc:
            raise CodingError(f"the file could not be read: {exc}") from None
        if size > limit:
            raise CodingError(
                f"{path} is too large to read ({size} bytes; limit {limit})"
            )
        try:
            data = target.read_bytes()
        except OSError as exc:
            raise CodingError(f"the file could not be read: {exc}") from None
        if b"\x00" in data[:4096]:
            raise CodingError(f"{path} is a binary file and cannot open as text")
        content = data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        return {"path": path, "content": content, "size": len(data)}

    def write_file(self, rel: str, content: str, confirm: bool = False) -> Dict[str, Any]:
        if confirm is not True:
            raise CodingError("confirm=true is required before writing a file")
        path = self._safe_code_path(rel)
        if not isinstance(content, str):
            raise CodingError("file content must be text")
        encoded = content.encode("utf-8")
        if len(encoded) > MAX_WRITE_BYTES:
            raise CodingError(
                f"the file is too large ({len(encoded)} bytes; limit {MAX_WRITE_BYTES})"
            )
        target = self.workspace.resolve(path)
        if is_link_like(target):
            raise CodingError("links or junctions are not available in the coding section")
        if target.is_dir():
            raise CodingError(f"{path} is a folder, not a file")
        parent = target.parent
        try:
            parent_relative = parent.relative_to(self.root)
        except ValueError:
            raise CodingError("path is outside the coding workspace") from None
        current = self.root
        for part in parent_relative.parts:
            current = current / part
            if is_link_like(current):
                raise CodingError("links or junctions are not available in the coding section")
        try:
            parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=target.name + ".", suffix=".tmp", dir=str(parent)
            )
            temporary = Path(temporary_name)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(encoded)
                    handle.flush()
                    os.fsync(handle.fileno())
                harden_file(temporary)
                os.replace(temporary, target)
                harden_file(target)
            except OSError:
                try:
                    temporary.unlink()
                except OSError:
                    pass
                raise
        except OSError as exc:
            raise CodingError(f"{path} could not be written: {exc}") from None
        return {"ok": True, "path": path, "bytes": len(encoded)}

    def rename_file(
        self, rel: str, new_rel: str, confirm: bool = False
    ) -> Dict[str, Any]:
        """Rename one regular workspace file after confirmation."""
        if confirm is not True:
            raise CodingError("confirm=true is required before renaming a file")
        old_path = self._safe_code_path(rel)
        new_path = self._safe_code_path(new_rel)
        if old_path == new_path:
            raise CodingError("the new path is the same as the current path")
        source = self.workspace.resolve(old_path)
        target = self.workspace.resolve(new_path)
        if is_link_like(source):
            raise CodingError("links or junctions are not available in the coding section")
        if not source.exists():
            raise CodingError(f"no such file: {old_path}")
        if not source.is_file():
            raise CodingError(f"{old_path} is a folder, not a file")
        if is_link_like(target):
            raise CodingError("links or junctions are not available in the coding section")
        if target.exists():
            raise CodingError(f"a file or folder already exists at {new_path}")
        parent = target.parent
        try:
            parent_relative = parent.relative_to(self.root)
        except ValueError:
            raise CodingError("path is outside the coding workspace") from None
        current = self.root
        for part in parent_relative.parts:
            current = current / part
            if is_link_like(current):
                raise CodingError("links or junctions are not available in the coding section")
        try:
            parent.mkdir(parents=True, exist_ok=True)
            os.rename(source, target)
        except OSError as exc:
            raise CodingError(f"{old_path} could not be renamed: {exc}") from None
        return {"ok": True, "path": old_path, "new_path": new_path}

    def delete_file(self, rel: str, confirm: bool = False) -> Dict[str, Any]:
        """Delete one regular workspace file after confirmation."""
        if confirm is not True:
            raise CodingError("confirm=true is required before deleting a file")
        path = self._safe_code_path(rel)
        target = self.workspace.resolve(path)
        if is_link_like(target):
            raise CodingError("links or junctions are not available in the coding section")
        if not target.exists():
            raise CodingError(f"no such file: {path}")
        if target.is_dir():
            raise CodingError(f"{path} is a folder, not a file")
        if not target.is_file():
            raise CodingError(f"{path} is not a regular file")
        try:
            target.unlink()
        except OSError as exc:
            raise CodingError(f"{path} could not be deleted: {exc}") from None
        return {"ok": True, "path": path}

    def run_task(
        self,
        task: str,
        runner: Optional[Any] = None,
        use_ai: bool = False,
    ) -> Dict[str, Any]:
        if not isinstance(task, str) or not task.strip():
            raise CodingError("a coding task is required")
        clean_task = _clean_text(task, MAX_TASK_CHARS)
        if not clean_task:
            raise CodingError("a coding task is required")
        active = runner
        if active is None and self.runner_factory is not None:
            try:
                active = self.runner_factory()
            except Exception as exc:  # noqa: BLE001
                raise CodingError(
                    f"the coding team could not be started: {exc}"
                ) from None
        if active is None:
            raise CodingError(
                "The coding team needs a running local model. "
                "Start the embedded model first."
            )
        if not hasattr(active, "run"):
            raise CodingError("the coding runner does not provide run()")
        try:
            result = active.run(clean_task)
        except Exception as exc:  # noqa: BLE001
            raise CodingError(f"the coding task failed: {exc}") from None
        if hasattr(result, "as_dict"):
            try:
                data = result.as_dict()
            except Exception:  # noqa: BLE001
                data = {}
        elif isinstance(result, dict):
            data = result
        elif isinstance(result, str):
            data = {"content": result}
        else:
            data = {}
        if not isinstance(data, dict):
            data = {}
        content = data.get("content")
        if content is None:
            content = data.get("summary")
        if not isinstance(content, str):
            content = ""
        meta: Dict[str, Any] = {}
        changed = data.get("changed_files")
        if changed is None:
            changed = data.get("changed")
        if isinstance(changed, list):
            meta["changed"] = [_clean_text(name, 200) for name in changed[:50]]
        verify = data.get("verify")
        if isinstance(verify, dict):
            meta["verify"] = {
                "command": _clean_meta_text(verify.get("command"), 300),
                "ok": verify.get("ok") if isinstance(verify.get("ok"), bool) else None,
            }
        usage = data.get("usage")
        if isinstance(usage, dict):
            meta["usage"] = {
                key: usage.get(key)
                for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                if isinstance(usage.get(key), (int, float)) and not isinstance(usage.get(key), bool)
            }
        agents = data.get("agents")
        if isinstance(agents, list):
            safe_agents = []
            for item in agents[:12]:
                if isinstance(item, dict):
                    safe_agents.append(
                        {
                            "agent": _clean_text(item.get("agent"), 60),
                            "turns": _bounded_int(item.get("turns"), 0, 0, 10000),
                        }
                    )
            if safe_agents:
                meta["agents"] = safe_agents
        response: Dict[str, Any] = {
            "ok": True,
            "content": content,
            "task": clean_task,
            "use_ai": bool(use_ai),
        }
        if meta:
            response["meta"] = meta
        return response


class ControlHub:
    """Hub, pairing, fleet, guard and wall status without credentials."""

    FEATURES = (
        "hub",
        "pairing",
        "fleet",
        "guard",
        "wall",
        "backup",
        "update",
    )

    def __init__(self, root: Path, config: Optional[Config] = None) -> None:
        self.root = Path(root).expanduser()
        self.config = _workspace_config(self.root, config)
        self._access: Optional[HubAccessStore] = None
        self._access_error = ""
        try:
            self._access = HubAccessStore(self.root)
        except Exception as exc:  # noqa: BLE001 - keep other sections usable
            self._access_error = str(exc)
        self._fleet: Optional[Fleet] = None
        self._fleet_error = ""
        try:
            self._fleet = Fleet(self.config).load()
        except Exception as exc:  # noqa: BLE001
            self._fleet_error = str(exc)
        state_env = os.environ.get("OFFGRID_HUB_STATE_DIR", "").strip()
        if state_env:
            state_dir = Path(state_env).expanduser()
            if not state_dir.is_absolute():
                state_dir = self.root / state_dir
        else:
            state_dir = self.root / ".offgrid"
        self.guard_state_dir = state_dir
        self._guard: Optional[GuardEventStore] = None
        self._guard_error = ""
        try:
            self._guard = GuardEventStore(self.guard_state_dir)
        except Exception as exc:  # noqa: BLE001
            self._guard_error = str(exc)
        self._wall: Optional[WallLockStore] = None
        self._wall_error = ""
        try:
            self._wall = WallLockStore(self.root)
        except Exception as exc:  # noqa: BLE001
            self._wall_error = str(exc)

    def _access_store(self) -> HubAccessStore:
        if self._access is None:
            raise HubSectionError(
                self._access_error or "pairing state is not available", 503
            )
        return self._access

    def _guard_store(self) -> GuardEventStore:
        if self._guard is None:
            raise HubSectionError(
                self._guard_error or "guard events are not available", 503
            )
        return self._guard

    def _guard_overview(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "last_event": None,
            "last_line": "last event: none",
            "summary": {},
            "recent": [],
        }
        if self._guard is None:
            if self._guard_error:
                result["error"] = _clean_meta_text(self._guard_error, 200)
            return result
        try:
            store = self._guard
            summary = store.summary()
            result["summary"] = summary
            result["last_event"] = summary.get("last_event")
            result["last_line"] = store.format_last_line()
            result["recent"] = store.recent(20)
        except (GuardEventError, OSError, ValueError) as exc:
            result["error"] = _clean_meta_text(str(exc), 200)
        return result

    def _wall_overview(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "available": False,
            "pin_set": False,
            "locked": False,
            "auto_lock_seconds": 0,
        }
        try:
            # Read a fresh snapshot so a lock change made by another store
            # (the hub UI or a wall helper) appears without a restart.
            status = WallLockStore(self.root).status()
            result.update(
                {
                    "available": True,
                    "pin_set": bool(status.get("pin_set")),
                    "locked": bool(status.get("locked")),
                    "auto_lock_seconds": int(status.get("auto_lock_seconds") or 0),
                    "corrupt": bool(status.get("corrupt")),
                }
            )
            if status.get("error"):
                result["error"] = _clean_meta_text(status.get("error"), 200)
        except (WallLockError, OSError, ValueError) as exc:
            result["error"] = _clean_meta_text(str(exc), 200)
        return result

    def _fleet_overview(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "enabled": bool(getattr(self.config, "fleet", False)),
            "peers": [],
        }
        if self._fleet is None:
            if self._fleet_error:
                result["error"] = _clean_meta_text(self._fleet_error, 200)
            return result
        try:
            self._fleet.refresh()
            peers = list(self._fleet.peers)
        except (FleetError, OSError, ValueError) as exc:
            result["error"] = _clean_meta_text(str(exc), 200)
            return result
        for peer in peers:
            models = peer.models if isinstance(peer.models, (list, tuple)) else ()
            result["peers"].append(
                {
                    "name": str(peer.name),
                    "url": str(peer.url),
                    "tier": str(peer.tier or ""),
                    "models": [str(item) for item in list(models)[:30]],
                    "healthy": bool(peer.healthy),
                    "last_error": _clean_meta_text(peer.last_error, 200),
                    "mac": str(getattr(peer, "mac", "") or ""),
                }
            )
        return result

    def _devices(self) -> List[Dict[str, Any]]:
        store = self._access_store()
        try:
            return store.list_devices()
        except HubAccessError as exc:
            raise HubSectionError(str(exc), exc.status or 400) from None
        except (OSError, ValueError) as exc:
            raise HubSectionError(f"paired devices could not be read: {exc}", 500) from None

    def overview(self) -> Dict[str, Any]:
        devices: List[Dict[str, Any]] = []
        device_error = ""
        if self._access is None:
            if self._access_error:
                device_error = _clean_meta_text(self._access_error, 200)
        else:
            try:
                devices = self._access.list_devices()
            except Exception as exc:  # noqa: BLE001 - optional failed state
                device_error = _clean_meta_text(str(exc), 200)
        payload: Dict[str, Any] = {
            "workspace": str(self.root),
            "studio_url": "",
            "fleet": self._fleet_overview(),
            "devices": devices,
            "guard": self._guard_overview(),
            "wall": self._wall_overview(),
            "backup_available": True,
            "features": list(self.FEATURES),
        }
        if device_error:
            payload["device_error"] = device_error
        return payload

    def create_pair_code(self, label: str = "") -> Dict[str, Any]:
        store = self._access_store()
        if not isinstance(label, str):
            raise HubSectionError("device label must be text", 400)
        try:
            return store.create_pairing_code(label_hint=label)
        except HubAccessError as exc:
            raise HubSectionError(str(exc), exc.status or 400) from None
        except (OSError, ValueError) as exc:
            raise HubSectionError(f"a pairing code could not be created: {exc}", 500) from None

    def list_devices(self) -> List[Dict[str, Any]]:
        return self._devices()

    def revoke_device(self, device_id: str) -> bool:
        store = self._access_store()
        if not isinstance(device_id, str) or not device_id.strip():
            return False
        try:
            return bool(store.revoke_device(device_id.strip()))
        except HubAccessError as exc:
            raise HubSectionError(str(exc), exc.status or 400) from None
        except (OSError, ValueError) as exc:
            raise HubSectionError(f"the device could not be revoked: {exc}", 500) from None

    def revoke_all(self) -> int:
        store = self._access_store()
        try:
            return int(store.revoke_all_devices())
        except HubAccessError as exc:
            raise HubSectionError(str(exc), exc.status or 400) from None
        except (OSError, ValueError) as exc:
            raise HubSectionError(f"the devices could not be revoked: {exc}", 500) from None

    def wake_peer(self, name: str) -> Dict[str, Any]:
        if self._fleet is None:
            raise HubSectionError(
                self._fleet_error or "the fleet registry is not available", 503
            )
        if not isinstance(name, str) or not name.strip():
            raise HubSectionError("a peer name is required to wake a peer", 400)
        try:
            result = self._fleet.wake_peer(name.strip())
        except FleetError as exc:
            raise HubSectionError(str(exc), 400) from None
        except Exception as exc:  # noqa: BLE001
            raise HubSectionError(f"the peer could not be woken: {exc}", 500) from None
        if not isinstance(result, dict):
            return {}
        # Keep only token-free wake fields; never pass through extra settings.
        allowed = (
            "name",
            "ok",
            "mac",
            "target",
            "port",
            "sent",
            "repeats",
            "error",
        )
        return {key: result[key] for key in allowed if key in result}
