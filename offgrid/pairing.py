"""Local LAN pairing for a phone or laptop, with alerts and dictation.

A paired device is a small, limited companion for one OffGrid system on the
same private local network. It can read a snapshot of local alerts, send
dictation text that stays local, and download only incident clips that the
operator explicitly allowed to be shared. It cannot run a command, change a
setting, delete anything, read back other dictation or control hardware.

The server is off unless the local operator starts it. Pairing needs a
one-time code made locally; the device exchanges it for a bearer token that is
shown once and stored locally as a SHA-256 digest only. Private state lives in
``.offgrid/pairing/state.json`` (mode 0600, directory 0700) and is written
atomically. A corrupt, unreadable or symlinked state path fails closed.

Honest limits (also returned by ``PAIRING_NOTE`` and shown on the page):

- local private network addresses only; public source addresses are refused;
- the HTTP server is plain text, not TLS. Use it only on a trusted private LAN
  or VPN, never port-forward it;
- a paired device holds a bearer token, so anyone who copies the token can act
  as that device until the operator revokes it or rotates keys;
- there is no phone app: a small self-contained page in a browser is provided;
- alerts are a read-only snapshot, not a remote acknowledge or delete;
- dictation is stored locally for the operator to read and is never executed;
- shared footage needs the ledger sharing opt-in, a per-incident share opt-in
  and the server's explicit ``share_footage`` permission.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .private import ensure_private_dir, harden_file

try:  # POSIX advisory lock for state writes
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:  # Windows advisory lock for state writes
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

PAIRING_VERSION = 1
DEFAULT_PAIRING_DIR = ".offgrid/pairing"
STATE_FILE = "state.json"
LOCK_FILE = "lock"
MAX_STATE_BYTES = 16 * 1024 * 1024
MAX_DEVICES = 32
MAX_CODES = 20
MAX_DICTATION = 500
MAX_DICTATION_CHARS = 4000
MAX_DEVICE_NAME = 60
MAX_CODE_NAME = 60
DEFAULT_CODE_TTL = 300
MAX_CODE_TTL = 3600
MAX_ALERTS = 200
MAX_SHARED_INCIDENTS = 200
MAX_INLINE_CLIP_BYTES = 64 * 1024 * 1024
STREAM_CHUNK = 64 * 1024
MAX_BODY = 64 * 1024
DEFAULT_PORT = 8780
LAST_SEEN_UPDATE_SECONDS = 30.0
CLAIM_BURST = 12
CLAIM_REFILL = 0.2
AUTH_BURST = 30
AUTH_REFILL = 0.5

PAIRING_NOTE = (
    "Local network pairing only. HTTP is not encrypted: use it only on a trusted "
    "private LAN and never port-forward it. Paired devices hold bearer tokens. "
    "The pairing server is off until the local operator starts it. There is no "
    "phone app and no remote shell, settings change, delete or control. Alerts "
    "are a read-only snapshot; dictation is stored locally and never executed; "
    "shared footage needs system opt-in, per-incident opt-in and server "
    "permission. Revoke a lost device locally; key rotation clears all paired "
    "devices and codes."
)

ALERTS_NOTE = (
    "Read-only snapshot of unread local notices, recent security incidents and "
    "recent evidence incidents. Acknowledge notices on the local system. Dictation "
    "is not readable from this endpoint."
)

CLAIM_NOTE = (
    "Store this device token only on this device. It is shown once and cannot "
    "be recovered. Revoke the device locally if it is lost."
)

FOOTAGE_NOTE = (
    "Only incidents marked okay to share are listed. Shared footage also needs "
    "sharing turned on for the local system and for this server. Downloads need "
    "the same device token."
)

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_STATE_THREAD_LOCK = threading.RLock()


class PairingError(Exception):
    """Pairing input was refused, or a clip cannot be shared."""


class PairingStateError(PairingError):
    """The private pairing state is corrupt, unreadable or unsafe to use."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _workspace_root(config: Any) -> Path:
    return Path(getattr(config, "workspace", ".") or ".").expanduser().resolve()


def pairing_dir(config: Any) -> Path:
    """Return the private pairing directory for one workspace."""
    raw = str(getattr(config, "pairing_dir", "") or DEFAULT_PAIRING_DIR)
    path = Path(raw).expanduser()
    if path.is_absolute():
        return path
    return Path(getattr(config, "workspace", ".") or ".").expanduser() / path


def state_path(config: Any) -> Path:
    return pairing_dir(config) / STATE_FILE


def _now_from(clock: Optional[Callable[[], float]]) -> float:
    if clock is None:
        return time.time()
    try:
        value = float(clock())
    except Exception:
        return time.time()
    return value if math.isfinite(value) else time.time()


def _iso(timestamp: Any) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(timestamp)))
    except (OverflowError, OSError, TypeError, ValueError):
        return ""


def _clean(value: Any, limit: int, *, multiline: bool = False) -> str:
    """UTF-8 safe text with controls removed, bounded to *limit* characters."""
    if value is None:
        text = ""
    elif isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = str(value)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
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
    cleaned = "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text)
    return " ".join(cleaned.split())[:limit]


def _number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _digest_text(value: Any) -> str:
    return hashlib.sha256(str(value or "").strip().encode("utf-8")).hexdigest()


def _normalise_code(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    raw = "".join(ch for ch in value if ch not in " \t\r\n-")
    return raw.upper()[:32]


def _new_code() -> Tuple[str, str]:
    """Return ``(shown, normalised)`` for a fresh one-time pairing code."""
    raw = secrets.token_hex(4).upper()
    return f"{raw[:4]}-{raw[4:]}", raw


def _is_hex_digest(value: str) -> bool:
    return len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


def _safe_filename(value: Any) -> str:
    base = Path(str(value or "clip.bin")).name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._") or "clip.bin"
    return cleaned[:80]


def _download_name(incident_id: int, clip_id: int, original: Any) -> str:
    return (
        f"incident-{int(incident_id):06d}-clip-{int(clip_id):06d}-"
        f"{_safe_filename(original)}"
    )[:120]


def _refuse_symlink_chain(root: Path, path: Path) -> None:
    """Refuse a managed path or any workspace parent that is a symlink."""
    path = Path(path)
    try:
        relative = path.relative_to(root)
    except ValueError:
        if path.is_symlink():
            raise PairingStateError(f"refusing a symlinked path: {path}") from None
        parent = path.parent
        if parent.exists() and parent.is_symlink():
            raise PairingStateError(f"refusing a symlinked path: {parent}") from None
        return
    current = Path(root)
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise PairingStateError(f"refusing a symlinked path: {current}") from None


def _default_state(now: float) -> Dict[str, Any]:
    return {
        "version": PAIRING_VERSION,
        "updated": now,
        "devices": [],
        "codes": [],
        "dictation": [],
    }


def _clean_digest(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if _is_hex_digest(text) else ""


def _normalise_state(raw: Any, now: float) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise PairingStateError("pairing state is corrupt; refusing to continue")
    try:
        version = int(raw.get("version", PAIRING_VERSION))
    except (TypeError, ValueError):
        raise PairingStateError("pairing state version is invalid") from None
    if version > PAIRING_VERSION:
        raise PairingStateError(
            f"pairing state was written by a newer OffGrid (version {version})"
        )
    devices_raw = raw.get("devices", [])
    codes_raw = raw.get("codes", [])
    dictation_raw = raw.get("dictation", [])
    if not isinstance(devices_raw, list) or not isinstance(codes_raw, list) or not isinstance(dictation_raw, list):
        raise PairingStateError("pairing state lists are corrupt; refusing to continue")

    devices: List[Dict[str, Any]] = []
    seen_ids = set()
    seen_digests = set()
    for entry in devices_raw:
        if not isinstance(entry, dict):
            continue
        device_id = _clean(entry.get("id"), 40)
        digest = _clean_digest(entry.get("token_digest"))
        if not device_id or not digest or device_id in seen_ids or digest in seen_digests:
            continue
        created = _number(entry.get("created"), now)
        last_seen = _number(entry.get("last_seen"), 0.0)
        if last_seen < 0:
            last_seen = 0.0
        seen_ids.add(device_id)
        seen_digests.add(digest)
        devices.append(
            {
                "id": device_id,
                "name": _clean(entry.get("name"), MAX_DEVICE_NAME) or "device",
                "token_digest": digest,
                "created": created,
                "created_iso": _clean(entry.get("created_iso"), 40) or _iso(created),
                "last_seen": last_seen,
                "last_seen_iso": _clean(entry.get("last_seen_iso"), 40)
                or (_iso(last_seen) if last_seen else ""),
            }
        )
    devices.sort(key=lambda item: item["created"])
    state_devices = devices[-MAX_DEVICES:]

    codes: List[Dict[str, Any]] = []
    seen_code_digests = set()
    for entry in codes_raw:
        if not isinstance(entry, dict):
            continue
        digest = _clean_digest(entry.get("digest"))
        if not digest or digest in seen_code_digests:
            continue
        created = _number(entry.get("created"), now)
        expires = _number(entry.get("expires"), 0.0)
        if expires <= 0:
            continue
        seen_code_digests.add(digest)
        codes.append(
            {
                "digest": digest,
                "name": _clean(entry.get("name"), MAX_CODE_NAME),
                "created": created,
                "expires": expires,
            }
        )
    codes.sort(key=lambda item: item["expires"])
    state_codes = codes[-MAX_CODES:]

    dictation: List[Dict[str, Any]] = []
    for entry in dictation_raw:
        if not isinstance(entry, dict):
            continue
        ident = _clean(entry.get("id"), 80)
        text = _clean(entry.get("text"), MAX_DICTATION_CHARS, multiline=True)
        if not ident or not text:
            continue
        created = _number(entry.get("created"), now)
        dictation.append(
            {
                "id": ident,
                "device_id": _clean(entry.get("device_id"), 40),
                "device": _clean(entry.get("device"), MAX_DEVICE_NAME) or "device",
                "text": text,
                "created": created,
                "created_iso": _clean(entry.get("created_iso"), 40) or _iso(created),
            }
        )
    dictation.sort(key=lambda item: item["created"])
    state_dictation = dictation[-MAX_DICTATION:]

    return {
        "version": PAIRING_VERSION,
        "updated": now,
        "devices": state_devices,
        "codes": state_codes,
        "dictation": state_dictation,
    }


def _load_state(path: Path, root: Path, now: float) -> Dict[str, Any]:
    _refuse_symlink_chain(root, path)
    try:
        if path.is_symlink():
            raise PairingStateError("pairing state path is a symlink; refusing to read")
        if not path.exists():
            return _default_state(now)
        if not path.is_file():
            raise PairingStateError("pairing state path is not a regular file")
        if path.stat().st_size > MAX_STATE_BYTES:
            raise PairingStateError("pairing state is too large")
        raw_text = path.read_text(encoding="utf-8")
    except PairingStateError:
        raise
    except (OSError, UnicodeError) as exc:
        raise PairingStateError(
            f"pairing state is unreadable; refusing to continue: {exc}"
        ) from None
    try:
        raw = json.loads(raw_text)
    except ValueError as exc:
        raise PairingStateError(
            f"pairing state is corrupt; refusing to continue: {exc}"
        ) from None
    return _normalise_state(raw, now)


def _save_state(path: Path, root: Path, state: Dict[str, Any]) -> None:
    _refuse_symlink_chain(root, path)
    if path.is_symlink():
        raise PairingStateError("pairing state path is a symlink; refusing to write")
    if path.exists() and not path.is_file():
        raise PairingStateError("pairing state path is not a regular file")
    try:
        payload = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        blob = payload.encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise PairingStateError(f"could not encode pairing state: {exc}") from None
    if len(blob) > MAX_STATE_BYTES:
        raise PairingStateError("pairing state would be too large")
    parent = path.parent
    if parent.exists() and parent.is_symlink():
        raise PairingStateError(f"refusing a symlinked path: {parent}")
    try:
        ensure_private_dir(parent)
    except OSError as exc:
        raise PairingStateError(f"could not create pairing directory: {exc}") from None
    temp = parent / f".{path.name}.tmp-{os.getpid()}-{secrets.token_hex(4)}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    descriptor = None
    try:
        descriptor = os.open(str(temp), flags, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None
            handle.write(blob)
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
        raise PairingStateError(f"could not write pairing state: {exc}") from None


@contextlib.contextmanager
def _exclusive(lock_path: Path) -> Iterator[None]:
    """Serialise state changes across threads and processes."""
    with _STATE_THREAD_LOCK:
        if lock_path.is_symlink():
            raise PairingStateError(f"refusing a symlinked lock file: {lock_path}")
        try:
            ensure_private_dir(lock_path.parent)
            handle = open(lock_path, "a+b")
            harden_file(lock_path, 0o600)
        except OSError as exc:
            raise PairingStateError(f"could not open pairing state lock: {exc}") from None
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


def _prune_codes(state: Dict[str, Any], now: float) -> None:
    state["codes"] = [
        code for code in state.get("codes") or [] if float(code.get("expires") or 0) > now
    ]


def _public_device(device: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(device.get("id") or ""),
        "name": str(device.get("name") or "device"),
        "created": float(device.get("created") or 0.0),
        "created_iso": str(device.get("created_iso") or _iso(device.get("created") or 0.0)),
        "last_seen": float(device.get("last_seen") or 0.0),
        "last_seen_iso": str(device.get("last_seen_iso") or ""),
    }


# ---------------------------------------------------------------------------
# private source check
# ---------------------------------------------------------------------------
def is_private_source(ip: Any) -> bool:
    """True only for loopback, RFC1918, unique-local or link-local addresses.

    Public, unspecified, multicast and reserved addresses are refused. An
    IPv4-mapped IPv6 address is checked as its IPv4 address.
    """
    text = str(ip or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if not text or "%" in text:
        # A scoped IPv6 address with a zone id is link-local with a local
        # interface name; accept only the plain address form for clarity.
        if "%" in text:
            text = text.split("%", 1)[0]
        if not text:
            return False
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        mapped = address.ipv4_mapped
        if mapped is not None:
            address = mapped
        elif address.sixtofour is not None:
            return False
    if address.is_unspecified or address.is_multicast:
        return False
    if address.is_loopback or address.is_link_local:
        return True
    if address.is_reserved:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        private_nets = (
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"),
        )
        return any(address in network for network in private_nets)
    # IPv6 unique local addresses (fc00::/7).
    return address in ipaddress.ip_network("fc00::/7")


# ---------------------------------------------------------------------------
# pairing service
# ---------------------------------------------------------------------------
class PairingService:
    """Private pairing state, device tokens, dictation and read-only snapshots."""

    def __init__(
        self,
        config: Any,
        clock: Optional[Callable[[], float]] = None,
        workspace: Any = None,
    ) -> None:
        self.config = config
        self._clock = clock
        if workspace is not None:
            root_value = getattr(workspace, "root", workspace)
            self.workspace = Path(root_value).expanduser().resolve()
            if str(getattr(config, "workspace", ".") or ".") != str(self.workspace):
                try:
                    import copy

                    cloned = copy.copy(config)
                    cloned.workspace = str(self.workspace)
                    self.config = cloned
                except Exception:
                    self.config = config
        else:
            self.workspace = _workspace_root(config)
        raw = str(getattr(self.config, "pairing_dir", "") or DEFAULT_PAIRING_DIR)
        directory = Path(raw).expanduser()
        self._state_dir = directory if directory.is_absolute() else self.workspace / directory
        self._state_path = self._state_dir / STATE_FILE
        self._lock_path = self._state_dir / LOCK_FILE

    # -- state helpers -----------------------------------------------------
    def _now(self) -> float:
        return _now_from(self._clock)

    def _load(self) -> Dict[str, Any]:
        return _load_state(self._state_path, self.workspace, self._now())

    def _save(self, state: Dict[str, Any]) -> None:
        _save_state(self._state_path, self.workspace, state)

    def _evidence_dir(self) -> Path:
        raw = str(
            getattr(self.config, "evidence_dir", ".offgrid/evidence")
            or ".offgrid/evidence"
        )
        path = Path(raw).expanduser()
        return path if path.is_absolute() else self.workspace / path

    # -- pairing codes and devices ----------------------------------------
    def create_code(
        self, name: str = "", ttl: Any = DEFAULT_CODE_TTL, source: str = ""
    ) -> Dict[str, Any]:
        """Create a one-time local pairing code. The code is shown once."""
        if ttl is None:
            ttl_seconds = DEFAULT_CODE_TTL
        else:
            try:
                value = float(ttl)
            except (TypeError, ValueError):
                raise PairingError(
                    f"pairing code lifetime must be between 1 and {MAX_CODE_TTL} seconds"
                ) from None
            if not math.isfinite(value) or value < 1 or value > MAX_CODE_TTL:
                raise PairingError(
                    f"pairing code lifetime must be between 1 and {MAX_CODE_TTL} seconds"
                )
            ttl_seconds = int(value)
        label = _clean(name, MAX_CODE_NAME)
        now = self._now()
        with _exclusive(self._lock_path):
            state = self._load()
            _prune_codes(state, now)
            if len(state["codes"]) >= MAX_CODES:
                raise PairingError(
                    "too many pending pairing codes; claim one or wait for one to expire"
                )
            digest = ""
            shown = ""
            for _ in range(8):
                shown, raw_code = _new_code()
                digest = _digest_text(raw_code)
                if not any(
                    hmac.compare_digest(str(entry.get("digest") or ""), digest)
                    for entry in state["codes"]
                ):
                    break
            else:
                raise PairingError("could not make a unique pairing code; try again")
            expires = now + ttl_seconds
            state["codes"].append(
                {
                    "digest": digest,
                    "name": label,
                    "created": now,
                    "expires": expires,
                }
            )
            state["updated"] = now
            self._save(state)
        return {
            "code": shown,
            "name": label,
            "ttl": ttl_seconds,
            "expires": expires,
            "expires_iso": _iso(expires),
            "note": (
                "Share this code with the device you want to pair. It works once "
                f"and expires in {ttl_seconds} second(s)."
            ),
        }

    def claim(
        self, code: Any, device_name: str = "", source: str = ""
    ) -> Dict[str, Any]:
        """Exchange a one-time code for a device id and bearer token."""
        normalised = _normalise_code(code)
        if not normalised:
            raise PairingError("pairing code is unknown or expired")
        digest = _digest_text(normalised)
        now = self._now()
        with _exclusive(self._lock_path):
            state = self._load()
            _prune_codes(state, now)
            found_index: Optional[int] = None
            for index, entry in enumerate(state["codes"]):
                if hmac.compare_digest(str(entry.get("digest") or ""), digest):
                    found_index = index
            if found_index is None:
                raise PairingError("pairing code is unknown or expired")
            if len(state["devices"]) >= MAX_DEVICES:
                raise PairingError(
                    "pairing is full; revoke an old device before pairing a new one"
                )
            code_entry = state["codes"].pop(found_index)
            name = (
                _clean(device_name, MAX_DEVICE_NAME)
                or str(code_entry.get("name") or "")
                or "device"
            )
            existing_ids = {str(item.get("id") or "") for item in state["devices"]}
            device_id = ""
            for _ in range(8):
                candidate = "dev-" + secrets.token_hex(6)
                if candidate not in existing_ids:
                    device_id = candidate
                    break
            if not device_id:
                raise PairingError("could not make a unique device id; try again")
            token = secrets.token_urlsafe(32)
            device = {
                "id": device_id,
                "name": name,
                "token_digest": _digest_text(token),
                "created": now,
                "created_iso": _iso(now),
                "last_seen": now,
                "last_seen_iso": _iso(now),
            }
            state["devices"].append(device)
            state["updated"] = now
            self._save(state)
        return {
            "device_id": device_id,
            "name": name,
            "token": token,
            "created": now,
            "created_iso": _iso(now),
            "note": CLAIM_NOTE,
        }

    def devices(self) -> List[Dict[str, Any]]:
        """Public-safe device list, newest first. Never includes tokens."""
        state = self._load()
        items = [_public_device(device) for device in state["devices"]]
        items.sort(key=lambda item: item["created"], reverse=True)
        return items

    def revoke(self, device_id: Any) -> bool:
        """Revoke one device token. Returns True when a device was removed."""
        wanted = _clean(device_id, 40)
        if not wanted:
            return False
        now = self._now()
        with _exclusive(self._lock_path):
            state = self._load()
            before = len(state["devices"])
            state["devices"] = [
                device for device in state["devices"] if str(device.get("id")) != wanted
            ]
            if len(state["devices"]) == before:
                return False
            state["updated"] = now
            self._save(state)
        return True

    def authenticate(self, token: Any) -> Optional[Dict[str, Any]]:
        """Return the public device for a valid bearer token, else None."""
        if not isinstance(token, str) or not token.strip():
            return None
        digest = _digest_text(token.strip())
        state = self._load()
        matched: Optional[Dict[str, Any]] = None
        for device in state["devices"]:
            if hmac.compare_digest(str(device.get("token_digest") or ""), digest):
                matched = device
        if matched is None:
            return None
        now = self._now()
        last_seen = float(matched.get("last_seen") or 0.0)
        if now - last_seen >= LAST_SEEN_UPDATE_SECONDS:
            try:
                with _exclusive(self._lock_path):
                    fresh = self._load()
                    for device in fresh["devices"]:
                        if hmac.compare_digest(
                            str(device.get("token_digest") or ""), digest
                        ):
                            device["last_seen"] = now
                            device["last_seen_iso"] = _iso(now)
                            matched = device
                            fresh["updated"] = now
                            self._save(fresh)
                            break
            except (PairingError, OSError):
                # A read-only last-seen update must not break an authenticated
                # request; the token itself was already verified from state.
                pass
        return _public_device(matched)

    # -- dictation inbox ---------------------------------------------------
    def add_dictation(
        self, device_id: Any, text: Any, device_name: str = ""
    ) -> Dict[str, Any]:
        """Store dictation text locally. It is never executed or parsed."""
        if not isinstance(text, str):
            raise PairingError("dictation text must be text")
        if len(text) > MAX_DICTATION_CHARS:
            raise PairingError(
                f"dictation is limited to {MAX_DICTATION_CHARS} characters"
            )
        cleaned = _clean(text, MAX_DICTATION_CHARS, multiline=True)
        if not cleaned:
            raise PairingError("dictation text is empty")
        now = self._now()
        ident = f"t-{int(now * 1000)}-{secrets.token_hex(3)}"
        entry = {
            "id": ident,
            "device_id": _clean(device_id, 40) or "device",
            "device": _clean(device_name, MAX_DEVICE_NAME) or "device",
            "text": cleaned,
            "created": now,
            "created_iso": _iso(now),
        }
        with _exclusive(self._lock_path):
            state = self._load()
            existing = {str(item.get("id") or "") for item in state["dictation"]}
            while ident in existing:
                ident = f"t-{int(now * 1000)}-{secrets.token_hex(3)}"
            entry["id"] = ident
            state["dictation"].append(entry)
            if len(state["dictation"]) > MAX_DICTATION:
                state["dictation"] = state["dictation"][-MAX_DICTATION:]
            state["updated"] = now
            self._save(state)
        return {
            "id": ident,
            "created": now,
            "created_iso": _iso(now),
            "device": entry["device"],
            "chars": len(cleaned),
        }

    def dictation(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Newest-first local dictation inbox, read-only."""
        try:
            count = int(limit)
        except (TypeError, ValueError):
            count = 50
        if count <= 0:
            count = 50
        count = min(count, MAX_DICTATION)
        state = self._load()
        entries = [
            {
                "id": item["id"],
                "device_id": item["device_id"],
                "device": item["device"],
                "text": item["text"],
                "created": item["created"],
                "created_iso": item["created_iso"],
            }
            for item in state["dictation"]
        ]
        entries.reverse()
        return entries[:count]

    def clear_dictation(self) -> int:
        now = self._now()
        with _exclusive(self._lock_path):
            state = self._load()
            removed = len(state["dictation"])
            if not removed:
                return 0
            state["dictation"] = []
            state["updated"] = now
            self._save(state)
        return removed

    # -- alerts and evidence ----------------------------------------------
    def alerts(self, limit: int = 50) -> Dict[str, Any]:
        """Read-only snapshot of unread notices, security and evidence incidents."""
        try:
            count = int(limit)
        except (TypeError, ValueError):
            count = 50
        if count <= 0:
            count = 50
        count = min(count, MAX_ALERTS)
        now = self._now()
        notices: List[Dict[str, Any]] = []
        unread_total = 0
        notices_error = ""
        try:
            from .notices import NoticeBoard, notices_path

            board = NoticeBoard(
                notices_path(self.workspace, self.config), clock=self._clock
            )
            notices = board.list(include_read=False, limit=count)
            unread_total = board.unread_count()
        except Exception as exc:  # noqa: BLE001 - snapshot must not crash pairing
            notices_error = _clean(exc, 200) or "could not read notices"

        security_incidents: List[Dict[str, Any]] = []
        security_state: Dict[str, Any] = {
            "state_ok": False,
            "locked_down": True,
            "lockdown_reason": "security state is unreadable; failing closed",
            "incident_count": 0,
        }
        try:
            from .keyrotation import SecurityGuard

            status = SecurityGuard(self.config).status()
            raw_incidents = status.get("incidents")
            if isinstance(raw_incidents, list):
                for item in reversed(raw_incidents):
                    if not isinstance(item, dict):
                        continue
                    security_incidents.append(
                        {
                            "t": float(item.get("t") or 0.0),
                            "t_iso": str(item.get("t_iso") or ""),
                            "kind": str(item.get("kind") or ""),
                            "source": str(item.get("source") or ""),
                            "detail": str(item.get("detail") or ""),
                            "action": str(item.get("action") or ""),
                        }
                    )
                security_incidents = security_incidents[:count]
            security_state = {
                "state_ok": bool(status.get("state_ok", True)),
                "locked_down": bool(status.get("locked_down")),
                "lockdown_reason": str(status.get("lockdown_reason") or ""),
                "incident_count": int(
                    status.get("incident_count", len(security_incidents)) or 0
                ),
            }
        except Exception as exc:  # noqa: BLE001 - fail closed with a clear snapshot
            security_state = {
                "state_ok": False,
                "locked_down": True,
                "lockdown_reason": "security state is unreadable; failing closed",
                "incident_count": 0,
            }
            security_incidents = []
            security_error = _clean(exc, 200)
            if security_error:
                security_state["error"] = security_error

        evidence_incidents: List[Dict[str, Any]] = []
        evidence_error = ""
        directory = self._evidence_dir()
        try:
            from .evidence import EvidenceLedger, ledger_db_path

            db_path = ledger_db_path(directory)
            if (
                not directory.is_symlink()
                and not db_path.is_symlink()
                and db_path.is_file()
            ):
                ledger = EvidenceLedger(
                    directory, prune_on_open=False, clock=self._clock
                )
                try:
                    details = ledger.list_incidents(limit=count)
                finally:
                    ledger.close()
                for detail in details:
                    evidence_incidents.append(
                        {
                            "id": int(detail.get("id") or 0),
                            "source": str(detail.get("source") or ""),
                            "kind": str(detail.get("kind") or ""),
                            "severity": str(detail.get("severity") or "info"),
                            "created": float(detail.get("created") or 0.0),
                            "created_iso": str(
                                detail.get("created_iso")
                                or detail.get("timestamp_iso")
                                or ""
                            ),
                            "text": str(detail.get("text") or ""),
                            "pinned": bool(detail.get("pinned")),
                            "share_opt_in": bool(detail.get("share_opt_in")),
                            "saved_clips": int(detail.get("saved_clips") or 0),
                            "pruned_clips": int(detail.get("pruned_clips") or 0),
                        }
                    )
        except Exception as exc:  # noqa: BLE001 - evidence is optional for alerts
            evidence_error = _clean(exc, 200) or "could not read the evidence ledger"

        payload: Dict[str, Any] = {
            "generated": now,
            "generated_iso": _iso(now),
            "notices": notices,
            "unread_notices": int(unread_total),
            "security": security_state,
            "security_incidents": security_incidents,
            "evidence_incidents": evidence_incidents,
            "counts": {
                "notices": len(notices),
                "security_incidents": len(security_incidents),
                "evidence_incidents": len(evidence_incidents),
            },
            "note": ALERTS_NOTE,
        }
        if notices_error:
            payload["notices_error"] = notices_error
        if evidence_error:
            payload["evidence_error"] = evidence_error
        return payload

    def _open_ledger(self) -> Optional[Any]:
        from .evidence import EvidenceLedger, ledger_db_path

        directory = self._evidence_dir()
        if directory.is_symlink():
            return None
        db_path = ledger_db_path(directory)
        if db_path.is_symlink() or not db_path.is_file():
            return None
        return EvidenceLedger(directory, prune_on_open=False, clock=self._clock)

    def footage_shared(self) -> bool:
        """True only when the local evidence ledger system share opt-in is on."""
        try:
            ledger = self._open_ledger()
        except Exception:
            return False
        if ledger is None:
            return False
        try:
            return bool(ledger.settings().get("sharing_enabled", False))
        except Exception:
            return False
        finally:
            try:
                ledger.close()
            except Exception:
                pass

    def shared_incidents(self) -> List[Dict[str, Any]]:
        """Incidents marked okay to share, with clip metadata and no local paths."""
        try:
            ledger = self._open_ledger()
        except Exception:
            return []
        if ledger is None:
            return []
        try:
            if not ledger.settings().get("sharing_enabled", False):
                return []
            details = ledger.list_incidents(limit=MAX_SHARED_INCIDENTS)
            shared: List[Dict[str, Any]] = []
            for detail in details:
                if not detail.get("share_opt_in"):
                    continue
                clips: List[Dict[str, Any]] = []
                for clip in detail.get("clips") or []:
                    clips.append(
                        {
                            "id": int(clip.get("id") or 0),
                            "original_name": str(clip.get("original_name") or ""),
                            "bytes": int(clip.get("bytes") or 0),
                            "sha256": str(clip.get("sha256") or ""),
                            "created": float(clip.get("created") or 0.0),
                            "created_iso": str(clip.get("created_iso") or ""),
                            "kept": bool(clip.get("kept")),
                            "pruned": bool(clip.get("pruned")),
                        }
                    )
                shared.append(
                    {
                        "id": int(detail.get("id") or 0),
                        "source": str(detail.get("source") or ""),
                        "kind": str(detail.get("kind") or ""),
                        "severity": str(detail.get("severity") or "info"),
                        "created": float(detail.get("created") or 0.0),
                        "created_iso": str(
                            detail.get("created_iso")
                            or detail.get("timestamp_iso")
                            or ""
                        ),
                        "text": str(detail.get("text") or ""),
                        "pinned": bool(detail.get("pinned")),
                        "share_opt_in": True,
                        "saved_clips": int(detail.get("saved_clips") or 0),
                        "pruned_clips": int(detail.get("pruned_clips") or 0),
                        "bytes_saved": int(detail.get("bytes_saved") or 0),
                        "clips": clips,
                        "downloadable": any(clip["kept"] for clip in clips),
                    }
                )
            return shared
        except Exception:
            return []
        finally:
            try:
                ledger.close()
            except Exception:
                pass

    def resolve_shared_clip(
        self, incident_id: Any, clip_id: Any
    ) -> Tuple[Path, str, int]:
        """Resolve one explicitly shared clip to a safe local path for streaming."""
        if isinstance(incident_id, bool) or isinstance(clip_id, bool):
            raise PairingError("clip not found")
        try:
            incident_number = int(incident_id)
            clip_number = int(clip_id)
        except (TypeError, ValueError):
            raise PairingError("clip not found") from None
        if incident_number <= 0 or clip_number <= 0:
            raise PairingError("clip not found")
        try:
            ledger = self._open_ledger()
        except Exception:
            raise PairingError("clip not found") from None
        if ledger is None:
            raise PairingError("clip not found")
        try:
            try:
                if not ledger.settings().get("sharing_enabled", False):
                    raise PairingError("clip not found")
                detail = ledger.incident_detail(incident_number)
            except PairingError:
                raise
            except Exception:
                raise PairingError("clip not found") from None
            if not detail.get("share_opt_in"):
                raise PairingError("clip not found")
            clip: Optional[Dict[str, Any]] = None
            for candidate_clip in detail.get("clips") or []:
                if int(candidate_clip.get("id") or 0) == clip_number:
                    clip = candidate_clip
                    break
            if clip is None or clip.get("pruned") or not clip.get("kept"):
                raise PairingError("clip not found")
            stored = str(clip.get("stored_path") or "")
            if (
                not stored
                or stored in (".", "..")
                or "/" in stored
                or "\\" in stored
                or "\x00" in stored
            ):
                raise PairingError("clip not found")
            media_dir = ledger.media_dir
            if media_dir.is_symlink():
                raise PairingError("clip not found")
            try:
                media_root = media_dir.resolve()
            except OSError:
                raise PairingError("clip not found") from None
            if not media_root.is_dir():
                raise PairingError("clip not found")
            unresolved = media_root / stored
            if unresolved.is_symlink():
                raise PairingError("clip not found")
            try:
                resolved = unresolved.resolve(strict=True)
                resolved.relative_to(media_root)
            except (OSError, ValueError):
                raise PairingError("clip not found") from None
            if resolved.is_symlink() or not resolved.is_file():
                raise PairingError("clip not found")
            try:
                size = int(resolved.stat().st_size)
            except OSError:
                raise PairingError("clip not found") from None
            name = _download_name(
                incident_number, clip_number, clip.get("original_name") or ""
            )
            return resolved, name, size
        finally:
            try:
                ledger.close()
            except Exception:
                pass

    def read_shared_clip(self, incident_id: Any, clip_id: Any) -> Tuple[bytes, str]:
        """Return ``(clip_bytes, safe_download_name)`` for one shared clip."""
        path, name, size = self.resolve_shared_clip(incident_id, clip_id)
        if size > MAX_INLINE_CLIP_BYTES:
            raise PairingError(
                "clip is too large to read into memory; stream it with the server"
            )
        try:
            data = path.read_bytes()
        except OSError:
            raise PairingError("clip not found") from None
        return data, name

    # -- status and reset --------------------------------------------------
    def status(self) -> Dict[str, Any]:
        """Public counts and availability. Never includes tokens or code digests."""
        now = self._now()
        state = self._load()
        active_codes = [
            code
            for code in state["codes"]
            if float(code.get("expires") or 0) > now
        ]
        return {
            "state_ok": True,
            "devices": len(state["devices"]),
            "pending_codes": len(active_codes),
            "dictation": len(state["dictation"]),
            "footage_sharing": self.footage_shared(),
            "note": PAIRING_NOTE,
        }

    def reset(self) -> int:
        """Clear all device tokens and pending codes; keep dictation.

        Returns how many devices and codes were removed. Used by key rotation so
        old paired-device tokens cannot survive a local reset.
        """
        now = self._now()
        if not self._state_path.exists() and not self._state_path.is_symlink():
            return 0
        with _exclusive(self._lock_path):
            state = self._load()
            removed = len(state["devices"]) + len(state["codes"])
            state["devices"] = []
            state["codes"] = []
            state["updated"] = now
            self._save(state)
        return removed


def reset_pairing(config: Any) -> int:
    """Revoke all paired devices and pending codes for one workspace."""
    return PairingService(config).reset()


# ---------------------------------------------------------------------------
# token bucket for rate limiting
# ---------------------------------------------------------------------------
class _TokenBucket:
    """Small in-memory token bucket keyed by source IP, bounded in size."""

    def __init__(
        self,
        burst: float,
        refill: float,
        clock: Optional[Callable[[], float]] = None,
        max_keys: int = 512,
    ) -> None:
        self.burst = max(1.0, float(burst))
        self.refill = max(0.0, float(refill))
        self._clock = clock or time.monotonic
        self._max_keys = max(8, int(max_keys))
        self._buckets: Dict[str, Tuple[float, float]] = {}
        self._lock = threading.Lock()

    def _refilled(self, key: str, now: float) -> float:
        tokens, updated = self._buckets.get(key, (self.burst, now))
        if now > updated:
            tokens = min(self.burst, tokens + (now - updated) * self.refill)
        return tokens

    def _store(self, key: str, tokens: float, now: float) -> None:
        self._buckets[key] = (tokens, now)
        if len(self._buckets) > self._max_keys:
            ordered = sorted(self._buckets.items(), key=lambda item: item[1][1])
            for old_key, _value in ordered[: len(ordered) - self._max_keys]:
                self._buckets.pop(old_key, None)

    def check(self, key: str) -> bool:
        """True while the key has at least one token left. Does not consume."""
        with self._lock:
            now = float(self._clock())
            tokens = self._refilled(key, now)
            self._store(key, tokens, now)
            return tokens >= 1.0

    def take(self, key: str) -> bool:
        """Consume one token when available."""
        with self._lock:
            now = float(self._clock())
            tokens = self._refilled(key, now)
            allowed = tokens >= 1.0
            if allowed:
                tokens -= 1.0
            self._store(key, tokens, now)
            return allowed


# ---------------------------------------------------------------------------
# self-contained phone page
# ---------------------------------------------------------------------------
PAGE_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "connect-src 'self'; img-src 'self' data: blob:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)

PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>OffGrid local pairing</title>
<style>
:root {
  --ink: #111111;
  --paper: #ffffff;
  --line: #333333;
  --accent: #0b4f6c;
  --accent-ink: #ffffff;
  --muted: #3d3d3d;
  --alert: #8a1c1c;
  --ok: #1c5c2e;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  color: var(--ink);
  background: var(--paper);
  font-family: Arial, Helvetica, sans-serif;
  font-size: 18px;
  line-height: 1.5;
}
header, main, footer {
  max-width: 46rem;
  margin: 0 auto;
  padding: 1rem;
}
h1 { font-size: 1.8rem; line-height: 1.2; }
h2 {
  font-size: 1.35rem;
  margin-top: 2rem;
  border-top: 2px solid var(--line);
  padding-top: 1rem;
}
button {
  min-height: 48px;
  min-width: 48px;
  padding: 0.65rem 1rem;
  font-size: 1rem;
  font-weight: 700;
  color: var(--accent-ink);
  background: var(--accent);
  border: 2px solid var(--accent);
  border-radius: 6px;
  cursor: pointer;
}
button.secondary {
  color: var(--accent);
  background: var(--paper);
}
button:focus, input:focus, textarea:focus {
  outline: 3px solid var(--ink);
  outline-offset: 2px;
}
label {
  display: block;
  font-weight: 700;
  margin: 0.75rem 0 0.25rem;
}
input, textarea {
  width: 100%;
  font: inherit;
  color: var(--ink);
  background: var(--paper);
  border: 2px solid var(--line);
  border-radius: 6px;
  padding: 0.6rem;
}
textarea { min-height: 8rem; }
.hint { color: var(--muted); }
.status { min-height: 1.5rem; font-weight: 700; }
.error { color: var(--alert); }
.ok { color: var(--ok); }
.note {
  border-left: 4px solid var(--line);
  padding-left: 0.75rem;
  color: var(--muted);
}
.card {
  border: 2px solid var(--line);
  border-radius: 6px;
  padding: 0.75rem;
  margin: 0.75rem 0;
}
.meta { color: var(--muted); font-size: 0.95rem; }
[hidden] { display: none !important; }
footer {
  border-top: 2px solid var(--line);
  margin-top: 2rem;
}
</style>
</head>
<body>
<header>
<h1>OffGrid local pairing</h1>
<p>Pair this phone or laptop with the OffGrid system on your local network.</p>
</header>
<main>
<p class="note">Traffic uses plain HTTP on the local network and is not encrypted. Use it only on a trusted private network. If you lose this device or share the network, forget this device here and ask the local operator to revoke it on the OffGrid system.</p>

<section id="pair-section" aria-labelledby="pair-heading">
<h2 id="pair-heading">Pair this device</h2>
<p>Ask the local operator for a one-time pairing code. The code is shown on the OffGrid screen and can be used once.</p>
<form id="pair-form" novalidate>
<label for="pair-code">Pairing code</label>
<input id="pair-code" name="code" type="text" autocomplete="off" autocapitalize="characters" spellcheck="false" required maxlength="32">
<label for="pair-name">Name for this device (optional)</label>
<input id="pair-name" name="name" type="text" autocomplete="off" maxlength="60" placeholder="My phone">
<button type="submit">Pair</button>
</form>
<p id="pair-status" class="status" role="status" aria-live="polite"></p>
</section>

<section id="device-section" aria-labelledby="device-heading" hidden>
<h2 id="device-heading">This device</h2>
<p>Connected as <strong id="device-name">this device</strong>.</p>
<button type="button" class="secondary" id="forget-button">Forget this device</button>
<p class="hint">Forgetting removes the saved token from this browser. Ask the local operator to revoke the device on the OffGrid system too.</p>
</section>

<section id="alerts-section" aria-labelledby="alerts-heading" hidden>
<h2 id="alerts-heading">Alerts</h2>
<p>Read-only snapshot of local notices, security incidents and recorded incidents. Acknowledge notices on the OffGrid system itself.</p>
<button type="button" id="alerts-refresh">Refresh alerts</button>
<p id="alerts-status" class="status" role="status" aria-live="polite"></p>
<div id="alerts-list"></div>
</section>

<section id="dictation-section" aria-labelledby="dictation-heading" hidden>
<h2 id="dictation-heading">Send dictation</h2>
<p>Type or use your keyboard dictation. The text is saved locally for the operator to read. It is not run as a command.</p>
<form id="dictation-form" novalidate>
<label for="dictation-text">Dictation text</label>
<textarea id="dictation-text" name="text" maxlength="4000" required></textarea>
<button type="submit">Send dictation</button>
</form>
<p id="dictation-status" class="status" role="status" aria-live="polite"></p>
</section>

<section id="footage-section" aria-labelledby="footage-heading" hidden>
<h2 id="footage-heading">Shared event clips</h2>
<p>Only incidents that the operator marked okay to share are listed here. Shared footage also needs sharing turned on for the local system and for this server.</p>
<button type="button" id="footage-refresh">Refresh shared clips</button>
<p id="footage-status" class="status" role="status" aria-live="polite"></p>
<div id="footage-list"></div>
</section>
</main>
<footer>
<p class="note">OffGrid pairing. No remote shell, settings change or deletion is available here. This page works offline and loads nothing from another site.</p>
</footer>
<script>
(function () {
  "use strict";
  var TOKEN_KEY = "offgrid-pair-token";
  var NAME_KEY = "offgrid-pair-name";
  var memoryToken = "";
  var memoryName = "";
  var footageSharing = false;

  function byId(id) { return document.getElementById(id); }
  function getToken() {
    try { return window.localStorage.getItem(TOKEN_KEY) || memoryToken; }
    catch (err) { return memoryToken; }
  }
  function getName() {
    try { return window.localStorage.getItem(NAME_KEY) || memoryName || "this device"; }
    catch (err) { return memoryName || "this device"; }
  }
  function setToken(token, name) {
    memoryToken = token || "";
    memoryName = name || "";
    try {
      if (token) {
        window.localStorage.setItem(TOKEN_KEY, token);
        window.localStorage.setItem(NAME_KEY, name || "");
      } else {
        window.localStorage.removeItem(TOKEN_KEY);
        window.localStorage.removeItem(NAME_KEY);
      }
    } catch (err) {}
  }
  function setStatus(id, text, kind) {
    var el = byId(id);
    if (!el) { return; }
    el.textContent = text || "";
    el.className = "status" + (kind ? " " + kind : "");
  }
  function clearNode(node) {
    while (node && node.firstChild) { node.removeChild(node.firstChild); }
  }
  function addText(parent, tag, text, className) {
    var el = document.createElement(tag);
    el.textContent = text;
    if (className) { el.className = className; }
    parent.appendChild(el);
    return el;
  }
  function api(path, options) {
    options = options || {};
    var headers = {};
    if (options.body !== undefined) { headers["Content-Type"] = "application/json"; }
    var token = getToken();
    if (options.auth && token) { headers["Authorization"] = "Bearer " + token; }
    return fetch(path, {
      method: options.method || "GET",
      headers: headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store"
    }).then(function (response) {
      if (response.status === 401 && options.auth) {
        var authError = new Error("This device is no longer paired. Ask the local operator for a new pairing code.");
        authError.code = 401;
        throw authError;
      }
      if (options.raw) {
        if (!response.ok) {
          var rawError = new Error("Download failed.");
          rawError.code = response.status;
          throw rawError;
        }
        return response;
      }
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) {
          var message = (data && data.error) ? data.error : ("Request failed (" + response.status + ").");
          var error = new Error(message);
          error.code = response.status;
          throw error;
        }
        return data;
      });
    });
  }
  function showPairing() {
    byId("pair-section").hidden = false;
    byId("device-section").hidden = true;
    byId("alerts-section").hidden = true;
    byId("dictation-section").hidden = true;
    byId("footage-section").hidden = true;
  }
  function showConnected(name) {
    byId("pair-section").hidden = true;
    byId("device-section").hidden = false;
    byId("device-name").textContent = name || "this device";
    byId("alerts-section").hidden = false;
    byId("dictation-section").hidden = false;
    byId("footage-section").hidden = !footageSharing;
    refreshAlerts();
    if (footageSharing) { refreshFootage(); }
  }
  function failStatus(statusId) {
    return function (err) {
      if (err && err.code === 401) {
        setToken("", "");
        clearNode(byId("alerts-list"));
        clearNode(byId("footage-list"));
        showPairing();
        setStatus("pair-status", "This device is no longer paired. Ask the local operator for a new pairing code.", "error");
        return;
      }
      var message = (err && err.message) ? err.message : "Request failed.";
      if (err && err.code === 503) {
        message = "The local OffGrid system is locked down or unavailable. Try again later.";
      }
      setStatus(statusId, message, "error");
    };
  }
  function renderAlerts(container, title, items, linesFor) {
    if (!items || !items.length) { return; }
    addText(container, "h3", title);
    items.forEach(function (item) {
      var lines = linesFor(item) || [];
      if (!lines.length) { return; }
      var card = document.createElement("div");
      card.className = "card";
      addText(card, "strong", lines[0]);
      for (var i = 1; i < lines.length; i++) {
        if (!lines[i]) { continue; }
        addText(card, "div", lines[i], i === 1 ? "meta" : "meta");
      }
      container.appendChild(card);
    });
  }
  function refreshAlerts() {
    if (!getToken()) { return; }
    setStatus("alerts-status", "Loading...", "");
    api("/pair/alerts?limit=50", { auth: true }).then(function (data) {
      var list = byId("alerts-list");
      clearNode(list);
      var security = data.security || {};
      if (security.locked_down) {
        var reason = security.lockdown_reason ? (" Reason: " + security.lockdown_reason) : " Check the local system.";
        addText(list, "p", "The local system is in security lockdown." + reason, "error");
      }
      renderAlerts(list, "Unread notices", data.notices || [], function (item) {
        return [item.title || "(notice)", item.detail || "", (item.created_iso || "") + (item.kind ? (" - " + item.kind) : "")];
      });
      renderAlerts(list, "Security incidents", data.security_incidents || [], function (item) {
        return [item.kind || "security incident", (item.action || "") + (item.source ? (" - source " + item.source) : ""), (item.t_iso || "") + (item.detail ? (" - " + item.detail) : "")];
      });
      renderAlerts(list, "Recorded incidents", data.evidence_incidents || [], function (item) {
        return ["#" + item.id + " " + (item.kind || "incident") + " (" + (item.severity || "info") + ")", item.text || "(no text)", (item.created_iso || "") + (item.source ? (" - " + item.source) : "")];
      });
      if (!list.firstChild) { addText(list, "p", "No unread alerts.", "hint"); }
      var counts = data.counts || {};
      setStatus("alerts-status", "Updated. " + (data.unread_notices || 0) + " unread notice(s), " + (counts.security_incidents || 0) + " security incident(s), " + (counts.evidence_incidents || 0) + " recorded incident(s).", "ok");
    }).catch(failStatus("alerts-status"));
  }
  function refreshFootage() {
    if (!getToken() || !footageSharing) { return; }
    setStatus("footage-status", "Loading...", "");
    api("/pair/footage", { auth: true }).then(function (data) {
      var list = byId("footage-list");
      clearNode(list);
      var incidents = data.incidents || [];
      if (!incidents.length) { addText(list, "p", "No incidents are marked for sharing.", "hint"); }
      incidents.forEach(function (incident) {
        var card = document.createElement("div");
        card.className = "card";
        addText(card, "h3", "#" + incident.id + " " + (incident.kind || "incident") + " (" + (incident.severity || "info") + ")");
        addText(card, "p", (incident.text || "(no text)") + " " + (incident.created_iso || ""), "meta");
        (incident.clips || []).forEach(function (clip) {
          var row = document.createElement("p");
          if (clip.pruned) {
            addText(row, "span", (clip.original_name || "clip") + " was cycled out and is no longer available.", "hint");
          } else {
            var button = document.createElement("button");
            button.type = "button";
            button.className = "secondary";
            var label = "Download " + (clip.original_name || "clip");
            if (clip.bytes) { label += " (" + Math.round(Number(clip.bytes) / 1024) + " KB)"; }
            button.textContent = label;
            button.addEventListener("click", function () {
              downloadClip(incident.id, clip.id, clip.original_name || "clip");
            });
            row.appendChild(button);
          }
          card.appendChild(row);
        });
        list.appendChild(card);
      });
      setStatus("footage-status", "Updated. " + incidents.length + " shared incident(s).", "ok");
    }).catch(failStatus("footage-status"));
  }
  function downloadClip(incidentId, clipId, name) {
    setStatus("footage-status", "Downloading...", "");
    api("/pair/footage/" + encodeURIComponent(String(incidentId)) + "/" + encodeURIComponent(String(clipId)), { auth: true, raw: true }).then(function (response) {
      return response.blob();
    }).then(function (blob) {
      var url = URL.createObjectURL(blob);
      var link = document.createElement("a");
      link.href = url;
      link.download = "offgrid-incident-" + incidentId + "-clip-" + clipId + "-" + String(name).replace(/[^A-Za-z0-9._-]+/g, "_");
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      setStatus("footage-status", "Download started.", "ok");
    }).catch(failStatus("footage-status"));
  }

  byId("pair-form").addEventListener("submit", function (event) {
    event.preventDefault();
    var code = byId("pair-code").value.trim();
    var name = byId("pair-name").value.trim();
    if (!code) {
      setStatus("pair-status", "Enter the pairing code from the local OffGrid system.", "error");
      return;
    }
    setStatus("pair-status", "Pairing...", "");
    api("/pair/claim", { method: "POST", body: { code: code, name: name } }).then(function (data) {
      setToken(data.token, data.name || name || "this device");
      byId("pair-code").value = "";
      byId("pair-name").value = "";
      setStatus("pair-status", "Paired. This device token is stored in this browser only.", "ok");
      showConnected(data.name || name || "this device");
    }).catch(function (err) {
      setStatus("pair-status", (err && err.message) ? err.message : "Pairing failed.", "error");
    });
  });
  byId("forget-button").addEventListener("click", function () {
    setToken("", "");
    clearNode(byId("alerts-list"));
    clearNode(byId("footage-list"));
    showPairing();
    setStatus("pair-status", "This browser forgot the device token. Ask the operator to revoke the device too.", "ok");
  });
  byId("alerts-refresh").addEventListener("click", refreshAlerts);
  byId("footage-refresh").addEventListener("click", refreshFootage);
  byId("dictation-form").addEventListener("submit", function (event) {
    event.preventDefault();
    var text = byId("dictation-text").value;
    if (!text.trim()) {
      setStatus("dictation-status", "Type or dictate some text first.", "error");
      return;
    }
    setStatus("dictation-status", "Sending...", "");
    api("/pair/dictation", { method: "POST", auth: true, body: { text: text } }).then(function () {
      byId("dictation-text").value = "";
      setStatus("dictation-status", "Saved locally for the operator. It was not run as a command.", "ok");
    }).catch(failStatus("dictation-status"));
  });

  api("/pair/info").then(function (info) {
    footageSharing = !!(info && info.footage_sharing);
  }).catch(function () {
    footageSharing = false;
  }).then(function () {
    if (getToken()) { showConnected(getName()); } else { showPairing(); }
  });
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# LAN HTTP server
# ---------------------------------------------------------------------------
class PairingServer:
    """Serve the local pairing API and phone page on a private network."""

    def __init__(
        self,
        service: PairingService,
        host: str = "0.0.0.0",
        port: Optional[int] = None,
        share_footage: bool = False,
    ) -> None:
        self.service = service
        self.host = host or "0.0.0.0"
        default_port = getattr(service.config, "pairing_port", DEFAULT_PORT) or DEFAULT_PORT
        try:
            self.port = int(port if port is not None else default_port)
        except (TypeError, ValueError):
            self.port = DEFAULT_PORT
        self.share_footage = bool(share_footage)
        from .keyrotation import SecurityGuard

        self.security = SecurityGuard(service.config)
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._claim_limiter = _TokenBucket(CLAIM_BURST, CLAIM_REFILL)
        self._auth_limiter = _TokenBucket(AUTH_BURST, AUTH_REFILL)
        self._host_name = _clean(socket.gethostname() or "OffGrid", 60) or "OffGrid"

    def _footage_enabled(self) -> bool:
        if not self.share_footage:
            return False
        try:
            return bool(self.service.footage_shared())
        except Exception:
            return False

    def info(self) -> Dict[str, Any]:
        status = self.service.status()
        return {
            "offgrid": 1,
            "pairing": 1,
            "name": self._host_name,
            "port": self.port,
            "footage_sharing": self._footage_enabled(),
            "devices": status["devices"],
            "note": PAIRING_NOTE,
        }

    def start(self, host: Optional[str] = None) -> int:
        if host:
            self.host = host
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "offgrid-pairing"
            sys_version = ""

            def log_message(self, *args: Any) -> None:  # keep the terminal clean
                pass

            def _client_ip(self) -> str:
                try:
                    return str(self.client_address[0])
                except Exception:
                    return "?"

            def _send_bytes(
                self,
                code: int,
                blob: bytes,
                content_type: str,
                extra_headers: Optional[Dict[str, str]] = None,
            ) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(blob)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                for key, value in (extra_headers or {}).items():
                    self.send_header(key, value)
                self.close_connection = True
                self.end_headers()
                try:
                    self.wfile.write(blob)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
                blob = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
                self._send_bytes(code, blob, "application/json; charset=utf-8")

            def _guard_ok(self) -> bool:
                ip = self._client_ip()
                if not is_private_source(ip):
                    self._send_json(
                        403,
                        {"error": "pairing only accepts private local network addresses"},
                    )
                    return False
                try:
                    verdict = server.security.request_verdict(ip)
                except Exception:
                    verdict = "locked"
                if verdict != "ok":
                    self._send_json(503, {"error": "service temporarily unavailable"})
                    return False
                return True

            def _bearer_token(self) -> str:
                raw = (self.headers.get("Authorization") or "").strip()
                if raw[:7].lower() == "bearer ":
                    return raw[7:].strip()
                return ""

            def _decoy_guard(self, token: str) -> bool:
                try:
                    if token and server.security.is_decoy_token(token):
                        try:
                            server.security.tripwire(
                                "decoy_token_used", source=self._client_ip()
                            )
                        except Exception:
                            pass
                        self._send_json(401, {"error": "a device token is required"})
                        return True
                except Exception:
                    return False
                return False

            def _require_device(self) -> Optional[Dict[str, Any]]:
                ip = self._client_ip()
                if not server._auth_limiter.check(ip):
                    self._send_json(
                        429, {"error": "too many failed attempts; wait a minute"}
                    )
                    return None
                token = self._bearer_token()
                if not token:
                    server._auth_limiter.take(ip)
                    self._send_json(401, {"error": "a device token is required"})
                    return None
                if self._decoy_guard(token):
                    return None
                try:
                    device = server.service.authenticate(token)
                except PairingStateError:
                    self._send_json(503, {"error": "pairing state is unavailable"})
                    return None
                except Exception:
                    self._send_json(503, {"error": "pairing state is unavailable"})
                    return None
                if device is None:
                    server._auth_limiter.take(ip)
                    self._send_json(401, {"error": "a device token is required"})
                    return None
                return device

            def _read_json(self) -> Optional[Dict[str, Any]]:
                if self.headers.get("Transfer-Encoding"):
                    self._send_json(400, {"error": "chunked bodies are not accepted"})
                    return None
                raw_length = self.headers.get("Content-Length")
                try:
                    length = int(raw_length) if raw_length is not None else 0
                except (TypeError, ValueError):
                    length = 0
                if length <= 0:
                    self._send_json(400, {"error": "a JSON body is required"})
                    return None
                if length > MAX_BODY:
                    self._send_json(413, {"error": "body is too large"})
                    return None
                try:
                    raw = self.rfile.read(length)
                except OSError:
                    return None
                try:
                    body = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._send_json(400, {"error": "invalid json"})
                    return None
                if not isinstance(body, dict):
                    self._send_json(400, {"error": "invalid json object"})
                    return None
                return body

            def _path(self) -> str:
                raw = urllib.parse.urlparse(self.path).path or "/"
                return raw if raw == "/" else raw.rstrip("/")

            def _query_limit(self, default: int = 50) -> int:
                try:
                    query = urllib.parse.parse_qs(
                        urllib.parse.urlparse(self.path).query
                    )
                    values = query.get("limit")
                    if not values:
                        return default
                    number = int(str(values[0]).strip())
                except (TypeError, ValueError):
                    return default
                if number <= 0:
                    return default
                return min(number, MAX_ALERTS)

            def do_GET(self) -> None:
                if not self._guard_ok():
                    return
                path = self._path()
                if path == "/":
                    self._send_bytes(
                        200,
                        PAGE_HTML.encode("utf-8"),
                        "text/html; charset=utf-8",
                        {
                            "Content-Security-Policy": PAGE_CSP,
                            "X-Frame-Options": "DENY",
                            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                        },
                    )
                    return
                if path == "/pair/info":
                    try:
                        payload = server.info()
                    except PairingStateError:
                        self._send_json(503, {"error": "pairing state is unavailable"})
                        return
                    except Exception:
                        self._send_json(503, {"error": "service temporarily unavailable"})
                        return
                    self._send_json(200, payload)
                    return
                if path == "/pair/alerts":
                    device = self._require_device()
                    if device is None:
                        return
                    try:
                        payload = server.service.alerts(limit=self._query_limit())
                    except PairingStateError:
                        self._send_json(503, {"error": "pairing state is unavailable"})
                        return
                    except Exception:
                        self._send_json(500, {"error": "could not read alerts"})
                        return
                    self._send_json(200, payload)
                    return
                if path == "/pair/footage":
                    device = self._require_device()
                    if device is None:
                        return
                    if not server._footage_enabled():
                        self._send_json(403, {"error": "shared footage is off"})
                        return
                    try:
                        incidents = server.service.shared_incidents()
                    except PairingStateError:
                        self._send_json(503, {"error": "pairing state is unavailable"})
                        return
                    except Exception:
                        self._send_json(500, {"error": "could not read shared footage"})
                        return
                    self._send_json(
                        200,
                        {
                            "incidents": incidents,
                            "count": len(incidents),
                            "note": FOOTAGE_NOTE,
                        },
                    )
                    return
                if path.startswith("/pair/footage/"):
                    device = self._require_device()
                    if device is None:
                        return
                    if not server._footage_enabled():
                        self._send_json(403, {"error": "shared footage is off"})
                        return
                    parts = path.lstrip("/").split("/")
                    if len(parts) != 4:
                        self._send_json(404, {"error": "clip not found"})
                        return
                    _pair, _footage, incident_text, clip_text = parts
                    if not incident_text.isdigit() or not clip_text.isdigit():
                        self._send_json(404, {"error": "clip not found"})
                        return
                    try:
                        clip_path, download_name, size = (
                            server.service.resolve_shared_clip(
                                int(incident_text), int(clip_text)
                            )
                        )
                    except PairingError:
                        self._send_json(404, {"error": "clip not found"})
                        return
                    except Exception:
                        self._send_json(404, {"error": "clip not found"})
                        return
                    try:
                        handle = clip_path.open("rb")
                    except OSError:
                        self._send_json(404, {"error": "clip not found"})
                        return
                    with handle:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(size))
                        self.send_header(
                            "Content-Disposition",
                            f'attachment; filename="{download_name}"',
                        )
                        self.send_header("Connection", "close")
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.send_header("Referrer-Policy", "no-referrer")
                        self.close_connection = True
                        self.end_headers()
                        try:
                            while True:
                                chunk = handle.read(STREAM_CHUNK)
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            pass
                    return
                self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:
                if not self._guard_ok():
                    return
                path = self._path()
                ip = self._client_ip()
                if path == "/pair/claim":
                    if not server._claim_limiter.take(ip):
                        self._send_json(
                            429, {"error": "too many pairing attempts; wait a minute"}
                        )
                        return
                    body = self._read_json()
                    if body is None:
                        return
                    code = body.get("code")
                    name = body.get("name")
                    if name is None:
                        name = body.get("device_name", "")
                    if not isinstance(code, str) or not isinstance(name, str):
                        self._send_json(
                            400, {"error": "code and name must be text"}
                        )
                        return
                    try:
                        payload = server.service.claim(
                            code, device_name=name, source=ip
                        )
                    except PairingStateError:
                        self._send_json(503, {"error": "pairing state is unavailable"})
                        return
                    except PairingError as exc:
                        message = _clean(exc, 200) or "pairing failed"
                        status = 403 if "full" in message else 401
                        self._send_json(status, {"error": message})
                        return
                    except Exception:
                        self._send_json(503, {"error": "pairing state is unavailable"})
                        return
                    self._send_json(200, {"ok": True, **payload})
                    return
                if path == "/pair/dictation":
                    device = self._require_device()
                    if device is None:
                        return
                    body = self._read_json()
                    if body is None:
                        return
                    text = body.get("text")
                    if not isinstance(text, str):
                        self._send_json(400, {"error": "text must be a string"})
                        return
                    try:
                        item = server.service.add_dictation(
                            device["id"], text, device_name=device.get("name", "")
                        )
                    except PairingStateError:
                        self._send_json(503, {"error": "pairing state is unavailable"})
                        return
                    except PairingError as exc:
                        message = _clean(exc, 200) or "dictation was refused"
                        self._send_json(400, {"error": message})
                        return
                    except Exception:
                        self._send_json(500, {"error": "could not store dictation"})
                        return
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "id": item["id"],
                            "created": item["created"],
                            "created_iso": item["created_iso"],
                        },
                    )
                    return
                self._send_json(404, {"error": "not found"})

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
