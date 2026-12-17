"""Local change notices for long-running OffGrid systems.

Maintenance, self-debug and learning passes can change local state or find a
problem. This module keeps a small, private, bounded notice list so the
operator sees those changes in the home screen without repeated spam or any
network message.

Notices live in ``.offgrid/notices.json`` (or the configured session
directory) with owner-only permissions. Reading, listing and counting notices
never creates the file or its directory.
"""

from __future__ import annotations

import json
import math
import os
import secrets
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .private import ensure_private_dir, harden_file

NOTICE_VERSION = 1
MAX_NOTICES = 200
MAX_FILE_BYTES = 2 * 1024 * 1024
DEFAULT_DEDUPE_SECONDS = 3600.0
MAX_KIND = 40
MAX_KEY = 200
MAX_TITLE = 160
MAX_DETAIL = 800
MAX_SOURCE = 80


class NoticeError(Exception):
    """Raised when a notice cannot be written safely."""


def notices_path(
    workspace_root: Any, config: Any = None, session_dir: str = ".offgrid"
) -> Path:
    """Return the private notices file path for one workspace."""
    raw = session_dir
    if config is not None:
        raw = str(getattr(config, "session_dir", session_dir) or session_dir)
    return Path(workspace_root) / raw / "notices.json"


def _clean(value: Any, limit: int, *, multiline: bool = False) -> str:
    """UTF-8 safe, single-line (or bounded multiline) text without controls."""
    text = "" if value is None else str(value)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", "replace").decode("utf-8")
    if multiline:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines: List[str] = []
        for line in text.split("\n"):
            cleaned = "".join(
                ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in line
            )
            cleaned = " ".join(cleaned.split())
            if cleaned:
                lines.append(cleaned)
        return "\n".join(lines)[:limit]
    cleaned = "".join(
        ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text
    )
    return " ".join(cleaned.split())[:limit]


def _as_float(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return number


def _iso(timestamp: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(timestamp))


def _normalise(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    ident = _clean(raw.get("id"), 80)
    kind = _clean(raw.get("kind"), MAX_KIND)
    title = _clean(raw.get("title"), MAX_TITLE)
    if not ident or not kind or not title:
        return None
    created = _as_float(raw.get("created"))
    read = bool(raw.get("read", raw.get("acked", False)))
    read_at: Optional[float]
    if read:
        raw_read_at = raw.get("read_at")
        read_at = _as_float(raw_read_at) if raw_read_at not in (None, "", 0) else None
    else:
        read_at = None
    return {
        "id": ident,
        "created": created,
        "created_iso": _clean(raw.get("created_iso"), 40) or _iso(created),
        "kind": kind,
        "key": _clean(raw.get("key"), MAX_KEY),
        "title": title,
        "detail": _clean(raw.get("detail"), MAX_DETAIL, multiline=True),
        "source": _clean(raw.get("source"), MAX_SOURCE),
        "read": read,
        "acked": read,
        "read_at": read_at,
    }


class NoticeBoard:
    """A bounded, private, local list of notices with simple acknowledgement."""

    def __init__(
        self,
        path: Path,
        max_notices: int = MAX_NOTICES,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.path = Path(path)
        try:
            self.max_notices = max(1, int(max_notices))
        except (TypeError, ValueError):
            self.max_notices = MAX_NOTICES
        self._clock = clock or time.time

    def _now(self) -> float:
        try:
            return float(self._clock())
        except Exception:
            return time.time()

    def _unsafe(self) -> bool:
        try:
            if self.path.is_symlink():
                return True
            parent = self.path.parent
            if parent.exists() and parent.is_symlink():
                return True
        except OSError:
            return True
        return False

    def _load(self) -> List[Dict[str, Any]]:
        """Read notices without creating or modifying anything."""
        if self._unsafe():
            return []
        try:
            if not self.path.is_file():
                return []
            if self.path.stat().st_size > MAX_FILE_BYTES:
                return []
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, ValueError, UnicodeError):
            return []
        if isinstance(data, dict):
            items = data.get("notices")
        elif isinstance(data, list):
            items = data
        else:
            items = []
        if not isinstance(items, list):
            return []
        notices: List[Dict[str, Any]] = []
        for item in items:
            notice = _normalise(item)
            if notice is not None:
                notices.append(notice)
        notices.sort(key=lambda item: (item["created"], item["id"]))
        return notices[-self.max_notices :]

    def _bound(self, notices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Keep the newest notices; drop oldest read ones first."""
        while len(notices) > self.max_notices:
            drop = next(
                (index for index, item in enumerate(notices) if item.get("read")),
                0,
            )
            del notices[drop]
        return notices

    def _save(self, notices: List[Dict[str, Any]]) -> None:
        if self._unsafe():
            raise NoticeError(
                "notices file or directory is a symlink; refusing to write"
            )
        directory = self.path.parent
        try:
            ensure_private_dir(directory)
            payload = {
                "version": NOTICE_VERSION,
                "updated": self._now(),
                "notices": notices,
            }
            text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            temp = self.path.with_name(
                f".{self.path.name}.tmp-{os.getpid()}-{secrets.token_hex(4)}"
            )
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(str(temp), flags, 0o600)
            try:
                with os.fdopen(
                    descriptor, "w", encoding="utf-8", newline="\n"
                ) as handle:
                    handle.write(text)
                    handle.flush()
                    os.fsync(handle.fileno())
            except BaseException:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
                try:
                    temp.unlink()
                except OSError:
                    pass
                raise
            harden_file(temp)
            os.replace(str(temp), str(self.path))
            harden_file(self.path)
        except NoticeError:
            raise
        except OSError as exc:
            raise NoticeError(f"could not write local notices: {exc}") from None

    def add(
        self,
        kind: str,
        key: str,
        title: str,
        detail: str = "",
        source: str = "",
        dedupe_seconds: float = DEFAULT_DEDUPE_SECONDS,
    ) -> Tuple[Dict[str, Any], bool]:
        """Add a notice unless an unread or recent notice has the same key.

        Returns ``(notice, created)``. ``created`` is False when an existing
        notice was returned instead of storing a duplicate.
        """
        kind_text = _clean(kind, MAX_KIND) or "notice"
        title_text = _clean(title, MAX_TITLE) or "(notice)"
        key_text = _clean(key, MAX_KEY)
        if not key_text:
            key_text = _clean(f"{kind_text}:{title_text}", MAX_KEY)
        detail_text = _clean(detail, MAX_DETAIL, multiline=True)
        source_text = _clean(source, MAX_SOURCE)
        try:
            dedupe = float(dedupe_seconds)
        except (TypeError, ValueError):
            dedupe = DEFAULT_DEDUPE_SECONDS
        if not math.isfinite(dedupe) or dedupe < 0:
            dedupe = DEFAULT_DEDUPE_SECONDS

        now = self._now()
        notices = self._load()
        for existing in reversed(notices):
            if existing.get("key") != key_text:
                continue
            if not existing.get("read") or (now - existing["created"] < dedupe):
                return dict(existing), False

        ident = f"n-{int(now * 1000)}-{secrets.token_hex(3)}"
        while any(item["id"] == ident for item in notices):
            ident = f"n-{int(now * 1000)}-{secrets.token_hex(3)}"
        notice = {
            "id": ident,
            "created": now,
            "created_iso": _iso(now),
            "kind": kind_text,
            "key": key_text,
            "title": title_text,
            "detail": detail_text,
            "source": source_text,
            "read": False,
            "acked": False,
            "read_at": None,
        }
        notices.append(notice)
        notices = self._bound(notices)
        self._save(notices)
        return dict(notice), True

    def list(
        self, include_read: bool = False, limit: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Return notices newest first. Read-only; never creates the file."""
        notices = self._load()
        if not include_read:
            notices = [item for item in notices if not item.get("read")]
        notices = list(reversed(notices))
        if limit is not None:
            try:
                wanted = max(0, int(limit))
            except (TypeError, ValueError):
                wanted = 0
            notices = notices[:wanted]
        return [dict(item) for item in notices]

    def unread_count(self) -> int:
        return len(self.list(include_read=False))

    def ack(self, ident: str) -> Optional[Dict[str, Any]]:
        """Mark one notice read. Returns None when the id is not found."""
        wanted = _clean(ident, 80)
        if not wanted:
            return None
        notices = self._load()
        found: Optional[Dict[str, Any]] = None
        changed = False
        now = self._now()
        for item in notices:
            if item["id"] != wanted:
                continue
            found = item
            if not item.get("read"):
                item["read"] = True
                item["acked"] = True
                item["read_at"] = now
                changed = True
            break
        if found is None:
            return None
        if changed:
            self._save(notices)
        return dict(found)

    def ack_all(self) -> int:
        """Mark every unread notice read and return how many changed."""
        notices = self._load()
        now = self._now()
        count = 0
        for item in notices:
            if not item.get("read"):
                item["read"] = True
                item["acked"] = True
                item["read_at"] = now
                count += 1
        if count:
            self._save(notices)
        return count
