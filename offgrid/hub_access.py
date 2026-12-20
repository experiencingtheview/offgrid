"""Per-device pairing and session control for the OffGrid hub.

The hub owner creates a short-lived, single-use pairing code.  A LAN client
claims that code once with a device label and receives a random device token.
Only SHA-256 digests of pairing codes and device tokens are stored, in a
private file under ``<root>/.offgrid/hub-access.json``.  The owner can list
paired devices without seeing any credential and revoke one device or all of
them without signing out every other device.

The module is standalone and thread-safe.  Studio owns the HTTP routes; this
file owns the state rules so those rules can be tested without a browser.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import private
from .path_safety import is_link_like

STATE_DIRECTORY = ".offgrid"
STATE_FILENAME = "hub-access.json"

DEFAULT_PAIR_TTL_SECONDS = 600.0
MAX_PAIR_TTL_SECONDS = 24 * 60 * 60.0
DEFAULT_DEVICE_TTL_SECONDS = 30 * 24 * 60 * 60.0
DEFAULT_DEVICE_IDLE_SECONDS = 7 * 24 * 60 * 60.0
MAX_PENDING_CODES = 16
MAX_DEVICES = 32
MAX_LABEL_CHARS = 80

MAX_CLAIM_FAILURES = 5
BASE_BACKOFF_SECONDS = 5.0
MAX_BACKOFF_SECONDS = 300.0
FAILURE_WINDOW_SECONDS = 15 * 60.0

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 12
_CODE_GROUPS = 4

_PUBLIC_DEVICE_FIELDS = (
    "id",
    "label",
    "created_at",
    "last_seen_at",
    "expires_at",
)


class HubAccessError(Exception):
    """A pairing or device-session operation could not be completed."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = int(status)


def _digest(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def _is_hex_digest(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    return all(ch in "0123456789abcdef" for ch in value)


def _finite_number(value: Any, default: float, minimum: float = 1.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number) or number < minimum:
        return default
    return number


def _clean_label(value: Any, *, allow_empty: bool = False) -> str:
    if value is None:
        raw = ""
    elif isinstance(value, str):
        raw = value
    else:
        raw = str(value)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise HubAccessError("device label must not contain control characters", 400)
    label = raw.strip()
    if not label:
        if allow_empty:
            return ""
        return "Device"
    if len(label) > MAX_LABEL_CHARS:
        raise HubAccessError(
            f"device label must be {MAX_LABEL_CHARS} characters or fewer", 400
        )
    return label


def _normalize_code(value: Any) -> str:
    """Normalize user typing: case, spaces and hyphens do not matter."""
    if not isinstance(value, str):
        return ""
    compact = "".join(ch for ch in value.upper() if ch not in "- \t\r\n")
    if len(compact) != CODE_LENGTH:
        return ""
    if any(ch not in CODE_ALPHABET for ch in compact):
        return ""
    return compact


def _format_code(compact: str) -> str:
    return "-".join(
        compact[index : index + _CODE_GROUPS]
        for index in range(0, len(compact), _CODE_GROUPS)
    )


def _caller_digest(caller: Any) -> str:
    raw = str(caller or "").strip() or "local"
    return _digest("caller:" + raw)


class HubAccessStore:
    """Private, persistent pairing-code and paired-device store.

    Pairing codes expire after ``ttl_seconds`` (default 600 seconds) and can be
    claimed once.  A failed claim never consumes the code because only a
    successful claim removes it; a bad label, a full device table or a blocked
    caller leaves the code available for a valid claim.  Repeated wrong code
    attempts are rate-limited per caller key with exponential backoff.
    """

    def __init__(self, root: Path, clock: Any = time.time) -> None:
        self.root = Path(root).expanduser()
        self.state_dir = self.root / STATE_DIRECTORY
        self.path = self.state_dir / STATE_FILENAME
        self._clock = clock or time.time
        self._lock = threading.Lock()
        # Keyed by SHA-256 digest of the normalized pairing code.
        self._codes: Dict[str, Dict[str, Any]] = {}
        # Keyed by SHA-256 digest of the random device token.
        self._devices: Dict[str, Dict[str, Any]] = {}
        # Keyed by SHA-256 digest of the caller key; raw IPs are not stored.
        self._failures: Dict[str, Dict[str, Any]] = {}
        self._loaded_stamp: Any = None
        with self._lock:
            self._load_locked()

    # -- time and persistence -------------------------------------------------
    def _now(self) -> float:
        try:
            now = float(self._clock())
        except (TypeError, ValueError, OverflowError):
            now = time.time()
        return now if math.isfinite(now) else time.time()

    def _check_not_symlink_locked(self) -> None:
        if is_link_like(self.state_dir):
            raise HubAccessError(
                f"hub access state folder must not be a symlink: {self.state_dir}",
                500,
            )
        if is_link_like(self.path):
            raise HubAccessError(
                f"hub access state file must not be a symlink: {self.path}",
                500,
            )

    def _file_stamp_locked(self) -> Any:
        try:
            info = self.path.stat()
        except OSError:
            return None
        return (info.st_mtime_ns, info.st_size, getattr(info, "st_ino", 0))

    def _load_locked(self) -> None:
        # Never read, chmod or parse a path that a workspace can point elsewhere.
        self._check_not_symlink_locked()
        self._codes.clear()
        self._devices.clear()
        self._failures.clear()
        self._loaded_stamp = None
        if not self.path.is_file():
            return
        self._loaded_stamp = self._file_stamp_locked()
        private.harden_file(self.path)
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            # Corrupt or unreadable state must not block local pairing.  Start
            # with an empty table; the next successful save repairs the file.
            return
        if not isinstance(raw, dict) or raw.get("version") != 1:
            return
        now = self._now()

        codes = raw.get("codes")
        if isinstance(codes, dict):
            for digest, item in codes.items():
                if not _is_hex_digest(digest) or not isinstance(item, dict):
                    continue
                try:
                    created = float(item.get("created_at") or now)
                    expires = float(item.get("expires_at") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                if not (math.isfinite(created) and math.isfinite(expires)):
                    continue
                if expires <= now:
                    continue
                hint = item.get("label_hint")
                if not isinstance(hint, str) or any(
                    ord(ch) < 32 or ord(ch) == 127 for ch in hint
                ):
                    hint = ""
                hint = hint.strip()[:MAX_LABEL_CHARS]
                self._codes[digest] = {
                    "created_at": min(created, now),
                    "expires_at": expires,
                    "label_hint": hint,
                }

        devices = raw.get("devices")
        if isinstance(devices, dict):
            for digest, item in devices.items():
                if not _is_hex_digest(digest) or not isinstance(item, dict):
                    continue
                if len(self._devices) >= MAX_DEVICES:
                    break
                ident = item.get("id")
                if not isinstance(ident, str) or not ident.strip():
                    continue
                try:
                    label = _clean_label(item.get("label"))
                except HubAccessError:
                    continue
                try:
                    created = float(item.get("created_at") or now)
                    last_seen = float(item.get("last_seen_at") or created)
                    expires = float(item.get("expires_at") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                if not all(
                    math.isfinite(value)
                    for value in (created, last_seen, expires)
                ):
                    continue
                idle = _finite_number(
                    item.get("idle_seconds"), DEFAULT_DEVICE_IDLE_SECONDS
                )
                if expires <= now or now - last_seen >= idle:
                    continue
                self._devices[digest] = {
                    "id": ident.strip()[:64],
                    "label": label,
                    "created_at": min(created, now),
                    "last_seen_at": min(max(last_seen, created), now),
                    "expires_at": expires,
                    "idle_seconds": idle,
                }

        failures = raw.get("failures")
        if isinstance(failures, dict):
            for digest, item in failures.items():
                if not _is_hex_digest(digest) or not isinstance(item, dict):
                    continue
                try:
                    count = int(item.get("count") or 0)
                    last_failure = float(item.get("last_failure") or 0)
                    blocked_until = float(item.get("blocked_until") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                if count <= 0 or not math.isfinite(last_failure):
                    continue
                if now - last_failure > FAILURE_WINDOW_SECONDS:
                    continue
                if not math.isfinite(blocked_until):
                    blocked_until = 0.0
                self._failures[digest] = {
                    "count": min(count, 1000),
                    "last_failure": min(last_failure, now),
                    "blocked_until": max(0.0, min(blocked_until, now + MAX_BACKOFF_SECONDS)),
                }

    def _save_locked(self) -> None:
        self._check_not_symlink_locked()
        payload = {
            "version": 1,
            "codes": self._codes,
            "devices": self._devices,
            "failures": self._failures,
        }
        try:
            private.write_private_text(
                self.path, json.dumps(payload, indent=2, sort_keys=True) + "\n"
            )
        except OSError as exc:
            raise HubAccessError(f"could not save hub access state: {exc}", 500) from None
        self._loaded_stamp = self._file_stamp_locked()

    def _sync_locked(self) -> None:
        """Reload when another process (such as termux_pair.py) changed state."""
        self._check_not_symlink_locked()
        stamp = self._file_stamp_locked()
        if stamp != self._loaded_stamp:
            self._load_locked()

    def _prune_locked(self, now: float) -> bool:
        changed = False
        for digest, item in list(self._codes.items()):
            if item["expires_at"] <= now:
                self._codes.pop(digest, None)
                changed = True
        for digest, item in list(self._devices.items()):
            idle = _finite_number(item.get("idle_seconds"), DEFAULT_DEVICE_IDLE_SECONDS)
            if (
                item["expires_at"] <= now
                or now - item["last_seen_at"] >= idle
            ):
                self._devices.pop(digest, None)
                changed = True
        for digest, item in list(self._failures.items()):
            if now - item["last_failure"] > FAILURE_WINDOW_SECONDS:
                self._failures.pop(digest, None)
                changed = True
        return changed

    # -- public device shape ---------------------------------------------------
    @staticmethod
    def _public_device(record: Dict[str, Any]) -> Dict[str, Any]:
        return {key: record[key] for key in _PUBLIC_DEVICE_FIELDS}

    # -- pairing codes ---------------------------------------------------------
    def create_pairing_code(
        self,
        label_hint: str = "",
        ttl_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Create a short-lived, single-use pairing code and return it once."""
        hint = _clean_label(label_hint, allow_empty=True)
        ttl = DEFAULT_PAIR_TTL_SECONDS if ttl_seconds is None else ttl_seconds
        try:
            ttl_float = float(ttl)
        except (TypeError, ValueError):
            raise HubAccessError("pairing code lifetime must be a number", 400) from None
        if not math.isfinite(ttl_float) or ttl_float <= 0:
            raise HubAccessError("pairing code lifetime must be positive", 400)
        if ttl_float > MAX_PAIR_TTL_SECONDS:
            raise HubAccessError(
                "pairing code lifetime is too long; use 24 hours or less", 400
            )
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            if len(self._codes) >= MAX_PENDING_CODES:
                if changed:
                    self._save_locked()
                raise HubAccessError(
                    "too many pending pairing codes; wait for one to expire or clear them",
                    429,
                )
            for _ in range(100):
                compact = "".join(
                    secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH)
                )
                digest = _digest(compact)
                if digest not in self._codes:
                    break
            else:
                raise HubAccessError("could not create a unique pairing code", 500)
            expires = now + ttl_float
            self._codes[digest] = {
                "created_at": now,
                "expires_at": expires,
                "label_hint": hint,
            }
            self._save_locked()
            return {
                "code": _format_code(compact),
                "label_hint": hint,
                "created_at": now,
                "expires_at": expires,
                "expires_in": ttl_float,
            }

    def _record_failure_locked(self, caller_digest: str, now: float) -> None:
        item = self._failures.get(caller_digest)
        if item is None:
            item = {"count": 0, "last_failure": now, "blocked_until": 0.0}
        elif now - item["last_failure"] > FAILURE_WINDOW_SECONDS:
            item = {"count": 0, "last_failure": now, "blocked_until": 0.0}
        item["count"] = min(int(item["count"]) + 1, 1000)
        item["last_failure"] = now
        if item["count"] >= MAX_CLAIM_FAILURES:
            exponent = min(item["count"] - MAX_CLAIM_FAILURES, 20)
            backoff = min(
                MAX_BACKOFF_SECONDS, BASE_BACKOFF_SECONDS * (2 ** exponent)
            )
            item["blocked_until"] = now + backoff
        self._failures[caller_digest] = item

    def claim_pairing_code(
        self,
        code: str,
        device_label: str = "",
        *,
        ttl_seconds: Optional[float] = None,
        idle_seconds: Optional[float] = None,
        caller: str = "",
    ) -> Dict[str, Any]:
        """Redeem one pairing code for one labeled device token.

        The code is consumed only after label, lifetime, capacity and rate
        checks pass.  Wrong, expired or already-used codes give the same error
        so an attacker cannot tell which case happened.
        """
        label = _clean_label(device_label)
        ttl = (
            DEFAULT_DEVICE_TTL_SECONDS
            if ttl_seconds is None
            else _finite_number(ttl_seconds, -1.0)
        )
        idle = (
            DEFAULT_DEVICE_IDLE_SECONDS
            if idle_seconds is None
            else _finite_number(idle_seconds, -1.0)
        )
        if ttl < 1.0:
            raise HubAccessError("device session lifetime must be positive", 400)
        if idle < 1.0:
            raise HubAccessError("device idle lifetime must be positive", 400)
        normalized = _normalize_code(code)
        caller_digest = _caller_digest(caller)
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            blocked = self._failures.get(caller_digest)
            if blocked and blocked.get("blocked_until", 0.0) > now:
                if changed:
                    self._save_locked()
                wait = max(1, int(math.ceil(blocked["blocked_until"] - now)))
                raise HubAccessError(
                    f"too many pairing attempts; try again in {wait} second(s)",
                    429,
                )
            match_digest: Optional[str] = None
            if normalized:
                candidate = _digest(normalized)
                for stored in self._codes:
                    if hmac.compare_digest(candidate, stored):
                        match_digest = stored
                        break
            if match_digest is None:
                self._record_failure_locked(caller_digest, now)
                self._save_locked()
                raise HubAccessError("invalid or expired pairing code", 400)
            if len(self._devices) >= MAX_DEVICES:
                if changed:
                    self._save_locked()
                raise HubAccessError(
                    "too many paired devices; revoke a device before pairing another",
                    409,
                )
            self._codes.pop(match_digest, None)
            token = secrets.token_urlsafe(32)
            token_digest = _digest(token)
            while token_digest in self._devices:
                token = secrets.token_urlsafe(32)
                token_digest = _digest(token)
            existing_ids = {item["id"] for item in self._devices.values()}
            ident = secrets.token_hex(8)
            while ident in existing_ids:
                ident = secrets.token_hex(8)
            record = {
                "id": ident,
                "label": label,
                "created_at": now,
                "last_seen_at": now,
                "expires_at": now + ttl,
                "idle_seconds": idle,
            }
            self._devices[token_digest] = record
            self._failures.pop(caller_digest, None)
            self._save_locked()
            public = self._public_device(record)
            return {
                "token": token,
                "device": public,
                "expires_at": record["expires_at"],
                "expires_in": ttl,
            }

    def clear_pairing_codes(self) -> int:
        """Remove all pending pairing codes and return how many were removed."""
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            count = len(self._codes)
            self._codes.clear()
            if count or changed:
                self._save_locked()
            return count

    # -- devices ---------------------------------------------------------------
    def validate_device_token(
        self, token: str, touch: bool = True
    ) -> Optional[Dict[str, Any]]:
        """Return the public device for a valid token, or None.

        The token is stored only as a digest.  A valid check touches
        ``last_seen_at`` unless ``touch=False``; expired or idle devices are
        pruned before they can be used.
        """
        if not isinstance(token, str) or not token:
            return None
        digest = _digest(token)
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            match_digest: Optional[str] = None
            for stored in self._devices:
                if hmac.compare_digest(digest, stored):
                    match_digest = stored
                    break
            if match_digest is None:
                if changed:
                    self._save_locked()
                return None
            record = self._devices[match_digest]
            if touch:
                record["last_seen_at"] = now
                changed = True
            if changed:
                self._save_locked()
            return self._public_device(record)

    def list_devices(self) -> List[Dict[str, Any]]:
        """Return token-free device rows sorted by creation time, then id."""
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            if changed:
                self._save_locked()
            devices = [self._public_device(item) for item in self._devices.values()]
        devices.sort(key=lambda item: (item["created_at"], item["id"]))
        return devices

    def revoke_device(self, device_id: str) -> bool:
        """Revoke one device by id without touching other devices."""
        wanted = str(device_id or "").strip()
        if not wanted:
            return False
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            match_digest: Optional[str] = None
            for digest, record in self._devices.items():
                if hmac.compare_digest(record["id"], wanted):
                    match_digest = digest
                    break
            if match_digest is None:
                if changed:
                    self._save_locked()
                return False
            self._devices.pop(match_digest, None)
            self._save_locked()
            return True

    def revoke_all_devices(self) -> int:
        """Revoke every paired device and return how many were removed."""
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            count = len(self._devices)
            self._devices.clear()
            if count or changed:
                self._save_locked()
            return count

    def revoke_all_access(self) -> Dict[str, int]:
        """Revoke every device token and clear every pending pairing code.

        Both changes are saved together under one lock, so a rotation cannot
        leave old pairing codes behind after the device sessions are gone.
        This local store does not own the Studio access key file; rotating
        that server key still needs the hub phone command.
        """
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            devices = len(self._devices)
            codes = len(self._codes)
            self._devices.clear()
            self._codes.clear()
            if devices or codes or changed:
                self._save_locked()
            return {"devices": devices, "codes": codes}

    def device_count(self) -> int:
        with self._lock:
            self._sync_locked()
            now = self._now()
            changed = self._prune_locked(now)
            if changed:
                self._save_locked()
            return len(self._devices)
