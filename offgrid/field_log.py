"""Shared, local, reviewable record of autonomous OffGrid actions.

The Field tools (guardian, generator tracker, convoy, voice control, update,
parts library and repair companion) write a small entry here each time they
act on their own, raise an alert, or make a decision.  The daily digest reads
this file and shows the user what happened while they were away.

Rules:

* everything stays in ``.offgrid/field/actions.json`` in the workspace;
* entries are bounded and redacted before they are saved;
* a person can mark an entry reviewed, accepted or dismissed with a note;
* this module never sends data anywhere and never deletes old entries.
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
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

STATE_DIRECTORY = ".offgrid/field"
LOG_FILENAME = "actions.json"
SCHEMA_VERSION = 1
MAX_ENTRIES = 500
CATEGORIES = ("action", "alert", "decision")
REVIEW_STATUSES = ("unreviewed", "reviewed", "accepted", "dismissed")
MAX_SOURCE = 40
MAX_TITLE = 160
MAX_DETAIL = 400
MAX_NOTE = 300


class FieldLogError(ValueError):
    """Raised when the local action record cannot be saved safely."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    if not text:
        return ""
    return redact_secrets(text, limit)


def log_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / LOG_FILENAME


def _clean_meta(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    out: Dict[str, Any] = {}
    for key, raw in list(value.items())[:20]:
        name = _clean(key, 40)
        if not name:
            continue
        if isinstance(raw, bool) or raw is None:
            out[name] = raw
        elif isinstance(raw, (int, float)):
            out[name] = raw
        else:
            out[name] = _clean(raw, 200)
    return out


def _clean_review(value: Any) -> Dict[str, str]:
    if not isinstance(value, Mapping):
        return {"status": "unreviewed", "note": "", "at": ""}
    status = str(value.get("status") or "unreviewed").strip().lower()
    if status not in REVIEW_STATUSES:
        status = "unreviewed"
    return {
        "status": status,
        "note": _clean(value.get("note"), MAX_NOTE),
        "at": _clean(value.get("at"), 40),
    }


def _clean_entry(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, Mapping):
        return None
    category = str(item.get("category") or "action").strip().lower()
    if category not in CATEGORIES:
        category = "action"
    title = _clean(item.get("title"), MAX_TITLE)
    if not title:
        return None
    entry: Dict[str, Any] = {
        "id": _clean(item.get("id"), 32) or uuid.uuid4().hex[:12],
        "at": _clean(item.get("at"), 40),
        "category": category,
        "source": _clean(item.get("source"), MAX_SOURCE) or "offgrid",
        "title": title,
        "detail": _clean(item.get("detail"), MAX_DETAIL),
        "meta": _clean_meta(item.get("meta")),
        "review": _clean_review(item.get("review")),
    }
    return entry


def _load(root: Path) -> List[Dict[str, Any]]:
    raw = read_private_json(root, log_path(root))
    if not isinstance(raw, Mapping):
        return []
    if raw.get("version") != SCHEMA_VERSION:
        return []
    items = raw.get("entries")
    if not isinstance(items, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in items:
        cleaned = _clean_entry(item)
        if cleaned:
            out.append(cleaned)
        if len(out) >= MAX_ENTRIES:
            break
    return out


def _save(root: Path, entries: List[Dict[str, Any]]) -> None:
    path = log_path(root)
    if not safe_state_path(root, path):
        raise FieldLogError("the action record path is not safe to write")
    write_private_json(
        root,
        path,
        {"version": SCHEMA_VERSION, "entries": entries[:MAX_ENTRIES]},
        error_cls=FieldLogError,
        invalid_message="the action record path is not safe to write",
        failure_prefix="the action record could not be saved",
    )


_lock = threading.Lock()


def record(
    root: Path,
    category: str,
    source: str,
    title: str,
    detail: str = "",
    *,
    meta: Optional[Mapping[str, Any]] = None,
    at: Any = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Append one entry and return it.  Never raises for a bad category."""
    key = str(category or "action").strip().lower()
    if key not in CATEGORIES:
        key = "action"
    clean_title = _clean(title, MAX_TITLE)
    if not clean_title:
        raise FieldLogError("an action title is required")
    parsed = parse_iso_stamp(at)
    stamp = iso_stamp(parsed) if parsed is not None else utc_stamp(clock)
    entry = {
        "id": uuid.uuid4().hex[:12],
        "at": stamp,
        "category": key,
        "source": _clean(source, MAX_SOURCE) or "offgrid",
        "title": clean_title,
        "detail": _clean(detail, MAX_DETAIL),
        "meta": _clean_meta(meta),
        "review": {"status": "unreviewed", "note": "", "at": ""},
    }
    with _lock:
        try:
            entries = _load(root)
        except Exception:  # noqa: BLE001 - a damaged record must not block new entries
            entries = []
        entries.insert(0, entry)
        _save(root, entries)
    return dict(entry)


def recent(root: Path, limit: int = 50) -> List[Dict[str, Any]]:
    """Return newest entries first."""
    try:
        count = max(1, min(int(limit), MAX_ENTRIES))
    except (TypeError, ValueError):
        count = 50
    try:
        with _lock:
            entries = _load(root)
    except Exception:  # noqa: BLE001 - the record is optional
        return []
    return [dict(item) for item in entries[:count]]


def between(
    root: Path,
    start: float,
    end: float,
    *,
    category: str = "",
) -> List[Dict[str, Any]]:
    """Return entries with ``start <= time <= end``, newest first."""
    wanted = str(category or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for entry in recent(root, MAX_ENTRIES):
        seconds = parse_iso_stamp(entry.get("at"))
        if seconds is None or seconds < start or seconds > end:
            continue
        if wanted and entry.get("category") != wanted:
            continue
        out.append(entry)
    return out


def entries_for_day(
    root: Path,
    day: Optional[str] = None,
    *,
    tz_offset_minutes: int = 0,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Return entries for one local calendar day (``YYYY-MM-DD``).

    ``tz_offset_minutes`` is the local offset from UTC (for example -300 for
    UTC-5).  When *day* is omitted the day of *now* in that offset is used.
    """
    current = float(now if now is not None else datetime.now(timezone.utc).timestamp())
    try:
        offset = max(-14 * 60, min(14 * 60, int(tz_offset_minutes)))
    except (TypeError, ValueError):
        offset = 0
    local_now = datetime.fromtimestamp(current + offset * 60, timezone.utc)
    label = str(day or "").strip() or local_now.strftime("%Y-%m-%d")
    try:
        parsed = datetime.strptime(label, "%Y-%m-%d")
    except ValueError:
        raise FieldLogError("use the date format YYYY-MM-DD, for example 2026-12-21")
    local_start = parsed.replace(tzinfo=timezone.utc).timestamp() - offset * 60
    local_end = local_start + 86400 - 1e-6
    items = between(root, local_start, local_end)
    return {
        "day": label,
        "tz_offset_minutes": offset,
        "entries": items,
        "start_utc": iso_stamp(local_start),
        "end_utc": iso_stamp(local_end),
    }


def mark_reviewed(
    root: Path,
    entry_id: str,
    status: str = "reviewed",
    note: str = "",
    *,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Set the review state of one entry and return the updated entry."""
    ident = str(entry_id or "").strip()
    if not ident:
        raise FieldLogError("choose an entry id from the digest")
    wanted = str(status or "reviewed").strip().lower()
    if wanted not in REVIEW_STATUSES or wanted == "unreviewed":
        raise FieldLogError(
            "review status must be reviewed, accepted or dismissed"
        )
    clean_note = _clean(note, MAX_NOTE)
    with _lock:
        entries = _load(root)
        for entry in entries:
            if entry.get("id") == ident:
                entry["review"] = {
                    "status": wanted,
                    "note": clean_note,
                    "at": utc_stamp(clock),
                }
                _save(root, entries)
                return dict(entry)
    raise FieldLogError(f"no action record has the id {ident}")
