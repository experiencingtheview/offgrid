"""Local evidence ledger for incidents and media from any feed.

Future camera, drone and sensor modules need one honest place to record what
happened and what clip belongs to it. This module is that place. It does not
capture video, run recognition, control a drone or talk to a camera. It accepts
metadata and files from a feed or a person and records them locally.

Storage layout (all under one private directory, default `.offgrid/evidence`):

- `ledger.db` - SQLite store for incidents, clip metadata, local limits and
  share decisions.
- `media/` - copied clips named by incident and clip id.

Limits are stored in the database and shown by the CLI: a total media byte cap
and a maximum clip age in days. Clips belonging to a pinned incident are kept
past those limits until the pin is cleared. Metadata for an incident survives
when its clips are pruned.

Sharing is off by default. Even when opt-in sharing is enabled for the system,
sharing still needs an explicit request with a destination outside the ledger
directory, and the decision and destination are recorded on the incident.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from .private import ensure_private_dir, harden_file, write_private_text

DEFAULT_MAX_BYTES = 128 * 1024 * 1024  # 128 MiB per local ledger
DEFAULT_MAX_AGE_DAYS = 14.0
LEDGER_DB = "ledger.db"
MEDIA_DIR = "media"
SCHEMA_VERSION = 1
MAX_SOURCE = 80
MAX_KIND = 60
MAX_SEVERITY = 24
MAX_TEXT = 1000
MAX_METADATA_CHARS = 8000
MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024  # refuse an accidental single 2 GiB+ copy

LEDGER_NOTE = (
    "Local evidence ledger. It records incidents from any feed; it does not "
    "capture video, run recognition or control hardware."
)

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+")
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class EvidenceError(Exception):
    """A ledger operation was refused or failed, with a person-readable reason."""


class SharingRefused(EvidenceError):
    """Sharing was requested while the system opt-in is off (or unsafe)."""


class IncidentNotFound(EvidenceError):
    """No incident exists with that id."""


def ledger_db_path(directory: Path) -> Path:
    return Path(directory) / LEDGER_DB


def ledger_media_dir(directory: Path) -> Path:
    return Path(directory) / MEDIA_DIR


def _iso(timestamp: Any) -> Optional[str]:
    try:
        value = float(timestamp)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def _size_text(value: int) -> str:
    number = int(value)
    if number < 1024 * 1024:
        return f"{number} byte(s)"
    if number < 1024 * 1024 * 1024:
        return f"{number / (1024 * 1024):.2f} MB"
    return f"{number / (1024 * 1024 * 1024):.2f} GB"


def _clean_timestamp(value: Any, clock: Callable[[], float], what: str) -> float:
    if value is None:
        return float(clock())
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise EvidenceError(f"{what} must be a number") from None
    if not math.isfinite(number) or number <= 0:
        raise EvidenceError(f"{what} must be a positive number")
    return number


def _clean_label(value: Any, fallback: str, limit: int) -> str:
    text = _CONTROL_RE.sub(" ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return (text or fallback)[:limit]


def _clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    text = _CONTROL_RE.sub(" ", str(value or ""))
    return text.strip()[:limit]


def _safe_filename(name: str) -> str:
    base = Path(str(name or "clip.bin")).name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._") or "clip.bin"
    return cleaned[:80]


def _as_int_setting(value: Any, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def _as_age_setting(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number) or number <= 0:
        return default
    return number


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off", ""):
            return False
    return default


def empty_status(
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_age_days: float = DEFAULT_MAX_AGE_DAYS,
    sharing_enabled: bool = False,
    directory: Optional[Path] = None,
) -> Dict[str, Any]:
    """Counts for a workspace that has not created its ledger yet."""
    payload: Dict[str, Any] = {
        "incidents": 0,
        "saved_clips": 0,
        "clips": 0,
        "pinned_clips": 0,
        "pinned_incidents": 0,
        "pruned_clips": 0,
        "shared_incidents": 0,
        "share_opted_in": 0,
        "disk_used": 0,
        "disk_used_text": _size_text(0),
        "oldest_kept": None,
        "oldest_kept_iso": None,
        "oldest_incident": None,
        "oldest_incident_iso": None,
        "max_bytes": int(max_bytes),
        "max_mb": round(int(max_bytes) / (1024 * 1024), 6),
        "max_age_days": float(max_age_days),
        "sharing_enabled": bool(sharing_enabled),
        "ledger_dir": str(directory) if directory is not None else "",
        "db_path": str(Path(directory) / LEDGER_DB) if directory is not None else "",
        "media_dir": str(Path(directory) / MEDIA_DIR) if directory is not None else "",
        "limit_note": (
            f"Local clips are capped at {_size_text(int(max_bytes))} and "
            f"{float(max_age_days):g} day(s); pinned incidents keep their clips "
            "until you clear them."
        ),
        "note": LEDGER_NOTE,
    }
    return payload


class EvidenceLedger:
    """SQLite incident store plus local clip files with automatic cycling."""

    def __init__(
        self,
        directory: Path,
        *,
        max_bytes: Optional[int] = None,
        max_age_days: Optional[float] = None,
        sharing_enabled: Optional[bool] = None,
        clock: Optional[Callable[[], float]] = None,
        prune_on_open: bool = True,
    ) -> None:
        self.directory = Path(directory).expanduser().resolve()
        self.db_path = ledger_db_path(self.directory)
        self.media_dir = ledger_media_dir(self.directory)
        ensure_private_dir(self.directory)
        ensure_private_dir(self.media_dir)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        harden_file(self.db_path)
        try:
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            pass
        try:
            self._migrate()
            self._initial_settings()
        except BaseException:
            self._db.close()
            raise
        if (
            max_bytes is not None
            or max_age_days is not None
            or sharing_enabled is not None
        ):
            self.configure(
                max_bytes=max_bytes,
                max_age_days=max_age_days,
                sharing_enabled=sharing_enabled,
                prune_now=False,
            )
        if prune_on_open:
            self.prune()

    # -- schema ------------------------------------------------------------
    def _migrate(self) -> None:
        with self._lock, self._db:
            version = int(self._db.execute("PRAGMA user_version").fetchone()[0] or 0)
            if version > SCHEMA_VERSION:
                raise EvidenceError(
                    "evidence ledger was written by a newer OffGrid "
                    f"(schema {version}, this build supports {SCHEMA_VERSION})"
                )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    created REAL NOT NULL,
                    text TEXT NOT NULL DEFAULT '',
                    share_opt_in INTEGER NOT NULL DEFAULT 0,
                    share_decision TEXT NOT NULL DEFAULT 'not_shared',
                    shared_at REAL NOT NULL DEFAULT 0,
                    shared_to TEXT NOT NULL DEFAULT '',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    pinned_at REAL NOT NULL DEFAULT 0,
                    metadata TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS idx_incidents_created ON incidents(created)"
            )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id INTEGER NOT NULL,
                    original_name TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    created REAL NOT NULL,
                    pruned_at REAL NOT NULL DEFAULT 0,
                    pruned_reason TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY(incident_id) REFERENCES incidents(id)
                )
                """
            )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_created ON media(created, id)"
            )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_incident ON media(incident_id)"
            )
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS share_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id INTEGER NOT NULL,
                    at REAL NOT NULL,
                    destination TEXT NOT NULL DEFAULT '',
                    outcome TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    media_count INTEGER NOT NULL DEFAULT 0,
                    bytes INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS idx_share_log_incident ON share_log(incident_id, at)"
            )
            self._db.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")

    def _initial_settings(self) -> None:
        defaults = {
            "max_bytes": str(DEFAULT_MAX_BYTES),
            "max_age_days": str(DEFAULT_MAX_AGE_DAYS),
            "sharing_enabled": "0",
        }
        with self._lock, self._db:
            for key, value in defaults.items():
                self._db.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (key, value),
                )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- settings ----------------------------------------------------------
    def _get_setting(self, key: str, default: str) -> str:
        with self._lock:
            row = self._db.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return str(row["value"]) if row is not None else default

    def settings(self) -> Dict[str, Any]:
        max_bytes = _as_int_setting(self._get_setting("max_bytes", ""), DEFAULT_MAX_BYTES)
        max_age_days = _as_age_setting(
            self._get_setting("max_age_days", ""), DEFAULT_MAX_AGE_DAYS
        )
        sharing = _as_bool(self._get_setting("sharing_enabled", "0"), False)
        return {
            "max_bytes": max_bytes,
            "max_age_days": max_age_days,
            "sharing_enabled": sharing,
        }

    def configure(
        self,
        *,
        max_bytes: Optional[int] = None,
        max_age_days: Optional[float] = None,
        sharing_enabled: Optional[bool] = None,
        prune_now: bool = True,
    ) -> Dict[str, Any]:
        """Update local limits or the system-wide opt-in share setting."""
        updates: Dict[str, str] = {}
        if max_bytes is not None:
            if isinstance(max_bytes, bool):
                raise EvidenceError("max_bytes must be a positive number of bytes")
            try:
                byte_limit = int(max_bytes)
            except (TypeError, ValueError):
                raise EvidenceError("max_bytes must be a positive number of bytes") from None
            if byte_limit < 1:
                raise EvidenceError("max_bytes must be at least 1")
            updates["max_bytes"] = str(byte_limit)
        if max_age_days is not None:
            if isinstance(max_age_days, bool):
                raise EvidenceError("max_age_days must be a positive number")
            try:
                age_limit = float(max_age_days)
            except (TypeError, ValueError):
                raise EvidenceError("max_age_days must be a positive number") from None
            if not math.isfinite(age_limit) or age_limit <= 0:
                raise EvidenceError("max_age_days must be a positive number")
            updates["max_age_days"] = str(age_limit)
        if sharing_enabled is not None:
            updates["sharing_enabled"] = "1" if bool(sharing_enabled) else "0"
        if updates:
            with self._lock, self._db:
                for key, value in updates.items():
                    self._db.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, value),
                    )
        pruned = self.prune() if prune_now else None
        return {"settings": self.settings(), "pruned": pruned}

    # -- recording ---------------------------------------------------------
    def _require_incident(self, ident: Any) -> sqlite3.Row:
        try:
            number = int(ident)
        except (TypeError, ValueError):
            raise IncidentNotFound(f"no incident with id {ident!r}") from None
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM incidents WHERE id = ?", (number,)
            ).fetchone()
        if row is None:
            raise IncidentNotFound(f"no incident with id {number}")
        return row

    def _copy_media_file(
        self, incident_id: int, source: Path, created: float, next_id: int
    ) -> Dict[str, Any]:
        original = source.expanduser()
        if not original.is_file():
            raise EvidenceError(f"media file does not exist: {source}")
        try:
            size_hint = original.stat().st_size
        except OSError as exc:
            raise EvidenceError(f"cannot read media file {source.name}: {exc}") from None
        if size_hint > MAX_FILE_BYTES:
            raise EvidenceError(
                f"media file {source.name} is larger than {_size_text(MAX_FILE_BYTES)}"
            )
        safe = _safe_filename(original.name)
        stored_name = f"{incident_id:06d}-{next_id:06d}-{safe}"
        dest = self.media_dir / stored_name
        temp = self.media_dir / (stored_name + ".part")
        digest = hashlib.sha256()
        size = 0
        try:
            with original.open("rb") as reader, temp.open("wb") as writer:
                while True:
                    block = reader.read(1 << 20)
                    if not block:
                        break
                    writer.write(block)
                    digest.update(block)
                    size += len(block)
                    if size > MAX_FILE_BYTES:
                        raise EvidenceError(
                            f"media file {source.name} is larger than "
                            f"{_size_text(MAX_FILE_BYTES)}"
                        )
            harden_file(temp)
            os.replace(str(temp), str(dest))
            harden_file(dest)
        except EvidenceError:
            try:
                temp.unlink()
            except OSError:
                pass
            raise
        except OSError as exc:
            try:
                temp.unlink()
            except OSError:
                pass
            raise EvidenceError(f"could not copy media file {source.name}: {exc}") from None
        return {
            "original_name": original.name[:200],
            "stored_path": stored_name,
            "bytes": size,
            "sha256": digest.hexdigest(),
            "created": float(created),
            "dest": dest,
        }

    def record_incident(
        self,
        source: str,
        kind: str,
        severity: str = "info",
        text: str = "",
        *,
        timestamp: Optional[float] = None,
        share_opt_in: bool = False,
        media: Optional[Sequence[Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Record one incident and copy any supplied media into the local store.

        Any feed can call this. The ledger does not capture or analyse media.
        Pruning runs immediately so cycling needs no separate user action.
        """
        clean_source = _clean_label(source, "unknown", MAX_SOURCE)
        clean_kind = _clean_label(kind, "incident", MAX_KIND)
        clean_severity = _clean_label(severity, "info", MAX_SEVERITY).lower()
        clean_text = _clean_text(text)
        created = _clean_timestamp(timestamp, self._clock, "incident timestamp")
        media_paths: List[Path] = []
        for item in media or ():
            path = Path(str(item)).expanduser()
            if not path.is_file():
                raise EvidenceError(f"media file does not exist: {item}")
            media_paths.append(path)
        meta = metadata if isinstance(metadata, dict) else {}
        try:
            meta_blob = json.dumps(meta, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            raise EvidenceError("incident metadata is not JSON-serialisable") from None
        if len(meta_blob) > MAX_METADATA_CHARS:
            raise EvidenceError("incident metadata is too large")
        copied_files: List[Path] = []
        with self._lock:
            try:
                with self._db:
                    cursor = self._db.execute(
                        "INSERT INTO incidents "
                        "(source, kind, severity, created, text, share_opt_in, "
                        "share_decision, metadata) "
                        "VALUES (?, ?, ?, ?, ?, ?, 'not_shared', ?)",
                        (
                            clean_source,
                            clean_kind,
                            clean_severity,
                            created,
                            clean_text,
                            1 if share_opt_in else 0,
                            meta_blob,
                        ),
                    )
                    incident_id = int(cursor.lastrowid)
                    row = self._db.execute(
                        "SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM media"
                    ).fetchone()
                    next_id = int(row["next_id"] or 1)
                    for path in media_paths:
                        info = self._copy_media_file(incident_id, path, created, next_id)
                        copied_files.append(info["dest"])
                        next_id += 1
                        self._db.execute(
                            "INSERT INTO media "
                            "(incident_id, original_name, stored_path, bytes, sha256, created) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (
                                incident_id,
                                info["original_name"],
                                info["stored_path"],
                                info["bytes"],
                                info["sha256"],
                                info["created"],
                            ),
                        )
            except BaseException:
                for path in copied_files:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                raise
            self.prune()
        return self.get_incident(incident_id)

    def add_media(
        self, incident_id: Any, path: Any, *, timestamp: Optional[float] = None
    ) -> Dict[str, Any]:
        """Attach one media file to an existing incident, then cycle if needed."""
        self._require_incident(incident_id)
        source = Path(str(path)).expanduser()
        if not source.is_file():
            raise EvidenceError(f"media file does not exist: {path}")
        number = int(incident_id)
        created = _clean_timestamp(timestamp, self._clock, "media timestamp")
        copied: Optional[Path] = None
        with self._lock:
            try:
                with self._db:
                    row = self._db.execute(
                        "SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM media"
                    ).fetchone()
                    next_id = int(row["next_id"] or 1)
                    info = self._copy_media_file(number, source, created, next_id)
                    copied = info["dest"]
                    self._db.execute(
                        "INSERT INTO media "
                        "(incident_id, original_name, stored_path, bytes, sha256, created) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            number,
                            info["original_name"],
                            info["stored_path"],
                            info["bytes"],
                            info["sha256"],
                            info["created"],
                        ),
                    )
            except BaseException:
                if copied is not None:
                    try:
                        copied.unlink()
                    except OSError:
                        pass
                raise
            self.prune()
        return self.get_incident(number)

    def pin_incident(self, incident_id: Any) -> Dict[str, Any]:
        """Mark an incident so its local clips survive cycling until cleared."""
        self._require_incident(incident_id)
        number = int(incident_id)
        now = float(self._clock())
        with self._lock, self._db:
            self._db.execute(
                "UPDATE incidents SET pinned = 1, pinned_at = ? WHERE id = ?",
                (now, number),
            )
        return self.get_incident(number)

    def clear_pin(self, incident_id: Any) -> Dict[str, Any]:
        """Clear the save mark, then let normal cycling prune the clips if due."""
        self._require_incident(incident_id)
        number = int(incident_id)
        with self._lock, self._db:
            self._db.execute(
                "UPDATE incidents SET pinned = 0, pinned_at = 0 WHERE id = ?",
                (number,),
            )
        self.prune()
        return self.get_incident(number)

    def set_share_opt_in(self, incident_id: Any, allowed: bool = True) -> Dict[str, Any]:
        """Record or clear the per-incident permission to share later."""
        self._require_incident(incident_id)
        number = int(incident_id)
        with self._lock, self._db:
            self._db.execute(
                "UPDATE incidents SET share_opt_in = ? WHERE id = ?",
                (1 if allowed else 0, number),
            )
        return self.get_incident(number)

    # -- cycling -----------------------------------------------------------
    def prune(self) -> Dict[str, Any]:
        """Cycle unpinned clips oldest-first by age and total byte limits."""
        with self._lock:
            settings = self.settings()
            max_bytes = int(settings["max_bytes"])
            max_age_days = float(settings["max_age_days"])
            max_age_seconds = max_age_days * 86400.0
            now = float(self._clock())
            pruned = 0
            freed = 0
            with self._db:
                rows = self._db.execute(
                    "SELECT m.id, m.bytes, m.created, m.stored_path "
                    "FROM media m JOIN incidents i ON i.id = m.incident_id "
                    "WHERE m.pruned_at = 0 AND i.pinned = 0 "
                    "ORDER BY m.created ASC, m.id ASC"
                ).fetchall()
                total = int(
                    self._db.execute(
                        "SELECT COALESCE(SUM(bytes), 0) AS total FROM media "
                        "WHERE pruned_at = 0"
                    ).fetchone()["total"]
                    or 0
                )
                for row in rows:
                    age_expired = (now - float(row["created"])) > max_age_seconds
                    size_over = total > max_bytes
                    if not age_expired and not size_over:
                        break
                    reason = "age_limit" if age_expired else "size_limit"
                    target = self.media_dir / str(row["stored_path"])
                    try:
                        target.unlink()
                    except FileNotFoundError:
                        pass
                    except OSError:
                        # Leave this row active so disk accounting stays truthful.
                        continue
                    self._db.execute(
                        "UPDATE media SET pruned_at = ?, pruned_reason = ? WHERE id = ?",
                        (now, reason, row["id"]),
                    )
                    value = int(row["bytes"] or 0)
                    pruned += 1
                    freed += value
                    total -= value
            return {
                "pruned": pruned,
                "freed_bytes": freed,
                "disk_used": total,
                "max_bytes": max_bytes,
                "max_age_days": max_age_days,
            }

    # -- reading -----------------------------------------------------------
    def _clip_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        stored = str(row["stored_path"] or "")
        return {
            "id": int(row["id"]),
            "incident_id": int(row["incident_id"]),
            "original_name": str(row["original_name"] or ""),
            "stored_path": stored,
            "path": str(self.media_dir / stored) if stored else "",
            "bytes": int(row["bytes"] or 0),
            "sha256": str(row["sha256"] or ""),
            "created": float(row["created"] or 0.0),
            "created_iso": _iso(row["created"]),
            "kept": not bool(row["pruned_at"]),
            "pruned": bool(row["pruned_at"]),
            "pruned_at": float(row["pruned_at"] or 0.0) or None,
            "pruned_at_iso": _iso(row["pruned_at"]),
            "pruned_reason": str(row["pruned_reason"] or ""),
        }

    def incident_detail(self, incident_id: Any) -> Dict[str, Any]:
        row = self._require_incident(incident_id)
        number = int(row["id"])
        with self._lock:
            clips = self._db.execute(
                "SELECT * FROM media WHERE incident_id = ? ORDER BY created ASC, id ASC",
                (number,),
            ).fetchall()
            attempts = self._db.execute(
                "SELECT at, destination, outcome, detail, media_count, bytes "
                "FROM share_log WHERE incident_id = ? ORDER BY at ASC, id ASC",
                (number,),
            ).fetchall()
        clip_dicts = [self._clip_dict(clip) for clip in clips]
        try:
            metadata = json.loads(row["metadata"] or "{}")
        except (TypeError, ValueError):
            metadata = {}
        if not isinstance(metadata, dict):
            metadata = {}
        return {
            "id": number,
            "source": str(row["source"] or ""),
            "kind": str(row["kind"] or ""),
            "severity": str(row["severity"] or "info"),
            "timestamp": float(row["created"] or 0.0),
            "created": float(row["created"] or 0.0),
            "timestamp_iso": _iso(row["created"]),
            "text": str(row["text"] or ""),
            "share_opt_in": bool(row["share_opt_in"]),
            "share_decision": str(row["share_decision"] or "not_shared"),
            "shared": bool(row["shared_at"]),
            "shared_at": float(row["shared_at"] or 0.0) or None,
            "shared_at_iso": _iso(row["shared_at"]),
            "shared_to": str(row["shared_to"] or ""),
            "pinned": bool(row["pinned"]),
            "pinned_at": float(row["pinned_at"] or 0.0) or None,
            "metadata": metadata,
            "clips": clip_dicts,
            "saved_clips": sum(1 for clip in clip_dicts if clip["kept"]),
            "pruned_clips": sum(1 for clip in clip_dicts if clip["pruned"]),
            "bytes_saved": sum(clip["bytes"] for clip in clip_dicts if clip["kept"]),
            "share_attempts": [
                {
                    "at": float(item["at"] or 0.0),
                    "at_iso": _iso(item["at"]),
                    "destination": str(item["destination"] or ""),
                    "outcome": str(item["outcome"] or ""),
                    "detail": str(item["detail"] or ""),
                    "media_count": int(item["media_count"] or 0),
                    "bytes": int(item["bytes"] or 0),
                }
                for item in attempts
            ],
        }

    def get_incident(self, incident_id: Any) -> Dict[str, Any]:
        return self.incident_detail(incident_id)

    def list_incidents(self, limit: int = 100) -> List[Dict[str, Any]]:
        """List incidents newest first. Calls prune first so totals are current."""
        self.prune()
        try:
            count = max(1, min(int(limit), 1000))
        except (TypeError, ValueError):
            count = 100
        with self._lock:
            rows = self._db.execute(
                "SELECT id FROM incidents ORDER BY created DESC, id DESC LIMIT ?",
                (count,),
            ).fetchall()
        return [self.incident_detail(row["id"]) for row in rows]

    def status(self, *, auto_prune: bool = True) -> Dict[str, Any]:
        """Real ledger counts and limits for the home dashboard and JSON."""
        if auto_prune:
            self.prune()
        settings = self.settings()
        with self._lock:
            incidents = int(
                self._db.execute("SELECT COUNT(*) AS c FROM incidents").fetchone()["c"]
                or 0
            )
            saved_clips = int(
                self._db.execute(
                    "SELECT COUNT(*) AS c FROM media WHERE pruned_at = 0"
                ).fetchone()["c"]
                or 0
            )
            pinned_clips = int(
                self._db.execute(
                    "SELECT COUNT(*) AS c FROM media m JOIN incidents i "
                    "ON i.id = m.incident_id WHERE m.pruned_at = 0 AND i.pinned = 1"
                ).fetchone()["c"]
                or 0
            )
            pinned_incidents = int(
                self._db.execute(
                    "SELECT COUNT(*) AS c FROM incidents WHERE pinned = 1"
                ).fetchone()["c"]
                or 0
            )
            pruned_clips = int(
                self._db.execute(
                    "SELECT COUNT(*) AS c FROM media WHERE pruned_at > 0"
                ).fetchone()["c"]
                or 0
            )
            shared_incidents = int(
                self._db.execute(
                    "SELECT COUNT(*) AS c FROM incidents WHERE shared_at > 0"
                ).fetchone()["c"]
                or 0
            )
            share_opted_in = int(
                self._db.execute(
                    "SELECT COUNT(*) AS c FROM incidents WHERE share_opt_in = 1"
                ).fetchone()["c"]
                or 0
            )
            disk_used = int(
                self._db.execute(
                    "SELECT COALESCE(SUM(bytes), 0) AS total FROM media WHERE pruned_at = 0"
                ).fetchone()["total"]
                or 0
            )
            oldest_clip = self._db.execute(
                "SELECT MIN(created) AS oldest FROM media WHERE pruned_at = 0"
            ).fetchone()["oldest"]
            oldest_incident = self._db.execute(
                "SELECT MIN(created) AS oldest FROM incidents"
            ).fetchone()["oldest"]
        payload = empty_status(
            max_bytes=settings["max_bytes"],
            max_age_days=settings["max_age_days"],
            sharing_enabled=settings["sharing_enabled"],
            directory=self.directory,
        )
        payload.update(
            {
                "incidents": incidents,
                "saved_clips": saved_clips,
                "clips": saved_clips,
                "pinned_clips": pinned_clips,
                "pinned_incidents": pinned_incidents,
                "pruned_clips": pruned_clips,
                "shared_incidents": shared_incidents,
                "share_opted_in": share_opted_in,
                "disk_used": disk_used,
                "disk_used_text": _size_text(disk_used),
                "oldest_kept": float(oldest_clip) if oldest_clip is not None else None,
                "oldest_kept_iso": _iso(oldest_clip),
                "oldest_incident": (
                    float(oldest_incident) if oldest_incident is not None else None
                ),
                "oldest_incident_iso": _iso(oldest_incident),
            }
        )
        return payload

    # -- sharing -----------------------------------------------------------
    def _log_share(
        self,
        incident_id: int,
        outcome: str,
        destination: str,
        detail: str = "",
        media_count: int = 0,
        total_bytes: int = 0,
        at: Optional[float] = None,
    ) -> None:
        now = float(self._clock()) if at is None else float(at)
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO share_log "
                "(incident_id, at, destination, outcome, detail, media_count, bytes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    incident_id,
                    now,
                    destination[:400],
                    outcome[:40],
                    detail[:400],
                    int(media_count),
                    int(total_bytes),
                ),
            )

    def share_incident(self, incident_id: Any, destination: Any) -> Dict[str, Any]:
        """Copy an incident manifest and available clips outside the ledger.

        Refused unless the system opt-in sharing setting is on and the incident
        is marked okay to share. A refusal is logged. A success replaces any
        earlier OffGrid export for that incident, writes owner-only files, and
        records the decision, time and destination on the incident.
        """
        detail = self.incident_detail(incident_id)
        number = int(detail["id"])
        settings = self.settings()
        destination_text = str(destination or "").strip()
        if not settings["sharing_enabled"]:
            reason = "opt-in sharing is off for this system; enable it first"
            self._log_share(number, "refused", destination_text[:400], reason)
            raise SharingRefused(reason)
        if not detail["share_opt_in"]:
            reason = (
                f"incident #{number} is not marked okay to share; record it with "
                "--share-opt-in or add --share-opt-in to the share command"
            )
            self._log_share(number, "refused", destination_text[:400], reason)
            raise SharingRefused(reason)
        if not destination_text:
            reason = "a destination outside the ledger is required to share"
            self._log_share(number, "refused", "", reason)
            raise EvidenceError(reason)
        export_root = Path(destination_text).expanduser().resolve()
        try:
            export_root.relative_to(self.directory)
        except ValueError:
            pass
        else:
            reason = "share destination must be outside the local ledger directory"
            self._log_share(number, "refused", str(export_root), reason)
            raise SharingRefused(reason)
        if export_root.exists() and not export_root.is_dir():
            reason = "share destination must be a directory, not a file"
            self._log_share(number, "failed", str(export_root), reason)
            raise EvidenceError(reason)
        export_dir = export_root / f"incident-{number:06d}"
        if export_dir.is_symlink():
            reason = "share destination incident path must not be a symlink"
            self._log_share(number, "refused", str(export_root), reason)
            raise SharingRefused(reason)
        if export_dir.exists():
            if not export_dir.is_dir():
                reason = "share destination incident path exists and is not a directory"
                self._log_share(number, "refused", str(export_root), reason)
                raise SharingRefused(reason)
            owned = False
            try:
                previous = json.loads(
                    (export_dir / "incident.json").read_text(encoding="utf-8")
                )
            except (OSError, ValueError):
                previous = None
            if (
                isinstance(previous, dict)
                and previous.get("kind") == "offgrid-incident-share"
            ):
                owned = True
            if not owned and any(export_dir.iterdir()):
                reason = (
                    "destination folder already exists and is not an OffGrid "
                    "share export; choose another destination"
                )
                self._log_share(number, "refused", str(export_root), reason)
                raise SharingRefused(reason)
        now = float(self._clock())
        manifest_path = export_dir / "incident.json"
        clips_manifest: List[Dict[str, Any]] = []
        copied = 0
        copied_bytes = 0
        temp_dir: Optional[Path] = None
        try:
            export_root.mkdir(parents=True, mode=0o700, exist_ok=True)
            temp_dir = Path(
                tempfile.mkdtemp(
                    prefix=f".incident-{number:06d}-", suffix=".tmp", dir=str(export_root)
                )
            )
            for clip in detail["clips"]:
                entry = {
                    "id": clip["id"],
                    "original_name": clip["original_name"],
                    "bytes": clip["bytes"],
                    "sha256": clip["sha256"],
                    "created": clip["created"],
                    "created_iso": clip["created_iso"],
                    "kept": clip["kept"],
                    "pruned": clip["pruned"],
                    "pruned_reason": clip["pruned_reason"],
                    "exported_file": "",
                }
                if clip["kept"]:
                    source = Path(clip["path"])
                    if source.is_file():
                        target = temp_dir / (
                            f"clip-{int(clip['id']):06d}-"
                            f"{_safe_filename(clip['original_name'])}"
                        )
                        shutil.copyfile(source, target)
                        harden_file(target)
                        entry["exported_file"] = target.name
                        copied += 1
                        copied_bytes += int(clip["bytes"])
                    else:
                        entry["note"] = "clip row is active but its local file is missing"
                clips_manifest.append(entry)
            manifest = {
                "kind": "offgrid-incident-share",
                "version": 1,
                "shared_at": now,
                "shared_at_iso": _iso(now),
                "destination": str(export_root),
                "share_opt_in": True,
                "incident": {
                    "id": detail["id"],
                    "source": detail["source"],
                    "kind": detail["kind"],
                    "severity": detail["severity"],
                    "timestamp": detail["timestamp"],
                    "timestamp_iso": detail["timestamp_iso"],
                    "text": detail["text"],
                    "metadata": detail["metadata"],
                },
                "clips": clips_manifest,
                "notice": (
                    "Shared by explicit operator action after opt-in sharing was "
                    "enabled for this OffGrid system."
                ),
            }
            write_private_text(
                temp_dir / "incident.json",
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            )
            if export_dir.exists():
                shutil.rmtree(export_dir)
            os.replace(str(temp_dir), str(export_dir))
            temp_dir = None
        except OSError as exc:
            if temp_dir is not None:
                shutil.rmtree(temp_dir, ignore_errors=True)
            reason = f"could not write share export: {exc}"
            self._log_share(number, "failed", str(export_root), reason)
            raise EvidenceError(reason) from None
        with self._lock, self._db:
            self._db.execute(
                "UPDATE incidents SET share_decision = 'shared', "
                "shared_at = ?, shared_to = ? WHERE id = ?",
                (now, str(export_root)[:400], number),
            )
        self._log_share(
            number,
            "shared",
            str(export_root),
            f"{copied} clip(s) copied",
            copied,
            copied_bytes,
            at=now,
        )
        return {
            "shared": True,
            "incident": self.get_incident(number),
            "export_dir": str(export_dir),
            "manifest": str(manifest_path),
            "clips_shared": copied,
            "bytes_shared": copied_bytes,
        }

    def share_attempts(self, incident_id: Optional[Any] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if incident_id is None:
                rows = self._db.execute(
                    "SELECT * FROM share_log ORDER BY at ASC, id ASC"
                ).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM share_log WHERE incident_id = ? ORDER BY at ASC, id ASC",
                    (int(incident_id),),
                ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "incident_id": int(row["incident_id"]),
                "at": float(row["at"] or 0.0),
                "at_iso": _iso(row["at"]),
                "destination": str(row["destination"] or ""),
                "outcome": str(row["outcome"] or ""),
                "detail": str(row["detail"] or ""),
                "media_count": int(row["media_count"] or 0),
                "bytes": int(row["bytes"] or 0),
            }
            for row in rows
        ]
