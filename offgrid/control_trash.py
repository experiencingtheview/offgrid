"""Small safe local trash for Command Center undo actions.

Deleted notes, imported manuals and saved chat threads can be kept here for a
short time so the user can restore them.  Entries are stored in one private
JSON file under ``.offgrid/command-center/``.  Payloads are bounded, links are
refused, and a damaged file is treated as empty instead of breaking the page.
"""

from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

TRASH_FILENAME = "trash.json"
TRASH_VERSION = 1
MAX_ITEMS = 25
MAX_PAYLOAD_BYTES = 512 * 1024
MAX_TITLE_CHARS = 160
MAX_PATH_CHARS = 500
MAX_DETAIL_CHARS = 300
ALLOWED_KINDS = frozenset({"note", "manual", "chat"})


class TrashError(ValueError):
    """A trash request was invalid, unsafe, or named a missing item."""


def _clean_text(value: Any, field: str, limit: int, *, fallback: str = "") -> str:
    if value is None:
        return fallback
    if not isinstance(value, str):
        raise TrashError(f"{field} must be text")
    if any((ord(ch) < 32 and ch not in "\t") or ord(ch) == 127 for ch in value):
        raise TrashError(f"{field} must not contain control characters")
    text = value.replace("\t", " ").strip()
    if not text:
        return fallback
    return text[:limit]


def _clean_payload(payload: Any) -> tuple[Dict[str, Any], int]:
    if not isinstance(payload, Mapping):
        raise TrashError("payload must be an object")
    try:
        encoded = json.dumps(
            dict(payload), ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
    except (TypeError, ValueError, RecursionError):
        raise TrashError("payload must be plain JSON data") from None
    size = len(encoded.encode("utf-8"))
    if size > MAX_PAYLOAD_BYTES:
        raise TrashError(
            f"trash payload is too large (maximum {MAX_PAYLOAD_BYTES} bytes)"
        )
    try:
        clean = json.loads(encoded)
    except ValueError:
        raise TrashError("payload must be plain JSON data") from None
    if not isinstance(clean, dict):
        raise TrashError("payload must be an object")
    return clean, size


def _summary(entry: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": entry.get("id", ""),
        "kind": entry.get("kind", ""),
        "title": entry.get("title", ""),
        "original_path": entry.get("original_path", ""),
        "detail": entry.get("detail", ""),
        "deleted_at": entry.get("deleted_at", ""),
        "size_bytes": int(entry.get("size_bytes") or 0),
    }


class ControlTrash:
    """Private, bounded, local-only trash store for Command Center undo."""

    def __init__(self, root: Path, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.path = self.root / ".offgrid" / "command-center" / TRASH_FILENAME
        self._clock = clock or time.time
        self._lock = threading.Lock()

    # -- storage ---------------------------------------------------------
    def _path_problem(self) -> str:
        for guard in (self.root / ".offgrid", self.path.parent):
            try:
                if is_link_like(guard):
                    return "the trash folder must not be a link or junction"
                if guard.exists() and not guard.is_dir():
                    return "the trash folder must be a directory"
            except OSError:
                return "the trash folder could not be checked"
        try:
            if is_link_like(self.path):
                return "the trash file must not be a link or junction"
            if self.path.exists() and not self.path.is_file():
                return "the trash file must be a regular local file"
        except OSError:
            return "the trash file could not be checked"
        return ""

    def _check_safe(self) -> None:
        problem = self._path_problem()
        if problem:
            raise TrashError(problem)

    def _timestamp(self) -> str:
        try:
            seconds = float(self._clock())
        except Exception:  # noqa: BLE001 - an odd clock must not break deletes
            seconds = time.time()
        try:
            return datetime.fromtimestamp(seconds, timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
        except (OverflowError, OSError, ValueError):
            return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _normalise_entry(self, raw: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, Mapping):
            return None
        ident = raw.get("id")
        kind = raw.get("kind")
        if not isinstance(ident, str) or not ident.strip() or len(ident) > 80:
            return None
        if kind not in ALLOWED_KINDS:
            return None
        payload = raw.get("payload")
        if not isinstance(payload, Mapping):
            return None
        try:
            clean_payload, size = _clean_payload(payload)
            title = _clean_text(
                raw.get("title"), "title", MAX_TITLE_CHARS, fallback="Deleted item"
            )
            original_path = _clean_text(
                raw.get("original_path"), "original_path", MAX_PATH_CHARS
            )
            detail = _clean_text(raw.get("detail"), "detail", MAX_DETAIL_CHARS)
        except TrashError:
            return None
        stamp = raw.get("deleted_at")
        if not isinstance(stamp, str) or not stamp.strip():
            stamp = self._timestamp()
        return {
            "id": ident.strip(),
            "kind": kind,
            "title": title,
            "original_path": original_path,
            "detail": detail,
            "deleted_at": stamp[:40],
            "size_bytes": size,
            "payload": clean_payload,
        }

    def _load_unlocked(self) -> List[Dict[str, Any]]:
        if self._path_problem():
            return []
        try:
            if not self.path.is_file():
                return []
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return []
        entries = raw.get("items") if isinstance(raw, Mapping) else raw
        if not isinstance(entries, list):
            return []
        cleaned: List[Dict[str, Any]] = []
        seen = set()
        for item in entries:
            entry = self._normalise_entry(item)
            if entry and entry["id"] not in seen:
                seen.add(entry["id"])
                cleaned.append(entry)
            if len(cleaned) >= MAX_ITEMS:
                break
        return cleaned

    def _save_unlocked(self, entries: List[Dict[str, Any]]) -> None:
        self._check_safe()
        ensure_private_dir(self.path.parent)
        payload = {"version": TRASH_VERSION, "items": entries[:MAX_ITEMS]}
        write_private_text(
            self.path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        )
        harden_file(self.path)

    # -- public API ------------------------------------------------------
    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [_summary(entry) for entry in self._load_unlocked()]

    def count(self) -> int:
        with self._lock:
            return len(self._load_unlocked())

    def add(
        self,
        kind: str,
        title: str,
        payload: Mapping[str, Any],
        *,
        original_path: str = "",
        detail: str = "",
    ) -> Dict[str, Any]:
        if not isinstance(kind, str):
            raise TrashError("kind must be text")
        clean_kind = kind.strip().lower()
        if clean_kind not in ALLOWED_KINDS:
            raise TrashError("kind must be note, manual or chat")
        clean_title = _clean_text(
            title, "title", MAX_TITLE_CHARS, fallback="Deleted item"
        )
        clean_path = _clean_text(original_path, "original_path", MAX_PATH_CHARS)
        clean_detail = _clean_text(detail, "detail", MAX_DETAIL_CHARS)
        clean_payload, size = _clean_payload(payload)
        with self._lock:
            self._check_safe()
            entries = self._load_unlocked()
            existing = {str(item.get("id") or "") for item in entries}
            ident = "trash-" + uuid.uuid4().hex[:16]
            while ident in existing:
                ident = "trash-" + uuid.uuid4().hex[:16]
            entry = {
                "id": ident,
                "kind": clean_kind,
                "title": clean_title,
                "original_path": clean_path,
                "detail": clean_detail,
                "deleted_at": self._timestamp(),
                "size_bytes": size,
                "payload": clean_payload,
            }
            entries.insert(0, entry)
            entries = entries[:MAX_ITEMS]
            self._save_unlocked(entries)
            return _summary(entry)

    def get(self, entry_id: str) -> Optional[Dict[str, Any]]:
        if not isinstance(entry_id, str):
            raise TrashError("a trash id is required")
        ident = entry_id.strip()
        if not ident:
            return None
        with self._lock:
            for entry in self._load_unlocked():
                if entry["id"] == ident:
                    return copy.deepcopy(entry)
        return None

    def _take(self, entry_id: str) -> Dict[str, Any]:
        if not isinstance(entry_id, str) or not entry_id.strip():
            raise TrashError("a trash id is required")
        ident = entry_id.strip()
        with self._lock:
            self._check_safe()
            entries = self._load_unlocked()
            index = next(
                (i for i, item in enumerate(entries) if item.get("id") == ident),
                None,
            )
            if index is None:
                raise TrashError("trash item not found")
            entry = entries.pop(index)
            self._save_unlocked(entries)
            return copy.deepcopy(entry)

    def pop(self, entry_id: str) -> Dict[str, Any]:
        """Remove one item and return its full entry (including payload)."""
        return self._take(entry_id)

    def remove(self, entry_id: str) -> Dict[str, Any]:
        """Remove one item and return its full entry (including payload)."""
        return self._take(entry_id)

    def clear(self) -> int:
        with self._lock:
            self._check_safe()
            count = len(self._load_unlocked())
            self._save_unlocked([])
            return count
