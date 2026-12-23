"""Bounded local activity log for the Command Center overview.

The log keeps a small newest-first list of useful local events such as backup
creation, backup verification, private lock use, field guidance reviews,
security fix runs, applied security actions, and loopback endpoint check or
source changes. Entries are redacted before they are saved and the file is
written through the private state helpers.
"""

from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)
from .security_center import redact_secrets

STATE_DIRECTORY = ".offgrid/command-center"
ACTIVITY_FILENAME = "activity-log.json"
SCHEMA_VERSION = 1
MAX_EVENTS = 50
ACTIVITY_KINDS = (
    "backup",
    "verify",
    "lock",
    "field",
    "fix",
    "security",
    "endpoint",
)
MAX_TITLE = 160
MAX_DETAIL = 240
MAX_ID = 64


class ActivityLogError(ValueError):
    """Raised when the local activity log cannot be saved safely."""


def _clean_text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    if not text:
        return ""
    return redact_secrets(text, limit)


def _clean_entry(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, Mapping):
        return None
    kind = str(item.get("kind") or "").strip().lower()
    if kind not in ACTIVITY_KINDS:
        kind = "security"
    title = _clean_text(item.get("title"), MAX_TITLE)
    if not title:
        return None
    entry: Dict[str, Any] = {
        "kind": kind,
        "title": title,
        "detail": _clean_text(item.get("detail"), MAX_DETAIL),
        "at": _clean_text(item.get("at"), 40),
    }
    entry_id = _clean_text(item.get("id"), MAX_ID)
    if entry_id:
        entry["id"] = entry_id
    return entry


class ActivityLog:
    """Small local event log with a fixed upper bound."""

    def __init__(self, root: Path, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.path = self.root / STATE_DIRECTORY / ACTIVITY_FILENAME
        self.clock = clock
        self._lock = threading.Lock()

    def _clean(self, events: Any) -> List[Dict[str, Any]]:
        if not isinstance(events, list):
            return []
        out: List[Dict[str, Any]] = []
        for item in events:
            cleaned = _clean_entry(item)
            if cleaned:
                out.append(cleaned)
            if len(out) >= MAX_EVENTS:
                break
        return out

    def _load(self) -> List[Dict[str, Any]]:
        raw = read_private_json(self.root, self.path)
        if isinstance(raw, dict):
            if raw.get("version") != SCHEMA_VERSION:
                return []
            return self._clean(raw.get("events"))
        if isinstance(raw, list):
            return self._clean(raw)
        return []

    def record(
        self, kind: str, title: str, detail: str = "", *, at: Any = None
    ) -> Dict[str, Any]:
        key = str(kind or "").strip().lower()
        if key not in ACTIVITY_KINDS:
            key = "security"
        clean_title = _clean_text(title, MAX_TITLE)
        if not clean_title:
            raise ActivityLogError("an activity title is required")
        stamp = str(at or "").strip()
        parsed = parse_iso_stamp(stamp)
        stamp = iso_stamp(parsed) if parsed is not None else utc_stamp(self.clock)
        entry = {
            "kind": key,
            "title": clean_title,
            "detail": _clean_text(detail, MAX_DETAIL),
            "at": stamp[:40],
            "id": uuid.uuid4().hex[:16],
        }
        with self._lock:
            try:
                events = [entry] + self._load()
            except Exception:  # noqa: BLE001 - a bad old file must not block new events
                events = [entry]
            events = events[:MAX_EVENTS]
            if not safe_state_path(self.root, self.path):
                raise ActivityLogError("the activity log path is not safe to write")
            write_private_json(
                self.root,
                self.path,
                {"version": SCHEMA_VERSION, "events": events},
                error_cls=ActivityLogError,
                invalid_message="the activity log path is not safe to write",
                failure_prefix="the activity log could not be saved",
            )
        return dict(entry)

    def recent(self, limit: int = 10) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(int(limit), MAX_EVENTS))
        except (TypeError, ValueError):
            count = 10
        try:
            with self._lock:
                events = self._load()
        except Exception:  # noqa: BLE001 - activity is optional
            return []
        return [dict(item) for item in events[:count]]
