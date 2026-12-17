"""One-action key rotation, decoy keys, lockdown and local defence.

Pressing one local control (``offgrid security rotate`` or the home menu
entry) does all of this without a prompt or passphrase:

- makes a new hub identity (Ed25519 signing key, X25519 key-exchange key and
  node id);
- revokes hub peer links and unused invites, and clears the hub store so old
  channel keys, inbox items, alerts and queued envelopes cannot be reused;
- replaces the sync token and fleet token;
- clears stored fleet peer tokens;
- revokes paired phone/laptop device tokens and pending pairing codes;
- refreshes realistic-looking decoy keys in ``.offgrid/security/honey``;
- records a new key generation in ``.offgrid/security/state.json``.

A decoy key is never used by OffGrid. If one is presented to the hub, sync or
fleet server, or supplied as a backup signing key, the guard trips: the source
is blocked, local servers fail closed, the incident is recorded, and the keys
are rotated again automatically. Informational notices stay local.

Honest limits:

- rotation revokes local keys and local trust state; it cannot change keys on
  another machine or erase copies an attacker already took. Friends must
  re-link with a fresh invite after a rotation;
- old files are deleted, not securely erased. Flash storage, journaling file
  systems, snapshots and backups can keep old bytes;
- a decoy is a tripwire, not proof against an attacker who reads this open
  source and knows which files are bait;
- response stays local and lawful: block, lock, revoke, rotate, notify and
  keep evidence. OffGrid does not attack back, sends nothing to a third party,
  and does not take over another device.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import math
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .meshcrypto import (
    b64e,
    derive_node_id,
    ed25519_public,
    new_box_private,
    new_channel_key,
    new_signing_seed,
    x25519_public,
)
from .notices import NoticeBoard, notices_path
from .private import ensure_private_dir, harden_file

try:  # POSIX advisory lock for state writes
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:  # Windows advisory lock for state writes
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

STATE_VERSION = 1
MAX_STATE_BYTES = 2 * 1024 * 1024
MAX_INCIDENTS = 200
MAX_HISTORY = 50
MAX_BLOCKS = 256
MAX_RETIRED_DECOYS = 64
BLOCK_SECONDS = 24 * 60 * 60
STATUS_INCIDENTS = 50
TOKEN_DECOY_KINDS = frozenset({"hub_token", "sync_token", "fleet_token"})

ROTATION_NOTE = (
    "Peer links, invites, channels, hub queues, sync/fleet tokens, stored "
    "fleet peer tokens and paired device tokens were reset. Friends and paired "
    "devices must link or pair again. Running hub, sync, fleet and pairing "
    "servers load the new keys automatically without a restart; start again "
    "only a server that had stopped."
)
RESPONSE_NOTE = (
    "Local defence only: block, lock, revoke, rotate, notify and keep evidence. "
    "No retaliation, no remote control, no third-party report. Follow local law."
)

_STATE_THREAD_LOCK = threading.RLock()


class RotationError(Exception):
    """Key rotation, state or lockdown could not be completed safely."""


# ---------------------------------------------------------------------------
# paths and small helpers
# ---------------------------------------------------------------------------
def security_dir(config: Any) -> Path:
    raw = str(getattr(config, "security_dir", ".offgrid/security") or ".offgrid/security")
    return Path(getattr(config, "workspace", ".") or ".") / raw


def state_path(config: Any) -> Path:
    return security_dir(config) / "state.json"


def lock_path(config: Any) -> Path:
    return security_dir(config) / "lock"


def honey_dir(config: Any) -> Path:
    return security_dir(config) / "honey"


def _hub_dir(config: Any) -> Path:
    raw = str(getattr(config, "hub_dir", ".offgrid/hub") or ".offgrid/hub")
    return Path(getattr(config, "workspace", ".") or ".") / raw


def _sync_token_path(config: Any) -> Path:
    raw = str(getattr(config, "sync_token_file", ".offgrid/sync-token") or ".offgrid/sync-token")
    path = Path(raw)
    if path.is_absolute():
        return path
    return Path(getattr(config, "workspace", ".") or ".") / path


def _fleet_token_path(config: Any) -> Path:
    # fleet.py has always kept its local token at this fixed path.
    return Path(getattr(config, "workspace", ".") or ".") / ".offgrid" / "fleet-token"


def _fleet_file_path(config: Any) -> Path:
    raw = str(getattr(config, "fleet_file", ".offgrid/fleet.json") or ".offgrid/fleet.json")
    path = Path(raw)
    if path.is_absolute():
        return path
    return Path(getattr(config, "workspace", ".") or ".") / path


def _workspace_root(config: Any) -> Path:
    return Path(getattr(config, "workspace", ".") or ".").resolve()


def _now_from(clock: Optional[Callable[[], float]]) -> float:
    if clock is None:
        return time.time()
    try:
        value = float(clock())
    except Exception:
        return time.time()
    return value if math.isfinite(value) else time.time()


def _iso(timestamp: float) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(timestamp)))
    except (OverflowError, OSError, TypeError, ValueError):
        return ""


def _clean(value: Any, limit: int) -> str:
    text = "" if value is None else str(value)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", "replace").decode("utf-8")
    cleaned = "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text)
    return " ".join(cleaned.split())[:limit]


def _number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _int(value: Any, default: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number >= 0 else default


def _digest_text(value: Any) -> str:
    return hashlib.sha256(str(value or "").strip().encode("utf-8")).hexdigest()


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(bytes(value).strip()).hexdigest()


def _default_state(now: float) -> Dict[str, Any]:
    return {
        "version": STATE_VERSION,
        "generation": 0,
        "rotation_count": 0,
        "rotated_at": 0.0,
        "rotated_iso": "",
        "last_reason": "",
        "last_node_id": "",
        "last_node_name": "",
        "restart_required": False,
        "updated_at": now,
        "lockdown": {
            "active": False,
            "reason": "",
            "since": 0.0,
            "since_iso": "",
            "operator": False,
            "tripwire": False,
        },
        "blocks": [],
        "incidents": [],
        "history": [],
        "decoys": {"active": [], "retired": []},
    }


def _normalise_decoy_list(raw: Any) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if not isinstance(raw, list):
        return items
    for entry in raw[-MAX_RETIRED_DECOYS * 2 :]:
        if not isinstance(entry, dict):
            continue
        kind = _clean(entry.get("kind"), 40)
        digest = _clean(entry.get("digest"), 64).lower()
        if not kind or not digest or any(ch not in "0123456789abcdef" for ch in digest):
            continue
        record: Dict[str, Any] = {
            "kind": kind,
            "digest": digest,
            "file": _clean(entry.get("file"), 80),
            "created": _number(entry.get("created")),
            "generation": _int(entry.get("generation")),
        }
        for field in ("node_id", "pub", "box"):
            value = _clean(entry.get(field), 160)
            if value:
                record[field] = value
        items.append(record)
    return items


def _normalise_state(raw: Any, now: float) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise RotationError("security state is not a JSON object")
    state = _default_state(now)
    state["generation"] = _int(raw.get("generation"))
    state["rotation_count"] = _int(raw.get("rotation_count"))
    state["rotated_at"] = _number(raw.get("rotated_at"))
    state["rotated_iso"] = _clean(raw.get("rotated_iso"), 40)
    state["last_reason"] = _clean(raw.get("last_reason"), 120)
    state["last_node_id"] = _clean(raw.get("last_node_id"), 64)
    state["last_node_name"] = _clean(raw.get("last_node_name"), 80)
    state["restart_required"] = bool(raw.get("restart_required", False))
    state["updated_at"] = _number(raw.get("updated_at"), now)

    raw_lockdown = raw.get("lockdown") if isinstance(raw.get("lockdown"), dict) else {}
    since = _number(raw_lockdown.get("since"))
    state["lockdown"] = {
        "active": bool(raw_lockdown.get("active", False)),
        "reason": _clean(raw_lockdown.get("reason"), 120),
        "since": since,
        "since_iso": _clean(raw_lockdown.get("since_iso"), 40) or _iso(since),
        "operator": bool(raw_lockdown.get("operator", False)),
        "tripwire": bool(raw_lockdown.get("tripwire", False)),
    }

    blocks: List[Dict[str, Any]] = []
    raw_blocks = raw.get("blocks")
    if isinstance(raw_blocks, list):
        for entry in raw_blocks[-MAX_BLOCKS * 2 :]:
            if not isinstance(entry, dict):
                continue
            ip = _clean(entry.get("ip"), 80)
            if not ip:
                continue
            since_value = _number(entry.get("since"))
            until = _number(entry.get("until"))
            if until <= 0:
                until = since_value + BLOCK_SECONDS
            blocks.append(
                {
                    "ip": ip,
                    "since": since_value,
                    "since_iso": _clean(entry.get("since_iso"), 40) or _iso(since_value),
                    "until": until,
                    "until_iso": _clean(entry.get("until_iso"), 40) or _iso(until),
                    "reason": _clean(entry.get("reason"), 120),
                }
            )
    state["blocks"] = blocks[-MAX_BLOCKS:]

    incidents: List[Dict[str, Any]] = []
    raw_incidents = raw.get("incidents")
    if isinstance(raw_incidents, list):
        for entry in raw_incidents[-MAX_INCIDENTS * 2 :]:
            if not isinstance(entry, dict):
                continue
            timestamp = _number(entry.get("t"))
            kind = _clean(entry.get("kind"), 80)
            if not kind:
                continue
            incidents.append(
                {
                    "t": timestamp,
                    "t_iso": _clean(entry.get("t_iso"), 40) or _iso(timestamp),
                    "kind": kind,
                    "source": _clean(entry.get("source"), 80),
                    "detail": _clean(entry.get("detail"), 200),
                    "action": _clean(entry.get("action"), 120),
                }
            )
    state["incidents"] = incidents[-MAX_INCIDENTS:]

    history: List[Dict[str, Any]] = []
    raw_history = raw.get("history")
    if isinstance(raw_history, list):
        for entry in raw_history[-MAX_HISTORY * 2 :]:
            if not isinstance(entry, dict):
                continue
            timestamp = _number(entry.get("rotated_at"))
            history.append(
                {
                    "generation": _int(entry.get("generation")),
                    "rotated_at": timestamp,
                    "rotated_iso": _clean(entry.get("rotated_iso"), 40) or _iso(timestamp),
                    "reason": _clean(entry.get("reason"), 120),
                    "node_id": _clean(entry.get("node_id"), 64),
                    "counts": entry.get("counts") if isinstance(entry.get("counts"), dict) else {},
                }
            )
    state["history"] = history[-MAX_HISTORY:]

    raw_decoys = raw.get("decoys") if isinstance(raw.get("decoys"), dict) else {}
    state["decoys"] = {
        "active": _normalise_decoy_list(raw_decoys.get("active")),
        "retired": _normalise_decoy_list(raw_decoys.get("retired"))[-MAX_RETIRED_DECOYS:],
    }
    return state


def _refuse_symlink_chain(root: Path, path: Path) -> None:
    """Refuse a managed path or any workspace parent that is a symlink."""
    path = Path(path)
    try:
        relative = path.relative_to(root)
    except ValueError:
        if path.is_symlink():
            raise RotationError(f"refusing a symlinked path: {path}") from None
        return
    current = Path(root)
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise RotationError(f"refusing a symlinked path: {current}") from None


def _ensure_safe_dir(root: Path, directory: Path) -> None:
    _refuse_symlink_chain(root, directory)
    if directory.exists() and not directory.is_dir():
        raise RotationError(f"not a directory: {directory}")
    ensure_private_dir(directory)


@contextlib.contextmanager
def _exclusive(path: Path):
    """Serialise state changes across threads and processes."""
    with _STATE_THREAD_LOCK:
        path = Path(path)
        if path.is_symlink():
            raise RotationError(f"refusing a symlinked lock file: {path}")
        try:
            ensure_private_dir(path.parent)
            handle = open(path, "a+b")
            harden_file(path)
        except OSError as exc:
            raise RotationError(f"could not open state lock {path}: {exc}") from None
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            elif msvcrt is not None:
                handle.seek(0)
                if handle.read(1) == b"":
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            pass
        try:
            yield
        finally:
            try:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                elif msvcrt is not None:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            handle.close()


def _write_atomic_private(
    path: Path, text: str, *, make_parent_private: bool = True
) -> None:
    """Atomically write UTF-8 text with owner-only permissions."""
    path = Path(path)
    if path.is_symlink():
        raise RotationError(f"refusing a symlinked path: {path}")
    parent = path.parent
    if make_parent_private:
        ensure_private_dir(parent)
    elif not parent.is_dir():
        raise RotationError(f"directory does not exist: {parent}")
    temp = path.with_name(f".{path.name}.tmp-{os.getpid()}-{secrets.token_hex(4)}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    descriptor = None
    try:
        descriptor = os.open(str(temp), flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            descriptor = None
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        harden_file(temp, 0o600)
        os.replace(str(temp), str(path))
        harden_file(path, 0o600)
    except OSError as exc:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        try:
            temp.unlink()
        except OSError:
            pass
        raise RotationError(f"could not write {path}: {exc}") from None


def _read_state_unlocked(config: Any, now: float) -> Dict[str, Any]:
    path = state_path(config)
    try:
        if path.is_symlink():
            raise RotationError(f"refusing a symlinked security state: {path}")
        if not path.is_file():
            return _default_state(now)
        if path.stat().st_size > MAX_STATE_BYTES:
            raise RotationError(f"security state is too large: {path}")
        raw = json.loads(path.read_text(encoding="utf-8"))
    except RotationError:
        raise
    except (OSError, ValueError, UnicodeError) as exc:
        raise RotationError(f"security state is unreadable: {exc}") from None
    return _normalise_state(raw, now)


def _save_state_unlocked(config: Any, state: Dict[str, Any]) -> None:
    _write_atomic_private(
        state_path(config),
        json.dumps(state, indent=2, ensure_ascii=False) + "\n",
    )


def _add_notice(
    config: Any,
    kind: str,
    key: str,
    title: str,
    detail: str,
    *,
    dedupe_seconds: float = 3600.0,
) -> None:
    try:
        board = NoticeBoard(notices_path(_workspace_root(config), config))
        board.add(
            "security",
            key,
            title,
            detail,
            source="security",
            dedupe_seconds=dedupe_seconds,
        )
    except Exception:
        pass


def _add_block(state: Dict[str, Any], ip: str, reason: str, now: float) -> bool:
    ip = _clean(ip, 80)
    if not ip:
        return False
    state["blocks"] = [entry for entry in state["blocks"] if _number(entry.get("until")) > now]
    if any(entry.get("ip") == ip for entry in state["blocks"]):
        return False
    state["blocks"].append(
        {
            "ip": ip,
            "since": now,
            "since_iso": _iso(now),
            "until": now + BLOCK_SECONDS,
            "until_iso": _iso(now + BLOCK_SECONDS),
            "reason": _clean(reason, 120) or "security response",
        }
    )
    if len(state["blocks"]) > MAX_BLOCKS:
        state["blocks"] = state["blocks"][-MAX_BLOCKS:]
    return True


def _is_blocked(state: Dict[str, Any], ip: str, now: float) -> bool:
    ip = _clean(ip, 80)
    if not ip:
        return False
    return any(
        entry.get("ip") == ip and _number(entry.get("until")) > now
        for entry in state["blocks"]
    )


def _decoy_records(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    decoys = state.get("decoys") or {}
    return list(decoys.get("active") or []) + list(decoys.get("retired") or [])


# ---------------------------------------------------------------------------
# guard: read-only checks, tripwires, lockdown and blocks
# ---------------------------------------------------------------------------
class SecurityGuard:
    """Read state quickly, trip decoys and keep a local lockdown."""

    def __init__(self, config: Any, clock: Optional[Callable[[], float]] = None) -> None:
        self.config = config
        self.workspace = _workspace_root(config)
        self._clock = clock

    def _now(self) -> float:
        return _now_from(self._clock)

    def _load_for_check(self) -> Tuple[Optional[Dict[str, Any]], str]:
        try:
            return _read_state_unlocked(self.config, self._now()), ""
        except RotationError as exc:
            return None, str(exc)

    def generation(self) -> Optional[int]:
        """Current key generation, or None when security state is unreadable.

        Long-running servers compare this cheap read with the generation they
        loaded. A change means keys were rotated, so they reload credentials.
        Unreadable or corrupt state returns None and the caller fails closed.
        """
        state, error = self._load_for_check()
        if error or state is None:
            return None
        return _int(state.get("generation"))

    # -- request checks ---------------------------------------------------
    def locked_down(self) -> bool:
        state, error = self._load_for_check()
        if error or state is None:
            return True
        return bool((state.get("lockdown") or {}).get("active"))

    def lockdown_reason(self) -> str:
        state, error = self._load_for_check()
        if error or state is None:
            return "security state is unreadable; failing closed"
        return str((state.get("lockdown") or {}).get("reason") or "")

    def blocked(self, ip: str) -> bool:
        state, error = self._load_for_check()
        if error or state is None:
            return True
        return _is_blocked(state, ip, self._now())

    def request_verdict(self, ip: str = "") -> str:
        """Return ``ok``, ``locked`` or ``blocked``. Unreadable state fails closed."""
        state, error = self._load_for_check()
        if error or state is None:
            return "locked"
        if (state.get("lockdown") or {}).get("active"):
            return "locked"
        if self._is_blocked_state(state, ip):
            return "blocked"
        return "ok"

    def _is_blocked_state(self, state: Dict[str, Any], ip: str) -> bool:
        return _is_blocked(state, ip, self._now())

    # -- decoy checks -----------------------------------------------------
    def is_decoy_token(
        self, token: Any, kinds: Optional[Sequence[str]] = None
    ) -> bool:
        if not isinstance(token, str) or not token.strip():
            return False
        state, error = self._load_for_check()
        if error or state is None:
            return False
        allowed = set(kinds) if kinds is not None else set(TOKEN_DECOY_KINDS)
        digest = _digest_text(token)
        for record in _decoy_records(state):
            if record.get("kind") not in allowed:
                continue
            if hmac.compare_digest(str(record.get("digest") or ""), digest):
                return True
        return False

    def is_decoy_node(
        self, node_id: Any = "", pub: Any = "", box: Any = ""
    ) -> bool:
        """True when a node id or public key matches a decoy identity."""
        wanted = {
            "node_id": _clean(node_id, 160),
            "pub": _clean(pub, 160),
            "box": _clean(box, 160),
        }
        if not any(wanted.values()):
            return False
        state, error = self._load_for_check()
        if error or state is None:
            return False
        for record in _decoy_records(state):
            if record.get("kind") != "identity":
                continue
            for field, value in wanted.items():
                if value and record.get(field) and hmac.compare_digest(
                    str(record.get(field)), value
                ):
                    return True
        return False

    def is_decoy_bytes(self, raw: Any) -> bool:
        """True when file content matches a decoy key file (for example a backup key)."""
        if not isinstance(raw, (bytes, bytearray)):
            return False
        state, error = self._load_for_check()
        if error or state is None:
            return False
        digest = _digest_bytes(bytes(raw))
        for record in _decoy_records(state):
            if record.get("kind") not in (
                "backup_signing_key",
                "channel_key",
                "hub_token",
                "sync_token",
                "fleet_token",
                "identity",
            ):
                continue
            if hmac.compare_digest(str(record.get("digest") or ""), digest):
                return True
        return False

    # -- summary and status ----------------------------------------------
    def summary(self) -> Dict[str, Any]:
        now = self._now()
        state, error = self._load_for_check()
        if error or state is None:
            return {
                "state_ok": False,
                "state_error": error,
                "generation": 0,
                "rotation_count": 0,
                "rotated_iso": "",
                "locked_down": True,
                "lockdown_reason": "security state is unreadable; failing closed",
                "blocked_count": 0,
                "decoys_active": 0,
                "decoys_retired": 0,
                "restart_required": False,
            }
        lockdown = state.get("lockdown") or {}
        decoys = state.get("decoys") or {}
        active_blocks = [
            entry for entry in state.get("blocks") or [] if _number(entry.get("until")) > now
        ]
        return {
            "state_ok": True,
            "state_error": "",
            "generation": _int(state.get("generation")),
            "rotation_count": _int(state.get("rotation_count")),
            "rotated_at": _number(state.get("rotated_at")),
            "rotated_iso": str(state.get("rotated_iso") or ""),
            "last_reason": str(state.get("last_reason") or ""),
            "last_node_id": str(state.get("last_node_id") or ""),
            "last_node_name": str(state.get("last_node_name") or ""),
            "lockdown": dict(lockdown),
            "locked_down": bool(lockdown.get("active")),
            "lockdown_reason": str(lockdown.get("reason") or ""),
            "lockdown_since_iso": str(lockdown.get("since_iso") or ""),
            "blocked_count": len(active_blocks),
            "decoys_active": len(decoys.get("active") or []),
            "decoys_retired": len(decoys.get("retired") or []),
            "restart_required": bool(state.get("restart_required")),
        }

    def status(self) -> Dict[str, Any]:
        now = self._now()
        state, error = self._load_for_check()
        if error or state is None:
            base = self.summary()
            base.update({"note": RESPONSE_NOTE, "incidents": [], "incident_count": 0, "blocked": []})
            return base
        lockdown = state.get("lockdown") or {}
        active_blocks = [
            dict(entry)
            for entry in state.get("blocks") or []
            if _number(entry.get("until")) > now
        ]
        incidents = list(state.get("incidents") or [])
        decoys = state.get("decoys") or {}
        payload = self.summary()
        payload.update(
            {
                "state_error": "",
                "lockdown": dict(lockdown),
                "locked_down": bool(lockdown.get("active")),
                "blocked": active_blocks,
                "blocked_count": len(active_blocks),
                "incidents": incidents[-STATUS_INCIDENTS:],
                "incident_count": len(incidents),
                "decoys": {
                    "active": len(decoys.get("active") or []),
                    "retired": len(decoys.get("retired") or []),
                    "kinds": sorted(
                        {
                            str(record.get("kind") or "")
                            for record in _decoy_records(state)
                            if record.get("kind")
                        }
                    ),
                },
                "history": list(state.get("history") or [])[-10:],
                "note": RESPONSE_NOTE,
            }
        )
        return payload

    # -- state-changing responses ----------------------------------------
    def lockdown(self, reason: str = "local operator", source: str = "") -> Dict[str, Any]:
        """Fail closed now. This does not rotate keys."""
        now = self._now()
        reason_text = _clean(reason, 120) or "local operator"
        source_text = _clean(source, 80)
        with _exclusive(lock_path(self.config)):
            try:
                state = _read_state_unlocked(self.config, now)
            except RotationError:
                state = _default_state(now)
            if not (state.get("lockdown") or {}).get("active"):
                state["lockdown"] = {
                    "active": True,
                    "reason": reason_text,
                    "since": now,
                    "since_iso": _iso(now),
                    "operator": True,
                    "tripwire": False,
                }
            state["updated_at"] = now
            _save_state_unlocked(self.config, state)
        _add_notice(
            self.config,
            "security",
            "security:lockdown",
            "Security lockdown is active",
            f"Reason: {reason_text}. Inbound OffGrid services fail closed until the local "
            "operator runs `offgrid security unlock` (or rotates keys).",
        )
        return self.status()

    def unlock(self) -> Dict[str, Any]:
        """Clear a lockdown after the local operator has checked the machine."""
        now = self._now()
        with _exclusive(lock_path(self.config)):
            state = _read_state_unlocked(self.config, now)
            state["lockdown"] = {
                "active": False,
                "reason": "",
                "since": 0.0,
                "since_iso": "",
                "operator": False,
                "tripwire": False,
            }
            state["updated_at"] = now
            _save_state_unlocked(self.config, state)
        _add_notice(
            self.config,
            "security",
            "security:unlock",
            "Security lockdown cleared",
            "The local operator cleared the lockdown. Running OffGrid services load the "
            "current keys automatically; start any service that stopped during lockdown.",
        )
        return self.status()

    def unblock(self, target: str = "all") -> Dict[str, Any]:
        """Remove one blocked address or all active blocks. Returns public status."""
        now = self._now()
        wanted = _clean(target, 80).lower()
        if not wanted:
            raise RotationError("specify an IP address, or 'all'")
        removed = 0
        with _exclusive(lock_path(self.config)):
            state = _read_state_unlocked(self.config, now)
            before = len(state["blocks"])
            if wanted in ("all", "*"):
                state["blocks"] = []
            else:
                state["blocks"] = [
                    entry
                    for entry in state["blocks"]
                    if _clean(entry.get("ip"), 80).lower() != wanted
                ]
            removed = before - len(state["blocks"])
            state["updated_at"] = now
            _save_state_unlocked(self.config, state)
        payload = self.status()
        payload["unblocked"] = removed
        return payload

    def tripwire(
        self,
        kind: str,
        source: str = "",
        detail: str = "",
        *,
        auto_rotate: bool = True,
    ) -> Dict[str, Any]:
        """Respond to a decoy key use: block, lock down, record and rotate."""
        now = self._now()
        kind_text = _clean(kind, 80) or "decoy"
        source_text = _clean(source, 80) or "local"
        detail_text = _clean(detail, 200)
        already = False
        incident: Optional[Dict[str, Any]] = None
        with _exclusive(lock_path(self.config)):
            try:
                state = _read_state_unlocked(self.config, now)
            except RotationError:
                state = _default_state(now)
            current_lock = state.get("lockdown") or {}
            already = bool(current_lock.get("active") and current_lock.get("tripwire"))
            _add_block(state, source_text, f"tripwire:{kind_text}", now)
            if not already:
                state["lockdown"] = {
                    "active": True,
                    "reason": f"tripwire:{kind_text}",
                    "since": now,
                    "since_iso": _iso(now),
                    "operator": False,
                    "tripwire": True,
                }
                incident = {
                    "t": now,
                    "t_iso": _iso(now),
                    "kind": kind_text,
                    "source": source_text,
                    "detail": detail_text,
                    "action": "lockdown_and_rotate" if auto_rotate else "lockdown",
                }
                incidents = list(state.get("incidents") or [])
                incidents.append(incident)
                state["incidents"] = incidents[-MAX_INCIDENTS:]
            state["updated_at"] = now
            _save_state_unlocked(self.config, state)

        if already:
            return {
                "tripwire": True,
                "already_handled": True,
                "kind": kind_text,
                "source": source_text,
                "locked_down": True,
                "rotation": None,
                "rotation_error": "",
                "status": self.status(),
            }

        rotation: Optional[Dict[str, Any]] = None
        rotation_error = ""
        if auto_rotate:
            try:
                rotation = KeyRotator(self.config, clock=self._clock).rotate(
                    reason=f"tripwire:{kind_text}",
                    unlock=False,
                    source=source_text,
                    detail=detail_text,
                )
            except Exception as exc:
                rotation_error = _clean(exc, 300) or "rotation failed"
                _add_notice(
                    self.config,
                    "security",
                    f"security:tripwire-failed:{int(now)}",
                    "Decoy key used: lockdown active, key rotation failed",
                    f"Kind: {kind_text}. Source: {source_text}. "
                    f"Lockdown is active and servers fail closed. Error: {rotation_error}. "
                    "Run `offgrid security rotate` locally after checking the machine.",
                )
        payload = {
            "tripwire": True,
            "already_handled": False,
            "kind": kind_text,
            "source": source_text,
            "incident": incident,
            "locked_down": True,
            "rotation": rotation,
            "rotation_error": rotation_error,
            "status": self.status(),
        }
        return payload


# ---------------------------------------------------------------------------
# rotation
# ---------------------------------------------------------------------------
def _count_hub_file(path: Path) -> Tuple[int, int]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return 0, 0
    if not isinstance(data, dict):
        return 0, 0
    peers = data.get("peers")
    invites = data.get("invites")
    return (
        len(peers) if isinstance(peers, list) else 0,
        len(invites) if isinstance(invites, list) else 0,
    )


def _count_fleet_peers(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return 0
    peers = data.get("peers") if isinstance(data, dict) else None
    return len(peers) if isinstance(peers, list) else 0


def _existing_hub_name(hub: Path) -> str:
    try:
        data = json.loads((hub / "identity.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            name = _clean(data.get("name"), 80)
            if name:
                return name
    except (OSError, ValueError, UnicodeError):
        pass
    return _clean(socket.gethostname(), 80) or "offgrid"


def _rotate_backup_key(path: Path, root: Path) -> None:
    path = Path(path)
    _refuse_symlink_chain(root, path)
    if path.exists() and not path.is_file():
        raise RotationError(f"backup signing key is not a regular file: {path}")
    _write_atomic_private(path, secrets.token_hex(32) + "\n", make_parent_private=False)


def _make_decoys(
    config: Any,
    honey: Path,
    identity: Any,
    now: float,
    generation: int,
    hub_url: str,
) -> List[Dict[str, Any]]:
    """Write valid-looking false credentials and return their detection records."""
    from .hub import encode_invite

    fake_identity = identity.generate("offgrid-recovery")
    fake_created = now - 86400 * 37
    fake_identity_json = {
        "offgrid_hub": 2,
        "version": 2,
        "node_id": fake_identity.node_id,
        "name": fake_identity.name,
        "created": fake_created,
        "sign_priv": b64e(fake_identity.sign_priv),
        "box_priv": b64e(fake_identity.box_priv),
        "sign_pub": b64e(fake_identity.sign_pub),
        "box_pub": b64e(fake_identity.box_pub),
    }
    fake_hub_token = secrets.token_urlsafe(32)
    fake_sync_token = secrets.token_urlsafe(32)
    fake_fleet_token = secrets.token_urlsafe(32)
    fake_backup_key = secrets.token_hex(32)
    fake_channel_key = b64e(new_channel_key())
    invite_expiry = now + 365 * 86400
    fake_invite = encode_invite(
        {
            "offgrid_hub": 2,
            "url": hub_url,
            "token": fake_hub_token,
            "node_id": fake_identity.node_id,
            "name": fake_identity.name,
            "pub": b64e(fake_identity.sign_pub),
            "box": b64e(fake_identity.box_pub),
            "exp": invite_expiry,
        }
    )
    files = {
        "hub-identity.json": json.dumps(fake_identity_json, indent=2) + "\n",
        "hub-token.txt": fake_hub_token + "\n",
        "sync-token.txt": fake_sync_token + "\n",
        "fleet-token.txt": fake_fleet_token + "\n",
        "backup-signing.key": fake_backup_key + "\n",
        "channel.key": fake_channel_key + "\n",
        "invite-code.txt": fake_invite + "\n",
    }
    for name, text in files.items():
        _write_atomic_private(honey / name, text)

    def record(kind: str, digest: str, file_name: str, **extra: Any) -> Dict[str, Any]:
        item = {
            "kind": kind,
            "digest": digest,
            "file": file_name,
            "created": now,
            "generation": generation,
        }
        item.update(extra)
        return item

    return [
        record(
            "identity",
            _digest_text(files["hub-identity.json"]),
            "hub-identity.json",
            node_id=fake_identity.node_id,
            pub=b64e(fake_identity.sign_pub),
            box=b64e(fake_identity.box_pub),
        ),
        record("hub_token", _digest_text(fake_hub_token), "hub-token.txt"),
        record("sync_token", _digest_text(fake_sync_token), "sync-token.txt"),
        record("fleet_token", _digest_text(fake_fleet_token), "fleet-token.txt"),
        record(
            "backup_signing_key",
            _digest_bytes((fake_backup_key + "\n").encode("utf-8")),
            "backup-signing.key",
        ),
        record("channel_key", _digest_text(fake_channel_key), "channel.key"),
    ]


class KeyRotator:
    """Rotate every OffGrid-issued credential and reset local trust state."""

    def __init__(self, config: Any, clock: Optional[Callable[[], float]] = None) -> None:
        self.config = config
        self.workspace = _workspace_root(config)
        self._clock = clock

    def _now(self) -> float:
        return _now_from(self._clock)

    def rotate(
        self,
        reason: str = "button",
        *,
        unlock: bool = True,
        backup_key: Optional[Path] = None,
        source: str = "",
        detail: str = "",
    ) -> Dict[str, Any]:
        now = self._now()
        reason_text = _clean(reason, 120) or "button"
        source_text = _clean(source, 80)
        root = self.workspace
        secdir = security_dir(self.config)
        honey = honey_dir(self.config)
        hub = _hub_dir(self.config)
        sync_path = _sync_token_path(self.config)
        fleet_path = _fleet_token_path(self.config)
        fleet_file = _fleet_file_path(self.config)
        identity_path = hub / "identity.json"
        peers_path = hub / "peers.json"
        db_paths = [hub / "hub.db", hub / "hub.db-wal", hub / "hub.db-shm"]

        managed = [
            secdir,
            honey,
            state_path(self.config),
            lock_path(self.config),
            hub,
            identity_path,
            peers_path,
            sync_path,
            fleet_path,
            fleet_file,
            *db_paths,
        ]
        if backup_key is not None:
            managed.append(Path(backup_key))
        for path in managed:
            _refuse_symlink_chain(root, path)
        _ensure_safe_dir(root, secdir)
        _ensure_safe_dir(root, hub)
        _ensure_safe_dir(root, honey)
        if sync_path.parent != secdir:
            _refuse_symlink_chain(root, sync_path.parent)
            if sync_path.parent == root or root in sync_path.parent.parents:
                ensure_private_dir(sync_path.parent)
        if backup_key is not None:
            key_path = Path(backup_key)
            if not key_path.parent.is_dir():
                raise RotationError(
                    f"backup signing key directory does not exist: {key_path.parent}"
                )

        warnings: List[str] = []
        if os.environ.get("OFFGRID_SYNC_TOKEN", "").strip():
            warnings.append(
                "OFFGRID_SYNC_TOKEN is set and overrides the rotated sync token; running sync "
                "servers keep using that override token, so update or remove it"
            )
        if str(getattr(self.config, "fleet_token", "") or "").strip():
            warnings.append(
                "fleet_token from config or OFFGRID_FLEET_TOKEN is set and overrides the rotated "
                "fleet token; running fleet servers keep using that override token, so update it"
            )
        if str(getattr(self.config, "api_key", "") or "").strip():
            warnings.append(
                "a model api_key is configured outside this rotation; rotate it with the provider if it may have leaked"
            )

        from .hub import Identity, record_event

        hub_url = f"http://127.0.0.1:{int(getattr(self.config, 'hub_port', 8779) or 8779)}"
        with _exclusive(lock_path(self.config)):
            try:
                state = _read_state_unlocked(self.config, now)
            except RotationError:
                state = _default_state(now)
            existing_name = _existing_hub_name(hub)
            new_identity = Identity.generate(existing_name)
            new_identity.path = identity_path

            old_peers, old_invites = _count_hub_file(peers_path)
            old_fleet_peers = _count_fleet_peers(fleet_file)
            new_generation = _int(state.get("generation")) + 1

            # Hub identity and peer links.
            new_identity.save()
            _write_atomic_private(
                peers_path,
                json.dumps({"version": 2, "peers": [], "invites": []}, indent=2) + "\n",
            )

            # Hub store holds channel keys, inbox, alerts and outbox entries.
            hub_state_reset = True
            for db_path in db_paths:
                try:
                    if db_path.exists():
                        if db_path.is_dir():
                            raise OSError("is a directory")
                        db_path.unlink()
                except OSError as exc:
                    hub_state_reset = False
                    warnings.append(
                        f"could not clear {db_path.name} ({exc}); stop running servers and rotate again"
                    )

            # Sync token and fleet token.
            _write_atomic_private(sync_path, secrets.token_urlsafe(32) + "\n", make_parent_private=False)
            _write_atomic_private(fleet_path, secrets.token_urlsafe(32) + "\n")
            _write_atomic_private(
                fleet_file, json.dumps({"peers": []}, indent=2) + "\n"
            )

            # Paired phone/laptop tokens are OffGrid-issued credentials too.
            pairing_cleared = 0
            try:
                from .pairing import reset_pairing

                pairing_cleared = int(reset_pairing(self.config))
            except Exception as exc:
                warnings.append(
                    "could not revoke paired devices ("
                    f"{_clean(exc, 120) or 'pairing state unreadable'}); run "
                    "`offgrid home pair devices` and revoke them"
                )

            backup_rotated = False
            if backup_key is not None:
                _rotate_backup_key(Path(backup_key), root)
                backup_rotated = True
                warnings.append("backups signed with the old backup key must be re-signed")

            # Refresh decoys. Retire old records (bounded) so an older bait key
            # still trips the guard if a thief uses it later.
            old_decoys = state.get("decoys") or {}
            retired = (
                list(old_decoys.get("retired") or [])
                + list(old_decoys.get("active") or [])
            )[-MAX_RETIRED_DECOYS:]
            active = _make_decoys(
                self.config, honey, Identity, now, new_generation, hub_url
            )

            state["version"] = STATE_VERSION
            state["generation"] = new_generation
            state["rotation_count"] = _int(state.get("rotation_count")) + 1
            state["rotated_at"] = now
            state["rotated_iso"] = _iso(now)
            state["last_reason"] = reason_text
            state["last_node_id"] = new_identity.node_id
            state["last_node_name"] = new_identity.name
            state["restart_required"] = True
            state["updated_at"] = now
            if unlock:
                state["lockdown"] = {
                    "active": False,
                    "reason": "",
                    "since": 0.0,
                    "since_iso": "",
                    "operator": False,
                    "tripwire": False,
                }
            state["decoys"] = {"active": active, "retired": retired}
            counts = {
                "hub_peers_cleared": old_peers,
                "hub_invites_cleared": old_invites,
                "fleet_peers_cleared": old_fleet_peers,
                "hub_state_reset": 1 if hub_state_reset else 0,
                "decoys_created": len(active),
                "backup_key_rotated": 1 if backup_rotated else 0,
                "pairing_devices_cleared": pairing_cleared,
            }
            history = list(state.get("history") or [])
            history.append(
                {
                    "generation": new_generation,
                    "rotated_at": now,
                    "rotated_iso": _iso(now),
                    "reason": reason_text,
                    "node_id": new_identity.node_id,
                    "counts": counts,
                }
            )
            state["history"] = history[-MAX_HISTORY:]
            _save_state_unlocked(self.config, state)

        # Audit event in the hub directory (never contains keys or tokens).
        try:
            record_event(
                hub,
                "key_rotation",
                peer=reason_text[:64],
                counts={
                    "generation": new_generation,
                    "hub_peers_cleared": old_peers,
                    "hub_invites_cleared": old_invites,
                    "fleet_peers_cleared": old_fleet_peers,
                    "hub_state_reset": 1 if hub_state_reset else 0,
                    "pairing_devices_cleared": pairing_cleared,
                },
            )
        except Exception:
            pass

        tripwire_mode = reason_text.startswith("tripwire:")
        if tripwire_mode:
            title = "Decoy key used: keys rotated and system locked down"
        else:
            title = "Keys rotated and local security reset"
        detail_text = (
            f"Key generation {new_generation}. Peer links, invites and channels were cleared; "
            "sync and fleet tokens were rotated; paired phone/laptop devices were revoked; "
            "decoy keys were refreshed. Running hub, sync, fleet and pairing servers load the "
            "new keys automatically without a restart; start again only a server that had stopped."
        )
        if source_text:
            detail_text += f" Trigger: {reason_text} from {source_text}."
        if detail:
            detail_text += f" Detail: {_clean(detail, 200)}"
        if warnings:
            detail_text += " Warnings: " + "; ".join(warnings[:3])
        _add_notice(
            self.config,
            "security",
            f"security:rotation:{new_generation}",
            title,
            detail_text,
        )

        return {
            "rotated": True,
            "reason": reason_text,
            "generation": new_generation,
            "rotated_at": now,
            "rotated_iso": _iso(now),
            "node_id": new_identity.node_id,
            "node_name": new_identity.name,
            "reset": {
                "hub_identity": True,
                "hub_peers_cleared": old_peers,
                "hub_invites_cleared": old_invites,
                "hub_state_reset": hub_state_reset,
                "sync_token_rotated": True,
                "fleet_token_rotated": True,
                "fleet_peers_cleared": old_fleet_peers,
                "backup_key_rotated": backup_rotated,
                "decoys_created": len(active),
                "pairing_devices_cleared": pairing_cleared,
            },
            "lockdown": bool((state.get("lockdown") or {}).get("active")),
            "restart_required": True,
            "live_reload": True,
            "warnings": warnings,
            "note": ROTATION_NOTE,
        }


def rotate_keys(config: Any, reason: str = "button", **kwargs: Any) -> Dict[str, Any]:
    """Convenience wrapper for one-action rotation."""
    return KeyRotator(config).rotate(reason, **kwargs)


def key_status(config: Any) -> Dict[str, Any]:
    """Read-only public security key status."""
    return SecurityGuard(config).status()
