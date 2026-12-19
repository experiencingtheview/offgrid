"""Backup reminder schedule and rotation for the Command Center.

The schedule stores a destination folder, interval and keep-last count.  A
backup password is never stored, so each due backup is run with a password
from the page.  Rotation only removes older files that match the schedule's own
``offgrid-backup-*.ocb`` naming pattern.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text

SCHEDULE_FILENAME = "backup-schedule.json"
DEFAULT_INTERVAL_DAYS = 7
DEFAULT_KEEP_LAST = 3
MAX_INTERVAL_DAYS = 365
MAX_KEEP_LAST = 50
_NAME_RE = re.compile(r"^offgrid-backup-(\d{8}-\d{6})(?:-(\d+))?\.ocb$")
_DATE_FORMAT = "%Y%m%d-%H%M%S"


class ScheduleError(ValueError):
    """A backup schedule setting or run request was not valid."""


def _parse_iso(value: Any) -> Optional[float]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return None


def _iso(seconds: float) -> str:
    try:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bounded_int(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ScheduleError(f"{label} must be a whole number")
    if value < minimum or value > maximum:
        raise ScheduleError(f"{label} must be between {minimum} and {maximum}")
    return value


class BackupSchedule:
    """Persist reminder settings and rotate only schedule-created backups."""

    def __init__(self, root: Path, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock or time.time
        self.path = self.root / ".offgrid" / "command-center" / SCHEDULE_FILENAME

    def _now(self) -> float:
        try:
            value = float(self.clock())
            if value == value:
                return value
        except Exception:  # noqa: BLE001
            pass
        return time.time()

    def _safe_state_path(self) -> bool:
        for guard in (self.root / ".offgrid", self.path.parent):
            try:
                if is_link_like(guard) or (guard.exists() and not guard.is_dir()):
                    return False
            except OSError:
                return False
        try:
            if is_link_like(self.path) or self.path.is_dir():
                return False
        except OSError:
            return False
        return True

    def _read(self) -> Dict[str, Any]:
        if not self._safe_state_path():
            return {}
        try:
            if not self.path.is_file():
                return {}
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        folder = str(raw.get("folder") or "").strip()[:1000]
        interval = raw.get("interval_days", DEFAULT_INTERVAL_DAYS)
        keep = raw.get("keep_last", DEFAULT_KEEP_LAST)
        if isinstance(interval, bool) or not isinstance(interval, int):
            interval = DEFAULT_INTERVAL_DAYS
        if isinstance(keep, bool) or not isinstance(keep, int):
            keep = DEFAULT_KEEP_LAST
        return {
            "enabled": bool(raw.get("enabled")),
            "folder": folder,
            "interval_days": max(1, min(MAX_INTERVAL_DAYS, interval)),
            "keep_last": max(1, min(MAX_KEEP_LAST, keep)),
            "last_backup_at": str(raw.get("last_backup_at") or "")[:40],
            "last_backup_path": str(raw.get("last_backup_path") or "")[:1000],
            "updated_at": str(raw.get("updated_at") or "")[:40],
        }

    def _write(self, config: Dict[str, Any]) -> None:
        if not self._safe_state_path():
            raise ScheduleError("the backup schedule file must be a regular local file")
        try:
            ensure_private_dir(self.path.parent)
            payload = {
                "version": 1,
                "enabled": bool(config.get("enabled")),
                "folder": str(config.get("folder") or "")[:1000],
                "interval_days": int(config.get("interval_days") or DEFAULT_INTERVAL_DAYS),
                "keep_last": int(config.get("keep_last") or DEFAULT_KEEP_LAST),
                "last_backup_at": str(config.get("last_backup_at") or "")[:40],
                "last_backup_path": str(config.get("last_backup_path") or "")[:1000],
                "updated_at": str(config.get("updated_at") or "")[:40],
            }
            write_private_text(
                self.path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            )
            harden_file(self.path)
        except OSError as exc:
            raise ScheduleError(f"the backup schedule could not be saved: {exc}") from None

    def _folder(self, raw: Any) -> Path:
        if not isinstance(raw, str) or not raw.strip():
            raise ScheduleError("enter a backup folder")
        text = raw.strip()
        if len(text) > 1000 or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
            raise ScheduleError("the backup folder path is not valid")
        candidate = Path(text).expanduser()
        if not candidate.is_absolute():
            candidate = self.root / candidate
        if is_link_like(candidate):
            raise ScheduleError("the backup folder must not be a link or junction")
        if candidate.exists() and not candidate.is_dir():
            raise ScheduleError("the backup folder path is not a folder")
        return candidate

    def _backups(self, folder: Path) -> List[Dict[str, Any]]:
        if not folder.is_dir() or is_link_like(folder):
            return []
        rows: List[Dict[str, Any]] = []
        try:
            children = list(os.scandir(folder))
        except OSError:
            return []
        for entry in children:
            match = _NAME_RE.match(entry.name)
            if not match:
                continue
            child = Path(entry.path)
            try:
                if is_link_like(child) or not child.is_file():
                    continue
                info = child.stat()
            except OSError:
                continue
            rows.append(
                {
                    "name": entry.name,
                    "path": str(child),
                    "bytes": max(0, int(info.st_size)),
                    "modified_at": _iso(info.st_mtime),
                    "_stamp": match.group(1),
                    "_seq": int(match.group(2) or 0),
                }
            )
        # Sort by the timestamp and numeric suffix in the name, not file mtime:
        # same-second runs get -1, -2 suffixes and the newest must be kept.
        rows.sort(key=lambda item: (item["_stamp"], item["_seq"]), reverse=True)
        for row in rows:
            row.pop("_stamp", None)
            row.pop("_seq", None)
        return rows

    def status(self) -> Dict[str, Any]:
        config = self._read()
        folder_text = config.get("folder") or ""
        folder = Path(folder_text) if folder_text else None
        backups = self._backups(folder) if folder is not None else []
        interval = int(config.get("interval_days") or DEFAULT_INTERVAL_DAYS)
        last_at = str(config.get("last_backup_at") or "")
        last_seconds = _parse_iso(last_at)
        now = self._now()
        due = False
        next_due_at = ""
        if config.get("enabled") and folder_text:
            if last_seconds is None:
                due = True
                next_due_at = _iso(now)
            else:
                next_seconds = last_seconds + interval * 86400
                due = now >= next_seconds
                next_due_at = _iso(next_seconds)
        if not config.get("enabled"):
            message = "Backup reminders are off."
        elif not folder_text:
            message = "Choose a backup folder to turn on reminders."
        elif due:
            message = "A backup is due now."
        else:
            message = "Next backup is due " + next_due_at + "."
        return {
            "ok": True,
            "enabled": bool(config.get("enabled")),
            "folder": folder_text,
            "interval_days": interval,
            "keep_last": int(config.get("keep_last") or DEFAULT_KEEP_LAST),
            "last_backup_at": last_at,
            "last_backup_name": Path(config.get("last_backup_path") or "").name,
            "due": due,
            "next_due_at": next_due_at,
            "message": message,
            "backups": backups,
            "backup_count": len(backups),
            "total_bytes": sum(int(item.get("bytes") or 0) for item in backups),
            "password_note": "The backup password is never stored. Enter it when you run a due backup.",
            "updated_at": str(config.get("updated_at") or ""),
        }

    def configure(self, body: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {"enabled", "folder", "interval_days", "keep_last"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise ScheduleError("unknown backup schedule field: " + ", ".join(unknown))
        current = self._read()
        enabled = body.get("enabled", current.get("enabled", False))
        if not isinstance(enabled, bool):
            raise ScheduleError("enabled must be true or false")
        interval = _bounded_int(
            body.get("interval_days", current.get("interval_days", DEFAULT_INTERVAL_DAYS)),
            "interval_days",
            1,
            MAX_INTERVAL_DAYS,
        )
        keep = _bounded_int(
            body.get("keep_last", current.get("keep_last", DEFAULT_KEEP_LAST)),
            "keep_last",
            1,
            MAX_KEEP_LAST,
        )
        raw_folder = body.get("folder", current.get("folder", ""))
        folder = self._folder(raw_folder) if raw_folder else None
        if enabled and folder is None:
            raise ScheduleError("enter a backup folder before enabling reminders")
        if folder is not None:
            try:
                if not folder.is_dir():
                    ensure_private_dir(folder)
            except OSError as exc:
                raise ScheduleError(f"the backup folder could not be created: {exc}") from None
        folder_text = str(folder) if folder is not None else ""
        same_folder = folder_text == str(current.get("folder") or "")
        config = {
            "enabled": enabled,
            "folder": folder_text,
            "interval_days": interval,
            "keep_last": keep,
            "last_backup_at": current.get("last_backup_at", "") if same_folder else "",
            "last_backup_path": current.get("last_backup_path", "") if same_folder else "",
            "updated_at": _iso(self._now()),
        }
        self._write(config)
        return self.status()

    def rotate(self, folder: Optional[Path] = None, keep_last: Optional[int] = None) -> Dict[str, Any]:
        config = self._read()
        target = folder
        if target is None:
            raw = str(config.get("folder") or "")
            target = Path(raw) if raw else None
        keep = keep_last if keep_last is not None else int(config.get("keep_last") or DEFAULT_KEEP_LAST)
        if target is None:
            return {"removed": [], "freed_bytes": 0}
        rows = self._backups(target)
        extra = rows[keep:]
        removed: List[str] = []
        freed = 0
        for row in extra:
            path = Path(row["path"])
            try:
                if is_link_like(path) or not path.is_file():
                    continue
                size = int(path.stat().st_size)
                path.unlink()
            except OSError:
                continue
            removed.append(row["name"])
            freed += max(0, size)
        return {"removed": removed, "freed_bytes": freed}

    def note_backup(self, created: Path) -> Dict[str, Any]:
        config = self._read()
        folder = config.get("folder") or ""
        if not folder:
            return config
        try:
            target = Path(folder)
            same = os.path.normcase(str(created.parent.resolve())) == os.path.normcase(
                str(target.resolve())
            )
        except OSError:
            same = False
        if not same:
            return config
        config["last_backup_at"] = _iso(self._now())
        config["last_backup_path"] = str(created)
        config["updated_at"] = _iso(self._now())
        self._write(config)
        return config

    def run(
        self,
        passphrase: Any,
        creator: Callable[..., Path],
    ) -> Dict[str, Any]:
        if not isinstance(passphrase, str) or not passphrase:
            raise ScheduleError("a backup password is required")
        config = self._read()
        if not config.get("enabled"):
            raise ScheduleError("turn on backup reminders before running a backup")
        folder = self._folder(config.get("folder"))
        try:
            ensure_private_dir(folder)
        except OSError as exc:
            raise ScheduleError(f"the backup folder could not be created: {exc}") from None
        stamp = datetime.fromtimestamp(self._now(), timezone.utc).strftime(_DATE_FORMAT)
        existing: List[int] = []
        try:
            for child in os.scandir(folder):
                match = _NAME_RE.match(child.name)
                if match and match.group(1) == stamp:
                    existing.append(int(match.group(2) or 0))
        except OSError:
            existing = []
        if existing:
            candidate = folder / f"offgrid-backup-{stamp}-{max(existing) + 1}.ocb"
        else:
            candidate = folder / f"offgrid-backup-{stamp}.ocb"
        try:
            created = Path(creator(candidate, passphrase, overwrite=False))
        except Exception as exc:  # noqa: BLE001 - preserve the backup error text
            raise ScheduleError(str(exc) or "the scheduled backup could not be created") from None
        self.note_backup(created)
        rotation = self.rotate(folder, int(config.get("keep_last") or DEFAULT_KEEP_LAST))
        try:
            size = created.stat().st_size
        except OSError:
            size = 0
        return {
            "ok": True,
            "path": str(created),
            "bytes": int(size),
            "rotation": rotation,
            "schedule": self.status(),
        }


__all__ = [
    "BackupSchedule",
    "ScheduleError",
    "DEFAULT_INTERVAL_DAYS",
    "DEFAULT_KEEP_LAST",
]
