"""Private on-disk note drafts and one-step note-edit undo state.

Both stores keep a small amount of local note text under
``.offgrid/command-center/``.  Files are owner-only where the platform allows
it, writes are atomic, links and junctions are refused, and a damaged state
file is treated as empty instead of breaking the notes page.

Draft text is intentionally kept as written by the user (bounded to the normal
note limits) so a recovered draft does not silently change their words.  The
stores never access the network and never read note content from anywhere else.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

UNDO_FILENAME = "note-undo.json"
DRAFT_FILENAME = "note-drafts.json"
UNDO_VERSION = 1
DRAFT_VERSION = 1

# Keep one undo record per note path; oldest paths roll off first.
MAX_UNDO_ITEMS = 20
# Drafts are listed newest first; older drafts roll off once a limit is hit.
MAX_DRAFT_ITEMS = 50
MAX_UNDO_BYTES = 8 * 1024 * 1024
MAX_DRAFT_BYTES = 8 * 1024 * 1024

# These match the note limits in control_sections.py.
MAX_NOTE_TEXT_CHARS = 500_000
MAX_NOTE_TITLE_CHARS = 80
MAX_NOTE_TAGS = 12
MAX_TAG_CHARS = 32
MAX_NOTE_PATH_CHARS = 240
MAX_VERSION_CHARS = 128
MAX_PREVIEW_CHARS = 160
NEW_NOTE_DRAFT_KEY = "new"

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WS_RE = re.compile(r"\s+")


class NoteStateError(ValueError):
    """A note draft or undo request was invalid or could not be stored."""


class NoteUndoError(NoteStateError):
    """The private note undo store could not be read or written."""


class NoteDraftError(NoteStateError):
    """The private note draft store could not be read or written."""


def _timestamp(clock: Optional[Callable[[], float]]) -> str:
    try:
        seconds = float(clock()) if callable(clock) else time.time()
    except Exception:  # noqa: BLE001 - an odd clock must not break saving
        seconds = time.time()
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (OverflowError, OSError, TypeError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_note_key(value: Any, *, allow_new: bool) -> str:
    """Validate a note path key (or the special new-note draft key)."""
    if not isinstance(value, str):
        if allow_new:
            raise NoteStateError("a note draft key is required")
        raise NoteStateError("a note path is required")
    raw = value.strip()
    if allow_new and raw == NEW_NOTE_DRAFT_KEY:
        return NEW_NOTE_DRAFT_KEY
    if (
        not raw
        or len(raw) > MAX_NOTE_PATH_CHARS
        or "\\" in raw
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)
    ):
        raise NoteStateError("choose a note inside notes/")
    parts = raw.split("/")
    if len(parts) != 2 or parts[0] != "notes":
        raise NoteStateError("choose a note inside notes/")
    name = parts[1]
    if not name.endswith(".md") or name.startswith(".") or name in (".md", ".."):
        raise NoteStateError("choose a note inside notes/")
    return f"notes/{name}"


def _clean_title(value: Any, *, required: bool) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise NoteStateError("a note title must be text")
    text = _CONTROL_RE.sub(" ", value).strip()[:MAX_NOTE_TITLE_CHARS]
    if required and not text:
        raise NoteStateError("a note title is required")
    return text


def _clean_note_text(value: Any) -> str:
    if not isinstance(value, str):
        raise NoteStateError("note text must be text")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_NOTE_TEXT_CHARS:
        raise NoteStateError(
            f"the note is too long (maximum {MAX_NOTE_TEXT_CHARS} characters)"
        )
    return text


def _clean_tags(value: Any, *, strict: bool) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw: List[Any] = value.split(",")
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        if strict:
            raise NoteStateError("tags must be a list of short text values")
        return []
    tags: List[str] = []
    seen = set()
    for item in raw:
        if not isinstance(item, str):
            if strict:
                raise NoteStateError("each tag must be text")
            continue
        text = _CONTROL_RE.sub(" ", item).replace(",", " ")
        text = _WS_RE.sub(" ", text).strip()
        if not text:
            continue
        if len(text) > MAX_TAG_CHARS:
            if strict:
                raise NoteStateError(
                    f"each tag must be {MAX_TAG_CHARS} characters or fewer"
                )
            text = text[:MAX_TAG_CHARS]
        folded = text.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        if len(tags) >= MAX_NOTE_TAGS:
            if strict:
                raise NoteStateError(f"use at most {MAX_NOTE_TAGS} tags per note")
            break
        tags.append(text)
    return tags


def _clean_version(value: Any, *, required: bool) -> str:
    if value is None:
        if required:
            raise NoteStateError("a note version is required")
        return ""
    if not isinstance(value, str) or len(value) > MAX_VERSION_CHARS:
        raise NoteStateError("the note version is not valid")
    text = value.strip()
    if required and not text:
        raise NoteStateError("a note version is required")
    return text


def _preview(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()[:MAX_PREVIEW_CHARS]


class _PrivateJsonStore:
    """Shared atomic, private, bounded JSON item store."""

    FILENAME = ""
    VERSION = 1
    MAX_ITEMS = 1
    MAX_BYTES = 1
    error_cls: type[NoteStateError] = NoteStateError

    def __init__(
        self,
        root: Path,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.path = self.root / ".offgrid" / "command-center" / self.FILENAME
        self._clock = clock
        self._lock = threading.Lock()

    # -- storage safety -------------------------------------------------
    def _path_problem(self) -> str:
        for guard in (self.root / ".offgrid", self.path.parent):
            try:
                if is_link_like(guard):
                    return "the notes state folder must not be a link or junction"
                if guard.exists() and not guard.is_dir():
                    return "the notes state folder must be a directory"
            except OSError:
                return "the notes state folder could not be checked"
        try:
            if is_link_like(self.path):
                return "the notes state file must not be a link or junction"
            if self.path.exists() and not self.path.is_file():
                return "the notes state file must be a regular local file"
        except OSError:
            return "the notes state file could not be checked"
        return ""

    def _check_safe(self) -> None:
        problem = self._path_problem()
        if problem:
            raise self.error_cls(problem)

    def _now(self) -> str:
        return _timestamp(self._clock)

    def _entry_size(self, entry: Mapping[str, Any]) -> int:
        encoded = json.dumps(
            entry, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        return len(encoded) + 1

    def _bound_entries(self, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Keep the newest entries that fit the item and byte limits."""
        kept: List[Dict[str, Any]] = []
        used = 32  # framing: {"version":N,"items":[]}\n
        for entry in entries[: self.MAX_ITEMS]:
            size = self._entry_size(entry)
            if used + size > self.MAX_BYTES:
                break
            kept.append(entry)
            used += size
        if entries and not kept:
            raise self.error_cls("the local note state is too large to keep")
        return kept

    def _load_unlocked(self, normalise: Callable[[Any], Optional[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        if self._path_problem():
            return []
        try:
            if not self.path.is_file():
                return []
            if self.path.stat().st_size > self.MAX_BYTES:
                return []
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return []
        items = raw.get("items") if isinstance(raw, Mapping) else []
        if not isinstance(items, list):
            return []
        entries: List[Dict[str, Any]] = []
        seen = set()
        for item in items:
            entry = normalise(item)
            if entry is None:
                continue
            ident = self._identity(entry)
            if ident in seen:
                continue
            seen.add(ident)
            entries.append(entry)
            if len(entries) >= self.MAX_ITEMS:
                break
        return entries

    def _write_unlocked(self, entries: List[Dict[str, Any]]) -> None:
        self._check_safe()
        kept = self._bound_entries(entries)
        payload = {"version": self.VERSION, "items": kept}
        text = (
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            + "\n"
        )
        if len(text.encode("utf-8")) > self.MAX_BYTES:
            raise self.error_cls("the local note state is too large to keep")
        try:
            ensure_private_dir(self.path.parent)
            write_private_text(self.path, text)
            harden_file(self.path)
        except OSError as exc:
            raise self.error_cls(
                f"the local note state could not be saved: {exc}"
            ) from None

    def _identity(self, entry: Mapping[str, Any]) -> str:
        raise NotImplementedError


class NoteUndoStore(_PrivateJsonStore):
    """Keep the previous version of each note after a successful edit."""

    FILENAME = UNDO_FILENAME
    VERSION = UNDO_VERSION
    MAX_ITEMS = MAX_UNDO_ITEMS
    MAX_BYTES = MAX_UNDO_BYTES
    error_cls = NoteUndoError

    def _identity(self, entry: Mapping[str, Any]) -> str:
        return str(entry.get("current_path") or "")

    def _normalise(self, raw: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, Mapping):
            return None
        previous = raw.get("previous")
        if not isinstance(previous, Mapping):
            return None
        try:
            current_path = clean_note_key(raw.get("current_path"), allow_new=False)
            previous_path = clean_note_key(previous.get("path"), allow_new=False)
            title = _clean_title(previous.get("title"), required=True)
            text = _clean_note_text(previous.get("text"))
            tags = _clean_tags(previous.get("tags"), strict=False)
            updated_version = _clean_version(
                raw.get("updated_version"), required=True
            )
            previous_version = _clean_version(previous.get("version"), required=False)
        except NoteStateError:
            return None
        stamp = raw.get("saved_at")
        if not isinstance(stamp, str) or not stamp.strip():
            stamp = self._now()
        return {
            "current_path": current_path,
            "updated_version": updated_version,
            "saved_at": stamp.strip()[:40],
            "previous": {
                "path": previous_path,
                "title": title,
                "text": text,
                "tags": tags,
                "version": previous_version,
            },
        }

    def _summary(self, entry: Mapping[str, Any]) -> Dict[str, Any]:
        previous = entry.get("previous") or {}
        return {
            "current_path": str(entry.get("current_path") or ""),
            "previous_path": str(previous.get("path") or ""),
            "previous_title": str(previous.get("title") or ""),
            "updated_version": str(entry.get("updated_version") or ""),
            "saved_at": str(entry.get("saved_at") or ""),
        }

    def record(
        self,
        current_path: str,
        previous: Mapping[str, Any],
        *,
        updated_version: str,
    ) -> Dict[str, Any]:
        """Remember *previous* for the note now saved at *current_path*."""
        clean_current = clean_note_key(current_path, allow_new=False)
        if not isinstance(previous, Mapping):
            raise NoteUndoError("the previous note state is not valid")
        clean_previous = {
            "path": clean_note_key(previous.get("path"), allow_new=False),
            "title": _clean_title(previous.get("title"), required=True),
            "text": _clean_note_text(previous.get("text")),
            "tags": _clean_tags(previous.get("tags"), strict=True),
            "version": _clean_version(previous.get("version"), required=False),
        }
        entry = {
            "current_path": clean_current,
            "updated_version": _clean_version(updated_version, required=True),
            "saved_at": self._now(),
            "previous": clean_previous,
        }
        with self._lock:
            self._check_safe()
            entries = self._load_unlocked(self._normalise)
            entries = [
                item
                for item in entries
                if item.get("current_path") != clean_current
            ]
            entries.insert(0, entry)
            self._write_unlocked(entries)
            return copy.deepcopy(entry)

    def get(self, current_path: str) -> Optional[Dict[str, Any]]:
        clean = clean_note_key(current_path, allow_new=False)
        with self._lock:
            for entry in self._load_unlocked(self._normalise):
                if entry.get("current_path") == clean:
                    return copy.deepcopy(entry)
        return None

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                self._summary(entry)
                for entry in self._load_unlocked(self._normalise)
            ]

    def pop(self, current_path: str) -> Optional[Dict[str, Any]]:
        """Remove and return one undo entry, or None when it is absent."""
        clean = clean_note_key(current_path, allow_new=False)
        with self._lock:
            self._check_safe()
            entries = self._load_unlocked(self._normalise)
            found: Optional[Dict[str, Any]] = None
            kept: List[Dict[str, Any]] = []
            for entry in entries:
                if found is None and entry.get("current_path") == clean:
                    found = entry
                else:
                    kept.append(entry)
            if found is None:
                return None
            self._write_unlocked(kept)
            return copy.deepcopy(found)


class NoteDraftStore(_PrivateJsonStore):
    """Keep one bounded unsaved draft per note path and one new-note draft."""

    FILENAME = DRAFT_FILENAME
    VERSION = DRAFT_VERSION
    MAX_ITEMS = MAX_DRAFT_ITEMS
    MAX_BYTES = MAX_DRAFT_BYTES
    error_cls = NoteDraftError

    def _identity(self, entry: Mapping[str, Any]) -> str:
        return str(entry.get("key") or "")

    def _normalise(self, raw: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, Mapping):
            return None
        try:
            key = clean_note_key(
                raw.get("key", raw.get("path")), allow_new=True
            )
            title = _clean_title(raw.get("title"), required=False)
            text = _clean_note_text(raw.get("text"))
            tags = _clean_tags(raw.get("tags"), strict=False)
        except NoteStateError:
            return None
        stamp = raw.get("updated_at")
        if not isinstance(stamp, str) or not stamp.strip():
            stamp = self._now()
        return {
            "key": key,
            "path": key,
            "title": title,
            "text": text,
            "tags": tags,
            "updated_at": stamp.strip()[:40],
            "bytes": len(text.encode("utf-8")),
        }

    def _summary(self, entry: Mapping[str, Any]) -> Dict[str, Any]:
        text = str(entry.get("text") or "")
        return {
            "key": str(entry.get("key") or ""),
            "path": str(entry.get("path") or ""),
            "title": str(entry.get("title") or ""),
            "tags": list(entry.get("tags") or []),
            "updated_at": str(entry.get("updated_at") or ""),
            "bytes": int(entry.get("bytes") or 0),
            "preview": _preview(text),
        }

    def save(
        self,
        key: str,
        title: Any = "",
        text: Any = "",
        tags: Any = None,
    ) -> Dict[str, Any]:
        clean_key = clean_note_key(key, allow_new=True)
        entry = {
            "key": clean_key,
            "path": clean_key,
            "title": _clean_title(title, required=False),
            "text": _clean_note_text(text),
            "tags": _clean_tags(tags, strict=True),
            "updated_at": self._now(),
            "bytes": 0,
        }
        entry["bytes"] = len(entry["text"].encode("utf-8"))
        with self._lock:
            self._check_safe()
            entries = self._load_unlocked(self._normalise)
            entries = [item for item in entries if item.get("key") != clean_key]
            entries.insert(0, entry)
            self._write_unlocked(entries)
            return copy.deepcopy(entry)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        clean = clean_note_key(key, allow_new=True)
        with self._lock:
            for entry in self._load_unlocked(self._normalise):
                if entry.get("key") == clean:
                    return copy.deepcopy(entry)
        return None

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                self._summary(entry)
                for entry in self._load_unlocked(self._normalise)
            ]

    def delete(self, key: str) -> Dict[str, Any]:
        clean = clean_note_key(key, allow_new=True)
        with self._lock:
            self._check_safe()
            entries = self._load_unlocked(self._normalise)
            kept = [item for item in entries if item.get("key") != clean]
            if len(kept) == len(entries):
                return {"ok": True, "key": clean, "deleted": False}
            self._write_unlocked(kept)
            return {"ok": True, "key": clean, "deleted": True}
