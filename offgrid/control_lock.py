"""Optional password lock for private notes and chats.

When locked, protected files are encrypted in place with the existing
authenticated ChaCha20-Poly1305-style container from :mod:`command_backup`.
Only a salted PBKDF2 verifier is stored, never the password.  A forgotten
password cannot be recovered.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .command_backup import BackupError, decrypt_bytes, encrypt_bytes
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file
from .private_state import (
    iso_stamp,
    read_private_json,
    safe_state_path,
    write_private_json,
)

LOCK_FILENAME = "private-lock.json"
LOCK_MAGIC = b"OFFGRID-LOCK-1\n"
MIN_PASSWORD_CHARS = 8
MAX_PASSWORD_CHARS = 400
PBKDF2_ITERATIONS = 120_000
DEFAULT_IDLE_MINUTES = 15
MAX_IDLE_MINUTES = 240
LOCK_REASONS = ("manual", "idle", "page_close", "restart")
DEFAULT_LOCK_REASON = "manual"
NO_RECOVERY_WARNING = (
    "There is no password recovery. If you forget this password, OffGrid "
    "cannot unlock your private notes and chats."
)
PROTECTED_STATE_FILES = (
    "chat_history.json",
    "note-drafts.json",
    "note-undo.json",
    "trash.json",
    "backup_meta.json",
    "backup-schedule.json",
    "field-packet-presets.json",
)


def workspace_is_locked(root: Any) -> bool:
    """Read the saved workspace lock state without changing any files.

    CLI tools use this read-only check. It never creates a lock file and it
    never marks an unlocked session as locked. A malformed, unreadable, or
    linked lock state is treated as locked so a broken lock file fails closed.
    """
    base = Path(root).expanduser()
    lock_path = base / ".offgrid" / "command-center" / LOCK_FILENAME
    if not safe_state_path(base, lock_path):
        return True
    if not lock_path.exists():
        return False
    if not lock_path.is_file():
        return True
    raw = read_private_json(base, lock_path)
    if not isinstance(raw, dict):
        return True
    enabled = raw.get("enabled")
    locked = raw.get("locked")
    if locked is False and enabled in (True, False):
        return False
    if enabled is True and locked is True:
        return True
    # Any other combination is inconsistent or malformed; refuse to write.
    return True


class LockError(ValueError):
    """A private lock action failed or was refused."""


class PrivateLock:
    """Password gate plus at-rest encryption for private note and chat files."""

    def __init__(
        self,
        root: Path,
        *,
        library_root: Optional[Path] = None,
        clock: Any = None,
        on_lock: Optional[Callable[[], None]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.library_root = Path(library_root).expanduser() if library_root else None
        self.clock = clock or time.time
        self.path = self.root / ".offgrid" / "command-center" / LOCK_FILENAME
        self._lock = threading.RLock()
        self._on_lock = on_lock if callable(on_lock) else None
        self._passphrase: Optional[str] = None
        self._last_activity = self._now()
        self._session_locked = False
        try:
            config = self._read_config()
        except Exception:  # noqa: BLE001 - a bad lock file must not break startup
            config = {}
        if config.get("enabled") and not config.get("locked"):
            # A new app session cannot hold the old password in memory. Mark the
            # session locked so the user must unlock once before private data is
            # readable, then idle and page-close locking can work again.
            self._session_locked = True
            try:
                updated = dict(config)
                updated["locked"] = True
                stamp = self._timestamp()
                updated["last_locked_at"] = stamp
                updated["last_lock_reason"] = "restart"
                updated["updated_at"] = stamp
                self._write_config(updated)
            except LockError:
                pass

    def _now(self) -> float:
        try:
            value = float(self.clock())
            if value == value:
                return value
        except Exception:  # noqa: BLE001
            pass
        return time.time()

    def _timestamp(self) -> str:
        return iso_stamp(self._now())

    @staticmethod
    def _malformed_config(updated_at: Any = "") -> Dict[str, Any]:
        """Return a fail-closed lock state for a malformed lock file."""
        return {
            "version": 1,
            "enabled": True,
            "locked": True,
            "salt": "",
            "verifier": "",
            "iterations": PBKDF2_ITERATIONS,
            "idle_minutes": DEFAULT_IDLE_MINUTES,
            "lock_on_close": True,
            "last_locked_at": "",
            "last_lock_reason": "",
            "updated_at": str(updated_at or "")[:40],
        }

    def _read_config(self) -> Dict[str, Any]:
        if not safe_state_path(self.root, self.path):
            return self._malformed_config()
        if not self.path.exists():
            return {}
        if not self.path.is_file():
            return self._malformed_config()
        raw = read_private_json(self.root, self.path)
        if not isinstance(raw, dict):
            return self._malformed_config()
        enabled = raw.get("enabled")
        locked = raw.get("locked")
        if not isinstance(enabled, bool) or not isinstance(locked, bool):
            # A malformed lock file must not fail open. Keep the state locked
            # until the user repairs or replaces the file.
            return self._malformed_config(raw.get("updated_at"))
        idle = raw.get("idle_minutes", DEFAULT_IDLE_MINUTES)
        if isinstance(idle, bool) or not isinstance(idle, int):
            idle = DEFAULT_IDLE_MINUTES
        iterations = raw.get("iterations", PBKDF2_ITERATIONS)
        if (
            isinstance(iterations, bool)
            or not isinstance(iterations, int)
            or iterations < 1
            or iterations > 10_000_000
        ):
            iterations = PBKDF2_ITERATIONS
        last_reason = raw.get("last_lock_reason")
        if last_reason not in LOCK_REASONS:
            last_reason = ""
        last_locked = raw.get("last_locked_at")
        if not isinstance(last_locked, str):
            last_locked = ""
        return {
            "version": 1,
            "enabled": enabled,
            "locked": locked,
            "salt": str(raw.get("salt") or ""),
            "verifier": str(raw.get("verifier") or ""),
            "iterations": iterations,
            "idle_minutes": max(1, min(MAX_IDLE_MINUTES, idle)),
            "lock_on_close": bool(raw.get("lock_on_close", True)),
            "last_locked_at": last_locked[:40],
            "last_lock_reason": str(last_reason or ""),
            "updated_at": str(raw.get("updated_at") or "")[:40],
        }

    def _write_config(self, config: Mapping[str, Any]) -> None:
        payload = dict(config)
        payload["version"] = 1
        write_private_json(
            self.root,
            self.path,
            payload,
            error_cls=LockError,
            invalid_message="the private lock file must be a regular local file",
            failure_prefix="the private lock could not be saved",
        )

    @staticmethod
    def _hash(password: str, salt: bytes, iterations: int) -> bytes:
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(iterations), dklen=32
        )

    def _verify(self, config: Mapping[str, Any], password: Any) -> bool:
        if not isinstance(password, str) or not password:
            return False
        try:
            salt = bytes.fromhex(str(config.get("salt") or ""))
            expected = bytes.fromhex(str(config.get("verifier") or ""))
            iterations = int(config.get("iterations") or PBKDF2_ITERATIONS)
        except (ValueError, TypeError, OverflowError):
            return False
        if not salt or not expected:
            return False
        actual = self._hash(password, salt, iterations)
        return hmac.compare_digest(actual, expected)

    def _protected_files(self) -> List[Path]:
        state = self.root / ".offgrid" / "command-center"
        files: List[Path] = []
        for name in PROTECTED_STATE_FILES:
            candidate = state / name
            try:
                if is_link_like(candidate) or not candidate.is_file():
                    continue
            except OSError:
                continue
            files.append(candidate)
        library_root = self.library_root or self.root / "offgrid-library"
        index_path = library_root / "index.json"
        try:
            if not is_link_like(index_path) and index_path.is_file():
                files.append(index_path)
        except OSError:
            pass
        notes_dir = library_root / "notes"
        try:
            if notes_dir.is_dir() and not is_link_like(notes_dir):
                for child in sorted(notes_dir.iterdir(), key=lambda item: item.name):
                    if child.suffix.lower() != ".md" or child.name.startswith("."):
                        continue
                    if is_link_like(child) or not child.is_file():
                        continue
                    files.append(child)
        except OSError:
            pass
        return files

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        parent = path.parent
        ensure_private_dir(parent)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".locktmp", dir=str(parent)
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            harden_file(temporary)
            os.replace(temporary, path)
            harden_file(path)
        except OSError:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    def _encrypt_files(self, password: str) -> None:
        changed: List[tuple] = []
        try:
            for path in self._protected_files():
                try:
                    if is_link_like(path) or not path.is_file():
                        continue
                    raw = path.read_bytes()
                    if raw.startswith(LOCK_MAGIC):
                        continue
                    sealed = LOCK_MAGIC + encrypt_bytes(raw, password)
                    self._atomic_write(path, sealed)
                    changed.append((path, raw))
                except (OSError, BackupError) as exc:
                    raise LockError(
                        f"could not lock {path.name}: {exc}"
                    ) from None
        except LockError:
            for path, raw in reversed(changed):
                try:
                    self._atomic_write(path, raw)
                except (OSError, LockError):
                    pass
            raise

    def _decrypt_files(self, password: str) -> None:
        changed: List[tuple] = []
        try:
            for path in self._protected_files():
                try:
                    if is_link_like(path) or not path.is_file():
                        continue
                    raw = path.read_bytes()
                    if not raw.startswith(LOCK_MAGIC):
                        continue
                    plain = decrypt_bytes(raw[len(LOCK_MAGIC) :], password)
                    self._atomic_write(path, plain)
                    changed.append((path, raw))
                except (OSError, BackupError) as exc:
                    raise LockError(
                        "the password is wrong, or a locked file is damaged: " + str(exc)
                    ) from None
        except LockError:
            for path, raw in reversed(changed):
                try:
                    self._atomic_write(path, raw)
                except (OSError, LockError):
                    pass
            raise

    def guard(self) -> Any:
        """Return the reentrant lock that serializes private writes and locking."""
        return self._lock

    def status(self) -> Dict[str, Any]:
        config = self._read_config()
        enabled = bool(config.get("enabled"))
        locked = bool(enabled and (config.get("locked") or self._session_locked))
        return {
            "ok": True,
            "enabled": enabled,
            "locked": locked,
            "idle_minutes": int(config.get("idle_minutes") or DEFAULT_IDLE_MINUTES),
            "lock_on_close": bool(config.get("lock_on_close", True)),
            "last_locked_at": str(config.get("last_locked_at") or ""),
            "last_lock_reason": str(config.get("last_lock_reason") or ""),
            "updated_at": str(config.get("updated_at") or ""),
            "warning": NO_RECOVERY_WARNING,
            "method": "password" if enabled else "",
        }

    def is_locked(self) -> bool:
        config = self._read_config()
        return bool(config.get("enabled") and (config.get("locked") or self._session_locked))

    def touch(self) -> None:
        config = self._read_config()
        if config.get("enabled") and not config.get("locked") and not self._session_locked:
            self._last_activity = self._now()

    def maybe_auto_lock(self) -> bool:
        with self._lock:
            config = self._read_config()
            if (
                not config.get("enabled")
                or config.get("locked")
                or self._session_locked
            ):
                return False
            idle = int(config.get("idle_minutes") or 0)
            if idle <= 0:
                return False
            if self._now() - self._last_activity < idle * 60:
                return False
            if not self._passphrase:
                return False
            try:
                self.lock(reason="idle")
                return True
            except LockError:
                return False

    def setup(
        self,
        password: Any,
        *,
        confirm_password: Any = None,
        idle_minutes: Any = DEFAULT_IDLE_MINUTES,
        lock_on_close: Any = True,
        current_password: Any = "",
    ) -> Dict[str, Any]:
        with self._lock:
            config = self._read_config()
            if config.get("enabled") and (
                config.get("locked") or self._session_locked
            ):
                raise LockError("unlock private notes and chats before changing the password")
            if not isinstance(password, str) or len(password) < MIN_PASSWORD_CHARS:
                raise LockError(
                    f"use a password of at least {MIN_PASSWORD_CHARS} characters"
                )
            if len(password) > MAX_PASSWORD_CHARS:
                raise LockError("the password is too long")
            if confirm_password is not None and password != confirm_password:
                raise LockError("the two passwords do not match")
            if config.get("enabled"):
                if not self._verify(config, current_password):
                    raise LockError("the current lock password is not correct")
            if isinstance(idle_minutes, bool) or not isinstance(idle_minutes, int):
                raise LockError("idle_minutes must be a whole number")
            if idle_minutes < 1 or idle_minutes > MAX_IDLE_MINUTES:
                raise LockError(
                    f"idle_minutes must be between 1 and {MAX_IDLE_MINUTES}"
                )
            if not isinstance(lock_on_close, bool):
                raise LockError("lock_on_close must be true or false")
            salt = secrets.token_bytes(16)
            verifier = self._hash(password, salt, PBKDF2_ITERATIONS)
            updated = {
                **config,
                "enabled": True,
                "locked": False,
                "salt": salt.hex(),
                "verifier": verifier.hex(),
                "iterations": PBKDF2_ITERATIONS,
                "idle_minutes": idle_minutes,
                "lock_on_close": lock_on_close,
                "last_locked_at": str(config.get("last_locked_at") or "")
                if config.get("enabled")
                else "",
                "last_lock_reason": str(config.get("last_lock_reason") or "")
                if config.get("enabled")
                else "",
                "updated_at": self._timestamp(),
            }
            self._write_config(updated)
            self._session_locked = False
            self._passphrase = password
            self._last_activity = self._now()
            return self.status()

    def unlock(self, password: Any) -> Dict[str, Any]:
        with self._lock:
            config = self._read_config()
            if not config.get("enabled"):
                return self.status()
            if not self._verify(config, password):
                raise LockError("the lock password is not correct")
            if config.get("locked") or self._session_locked:
                self._decrypt_files(str(password))
                config["locked"] = False
                config["updated_at"] = self._timestamp()
                self._write_config(config)
                self._session_locked = False
            self._passphrase = str(password)
            self._last_activity = self._now()
            return self.status()

    def lock(self, password: Any = "", *, reason: Any = DEFAULT_LOCK_REASON) -> Dict[str, Any]:
        if not isinstance(reason, str) or reason not in LOCK_REASONS:
            raise LockError("the lock reason is not valid")
        with self._lock:
            config = self._read_config()
            if not config.get("enabled"):
                return self.status()
            if config.get("locked") or self._session_locked:
                return self.status()
            secret = self._passphrase
            if not secret:
                if not isinstance(password, str) or not self._verify(config, password):
                    raise LockError("enter your lock password to lock private notes and chats")
                secret = password
            # Write the locked marker first so a concurrent CLI tool refuses
            # to read or overwrite files while encryption is in progress.
            config["locked"] = True
            stamp = self._timestamp()
            config["last_locked_at"] = stamp
            config["last_lock_reason"] = reason
            config["updated_at"] = stamp
            self._write_config(config)
            # If encryption fails, keep the locked marker. _encrypt_files tries
            # to roll back, and a later unlock can repair any file that was
            # already sealed instead of exposing private files as unlocked.
            self._encrypt_files(secret)
            self._passphrase = None
            self._session_locked = False
            if self._on_lock is not None:
                try:
                    self._on_lock()
                except Exception:  # noqa: BLE001 - a lock callback must not block locking
                    pass
            return self.status()

    def disable(self, password: Any) -> Dict[str, Any]:
        with self._lock:
            config = self._read_config()
            if not config.get("enabled"):
                return self.status()
            if config.get("locked") or self._session_locked:
                raise LockError("unlock private notes and chats before turning off the lock")
            if not self._verify(config, password):
                raise LockError("the lock password is not correct")
            updated = {
                **config,
                "enabled": False,
                "locked": False,
                "salt": "",
                "verifier": "",
                "updated_at": self._timestamp(),
            }
            self._write_config(updated)
            self._passphrase = None
            self._session_locked = False
            return self.status()


__all__ = [
    "LOCK_REASONS",
    "LockError",
    "NO_RECOVERY_WARNING",
    "PrivateLock",
    "PROTECTED_STATE_FILES",
    "workspace_is_locked",
]
