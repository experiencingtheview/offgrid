"""Backup reminder schedule and rotation for the Command Center.

The schedule stores a destination folder, interval and keep-last count.  A
backup password is never stored, so each due backup is run with a password
from the page.  Rotation only removes older files that match the schedule's own
``offgrid-backup-*.ocb`` naming pattern.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .command_backup import restore_drill, verify_backup
from .path_safety import is_link_like
from .private import ensure_private_dir
from .private_state import (
    iso_stamp,
    parse_iso_stamp,
    read_private_json,
    write_private_json,
)

SCHEDULE_FILENAME = "backup-schedule.json"
DEFAULT_INTERVAL_DAYS = 7
DEFAULT_KEEP_LAST = 3
MAX_INTERVAL_DAYS = 365
MAX_KEEP_LAST = 50
VERIFY_STALE_DAYS = 30
MAX_VERIFICATIONS = 40
MAX_DRILL_CHECKS = 20
MAX_DRILL_ERRORS = 10
MAX_DRILL_TEXT = 300
_NAME_RE = re.compile(r"^offgrid-backup-(\d{8}-\d{6})(?:-(\d+))?\.ocb$")
_DATE_FORMAT = "%Y%m%d-%H%M%S"


class ScheduleError(ValueError):
    """A backup schedule setting or run request was not valid."""


def _iso(seconds: float) -> str:
    return iso_stamp(seconds)


def _bounded_int(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ScheduleError(f"{label} must be a whole number")
    if value < minimum or value > maximum:
        raise ScheduleError(f"{label} must be between {minimum} and {maximum}")
    return value


def _safe_backup_name(name: Any) -> str:
    if not isinstance(name, str) or len(name) > 200 or not _NAME_RE.fullmatch(name):
        return ""
    return name


def _clean_verifications(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    rows: List[Tuple[float, str, str]] = []
    for name, stamp in raw.items():
        clean = _safe_backup_name(name)
        if not clean or not isinstance(stamp, str):
            continue
        seconds = parse_iso_stamp(stamp)
        if seconds is None:
            continue
        rows.append((seconds, clean, stamp[:40]))
    rows.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return {name: stamp for _, name, stamp in rows[:MAX_VERIFICATIONS]}


def _clean_drill_text(value: Any, limit: int = MAX_DRILL_TEXT) -> str:
    text = " ".join(str(value or "").split())
    return text[: max(1, int(limit))]


def _clean_last_drill(raw: Any) -> Dict[str, Any]:
    """Return a bounded, secret-free copy of the latest drill summary."""
    if not isinstance(raw, Mapping) or not raw:
        return {}
    files = raw.get("files", 0)
    total = raw.get("bytes", 0)
    if isinstance(files, bool) or not isinstance(files, int) or files < 0:
        files = 0
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        total = 0
    stamp = raw.get("at")
    clean_stamp = ""
    if isinstance(stamp, str) and parse_iso_stamp(stamp) is not None:
        clean_stamp = stamp[:40]
    backup_name = _safe_backup_name(raw.get("backup_name"))
    checks: Dict[str, Dict[str, Any]] = {}
    raw_checks = raw.get("checks")
    if isinstance(raw_checks, Mapping):
        names = sorted(raw_checks, key=lambda item: str(item))[:MAX_DRILL_CHECKS]
        for name in names:
            item = raw_checks.get(name)
            if isinstance(item, Mapping):
                checks[str(name)[:60]] = {
                    "ok": bool(item.get("ok")),
                    "detail": _clean_drill_text(item.get("detail")),
                }
            else:
                checks[str(name)[:60]] = {
                    "ok": bool(item),
                    "detail": "",
                }
    errors: List[str] = []
    raw_errors = raw.get("errors")
    if isinstance(raw_errors, str):
        raw_errors = [raw_errors]
    if isinstance(raw_errors, (list, tuple)):
        for item in list(raw_errors)[:MAX_DRILL_ERRORS]:
            text = _clean_drill_text(item)
            if text:
                errors.append(text)
    return {
        "ok": raw.get("ok") is True,
        "at": clean_stamp,
        "backup_name": backup_name,
        "files": files,
        "bytes": total,
        "errors": errors,
        "checks": checks,
    }


def _scrub_secret(text: Any, secret: str) -> str:
    value = str(text or "")
    if secret:
        value = value.replace(secret, "***")
    return _clean_drill_text(value)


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

    def _read(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, self.path)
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
            "drill": bool(raw.get("drill")),
            "last_backup_at": str(raw.get("last_backup_at") or "")[:40],
            "last_backup_path": str(raw.get("last_backup_path") or "")[:1000],
            "verifications": _clean_verifications(raw.get("verifications")),
            "last_drill": _clean_last_drill(raw.get("last_drill")),
            "updated_at": str(raw.get("updated_at") or "")[:40],
        }

    def _write(self, config: Dict[str, Any]) -> None:
        payload = {
            "version": 1,
            "enabled": bool(config.get("enabled")),
            "folder": str(config.get("folder") or "")[:1000],
            "interval_days": int(config.get("interval_days") or DEFAULT_INTERVAL_DAYS),
            "keep_last": int(config.get("keep_last") or DEFAULT_KEEP_LAST),
            "drill": bool(config.get("drill")),
            "last_backup_at": str(config.get("last_backup_at") or "")[:40],
            "last_backup_path": str(config.get("last_backup_path") or "")[:1000],
            "verifications": _clean_verifications(config.get("verifications")),
            "last_drill": _clean_last_drill(config.get("last_drill")),
            "updated_at": str(config.get("updated_at") or "")[:40],
        }
        write_private_json(
            self.root,
            self.path,
            payload,
            error_cls=ScheduleError,
            invalid_message="the backup schedule file must be a regular local file",
            failure_prefix="the backup schedule could not be saved",
        )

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
        folder = Path(folder_text).expanduser() if folder_text else None
        backups = self._backups(folder) if folder is not None else []
        now = self._now()
        verifications = _clean_verifications(config.get("verifications"))
        verification_keys: Dict[str, str] = {}
        for key, value in verifications.items():
            verification_keys.setdefault(os.path.normcase(key), value)
        for row in backups:
            name = str(row.get("name") or "")
            stamp = verifications.get(name) or verification_keys.get(
                os.path.normcase(name), ""
            )
            verified_seconds = parse_iso_stamp(stamp)
            row["verified_at"] = stamp
            row["verification_age_days"] = (
                max(0, int((now - verified_seconds) // 86400))
                if verified_seconds is not None
                else None
            )
            row["verification_stale"] = bool(
                not stamp
                or (
                    row["verification_age_days"] is not None
                    and int(row["verification_age_days"]) >= VERIFY_STALE_DAYS
                )
            )
        latest = backups[0] if backups else None
        latest_verified = str(latest.get("verified_at") or "") if latest else ""
        latest_age = latest.get("verification_age_days") if latest else None
        verification_warning = ""
        verification_stale = False
        if latest is not None:
            if not latest_verified:
                verification_warning = (
                    "The newest backup has not been verified yet. Verify a backup."
                )
                verification_stale = True
            elif isinstance(latest_age, int) and latest_age >= VERIFY_STALE_DAYS:
                verification_warning = (
                    f"Last backup verification was {latest_age} days ago. "
                    "Verify a backup again."
                )
                verification_stale = True
        interval = int(config.get("interval_days") or DEFAULT_INTERVAL_DAYS)
        last_at = str(config.get("last_backup_at") or "")
        last_seconds = parse_iso_stamp(last_at)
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
        last_drill = config.get("last_drill") if isinstance(config.get("last_drill"), Mapping) else {}
        return {
            "ok": True,
            "enabled": bool(config.get("enabled")),
            "folder": folder_text,
            "interval_days": interval,
            "keep_last": int(config.get("keep_last") or DEFAULT_KEEP_LAST),
            "drill": bool(config.get("drill")),
            "last_drill_at": str(last_drill.get("at") or "") if last_drill else "",
            "last_drill_ok": bool(last_drill.get("ok")) if last_drill else None,
            "last_drill_name": str(last_drill.get("backup_name") or "") if last_drill else "",
            "last_drill": dict(last_drill) if last_drill else {},
            "last_backup_at": last_at,
            "last_backup_name": Path(config.get("last_backup_path") or "").name,
            "last_verified_at": latest_verified,
            "last_verified_name": str(latest.get("name") or "") if latest_verified and latest else "",
            "verification_age_days": latest_age,
            "verification_stale": bool(latest is not None and verification_stale),
            "verification_warning": verification_warning,
            "verify_after_days": VERIFY_STALE_DAYS,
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
        allowed = {"enabled", "folder", "interval_days", "keep_last", "drill"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise ScheduleError("unknown backup schedule field: " + ", ".join(unknown))
        current = self._read()
        enabled = body.get("enabled", current.get("enabled", False))
        if not isinstance(enabled, bool):
            raise ScheduleError("enabled must be true or false")
        drill = body.get("drill", current.get("drill", False))
        if not isinstance(drill, bool):
            raise ScheduleError("drill must be true or false")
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
            "drill": drill,
            "last_backup_at": current.get("last_backup_at", "") if same_folder else "",
            "last_backup_path": current.get("last_backup_path", "") if same_folder else "",
            "verifications": current.get("verifications", {}) if same_folder else {},
            "last_drill": current.get("last_drill", {}) if same_folder else {},
            "updated_at": _iso(self._now()),
        }
        self._write(config)
        return self.status()

    def rotate(self, folder: Optional[Path] = None, keep_last: Optional[int] = None) -> Dict[str, Any]:
        config = self._read()
        target = folder
        if target is None:
            raw = str(config.get("folder") or "")
            target = Path(raw).expanduser() if raw else None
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

    def note_backup(self, created: Path, verified: bool = False) -> Dict[str, Any]:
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
        stamp = _iso(self._now())
        config["last_backup_at"] = stamp
        config["last_backup_path"] = str(created)
        if verified:
            verifications = _clean_verifications(config.get("verifications"))
            try:
                resolved_created = created.resolve()
            except OSError:
                resolved_created = created
            name = _safe_backup_name(resolved_created.name)
            if name:
                verifications[name] = stamp
            config["verifications"] = verifications
        config["updated_at"] = stamp
        self._write(config)
        return config

    def note_verification(self, backup: Path) -> Dict[str, Any]:
        """Record that a backup in the scheduled folder passed verification."""
        backup = Path(backup).expanduser()
        config = self._read()
        folder = config.get("folder") or ""
        if not folder:
            return config
        resolved = backup
        try:
            target = Path(folder).expanduser()
            resolved = backup.resolve()
            same = os.path.normcase(str(resolved.parent)) == os.path.normcase(
                str(target.resolve())
            )
        except OSError:
            same = False
        if not same:
            return config
        name = _safe_backup_name(resolved.name)
        if not name:
            return config
        stamp = _iso(self._now())
        verifications = _clean_verifications(config.get("verifications"))
        verifications[name] = stamp
        config["verifications"] = verifications
        config["updated_at"] = stamp
        self._write(config)
        return config

    def _note_drill(
        self,
        created: Path,
        report: Mapping[str, Any],
        passphrase: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Store the latest restore drill result without any passphrase text."""
        config = self._read()
        if not config:
            return {}
        stamp = _iso(self._now())
        candidate = dict(report) if isinstance(report, Mapping) else {}
        candidate["at"] = stamp
        candidate["backup_name"] = Path(created).name
        cleaned = _clean_last_drill(candidate)
        if passphrase:
            cleaned["errors"] = [
                _scrub_secret(item, passphrase) for item in cleaned.get("errors") or []
            ]
            cleaned["checks"] = {
                name: {
                    "ok": bool(item.get("ok")),
                    "detail": _scrub_secret(item.get("detail"), passphrase),
                }
                for name, item in (cleaned.get("checks") or {}).items()
            }
        config["last_drill"] = cleaned
        config["updated_at"] = stamp
        self._write(config)
        return cleaned

    def _discard_backup(self, folder: Path, created: Path) -> bool:
        """Remove a new scheduled backup that failed verification or its drill."""
        try:
            if is_link_like(created) or not created.is_file():
                return False
            if os.path.normcase(str(created.parent.resolve())) != os.path.normcase(
                str(folder.resolve())
            ):
                return False
            if not _NAME_RE.match(created.name):
                return False
            created.unlink()
            return True
        except OSError:
            return False

    def run(
        self,
        passphrase: Any,
        creator: Callable[..., Path],
        verifier: Optional[Callable[..., Any]] = None,
        driller: Optional[Callable[..., Any]] = None,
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
        active_verifier = verify_backup if verifier is None else verifier
        verification: Dict[str, Any] = {}
        try:
            checked = active_verifier(created, passphrase)
        except Exception as exc:  # noqa: BLE001 - a failed check removes the new file
            self._discard_backup(folder, created)
            raise ScheduleError(
                "the scheduled backup could not be verified: "
                + (str(exc) or "verification failed")
            ) from None
        verified_ok = checked is True or (
            isinstance(checked, Mapping)
            and checked.get("ok") is True
            and checked.get("verified") is True
        )
        if not verified_ok:
            self._discard_backup(folder, created)
            raise ScheduleError("the scheduled backup could not be verified")
        if isinstance(checked, Mapping):
            verification = {
                str(key): checked.get(key)
                for key in (
                    "ok",
                    "verified",
                    "files",
                    "bytes",
                    "created_at",
                    "schema",
                    "manifest_digest",
                    "message",
                )
                if key in checked
            }
        else:
            verification = {"ok": True, "verified": True}
        drill_summary: Optional[Dict[str, Any]] = None
        if config.get("drill"):
            active_driller = restore_drill if driller is None else driller
            try:
                raw_drill = active_driller(
                    created,
                    passphrase,
                    workspace_root=self.root,
                    keep=False,
                )
            except Exception as exc:  # noqa: BLE001 - any drill failure blocks the run
                message = _scrub_secret(exc, passphrase) or "restore drill failed"
                self._discard_backup(folder, created)
                self._note_drill(
                    created,
                    {"ok": False, "errors": [message]},
                    passphrase,
                )
                raise ScheduleError(
                    "the scheduled backup failed the restore drill: " + message
                ) from None
            if raw_drill is True:
                drill_data: Mapping[str, Any] = {"ok": True}
                drill_ok = True
            elif isinstance(raw_drill, Mapping):
                drill_data = raw_drill
                drill_ok = raw_drill.get("ok") is True
            else:
                drill_data = {
                    "ok": False,
                    "errors": ["the restore drill did not return a report"],
                }
                drill_ok = False
            if not drill_ok and not drill_data.get("errors"):
                drill_data = dict(drill_data)
                drill_data["errors"] = ["the restore drill failed"]
            if not drill_ok:
                # Remove the new backup before saving the failed summary, so a
                # schedule write error cannot leave an untested backup behind.
                self._discard_backup(folder, created)
            drill_summary = self._note_drill(created, drill_data, passphrase)
            if not drill_ok:
                errors = drill_summary.get("errors") or []
                message = "the scheduled backup failed the restore drill"
                if errors:
                    message += ": " + str(errors[0])
                raise ScheduleError(message)
        self.note_backup(created, verified=True)
        rotation = self.rotate(folder, int(config.get("keep_last") or DEFAULT_KEEP_LAST))
        try:
            size = created.stat().st_size
        except OSError:
            size = 0
        result: Dict[str, Any] = {
            "ok": True,
            "path": str(created),
            "bytes": int(size),
            "rotation": rotation,
            "schedule": self.status(),
            "drill": drill_summary,
        }
        result["verification"] = verification
        return result


__all__ = [
    "BackupSchedule",
    "ScheduleError",
    "DEFAULT_INTERVAL_DAYS",
    "DEFAULT_KEEP_LAST",
]
