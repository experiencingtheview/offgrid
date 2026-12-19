"""Visible battery/heat guard events for hub status and browser notices.

The hub already writes a private ``battery-pause`` marker.  That marker says
the hub is paused now, but it does not say when the pause started, why it
ended, or that a guard reading became unavailable.  This module keeps a small
bounded event log in the hub state directory so ``--status``, the watchdog and
the browser can show the same last event.

Security rules:

* the log is private (directory ``0700``, file ``0600`` on POSIX);
* writes are atomic and replace a symlink instead of following it;
* a symlinked state directory is refused;
* reason/detail text is shortened to one line and token-like values are
  redacted before the event is written or shown;
* corrupt or unreadable files are treated as an empty log, never a crash.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

EVENTS_FILE_NAME = "guard-events.json"
EVENTS_VERSION = 1
DEFAULT_LIMIT = 50
MAX_TEXT_CHARS = 240
MAX_SOURCE_CHARS = 60
KINDS = ("paused", "resumed", "unavailable", "updated", "cleared")

_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{4,}")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b([A-Za-z0-9_.-]*(?:key|token|secret|password|passwd|auth|cookie|session)"
    r"[A-Za-z0-9_.-]*)\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_URL_USERINFO_RE = re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@")
_SECRET_PREFIX_RE = re.compile(r"\b(?:sk|pk|api)[-_][A-Za-z0-9_-]{8,}")


class GuardEventError(Exception):
    """A guard event could not be recorded or read safely."""


def redact(text: str) -> str:
    """Hide common token/password forms in a short human message."""
    value = _BEARER_RE.sub("Bearer [redacted]", text)
    value = _URL_USERINFO_RE.sub(r"\1[redacted]@", value)
    value = _SECRET_PREFIX_RE.sub("[redacted]", value)
    value = _SECRET_ASSIGNMENT_RE.sub(r"\1=[redacted]", value)
    return value


def _clean_text(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
    if value is None:
        return ""
    text = str(value)
    text = "".join(
        " " if ord(char) < 32 or ord(char) == 127 else char for char in text
    )
    text = redact(text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit > 0 and len(text) > limit:
        if limit <= 3:
            text = text[:limit]
        else:
            text = text[: limit - 3].rstrip() + "..."
    return text


def _relative_age(seconds: float) -> str:
    age = max(0.0, float(seconds))
    if age < 5:
        return "just now"
    if age < 60:
        return f"{int(age)}s ago"
    if age < 3600:
        return f"{int(age // 60)}m ago"
    if age < 86400:
        return f"{int(age // 3600)}h ago"
    return f"{int(age // 86400)}d ago"


class GuardEventStore:
    """Private, bounded, append-like event log under a state directory."""

    def __init__(
        self,
        state_dir: Path,
        clock: Callable[[], float] = time.time,
        limit: int = DEFAULT_LIMIT,
    ) -> None:
        if isinstance(limit, bool):
            raise GuardEventError("limit must be a positive integer")
        try:
            limit_value = int(limit)
        except (TypeError, ValueError) as exc:
            raise GuardEventError("limit must be a positive integer") from exc
        if limit_value < 1:
            raise GuardEventError("limit must be a positive integer")
        if not callable(clock):
            raise GuardEventError("clock must be callable")
        self.state_dir = Path(state_dir).expanduser()
        self.path = self.state_dir / EVENTS_FILE_NAME
        self.clock = clock
        self.limit = limit_value
        self._lock = threading.RLock()

    # -- file safety -----------------------------------------------------
    def _check_directory(self) -> None:
        if is_link_like(self.state_dir):
            raise GuardEventError(
                f"guard event directory is a symlink: {self.state_dir}"
            )

    def _read_locked(self) -> List[Dict[str, Any]]:
        self._check_directory()
        path = self.path
        try:
            if is_link_like(path) or not path.exists() or path.is_dir():
                return []
            text = path.read_text(encoding="utf-8")
        except OSError:
            return []
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            return []
        if isinstance(data, dict):
            raw = data.get("events")
        elif isinstance(data, list):
            raw = data
        else:
            return []
        if not isinstance(raw, list):
            return []
        events: List[Dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "").strip().lower()
            if kind not in KINDS:
                continue
            try:
                at = float(item.get("at"))
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(at):
                continue
            events.append(
                {
                    "kind": kind,
                    "reason": _clean_text(item.get("reason", ""), MAX_TEXT_CHARS),
                    "detail": _clean_text(item.get("detail", ""), MAX_TEXT_CHARS),
                    "source": _clean_text(
                        item.get("source", "hub") or "hub", MAX_SOURCE_CHARS
                    )
                    or "hub",
                    "at": at,
                }
            )
        # Opening the file read-only must not leave a world-readable mode on
        # an existing log when we can fix it cheaply.
        try:
            harden_file(path)
        except OSError:
            pass
        return events[-self.limit :]

    def _write_locked(self, events: List[Dict[str, Any]]) -> None:
        self._check_directory()
        try:
            ensure_private_dir(self.state_dir)
        except OSError as exc:
            raise GuardEventError(
                f"could not create guard event directory: {exc}"
            ) from exc
        bounded = list(events[-self.limit :])
        payload = {
            "version": EVENTS_VERSION,
            "events": bounded,
        }
        try:
            write_private_text(
                self.path,
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            )
        except OSError as exc:
            raise GuardEventError(f"could not save guard events: {exc}") from exc

    # -- public API ------------------------------------------------------
    def record(
        self,
        kind: str,
        reason: str = "",
        detail: str = "",
        source: str = "hub",
    ) -> Dict[str, Any]:
        """Append one event and return a copy of the stored event."""
        name = str(kind or "").strip().lower()
        if name not in KINDS:
            raise GuardEventError(
                "kind must be one of: " + ", ".join(KINDS)
            )
        try:
            now = float(self.clock())
        except (TypeError, ValueError) as exc:
            raise GuardEventError("clock returned an invalid time") from exc
        if not math.isfinite(now):
            raise GuardEventError("clock returned an invalid time")
        event = {
            "kind": name,
            "reason": _clean_text(reason, MAX_TEXT_CHARS),
            "detail": _clean_text(detail, MAX_TEXT_CHARS),
            "source": _clean_text(source or "hub", MAX_SOURCE_CHARS) or "hub",
            "at": now,
        }
        with self._lock:
            events = self._read_locked()
            events.append(event)
            self._write_locked(events)
        return dict(event)

    def last_event(self) -> Optional[Dict[str, Any]]:
        """Return the newest event, or None when no event is recorded."""
        with self._lock:
            events = self._read_locked()
            return dict(events[-1]) if events else None

    def recent(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return up to ``limit`` events, newest first."""
        if isinstance(limit, bool):
            raise GuardEventError("limit must be an integer")
        try:
            count = int(limit)
        except (TypeError, ValueError) as exc:
            raise GuardEventError("limit must be an integer") from exc
        if count <= 0:
            return []
        with self._lock:
            events = self._read_locked()
            return [dict(item) for item in reversed(events[-count:])]

    def clear(self) -> int:
        """Remove all stored events and return how many were present."""
        with self._lock:
            count = len(self._read_locked())
            self._write_locked([])
            return count

    def summary(self) -> Dict[str, Any]:
        """Return pause state and last timestamps, with no secret values."""
        with self._lock:
            events = self._read_locked()
        paused = False
        last_paused: Optional[float] = None
        last_resumed: Optional[float] = None
        last_unavailable: Optional[float] = None
        last_updated: Optional[float] = None
        last_cleared: Optional[float] = None
        for event in events:
            kind = event["kind"]
            at = event["at"]
            if kind == "paused":
                paused = True
                last_paused = at
            elif kind == "resumed":
                paused = False
                last_resumed = at
            elif kind == "unavailable":
                # The hub may still be paused from an earlier event; a missing
                # sensor reading alone does not claim it paused or running.
                last_unavailable = at
            elif kind == "updated":
                last_updated = at
            elif kind == "cleared":
                paused = False
                last_cleared = at
        return {
            "paused": paused,
            "last_paused": last_paused,
            "last_resumed": last_resumed,
            "last_unavailable": last_unavailable,
            "last_updated": last_updated,
            "last_cleared": last_cleared,
            "last_event": dict(events[-1]) if events else None,
            "count": len(events),
        }

    def format_last_line(self, now: Optional[float] = None) -> str:
        """Return a short one-line status string for ``--status``.

        Example: ``last event: paused (battery 18% < 25%) 2m ago``.
        """
        with self._lock:
            events = self._read_locked()
        if not events:
            return "last event: none"
        event = events[-1]
        try:
            current = float(self.clock()) if now is None else float(now)
        except (TypeError, ValueError):
            current = event["at"]
        if not math.isfinite(current):
            current = event["at"]
        detail = event.get("reason") or event.get("detail") or ""
        name = event["kind"]
        text = f"last event: {name}"
        if detail:
            text += f" ({detail})"
        text += " " + _relative_age(current - event["at"])
        return _clean_text(text, MAX_TEXT_CHARS + 80)


__all__ = [
    "DEFAULT_LIMIT",
    "EVENTS_FILE_NAME",
    "EVENTS_VERSION",
    "GuardEventError",
    "GuardEventStore",
    "KINDS",
    "redact",
]
