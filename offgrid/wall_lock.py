"""Wall lock and quick PIN state for the OffGrid wall/phone surface.

The wall lock protects a phone or wall display that is left signed in.  It is
deliberately separate from Studio's LAN login sessions: locking the wall
device must not sign out a laptop or tablet that is using the hub.

State is kept in ``<root>/.offgrid/wall-lock.json`` with owner-only
permissions.  PINs are never stored in plaintext: each PIN has its own random
salt and is hashed with PBKDF2-HMAC-SHA256.  Unlock tokens are stored only as
SHA-256 digests.  A corrupt state file fails closed (the wall stays locked)
until the owner calls :meth:`WallLockStore.recover` or resets with
``force=True``.

PIN rules: 4-8 digits by default, with configurable bounds from 4 to 12
digits.  All-same PINs (``0000``) and simple counting sequences (``1234``,
``4321``) are refused.  Other repeated patterns are allowed so the rule stays
easy to understand.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .path_safety import is_link_like
from .private import harden_file, write_private_text

STATE_DIRECTORY = ".offgrid"
STATE_NAME = "wall-lock.json"
STATE_VERSION = 1

DEFAULT_MIN_PIN_LENGTH = 4
DEFAULT_MAX_PIN_LENGTH = 8
MIN_PIN_LENGTH = 4
MAX_PIN_LENGTH = 12

PBKDF2_ALGORITHM = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 200_000
MIN_PBKDF2_ITERATIONS = 10_000
MAX_PBKDF2_ITERATIONS = 2_000_000
PIN_SALT_BYTES = 16
PIN_HASH_BYTES = 32

DEFAULT_MAX_FAILURES = 5
DEFAULT_BASE_BACKOFF_SECONDS = 30.0
DEFAULT_MAX_BACKOFF_SECONDS = 900.0

DEFAULT_AUTO_LOCK_SECONDS = 0
MIN_AUTO_LOCK_SECONDS = 15
MAX_AUTO_LOCK_SECONDS = 86_400

DEFAULT_UNLOCK_TTL_SECONDS = 12 * 60 * 60
MAX_UNLOCK_TTL_SECONDS = 7 * 24 * 60 * 60
DEFAULT_UNLOCK_IDLE_SECONDS = 30 * 60
MAX_UNLOCK_TOKENS = 8

RECENT_CHAT_SECONDS = 24 * 60 * 60
MAX_IDLE_TITLE_CHARS = 80

CORRUPT_MESSAGE = "wall lock state is corrupt; recover it or reset with force=True"


class WallLockError(Exception):
    """Wall lock refused an action, with a clear reason for the caller."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = int(status)


def verify_access_key(supplied: Any, access_key: Any) -> bool:
    """Compare a supplied access key with the configured key in constant time.

    An empty configured key never unlocks the wall.  Both values are encoded
    as UTF-8 bytes before ``hmac.compare_digest`` so non-ASCII keys work too.
    """

    expected = str(access_key or "")
    candidate = str(supplied or "")
    if not expected or not candidate:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _is_hex(value: Any, length: int) -> bool:
    if not isinstance(value, str) or len(value) != length:
        return False
    try:
        bytes.fromhex(value)
    except ValueError:
        return False
    return True


def _clean_title(value: Any) -> str:
    text = str(value or "")
    cleaned = "".join(
        ch if ch.isprintable() and ch not in "\r\n\t" else " " for ch in text
    )
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > MAX_IDLE_TITLE_CHARS:
        cleaned = cleaned[: MAX_IDLE_TITLE_CHARS - 3].rstrip() + "..."
    return cleaned


class WallLockStore:
    """Persistent quick-PIN lock for one wall/phone device.

    ``clock`` is injectable for tests.  All public methods are thread-safe.
    """

    verify_access_key = staticmethod(verify_access_key)

    def __init__(
        self,
        root: Path,
        clock: Optional[Callable[[], float]] = None,
        *,
        min_pin_length: int = DEFAULT_MIN_PIN_LENGTH,
        max_pin_length: int = DEFAULT_MAX_PIN_LENGTH,
        iterations: int = PBKDF2_ITERATIONS,
        max_failures: int = DEFAULT_MAX_FAILURES,
        base_backoff_seconds: float = DEFAULT_BASE_BACKOFF_SECONDS,
        max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
        unlock_idle_seconds: float = DEFAULT_UNLOCK_IDLE_SECONDS,
    ) -> None:
        if (
            isinstance(min_pin_length, bool)
            or not isinstance(min_pin_length, int)
            or isinstance(max_pin_length, bool)
            or not isinstance(max_pin_length, int)
            or not (MIN_PIN_LENGTH <= min_pin_length <= max_pin_length <= MAX_PIN_LENGTH)
        ):
            raise WallLockError(
                f"PIN length bounds must be whole numbers between "
                f"{MIN_PIN_LENGTH} and {MAX_PIN_LENGTH}",
                400,
            )
        if (
            isinstance(iterations, bool)
            or not isinstance(iterations, int)
            or not (MIN_PBKDF2_ITERATIONS <= iterations <= MAX_PBKDF2_ITERATIONS)
        ):
            raise WallLockError(
                f"PIN hashing iterations must be between "
                f"{MIN_PBKDF2_ITERATIONS} and {MAX_PBKDF2_ITERATIONS}",
                400,
            )
        if isinstance(max_failures, bool) or not isinstance(max_failures, int) or max_failures < 1:
            raise WallLockError("max_failures must be a positive whole number", 400)
        base = _finite_number(base_backoff_seconds)
        cap = _finite_number(max_backoff_seconds)
        if base is None or cap is None or base <= 0 or cap < base:
            raise WallLockError(
                "backoff seconds must be positive numbers, and the cap must be at least the base",
                400,
            )
        idle = _finite_number(unlock_idle_seconds)
        if idle is None or idle <= 0:
            raise WallLockError("unlock idle seconds must be a positive number", 400)

        self.root = Path(root)
        self.state_dir = self.root / STATE_DIRECTORY
        self.path = self.state_dir / STATE_NAME
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self.min_pin_length = min_pin_length
        self.max_pin_length = max_pin_length
        self.iterations = iterations
        self.max_failures = max_failures
        self.base_backoff_seconds = base
        self.max_backoff_seconds = cap
        self.unlock_idle_seconds = idle

        self._pin: Optional[Dict[str, Any]] = None
        self._locked = False
        self._auto_lock_seconds = DEFAULT_AUTO_LOCK_SECONDS
        self._last_activity = self._now()
        self._failed_attempts = 0
        self._backoff_level = 0
        self._lockout_until = 0.0
        self._unlock_tokens: Dict[str, Dict[str, float]] = {}
        self._corrupt = False
        self._corrupt_reason = ""

        with self._lock:
            self._load_locked()

    # -- clock and state helpers -----------------------------------------
    def _now(self) -> float:
        return float(self._clock())

    def _defaults_locked(self, *, locked: bool = False) -> None:
        self._pin = None
        self._locked = bool(locked)
        self._auto_lock_seconds = DEFAULT_AUTO_LOCK_SECONDS
        self._last_activity = self._now()
        self._failed_attempts = 0
        self._backoff_level = 0
        self._lockout_until = 0.0
        self._unlock_tokens = {}
        self._corrupt = False
        self._corrupt_reason = ""

    def _mark_corrupt_locked(self, reason: str) -> None:
        self._pin = None
        # Fail closed: a damaged state file must not silently remove the lock.
        self._locked = True
        self._auto_lock_seconds = DEFAULT_AUTO_LOCK_SECONDS
        self._last_activity = self._now()
        self._failed_attempts = 0
        self._backoff_level = 0
        self._lockout_until = 0.0
        self._unlock_tokens = {}
        self._corrupt = True
        self._corrupt_reason = reason

    def _require_healthy_locked(self) -> None:
        if self._corrupt:
            raise WallLockError(CORRUPT_MESSAGE, 409)

    def _check_paths_locked(self) -> None:
        if is_link_like(self.state_dir):
            raise WallLockError("wall lock state directory must not be a symlink", 500)
        if self.state_dir.exists() and not self.state_dir.is_dir():
            raise WallLockError("wall lock state directory is not a directory", 500)
        if is_link_like(self.path):
            raise WallLockError("wall lock state file must not be a symlink", 500)
        if self.path.exists() and not self.path.is_file():
            raise WallLockError("wall lock state path is not a regular file", 500)

    def _load_locked(self) -> None:
        self._check_paths_locked()
        if not self.path.exists():
            return
        try:
            raw_text = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            self._mark_corrupt_locked(f"state could not be read: {exc}")
            return
        try:
            raw = json.loads(raw_text)
        except ValueError:
            self._mark_corrupt_locked("state is not valid JSON")
            return
        if not isinstance(raw, dict) or raw.get("version") != STATE_VERSION:
            self._mark_corrupt_locked("state has an unknown format")
            return
        if not isinstance(raw.get("locked"), bool) or "pin" not in raw:
            self._mark_corrupt_locked("state is missing required fields")
            return

        pin = raw.get("pin")
        if pin is not None:
            if not isinstance(pin, dict):
                self._mark_corrupt_locked("PIN record is invalid")
                return
            iterations = pin.get("iterations")
            salt = pin.get("salt")
            digest = pin.get("hash")
            if (
                pin.get("algorithm") != PBKDF2_ALGORITHM
                or isinstance(iterations, bool)
                or not isinstance(iterations, int)
                or not (MIN_PBKDF2_ITERATIONS <= iterations <= MAX_PBKDF2_ITERATIONS)
                or not _is_hex(salt, PIN_SALT_BYTES * 2)
                or not _is_hex(digest, PIN_HASH_BYTES * 2)
            ):
                self._mark_corrupt_locked("PIN record is invalid")
                return
            pin = {
                "algorithm": PBKDF2_ALGORITHM,
                "iterations": iterations,
                "salt": salt,
                "hash": digest,
            }

        auto_lock = raw.get("auto_lock_seconds", DEFAULT_AUTO_LOCK_SECONDS)
        if (
            isinstance(auto_lock, bool)
            or not isinstance(auto_lock, int)
            or not (
                auto_lock == 0
                or MIN_AUTO_LOCK_SECONDS <= auto_lock <= MAX_AUTO_LOCK_SECONDS
            )
        ):
            self._mark_corrupt_locked("auto-lock setting is invalid")
            return

        now = self._now()
        last_activity = _finite_number(raw.get("last_activity", now))
        if last_activity is None:
            self._mark_corrupt_locked("activity time is invalid")
            return
        failed_attempts = raw.get("failed_attempts", 0)
        backoff_level = raw.get("backoff_level", 0)
        if (
            isinstance(failed_attempts, bool)
            or not isinstance(failed_attempts, int)
            or failed_attempts < 0
            or isinstance(backoff_level, bool)
            or not isinstance(backoff_level, int)
            or backoff_level < 0
        ):
            self._mark_corrupt_locked("failure counters are invalid")
            return
        lockout_until = _finite_number(raw.get("lockout_until", 0.0))
        if lockout_until is None or lockout_until < 0:
            self._mark_corrupt_locked("lockout time is invalid")
            return

        tokens_raw = raw.get("unlock_tokens", {})
        if not isinstance(tokens_raw, dict):
            self._mark_corrupt_locked("unlock token records are invalid")
            return
        tokens: Dict[str, Dict[str, float]] = {}
        for key, item in tokens_raw.items():
            if not _is_hex(key, 64) or not isinstance(item, dict):
                self._mark_corrupt_locked("unlock token records are invalid")
                return
            created = _finite_number(item.get("created"))
            expires = _finite_number(item.get("expires"))
            last_seen = _finite_number(item.get("last_seen"))
            if created is None or expires is None or last_seen is None:
                self._mark_corrupt_locked("unlock token records are invalid")
                return
            tokens[key] = {
                "created": created,
                "expires": expires,
                "last_seen": last_seen,
            }

        self._pin = pin
        self._locked = bool(raw["locked"])
        self._auto_lock_seconds = auto_lock
        self._last_activity = last_activity
        self._failed_attempts = failed_attempts
        self._backoff_level = backoff_level
        self._lockout_until = lockout_until
        self._unlock_tokens = tokens
        self._corrupt = False
        self._corrupt_reason = ""

    def _payload_locked(self) -> Dict[str, Any]:
        return {
            "version": STATE_VERSION,
            "pin": dict(self._pin) if self._pin is not None else None,
            "locked": bool(self._locked),
            "auto_lock_seconds": int(self._auto_lock_seconds),
            "last_activity": float(self._last_activity),
            "failed_attempts": int(self._failed_attempts),
            "backoff_level": int(self._backoff_level),
            "lockout_until": float(self._lockout_until),
            "unlock_tokens": {
                digest: {
                    "created": float(item["created"]),
                    "expires": float(item["expires"]),
                    "last_seen": float(item["last_seen"]),
                }
                for digest, item in self._unlock_tokens.items()
            },
        }

    def _save_locked(self) -> None:
        self._check_paths_locked()
        try:
            write_private_text(
                self.path,
                json.dumps(self._payload_locked(), indent=2, sort_keys=True) + "\n",
            )
        except OSError as exc:
            raise WallLockError(f"wall lock state could not be saved: {exc}", 500) from exc

    def _quarantine_corrupt_locked(self) -> Optional[Path]:
        if not self.path.exists():
            return None
        if is_link_like(self.path):
            raise WallLockError("wall lock state file must not be a symlink", 500)
        if not self.path.is_file():
            raise WallLockError("wall lock state path is not a regular file", 500)
        target = self.path.with_name(self.path.name + ".corrupt")
        counter = 1
        while target.exists():
            target = self.path.with_name(f"{self.path.name}.corrupt.{counter}")
            counter += 1
        try:
            os.replace(self.path, target)
            harden_file(target)
        except OSError as exc:
            raise WallLockError(
                f"corrupt wall lock state could not be moved aside: {exc}", 500
            ) from exc
        return target

    # -- PIN validation and hashing --------------------------------------
    @staticmethod
    def _is_sequential(pin: str) -> bool:
        if len(pin) < 2:
            return False
        digits = [int(ch) for ch in pin]
        differences = [digits[i + 1] - digits[i] for i in range(len(digits) - 1)]
        return all(diff == 1 for diff in differences) or all(
            diff == -1 for diff in differences
        )

    def _validate_new_pin_locked(self, pin: Any) -> str:
        if not isinstance(pin, str):
            raise WallLockError("PIN must be a string of digits", 400)
        if not pin.isascii() or not pin.isdigit():
            raise WallLockError("PIN must contain only digits 0-9", 400)
        if not (self.min_pin_length <= len(pin) <= self.max_pin_length):
            raise WallLockError(
                f"PIN must be {self.min_pin_length}-{self.max_pin_length} digits long",
                400,
            )
        if len(set(pin)) == 1:
            raise WallLockError(
                "PIN is too easy to guess; do not use the same digit for every position",
                400,
            )
        if self._is_sequential(pin):
            raise WallLockError(
                "PIN is too easy to guess; do not use a simple counting sequence",
                400,
            )
        return pin

    def _hash_pin_locked(self, pin: str, salt: bytes, iterations: int) -> bytes:
        return hashlib.pbkdf2_hmac(
            "sha256",
            pin.encode("utf-8"),
            salt,
            iterations,
            dklen=PIN_HASH_BYTES,
        )

    def _set_pin_record_locked(self, pin: str) -> None:
        salt = secrets.token_bytes(PIN_SALT_BYTES)
        digest = self._hash_pin_locked(pin, salt, self.iterations)
        self._pin = {
            "algorithm": PBKDF2_ALGORITHM,
            "iterations": self.iterations,
            "salt": salt.hex(),
            "hash": digest.hex(),
        }

    def _reset_failures_locked(self) -> None:
        self._failed_attempts = 0
        self._backoff_level = 0
        self._lockout_until = 0.0

    def _record_failure_locked(self, now: float) -> None:
        self._failed_attempts += 1
        if self._failed_attempts >= self.max_failures:
            self._backoff_level += 1
            delay = min(
                self.max_backoff_seconds,
                self.base_backoff_seconds * (2 ** (self._backoff_level - 1)),
            )
            self._lockout_until = max(self._lockout_until, now + delay)

    def _retry_after_locked(self, now: float) -> float:
        if self._corrupt:
            return 0.0
        remaining = self._lockout_until - now
        return remaining if remaining > 0 else 0.0

    def _prune_unlock_tokens_locked(self, now: float) -> bool:
        expired = [
            digest
            for digest, item in self._unlock_tokens.items()
            if item["expires"] <= now
            or now - item["last_seen"] >= self.unlock_idle_seconds
        ]
        for digest in expired:
            self._unlock_tokens.pop(digest, None)
        return bool(expired)

    def _auto_lock_locked(self, now: float) -> bool:
        if self._corrupt:
            return True
        if self._locked:
            return True
        if self._auto_lock_seconds <= 0:
            return False
        if now - self._last_activity < self._auto_lock_seconds:
            return False
        self._locked = True
        self._unlock_tokens = {}
        self._save_locked()
        return True

    # -- PIN management ---------------------------------------------------
    def pin_is_set(self) -> bool:
        with self._lock:
            return bool(not self._corrupt and self._pin is not None)

    def set_pin(
        self,
        new_pin: str,
        current_pin: Optional[str] = None,
        *,
        force: bool = False,
    ) -> None:
        """Set or change the quick PIN.

        The first PIN needs no current PIN.  Changing an existing PIN needs
        ``current_pin`` unless ``force=True`` is used by the owner to reset a
        forgotten PIN or a corrupt state file.
        """

        with self._lock:
            now = self._now()
            if self._corrupt:
                if not force:
                    raise WallLockError(CORRUPT_MESSAGE, 409)
                self._quarantine_corrupt_locked()
                self._defaults_locked(locked=True)
            new_pin = self._validate_new_pin_locked(new_pin)

            if self._pin is not None and not force:
                if current_pin is None:
                    raise WallLockError("current PIN is required to change the PIN", 403)
                retry = self._retry_after_locked(now)
                if retry > 0:
                    raise WallLockError(
                        f"too many PIN attempts; try again in {int(math.ceil(retry))} seconds",
                        429,
                    )
                if not self._verify_pin_locked(current_pin, now):
                    retry = self._retry_after_locked(now)
                    if retry > 0:
                        raise WallLockError(
                            f"too many PIN attempts; try again in {int(math.ceil(retry))} seconds",
                            429,
                        )
                    raise WallLockError("current PIN is incorrect", 403)

            self._set_pin_record_locked(new_pin)
            self._reset_failures_locked()
            self._unlock_tokens = {}
            self._save_locked()

    def clear_pin(
        self,
        current_pin: Optional[str] = None,
        *,
        force: bool = False,
    ) -> bool:
        """Remove the PIN and turn off the wall lock.

        A normal clear needs the current PIN.  ``force=True`` is the owner
        reset path: it clears the PIN, unlocks the wall, turns off auto-lock,
        and moves a corrupt state file aside.
        """

        with self._lock:
            now = self._now()
            if self._corrupt:
                if not force:
                    raise WallLockError(CORRUPT_MESSAGE, 409)
                self._quarantine_corrupt_locked()
                self._defaults_locked(locked=False)
                self._save_locked()
                return True
            if force:
                self._defaults_locked(locked=False)
                self._save_locked()
                return True
            if self._pin is None:
                return False
            if current_pin is None:
                raise WallLockError("current PIN is required to clear the PIN", 403)
            retry = self._retry_after_locked(now)
            if retry > 0:
                raise WallLockError(
                    f"too many PIN attempts; try again in {int(math.ceil(retry))} seconds",
                    429,
                )
            if not self._verify_pin_locked(current_pin, now):
                retry = self._retry_after_locked(now)
                if retry > 0:
                    raise WallLockError(
                        f"too many PIN attempts; try again in {int(math.ceil(retry))} seconds",
                        429,
                    )
                raise WallLockError("current PIN is incorrect", 403)
            self._pin = None
            self._locked = False
            self._auto_lock_seconds = DEFAULT_AUTO_LOCK_SECONDS
            self._reset_failures_locked()
            self._unlock_tokens = {}
            self._save_locked()
            return True

    def _verify_pin_locked(self, pin: Any, now: float) -> bool:
        if self._corrupt or self._pin is None:
            return False
        if self._retry_after_locked(now) > 0:
            return False
        candidate = str(pin) if pin is not None else ""
        record = self._pin
        try:
            salt = bytes.fromhex(record["salt"])
            expected = bytes.fromhex(record["hash"])
            iterations = int(record["iterations"])
        except (KeyError, TypeError, ValueError):
            return False
        actual = self._hash_pin_locked(candidate, salt, iterations)
        if hmac.compare_digest(actual, expected):
            self._reset_failures_locked()
            self._save_locked()
            return True
        self._record_failure_locked(now)
        self._save_locked()
        return False

    def verify_pin(self, pin: Any) -> bool:
        """Return True for the correct PIN, False for a wrong or throttled one."""

        with self._lock:
            return self._verify_pin_locked(pin, self._now())

    def retry_after(self) -> float:
        """Seconds until the next PIN attempt is allowed (0 when allowed)."""

        with self._lock:
            return self._retry_after_locked(self._now())

    # -- lock state -------------------------------------------------------
    def lock(self) -> None:
        """Lock this wall device and revoke its unlock tokens."""

        with self._lock:
            self._require_healthy_locked()
            self._locked = True
            self._unlock_tokens = {}
            self._save_locked()

    def is_locked(self) -> bool:
        with self._lock:
            if self._corrupt:
                return True
            self._auto_lock_locked(self._now())
            return bool(self._locked)

    def unlock(
        self,
        pin: Optional[str] = None,
        access_key: Optional[str] = None,
        supplied_key: Optional[str] = None,
    ) -> bool:
        """Unlock with the quick PIN or the configured access key.

        ``access_key`` is the configured key and ``supplied_key`` is the key
        presented by the user.  The access-key path is a recovery route for
        the owner and still works while PIN attempts are throttled.
        """

        with self._lock:
            self._require_healthy_locked()
            if not self._locked:
                return True
            now = self._now()
            failed = False
            if pin is not None:
                if self._verify_pin_locked(pin, now):
                    self._locked = False
                    self._last_activity = now
                    self._unlock_tokens = {}
                    self._save_locked()
                    return True
                failed = True
            if supplied_key is not None:
                expected = str(access_key or "")
                if verify_access_key(supplied_key, expected):
                    self._locked = False
                    self._last_activity = now
                    self._reset_failures_locked()
                    self._unlock_tokens = {}
                    self._save_locked()
                    return True
                if expected and not failed:
                    self._record_failure_locked(now)
                    self._save_locked()
            return False

    def set_auto_lock(self, seconds: Any) -> None:
        """Set idle auto-lock: 0 turns it off, otherwise 15..86400 seconds."""

        with self._lock:
            self._require_healthy_locked()
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
                raise WallLockError("auto-lock seconds must be a whole number", 400)
            if isinstance(seconds, float):
                if not math.isfinite(seconds) or not seconds.is_integer():
                    raise WallLockError("auto-lock seconds must be a whole number", 400)
                seconds = int(seconds)
            if seconds != 0 and not (
                MIN_AUTO_LOCK_SECONDS <= seconds <= MAX_AUTO_LOCK_SECONDS
            ):
                raise WallLockError(
                    f"auto-lock must be 0 (off) or between "
                    f"{MIN_AUTO_LOCK_SECONDS} and {MAX_AUTO_LOCK_SECONDS} seconds",
                    400,
                )
            self._auto_lock_seconds = int(seconds)
            if self._auto_lock_seconds > 0 and not self._locked:
                self._last_activity = self._now()
            self._save_locked()

    def note_activity(self) -> None:
        """Record user activity for idle auto-lock."""

        with self._lock:
            self._require_healthy_locked()
            if self._locked:
                return
            self._last_activity = self._now()
            self._save_locked()

    def auto_lock_if_idle(self) -> bool:
        """Lock the wall when the idle limit has passed.  Return True if locked."""

        with self._lock:
            return self._auto_lock_locked(self._now())

    # -- unlock tokens ----------------------------------------------------
    def issue_unlock_token(self, ttl_seconds: Optional[float] = None) -> str:
        """Issue a random unlock token; only its SHA-256 digest is stored."""

        with self._lock:
            self._require_healthy_locked()
            now = self._now()
            if ttl_seconds is None:
                ttl = float(DEFAULT_UNLOCK_TTL_SECONDS)
            else:
                if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)):
                    raise WallLockError("unlock token lifetime must be a number of seconds", 400)
                ttl = _finite_number(ttl_seconds)
                if ttl is None or ttl <= 0 or ttl > MAX_UNLOCK_TTL_SECONDS:
                    raise WallLockError(
                        f"unlock token lifetime must be between 1 and "
                        f"{MAX_UNLOCK_TTL_SECONDS} seconds",
                        400,
                    )
            self._prune_unlock_tokens_locked(now)
            if len(self._unlock_tokens) >= MAX_UNLOCK_TOKENS:
                oldest = min(
                    self._unlock_tokens,
                    key=lambda digest: self._unlock_tokens[digest]["last_seen"],
                )
                self._unlock_tokens.pop(oldest, None)
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            self._unlock_tokens[digest] = {
                "created": now,
                "expires": now + ttl,
                "last_seen": now,
            }
            self._save_locked()
            return token

    def validate_unlock_token(self, token: Any, *, touch: bool = True) -> bool:
        """Check an unlock token for expiry and idle timeout."""

        with self._lock:
            if self._corrupt or self._locked:
                return False
            if not isinstance(token, str) or not token:
                return False
            now = self._now()
            changed = self._prune_unlock_tokens_locked(now)
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            item = self._unlock_tokens.get(digest)
            if item is None:
                if changed:
                    self._save_locked()
                return False
            if item["expires"] <= now or now - item["last_seen"] >= self.unlock_idle_seconds:
                self._unlock_tokens.pop(digest, None)
                self._save_locked()
                return False
            if touch:
                item["last_seen"] = now
                self._save_locked()
            elif changed:
                self._save_locked()
            return True

    def revoke_unlock_tokens(self) -> None:
        with self._lock:
            self._require_healthy_locked()
            self._unlock_tokens = {}
            self._save_locked()

    # -- status and safe idle view ---------------------------------------
    def status(self) -> Dict[str, Any]:
        """Return token-free wall lock status for the UI."""

        with self._lock:
            if self._corrupt:
                return {
                    "pin_set": False,
                    "locked": True,
                    "auto_lock_seconds": 0,
                    "retry_after": 0.0,
                    "corrupt": True,
                    "error": CORRUPT_MESSAGE,
                    "unlock_token_count": 0,
                    "min_pin_length": self.min_pin_length,
                    "max_pin_length": self.max_pin_length,
                }
            now = self._now()
            self._auto_lock_locked(now)
            return {
                "pin_set": self._pin is not None,
                "locked": bool(self._locked),
                "auto_lock_seconds": int(self._auto_lock_seconds),
                "retry_after": round(self._retry_after_locked(now), 3),
                "corrupt": False,
                "unlock_token_count": len(self._unlock_tokens),
                "min_pin_length": self.min_pin_length,
                "max_pin_length": self.max_pin_length,
            }

    def idle_view_status(
        self, latest_title: Any = None, latest_at: Any = None
    ) -> Dict[str, Any]:
        """Return minimal data for a safe idle screen, with no chat text."""

        with self._lock:
            locked = self.is_locked()
            now = self._now()
            timestamp = _finite_number(latest_at)
            has_recent = False
            if timestamp is not None:
                age = now - timestamp
                has_recent = -300 <= age <= RECENT_CHAT_SECONDS
            return {
                "locked": bool(locked),
                "has_recent_chat": bool(has_recent),
                "latest_title": _clean_title(latest_title),
            }

    # -- recovery ---------------------------------------------------------
    def recover(self) -> Dict[str, Any]:
        """Owner recovery: move a corrupt state file aside and reset defaults."""

        with self._lock:
            if self._corrupt:
                self._quarantine_corrupt_locked()
                self._defaults_locked(locked=False)
                self._save_locked()
            return self.status()
