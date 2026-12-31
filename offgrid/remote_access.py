"""Remote access through an outbound tunnel, with hard data-budget guardrails.

The hub opens every tunnel connection itself (an outbound long poll to a relay
that the user runs), so it works behind Starlink CGNAT and needs no port
forwarding on the home network.  The relay never dials the hub.

Defaults are deliberately small:

* Alerts are tiny text frames, capped at 512 bytes on the wire.
* Video is sent only on an explicit request.  It is never queued with alerts.
* The tunnel can deliver an alert only when it is up.  When it is down, an
  alert falls back to the local network endpoint or to the Meshtastic convoy
  radio queue (opt-in), and finally to a small local outbox.
* Every byte that uses the tunnel is charged to a hard daily and monthly
  budget before it is sent.  Over-budget traffic is refused, not trimmed.

This module does not generate WireGuard configs or QR pairing codes; those
live on the companion branch.  Transport is encrypted by HTTPS on the relay
URL for every non-loopback host, and plain HTTP is accepted only on loopback
for tests and local demos.  The relay can read the requests it forwards.  The
pure-Python relay and its bearer tokens have not been independently audited,
and tests on loopback do not prove a real phone, Starlink link, or Meshtastic
radio.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Iterator, List, Mapping, Optional, Tuple


from .field_convoy import Convoy, ConvoyError
from .http_servers import OffGridHTTPServer
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)
from .providers import local_http_opener

STATE_DIRECTORY = ".offgrid/remote-access"
STATE_FILENAME = "state.json"
BUDGET_FILENAME = "budget.json"
BUDGET_LOCK_FILENAME = "budget.lock"
OUTBOX_FILENAME = "outbox.json"
SCHEMA_VERSION = 1
BUDGET_LOCK_TIMEOUT = 15.0

PLANS = ("unlimited", "metered")
# Metered keeps room for the hub's long-poll control connection (one request
# about every 20 seconds), tiny alerts and a rare explicit video chunk.
PLAN_LIMITS: Dict[str, Dict[str, int]] = {
    "unlimited": {
        "daily_bytes": 20_000_000,
        "monthly_bytes": 400_000_000,
        "video_chunk_bytes": 262_144,
    },
    "metered": {
        "daily_bytes": 5_000_000,
        "monthly_bytes": 40_000_000,
        "video_chunk_bytes": 65_536,
    },
}
HARD_MAX_DAILY_BYTES = 50_000_000
HARD_MAX_MONTHLY_BYTES = 1_000_000_000

MAX_ALERT_BYTES = 512
MAX_ALERT_TITLE = 60
MAX_ALERT_TEXT = 160
MAX_REQUEST_BYTES = 65_536
MAX_RESPONSE_BYTES = 65_536
MAX_VIDEO_CHUNK_BYTES = 262_144
MAX_VIDEO_ITEMS = 1
MAX_ALERTS_PER_CHANNEL = 50
MAX_CHANNELS = 16
MAX_OUTBOX = 50
MAX_PATH_CHARS = 1000
MAX_ALLOWED_PATHS = 20
MAX_PENDING_REQUESTS = 8
MAX_AUTH_DISCARD_BYTES = 65_536
RELAY_TIMEOUT = 3.0
REQUEST_TIMEOUT = 5.0
DEFAULT_POLL_WAIT = 20.0
# Conservative byte estimates charged before each tunnel step.  The real wire
# cost includes TLS and HTTP headers, so these allowances keep the cap hard.
POLL_COST_BYTES = 256
POST_OVERHEAD_BYTES = 160
REQUEST_OVERHEAD_BYTES = 96
DEFAULT_ALLOWED_PATHS = ("/phone/api/status", "/phone/api/home", "/phone/api/remote")
# Loopback-only pairing and sign-in routes are never forwarded through the
# tunnel, even if an owner adds a broad prefix by mistake.
FORBIDDEN_TUNNEL_PREFIXES = (
    "/phone/pair",
    "/phone/field-pair",
    "/phone/secure",
    "/phone/api/secure",
    "/phone/api/field-pair",
    "/phone/api/pair",
)

ALERT_LEVELS = ("notice", "warning", "critical")
ALLOWED_METHODS = ("GET", "POST")
FORWARD_HEADERS = ("accept", "content-type")
CHANNEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{2,31}$")
MIN_TOKEN_CHARS = 16
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
HOST_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")

ALERT_WIRE_NOTE = (
    "Alerts are tiny text frames only. Video is sent only when you ask for "
    "it explicitly, once, and never enters the alert queue."
)


class RemoteAccessError(ValueError):
    """A plain-language remote-access problem that the user can fix."""


class PolicyError(RemoteAccessError):
    """A request was refused by the remote-access policy."""


class BudgetExceeded(RemoteAccessError):
    """A hard daily or monthly data limit would be exceeded."""


class TunnelError(RemoteAccessError):
    """The tunnel relay or the hub worker could not complete a step."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")


def _now(clock: Optional[Callable[[], float]]) -> float:
    if clock is None:
        return time.time()
    try:
        value = float(clock())
    except Exception:  # noqa: BLE001 - keep working with a bad clock
        return time.time()
    if value != value:
        return time.time()
    return value


def _utc_day(seconds: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(seconds))


def _utc_month(seconds: float) -> str:
    return time.strftime("%Y-%m", time.gmtime(seconds))


def _is_loopback_host(host: str) -> bool:
    lowered = host.strip("[]").lower()
    if lowered in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(lowered).is_loopback
    except ValueError:
        return False


def _is_private_host(host: str) -> bool:
    lowered = host.strip("[]").lower()
    if _is_loopback_host(lowered) or lowered.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(lowered)
    except ValueError:
        return False
    return bool(address.is_private or address.is_link_local)


def _valid_host(host: str) -> bool:
    """Accept an IP address or a plain DNS name; refuse odd host spellings."""

    text = host.strip().strip("[]").lower()
    if not text or len(text) > 253:
        return False
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        pass
    labels = text.rstrip(".").split(".")
    return bool(labels) and all(HOST_LABEL.fullmatch(label) for label in labels)


def _split_url(value: Any, label: str) -> urllib.parse.SplitResult:
    text = str(value or "").strip()
    try:
        parts = urllib.parse.urlsplit(text)
        _ = parts.port
    except ValueError:
        raise RemoteAccessError(f"The {label} is not a valid URL.") from None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise RemoteAccessError(
            f"The {label} must be an http:// or https:// address with no sign-in, "
            "query or fragment."
        )
    if not _valid_host(parts.hostname):
        raise RemoteAccessError(f"The {label} has an invalid host name.")
    return parts


def validate_relay_url(value: Any) -> str:
    """Return a clean relay base URL, refusing plain HTTP off this computer."""

    text = str(value or "").strip()
    if not text:
        return ""
    parts = _split_url(text, "relay address")
    if parts.path not in ("", "/"):
        raise RemoteAccessError("Use only the relay's base address, with no path.")
    if parts.scheme == "http" and not _is_loopback_host(parts.hostname or ""):
        raise RemoteAccessError(
            "Use an https:// relay address. Plain http is allowed only on this computer."
        )
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}"


def _validate_private_url(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    parts = _split_url(text, label)
    if not _is_private_host(parts.hostname or ""):
        raise RemoteAccessError(
            f"The {label} must be a private local-network address or this computer."
        )
    return text.rstrip("/")


def _clean_channel(value: Any) -> str:
    channel = str(value or "").strip().lower()
    if not CHANNEL_PATTERN.fullmatch(channel):
        raise RemoteAccessError(
            "The tunnel channel must be 3 to 32 lower-case letters, digits or dashes."
        )
    return channel


def _clean_token(value: Any, label: str, *, required: bool = True) -> str:
    token = str(value or "").strip()
    if not token and not required:
        return ""
    if not TOKEN_PATTERN.fullmatch(token):
        raise RemoteAccessError(
            f"The {label} must be {MIN_TOKEN_CHARS} to 128 letters, digits, dashes or"
            " underscores."
        )
    return token


def _authorised(header: Any, expected: str) -> bool:
    # Compare bytes so an odd non-ASCII header gets a clean refusal, not an error.
    supplied = str(header or "").strip().encode("utf-8", "replace")
    wanted = f"Bearer {expected}".encode("utf-8")
    return hmac.compare_digest(supplied, wanted)


def _decode_b64(value: Any, limit: int, label: str) -> bytes:
    if not isinstance(value, str):
        raise RemoteAccessError(f"The {label} is missing.")
    encoded_limit = (limit * 4) // 3 + 8
    if len(value) > encoded_limit:
        raise RemoteAccessError(f"The {label} is too large.")
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        raise RemoteAccessError(f"The {label} is not valid base64.") from None
    if len(raw) > limit:
        raise RemoteAccessError(f"The {label} is too large.")
    return raw


def _clean_request_path(value: Any) -> str:
    if not isinstance(value, str):
        raise RemoteAccessError("A tunnel request needs a path.")
    path = value.strip()
    if (
        not path
        or not path.startswith("/")
        or path.startswith("//")
        or len(path) > MAX_PATH_CHARS
        or "://" in path
        or "?" in path
        or "#" in path
        or any(ord(char) < 32 or char == "\\" for char in path)
    ):
        raise RemoteAccessError("The tunnel request path is not allowed.")
    segments = urllib.parse.urlsplit(path).path.split("/")
    if any(segment in (".", "..") for segment in segments):
        raise RemoteAccessError("The tunnel request path is not allowed.")
    return path


def _clean_allowed_paths(value: Any, *, check_forbidden: bool = True) -> List[str]:
    """Validate tunnel path prefixes.  The whole server or pairing paths are refused."""

    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise RemoteAccessError("The allowed tunnel paths must be a list of path prefixes.")
    rows: List[str] = []
    for item in value:
        path = str(item or "").strip()
        if not path or path in ("/", "*") or not path.startswith("/"):
            raise RemoteAccessError(
                "Each allowed tunnel path must be a specific prefix such as /phone/api/status."
            )
        if (
            path.startswith("//")
            or "://" in path
            or ".." in path
            or len(path) > 120
            or any(ord(char) < 32 or char == "\\" for char in path)
        ):
            raise RemoteAccessError(f"The tunnel path prefix is not allowed: {path[:60]}")
        if check_forbidden and any(
            path == prefix or path.startswith(prefix + "/") for prefix in FORBIDDEN_TUNNEL_PREFIXES
        ):
            raise RemoteAccessError(
                "Pairing and sign-in routes are never allowed through the tunnel."
            )
        if path not in rows:
            rows.append(path)
    if len(rows) > MAX_ALLOWED_PATHS:
        raise RemoteAccessError(f"Use at most {MAX_ALLOWED_PATHS} allowed tunnel paths.")
    return rows


def _path_allowed(path: str, prefixes: Any) -> bool:
    if not isinstance(prefixes, (list, tuple)):
        return False
    if any(
        path == prefix or path.startswith(prefix + "/") for prefix in FORBIDDEN_TUNNEL_PREFIXES
    ):
        return False
    for item in prefixes:
        prefix = str(item or "")
        if not prefix:
            continue
        if prefix.endswith("/"):
            if path.startswith(prefix):
                return True
        elif path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def _clean_headers(value: Any) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    if not isinstance(value, Mapping):
        return headers
    for key, item in value.items():
        name = str(key or "").strip().lower()
        if name not in FORWARD_HEADERS:
            continue
        cleaned = _clean(item, 200)
        if cleaned:
            headers[name] = cleaned
    return headers


def _clean_alert_row(value: Any) -> Optional[Dict[str, Any]]:
    """Return a tiny text alert with only known fields, or None if it is not one."""

    if not isinstance(value, Mapping):
        return None
    if str(value.get("kind") or "").strip().lower() != "alert":
        return None
    level = str(value.get("level") or "notice").strip().lower()
    if level not in ALERT_LEVELS:
        level = "notice"
    title = _clean(value.get("title"), MAX_ALERT_TITLE)
    text = _clean(value.get("text"), MAX_ALERT_TEXT)
    if not title and not text:
        return None
    return {
        "kind": "alert",
        "level": level,
        "title": title,
        "text": text,
        "at": _clean(value.get("at"), 40),
    }


def _http_json(
    url: str,
    *,
    payload: Optional[Any] = None,
    token: str = "",
    timeout: float = RELAY_TIMEOUT,
    max_bytes: int = MAX_RESPONSE_BYTES * 2 + 4096,
) -> Any:
    """Call one relay endpoint and return parsed JSON, or raise TunnelError."""

    data: Optional[bytes] = None
    headers = {"Accept": "application/json", "User-Agent": "OffGrid-remote/1"}
    if payload is not None:
        data = _json_bytes(payload)
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    method = "POST" if payload is not None else "GET"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = local_http_opener()
    status = 0
    try:
        with opener.open(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            raw = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        status = int(exc.code or 0)
        try:
            raw = exc.read(max_bytes + 1)
        except Exception:  # noqa: BLE001 - keep the status, lose the detail
            raw = b""
        finally:
            exc.close()
    except Exception as exc:  # noqa: BLE001 - redirects, timeouts, refused links
        raise TunnelError(f"The tunnel relay did not answer: {exc}") from None
    if len(raw) > max_bytes:
        raise TunnelError("The tunnel relay sent a reply that is too large.")
    try:
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeError):
        raise TunnelError("The tunnel relay sent an unreadable reply.") from None
    if status >= 400:
        message = ""
        if isinstance(body, dict):
            message = _clean(body.get("error"), 200)
        raise TunnelError(message or f"The tunnel relay refused the request (HTTP {status}).")
    return body


# ---------------------------------------------------------------------------
# hard data budget
# ---------------------------------------------------------------------------
_BUDGET_LOCKS: Dict[str, threading.RLock] = {}
_BUDGET_LOCKS_GUARD = threading.Lock()


def _shared_budget_lock(path: Path) -> threading.RLock:
    key = str(path.expanduser().resolve())
    with _BUDGET_LOCKS_GUARD:
        lock = _BUDGET_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _BUDGET_LOCKS[key] = lock
        return lock


def _prepare_lock_file(root: Path, path: Path) -> int:
    """Open (and create) the shared lock file, refusing links and odd paths."""

    if not safe_state_path(root, path):
        raise RemoteAccessError("The data-budget lock path is not safe.")
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError as exc:
        raise RemoteAccessError(
            f"Could not prepare the data-budget lock folder: {exc}"
        ) from None
    try:
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        raise RemoteAccessError(f"Could not open the data-budget lock: {exc}") from None
    try:
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
    except OSError:
        pass
    return fd


def _acquire_file_lock(fd: int, timeout: float) -> None:
    """Take an exclusive operating-system lock, waiting up to *timeout*."""

    deadline = time.monotonic() + max(0.1, float(timeout))
    while True:
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise RemoteAccessError(
                    "The data-budget lock is busy. Another OffGrid process is using "
                    "this tunnel budget."
                ) from None
            time.sleep(0.01)


def _release_file_lock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


class DataBudget:
    """Persisted daily and monthly byte limits for hub tunnel data.

    Each tunnel step is charged a conservative byte estimate before it is sent:
    the payload plus a header allowance, and 256 bytes for every outbound poll.
    Parallel calls in one process share a lock, and separate processes that use
    the same workspace share a lock file (``.offgrid/remote-access/budget.lock``)
    around each read, charge and save, so they cannot overshoot a limit
    together.  File locks need a local filesystem; not every network share
    honours them.  A failed tunnel attempt still counts, because the bytes may
    have left the device.  Local-network and Meshtastic paths do not use this
    budget.
    """

    def __init__(self, root: Path, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.path = self.root / STATE_DIRECTORY / BUDGET_FILENAME
        self.lock_path = self.path.with_name(BUDGET_LOCK_FILENAME)
        self.clock = clock
        self._lock = _shared_budget_lock(self.path)
        self.lock_timeout = BUDGET_LOCK_TIMEOUT

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Hold the in-process lock and the shared file lock for one change."""

        with self._lock:
            fd = _prepare_lock_file(self.root, self.lock_path)
            try:
                _acquire_file_lock(fd, self.lock_timeout)
                try:
                    yield
                finally:
                    _release_file_lock(fd)
            finally:
                os.close(fd)
    def _defaults(self) -> Dict[str, Any]:
        preset = PLAN_LIMITS["unlimited"]
        return {
            "version": SCHEMA_VERSION,
            "plan": "unlimited",
            "daily_bytes": preset["daily_bytes"],
            "monthly_bytes": preset["monthly_bytes"],
            "day": "",
            "month": "",
            "day_used": 0,
            "month_used": 0,
            "total_used": 0,
            "charged": 0,
            "blocked": 0,
            "last_blocked": "",
            "updated_at": "",
        }

    def _normalise(self, raw: Any, now: float) -> Dict[str, Any]:
        data = self._defaults()
        if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
            plan = "unlimited"
            limits = PLAN_LIMITS[plan]
            data.update(
                {
                    "plan": plan,
                    "daily_bytes": limits["daily_bytes"],
                    "monthly_bytes": limits["monthly_bytes"],
                }
            )
        else:
            plan = raw.get("plan") if raw.get("plan") in PLANS else "unlimited"
            preset = PLAN_LIMITS[plan]
            try:
                daily = int(raw.get("daily_bytes") or 0)
                monthly = int(raw.get("monthly_bytes") or 0)
            except (TypeError, ValueError):
                daily = monthly = 0
            if daily <= 0 or daily > HARD_MAX_DAILY_BYTES:
                daily = preset["daily_bytes"]
            if monthly <= 0 or monthly > HARD_MAX_MONTHLY_BYTES:
                monthly = preset["monthly_bytes"]
            data.update(
                {
                    "plan": plan,
                    "daily_bytes": daily,
                    "monthly_bytes": monthly,
                    "day_used": max(0, int(raw.get("day_used") or 0)),
                    "month_used": max(0, int(raw.get("month_used") or 0)),
                    "total_used": max(0, int(raw.get("total_used") or 0)),
                    "charged": max(0, int(raw.get("charged") or 0)),
                    "blocked": max(0, int(raw.get("blocked") or 0)),
                    "last_blocked": _clean(raw.get("last_blocked"), 200),
                    "updated_at": _clean(raw.get("updated_at"), 40),
                    "day": _clean(raw.get("day"), 10),
                    "month": _clean(raw.get("month"), 7),
                }
            )
        today = _utc_day(now)
        month = _utc_month(now)
        if data["day"] != today:
            data["day"] = today
            data["day_used"] = 0
        if data["month"] != month:
            data["month"] = month
            data["month_used"] = 0
        return data

    def _load(self, now: float) -> Dict[str, Any]:
        raw = read_private_json(self.root, self.path)
        return self._normalise(raw, now)

    def _save(self, data: Mapping[str, Any], now: float) -> None:
        payload = dict(data)
        payload["updated_at"] = utc_stamp(lambda: now)
        write_private_json(
            self.root,
            self.path,
            payload,
            error_cls=RemoteAccessError,
            invalid_message="The data-budget file path is not safe.",
            failure_prefix="Could not save the data budget",
        )

    @staticmethod
    def _positive_limit(value: Any, hard_max: int, label: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise RemoteAccessError(f"The {label} must be a whole number of bytes.")
        if value <= 0:
            raise RemoteAccessError(f"The {label} must be at least 1 byte.")
        if value > hard_max:
            raise RemoteAccessError(
                f"The {label} cannot be more than {hard_max} bytes."
            )
        return value

    def configure(
        self,
        *,
        plan: Optional[str] = None,
        daily_bytes: Optional[int] = None,
        monthly_bytes: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Set the plan and hard limits.  Limits cannot exceed the hard ceilings."""

        with self._locked():
            now = _now(self.clock)
            data = self._load(now)
            chosen_plan = data["plan"]
            if plan is not None:
                chosen = str(plan).strip().lower()
                if chosen not in PLANS:
                    raise RemoteAccessError("Choose the unlimited or metered data plan.")
                chosen_plan = chosen
                preset = PLAN_LIMITS[chosen]
                data["plan"] = chosen
                data["daily_bytes"] = preset["daily_bytes"]
                data["monthly_bytes"] = preset["monthly_bytes"]
            daily = (
                self._positive_limit(daily_bytes, HARD_MAX_DAILY_BYTES, "daily budget")
                if daily_bytes is not None
                else data["daily_bytes"]
            )
            monthly = (
                self._positive_limit(monthly_bytes, HARD_MAX_MONTHLY_BYTES, "monthly budget")
                if monthly_bytes is not None
                else data["monthly_bytes"]
            )
            if daily > monthly:
                raise RemoteAccessError(
                    "The daily budget cannot be more than the monthly budget."
                )
            data["plan"] = chosen_plan
            data["daily_bytes"] = daily
            data["monthly_bytes"] = monthly
            self._save(data, now)
            return self._snapshot(data)

    def _snapshot(self, data: Mapping[str, Any]) -> Dict[str, Any]:
        daily_limit = int(data["daily_bytes"])
        monthly_limit = int(data["monthly_bytes"])
        day_used = int(data["day_used"])
        month_used = int(data["month_used"])
        return {
            "plan": data["plan"],
            "day": data["day"],
            "month": data["month"],
            "daily_limit_bytes": daily_limit,
            "monthly_limit_bytes": monthly_limit,
            "day_used_bytes": day_used,
            "month_used_bytes": month_used,
            "day_remaining_bytes": max(0, daily_limit - day_used),
            "month_remaining_bytes": max(0, monthly_limit - month_used),
            "total_used_bytes": int(data["total_used"]),
            "charged_count": int(data["charged"]),
            "blocked_count": int(data["blocked"]),
            "last_blocked": data["last_blocked"],
            "video_chunk_limit_bytes": min(
                PLAN_LIMITS[data["plan"]]["video_chunk_bytes"], MAX_VIDEO_CHUNK_BYTES
            ),
            "updated_at": data["updated_at"],
        }

    def snapshot(self) -> Dict[str, Any]:
        with self._locked():
            return self._snapshot(self._load(_now(self.clock)))

    def remaining(self) -> Tuple[int, int]:
        snap = self.snapshot()
        return snap["day_remaining_bytes"], snap["month_remaining_bytes"]

    def can_afford(self, size: int) -> bool:
        if size < 0:
            return False
        day_left, month_left = self.remaining()
        return size <= day_left and size <= month_left

    def charge(self, size: int, *, kind: str = "data") -> Dict[str, Any]:
        """Charge bytes before sending.  Raise BudgetExceeded when over a limit."""

        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise RemoteAccessError("The data size must be a whole number of bytes.")
        with self._locked():
            now = _now(self.clock)
            data = self._load(now)
            daily_limit = int(data["daily_bytes"])
            monthly_limit = int(data["monthly_bytes"])
            if int(data["day_used"]) + size > daily_limit:
                message = (
                    f"The daily data budget is reached ({data['day_used']} of "
                    f"{daily_limit} bytes used). Tunnel traffic is paused until tomorrow."
                )
                self._note_blocked(data, now, message)
                raise BudgetExceeded(message)
            if int(data["month_used"]) + size > monthly_limit:
                message = (
                    f"The monthly data budget is reached ({data['month_used']} of "
                    f"{monthly_limit} bytes used). Tunnel traffic is paused until next month."
                )
                self._note_blocked(data, now, message)
                raise BudgetExceeded(message)
            data["day_used"] = int(data["day_used"]) + size
            data["month_used"] = int(data["month_used"]) + size
            data["total_used"] = int(data["total_used"]) + size
            data["charged"] = int(data["charged"]) + 1
            self._save(data, now)
            snap = self._snapshot(data)
        snap["charged_bytes"] = size
        snap["kind"] = _clean(kind, 40)
        return snap

    def _note_blocked(self, data: Dict[str, Any], now: float, message: str) -> None:
        data["blocked"] = int(data["blocked"]) + 1
        data["last_blocked"] = _clean(message, 200)
        self._save(data, now)


# ---------------------------------------------------------------------------
# relay server
# ---------------------------------------------------------------------------
class TunnelRelay:
    """Loopback-first relay for the hub's outbound tunnel and tiny alerts.

    The hub connects out to this relay and polls for forwarded requests, so the
    hub never listens for an inbound connection.  The relay stores alerts until
    a paired client pulls them and holds video chunks only after an explicit
    request.  Tokens are required on every endpoint; ciphertext is not provided
    here, so put a public relay behind HTTPS.
    """

    def __init__(
        self,
        hub_token: Any,
        client_token: Any,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        request_timeout: float = REQUEST_TIMEOUT,
        alert_cap: int = MAX_ALERT_BYTES,
        video_cap: int = MAX_VIDEO_CHUNK_BYTES,
        max_channels: int = MAX_CHANNELS,
    ) -> None:
        self.hub_token = _clean_token(hub_token, "hub tunnel token")
        self.client_token = _clean_token(client_token, "phone tunnel token")
        if hmac.compare_digest(self.hub_token, self.client_token):
            raise RemoteAccessError("The hub and phone tunnel tokens must be different.")
        if alert_cap <= 0 or alert_cap > MAX_ALERT_BYTES:
            raise RemoteAccessError(f"Alert frames cannot be larger than {MAX_ALERT_BYTES} bytes.")
        if video_cap <= 0 or video_cap > MAX_VIDEO_CHUNK_BYTES:
            raise RemoteAccessError(
                f"Video chunks cannot be larger than {MAX_VIDEO_CHUNK_BYTES} bytes."
            )
        try:
            timeout = float(request_timeout)
        except (TypeError, ValueError):
            timeout = REQUEST_TIMEOUT
        if not (0.05 <= timeout <= 60.0):
            timeout = REQUEST_TIMEOUT
        self.host = str(host or "127.0.0.1")
        self._port = int(port)
        self.request_timeout = timeout
        self.alert_cap = int(alert_cap)
        self.video_cap = int(video_cap)
        self.max_channels = max(1, int(max_channels))
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._closed = False
        self.poll_calls = 0
        self._incoming: Dict[str, Deque[Dict[str, Any]]] = {}
        self._waiting: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._alerts: Dict[str, List[Dict[str, Any]]] = {}
        self._videos: Dict[str, List[Dict[str, Any]]] = {}
        self._httpd: Optional[OffGridHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.url = ""

    # -- channel state ----------------------------------------------------
    def ensure_channel(self, channel: str) -> bool:
        with self._cond:
            if channel in self._incoming:
                return True
            if len(self._incoming) >= self.max_channels:
                return False
            self._incoming[channel] = deque()
            self._waiting[channel] = {}
            self._alerts[channel] = []
            self._videos[channel] = []
            return True

    def poll(self, channel: str, wait: float = 0.0) -> Optional[Dict[str, Any]]:
        """Return the next request for the hub, waiting up to *wait* seconds."""

        try:
            seconds = max(0.0, min(float(wait), 25.0))
        except (TypeError, ValueError):
            seconds = 0.0
        deadline = time.monotonic() + seconds
        with self._cond:
            self.poll_calls += 1
            inbox = self._incoming.get(channel)
            if inbox is None:
                return None
            while not inbox and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
                inbox = self._incoming.get(channel)
                if inbox is None:
                    return None
            if self._closed and not inbox:
                return None
            return inbox.popleft() if inbox else None

    def submit_request(
        self, channel: str, request: Mapping[str, Any], timeout: Optional[float] = None
    ) -> Optional[Dict[str, Any]]:
        """Queue a remote request for the hub and wait for its reply."""

        wait = self.request_timeout if timeout is None else float(timeout)
        if not self.ensure_channel(channel):
            return None
        request_id = secrets.token_hex(8)
        event = threading.Event()
        row = {"id": request_id}
        row.update(dict(request))
        with self._cond:
            waiting = self._waiting.get(channel)
            inbox = self._incoming.get(channel)
            if waiting is None or inbox is None or self._closed:
                return None
            if len(inbox) >= MAX_PENDING_REQUESTS:
                return None
            waiting[request_id] = {"event": event, "reply": None}
            inbox.append(row)
            self._cond.notify_all()
        if not event.wait(wait):
            with self._cond:
                waiting = self._waiting.get(channel)
                if waiting is not None:
                    waiting.pop(request_id, None)
                inbox = self._incoming.get(channel)
                if inbox is not None:
                    for index, item in enumerate(inbox):
                        if isinstance(item, dict) and item.get("id") == request_id:
                            del inbox[index]
                            break
            return None
        with self._lock:
            entry = waiting.pop(request_id, None)
        if not entry or not isinstance(entry.get("reply"), dict):
            return None
        return dict(entry["reply"])

    def reply(self, channel: str, reply_id: Any, reply: Mapping[str, Any]) -> bool:
        if not isinstance(reply_id, str) or not reply_id:
            return False
        with self._cond:
            entry = self._waiting.get(channel, {}).get(reply_id)
            if entry is None:
                return False
            entry["reply"] = dict(reply)
            entry["event"].set()
            return True

    # -- tiny alerts ------------------------------------------------------
    def push_alert(self, channel: str, alert: Mapping[str, Any]) -> int:
        row = _clean_alert_row(alert)
        if row is None:
            return 0
        with self._lock:
            rows = self._alerts.get(channel)
            if rows is None:
                return 0
            rows.append(row)
            del rows[:-MAX_ALERTS_PER_CHANNEL]
            return len(rows)

    def pull_alerts(self, channel: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._alerts.get(channel)
            if not rows:
                return []
            out = [dict(item) for item in rows]
            rows.clear()
            return out

    # -- on-demand video --------------------------------------------------
    def push_video(self, channel: str, item: Mapping[str, Any]) -> int:
        with self._lock:
            rows = self._videos.get(channel)
            if rows is None:
                return 0
            if len(rows) >= MAX_VIDEO_ITEMS:
                return 0
            rows.append(dict(item))
            return len(rows)

    def pull_video(self, channel: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rows = self._videos.get(channel)
            if not rows:
                return None
            return dict(rows.pop(0))

    # -- inspection and lifecycle ----------------------------------------
    def peek(self, channel: str) -> Dict[str, Any]:
        """Return stored items for tests and status without clearing them."""

        with self._lock:
            return {
                "alerts": [dict(item) for item in self._alerts.get(channel, [])],
                "video_count": len(self._videos.get(channel, [])),
                "pending_requests": len(self._incoming.get(channel, ())),
                "waiting_clients": len(self._waiting.get(channel, {})),
            }

    @property
    def port(self) -> int:
        if self._httpd is None:
            return self._port
        return int(self._httpd.server_address[1])

    def start(self, host: Optional[str] = None) -> str:
        if self._httpd is not None:
            return self.url
        relay = self

        class Handler(_RelayHandler):
            @property
            def relay(self) -> "TunnelRelay":
                return relay

        try:
            httpd = OffGridHTTPServer((host or self.host, self._port), Handler)
        except OSError as exc:
            raise RemoteAccessError(f"Could not start the tunnel relay: {exc}") from None
        httpd.daemon_threads = True
        with self._cond:
            self._closed = False
        self._httpd = httpd
        actual_host, actual_port = httpd.server_address[:2]
        shown = f"[{actual_host}]" if ":" in str(actual_host) else str(actual_host)
        self.url = f"http://{shown}:{actual_port}"
        thread = threading.Thread(
            target=httpd.serve_forever, name="offgrid-tunnel-relay", daemon=True
        )
        thread.start()
        self._thread = thread
        return self.url

    def stop(self) -> None:
        with self._cond:
            self._closed = True
            for entries in self._waiting.values():
                for entry in entries.values():
                    entry["event"].set()
            self._cond.notify_all()
        httpd, self._httpd = self._httpd, None
        thread, self._thread = self._thread, None
        if httpd is not None:
            try:
                httpd.shutdown()
            finally:
                httpd.server_close()
        if thread is not None:
            thread.join(timeout=2.0)
        self.url = ""


class _RelayHandler(BaseHTTPRequestHandler):
    """HTTP handlers for the relay.  Kept small; every route needs a token."""

    protocol_version = "HTTP/1.1"
    timeout = 30
    relay: "TunnelRelay"

    def log_message(self, *args: Any) -> None:  # keep tokens and bodies out of logs
        pass

    def _path_parts(self) -> Optional[Tuple[str, str]]:
        path = urllib.parse.urlsplit(self.path).path
        parts = path.strip("/").split("/")
        if len(parts) != 4 or parts[0] != "v1" or parts[1] != "tunnel":
            return None
        channel = parts[2]
        if not CHANNEL_PATTERN.fullmatch(channel):
            return None
        return channel, parts[3]

    def _send(self, code: int, payload: Mapping[str, Any]) -> None:
        blob = _json_bytes(payload)
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(blob)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(blob)
        except OSError:
            self.close_connection = True

    def _error(self, code: int, message: str) -> None:
        self._send(code, {"error": message})

    def _read_json(self, limit: int) -> Tuple[Optional[Dict[str, Any]], int, str]:
        """Return (body, status, error).  A non-zero status means it was sent."""

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            return None, 400, "bad body length"
        if length < 0:
            self.close_connection = True
            return None, 400, "bad body length"
        if length > limit:
            self.close_connection = True
            return None, 413, "request body is too large"
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeError):
            self.close_connection = True
            return None, 400, "invalid json"
        if not isinstance(body, dict):
            self.close_connection = True
            return None, 400, "invalid json"
        return body, 0, ""

    def _discard_body(self) -> None:
        """Read and drop a small request body so a refusal does not reset the link."""

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            return
        if length <= 0:
            return
        if length > MAX_AUTH_DISCARD_BYTES:
            self.close_connection = True
            return
        try:
            self.rfile.read(length)
        except OSError:
            self.close_connection = True

    def _require(self, expected: str) -> bool:
        if _authorised(self.headers.get("Authorization"), expected):
            return True
        if self.command == "POST":
            self._discard_body()
        self.close_connection = True
        self._error(401, "a tunnel token is required")
        return False

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        relay = self.relay
        found = self._path_parts()
        if found is None:
            self._error(404, "not found")
            return
        channel, action = found
        if action not in ("alerts", "video"):
            self._error(404, "not found")
            return
        if not self._require(relay.client_token):
            return
        if not relay.ensure_channel(channel):
            self._error(429, "the relay is full")
            return
        if action == "alerts":
            rows = relay.pull_alerts(channel)
            self._send(200, {"alerts": rows, "count": len(rows)})
        else:
            item = relay.pull_video(channel)
            self._send(200, {"video": item})

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        relay = self.relay
        found = self._path_parts()
        if found is None:
            self._discard_body()
            self.close_connection = True
            self._error(404, "not found")
            return
        channel, action = found
        if action in ("poll", "reply", "alert", "video"):
            if not self._require(relay.hub_token):
                return
        elif action == "request":
            if not self._require(relay.client_token):
                return
        else:
            self._discard_body()
            self.close_connection = True
            self._error(404, "not found")
            return
        if not relay.ensure_channel(channel):
            self._discard_body()
            self.close_connection = True
            self._error(429, "the relay is full")
            return
        if action == "poll":
            body, status, error = self._read_json(1024)
            if body is None:
                self.close_connection = True
                self._error(status, error)
                return
            wait = body.get("wait", 0)
            try:
                seconds = max(0.0, min(float(wait), 25.0))
            except (TypeError, ValueError):
                seconds = 0.0
            request = relay.poll(channel, seconds)
            self._send(200, {"request": request})
            return
        if action == "reply":
            body, status, error = self._read_json((MAX_RESPONSE_BYTES * 4) // 3 + 4096)
            if body is None:
                self.close_connection = True
                self._error(status, error)
                return
            try:
                reply_status = int(body.get("status") or 0)
                reply_headers = _clean_headers(body.get("headers"))
                reply_body = _decode_b64(body.get("body_b64", ""), MAX_RESPONSE_BYTES, "reply")
            except RemoteAccessError as exc:
                self._error(400, str(exc) or "invalid reply")
                return
            if reply_status < 100 or reply_status > 599 or not isinstance(body.get("id"), str):
                self._error(400, "invalid reply")
                return
            ok = relay.reply(
                channel,
                body.get("id"),
                {
                    "status": reply_status,
                    "headers": reply_headers,
                    "body_b64": base64.b64encode(reply_body).decode("ascii"),
                },
            )
            if not ok:
                # A late reply for a request that timed out is not a tunnel fault;
                # tell the hub so it keeps the tunnel up instead of backing off.
                self._send(200, {"ok": True, "late": True, "accepted": False})
                return
            self._send(200, {"ok": True, "accepted": True})
            return
        if action == "alert":
            body, status, error = self._read_json(relay.alert_cap)
            if body is None:
                self.close_connection = True
                self._error(status, error)
                return
            if body.get("kind") != "alert":
                self.close_connection = True
                self._error(400, "only tiny text alerts are accepted here")
                return
            if len(_json_bytes(body)) > relay.alert_cap:
                self._error(413, "the alert frame is too large")
                return
            count = relay.push_alert(channel, body)
            if not count:
                self._error(400, "only tiny text alerts with a title or text are accepted here")
                return
            self._send(200, {"ok": True, "accepted": True, "count": count})
            return
        if action == "request":
            body, status, error = self._read_json((MAX_REQUEST_BYTES * 4) // 3 + 4096)
            if body is None:
                self.close_connection = True
                self._error(status, error)
                return
            try:
                method = str(body.get("method") or "").upper()
                if method not in ALLOWED_METHODS:
                    raise RemoteAccessError("Only GET and POST tunnel requests are allowed.")
                path = _clean_request_path(body.get("path"))
                raw_body = _decode_b64(body.get("body_b64", ""), MAX_REQUEST_BYTES, "request")
            except RemoteAccessError as exc:
                self.close_connection = True
                self._error(400, str(exc))
                return
            headers = _clean_headers(body.get("headers"))
            request = {
                "method": method,
                "path": path,
                "headers": headers,
                "body_b64": base64.b64encode(raw_body).decode("ascii"),
            }
            reply = relay.submit_request(channel, request)
            if reply is None:
                self._error(504, "the hub did not answer through the tunnel")
                return
            self._send(200, reply)
            return
        # action == "video"
        body, status, error = self._read_json((relay.video_cap * 4) // 3 + 4096)
        if body is None:
            self.close_connection = True
            self._error(status, error)
            return
        if body.get("explicit") is not True:
            self._error(400, "Video is sent only when you ask for it explicitly.")
            return
        try:
            raw = _decode_b64(body.get("data_b64"), relay.video_cap, "video chunk")
        except RemoteAccessError as exc:
            self._error(413, str(exc))
            return
        if not raw:
            self._error(400, "the video chunk is empty")
            return
        pushed = relay.push_video(
            channel,
            {
                "id": secrets.token_hex(8),
                "name": _clean(body.get("name"), 80) or "video",
                "bytes": len(raw),
                "data_b64": base64.b64encode(raw).decode("ascii"),
                "explicit": True,
            },
        )
        if not pushed:
            self._error(409, "A video chunk is already waiting. Pull it before sending another.")
            return
        self._send(200, {"ok": True, "bytes": len(raw)})


# ---------------------------------------------------------------------------
# remote-side client
# ---------------------------------------------------------------------------
class TunnelClient:
    """Remote side of the outbound tunnel: request local hub paths, pull alerts."""

    def __init__(
        self,
        base_url: str,
        channel: Any,
        client_token: Any,
        *,
        timeout: float = 8.0,
    ) -> None:
        self.base_url = validate_relay_url(base_url)
        if not self.base_url:
            raise RemoteAccessError("Give the tunnel client a relay address.")
        self.channel = _clean_channel(channel)
        self.client_token = _clean_token(client_token, "phone tunnel token")
        self.timeout = max(0.1, float(timeout))

    def _url(self, action: str) -> str:
        return f"{self.base_url}/v1/tunnel/{self.channel}/{action}"

    def request(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        headers: Optional[Mapping[str, Any]] = None,
        *,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        verb = str(method or "").upper()
        if verb not in ALLOWED_METHODS:
            raise RemoteAccessError("Only GET and POST tunnel requests are allowed.")
        clean_path = _clean_request_path(path)
        if not isinstance(body, (bytes, bytearray)):
            raise RemoteAccessError("The tunnel request body must be bytes.")
        raw = bytes(body)
        if len(raw) > MAX_REQUEST_BYTES:
            raise RemoteAccessError("The tunnel request body is too large.")
        payload = {
            "method": verb,
            "path": clean_path,
            "headers": _clean_headers(headers),
            "body_b64": base64.b64encode(raw).decode("ascii"),
        }
        data = _http_json(
            self._url("request"),
            payload=payload,
            token=self.client_token,
            timeout=timeout if timeout is not None else self.timeout,
            max_bytes=(MAX_RESPONSE_BYTES * 4) // 3 + 4096,
        )
        if not isinstance(data, dict):
            raise TunnelError("The tunnel relay sent an unreadable reply.")
        try:
            status = int(data.get("status") or 0)
            raw_reply = _decode_b64(data.get("body_b64", ""), MAX_RESPONSE_BYTES, "reply")
        except (RemoteAccessError, TypeError, ValueError) as exc:
            raise TunnelError(str(exc) or "The tunnel relay sent an unreadable reply.") from None
        if not 100 <= status <= 599:
            raise TunnelError("The tunnel relay sent an unreadable reply.")
        return {
            "status": status,
            "headers": _clean_headers(data.get("headers")),
            "body": raw_reply,
        }

    def pull_alerts(self) -> List[Dict[str, Any]]:
        data = _http_json(
            self._url("alerts"), token=self.client_token, timeout=self.timeout, max_bytes=1_000_000
        )
        rows = data.get("alerts") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise TunnelError("The tunnel relay sent an unreadable alert list.")
        cleaned: List[Dict[str, Any]] = []
        for row in rows:
            # A relay is not trusted to send only clean, tiny text alerts.
            alert = _clean_alert_row(row)
            if alert is not None:
                cleaned.append(alert)
        return cleaned

    def pull_video(self) -> Optional[Dict[str, Any]]:
        data = _http_json(
            self._url("video"),
            token=self.client_token,
            timeout=self.timeout,
            max_bytes=(MAX_VIDEO_CHUNK_BYTES * 4) // 3 + 4096,
        )
        item = data.get("video") if isinstance(data, dict) else None
        if item is None:
            return None
        if not isinstance(item, dict):
            raise TunnelError("The tunnel relay sent an unreadable video item.")
        try:
            raw = _decode_b64(item.get("data_b64"), MAX_VIDEO_CHUNK_BYTES, "video chunk")
        except RemoteAccessError as exc:
            raise TunnelError(str(exc)) from None
        return {
            "name": _clean(item.get("name"), 80) or "video",
            "bytes": len(raw),
            "data": raw,
        }


# ---------------------------------------------------------------------------
# hub-side remote access
# ---------------------------------------------------------------------------
def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "relay_url": "",
        "channel": "",
        "hub_token": "",
        "client_token": "",
        "lan_endpoint": "",
        "local_base_url": "",
        "allowed_paths": list(DEFAULT_ALLOWED_PATHS),
        "video_explicit_only": True,
    }


def _build_alert_frame(
    title: Any, text: Any, level: Any, clock: Optional[Callable[[], float]]
) -> Tuple[Dict[str, Any], bytes, bool]:
    kind = str(level or "notice").strip().lower()
    if kind not in ALERT_LEVELS:
        raise RemoteAccessError("Alert level must be notice, warning or critical.")
    clean_title = _clean(title, 200)
    clean_text = _clean(text, 1000)
    if not clean_title and not clean_text:
        raise RemoteAccessError("Write a short alert title or text first.")
    frame: Dict[str, Any] = {
        "kind": "alert",
        "level": kind,
        "title": clean_title[:MAX_ALERT_TITLE],
        "text": clean_text[:MAX_ALERT_TEXT],
        "at": utc_stamp(clock),
    }
    trimmed = frame["title"] != clean_title or frame["text"] != clean_text
    while len(_json_bytes(frame)) > MAX_ALERT_BYTES and frame["text"]:
        over = len(_json_bytes(frame)) - MAX_ALERT_BYTES
        frame["text"] = frame["text"][: max(0, len(frame["text"]) - max(1, over))]
        trimmed = True
    while len(_json_bytes(frame)) > MAX_ALERT_BYTES and frame["title"]:
        over = len(_json_bytes(frame)) - MAX_ALERT_BYTES
        frame["title"] = frame["title"][: max(0, len(frame["title"]) - max(1, over))]
        trimmed = True
    raw = _json_bytes(frame)
    if len(raw) > MAX_ALERT_BYTES:
        raise RemoteAccessError(f"An alert frame cannot be larger than {MAX_ALERT_BYTES} bytes.")
    return frame, raw, trimmed


class RemoteAccess:
    """Owner-side remote access: setup, tiny alerts, video, tunnel worker, budget."""

    def __init__(
        self,
        root: Path,
        *,
        clock: Optional[Callable[[], float]] = None,
        relay_timeout: float = RELAY_TIMEOUT,
    ) -> None:
        self.root = Path(root).expanduser()
        self.state_path = self.root / STATE_DIRECTORY / STATE_FILENAME
        self.outbox_path = self.root / STATE_DIRECTORY / OUTBOX_FILENAME
        self.clock = clock
        self.relay_timeout = max(0.1, float(relay_timeout))
        self.budget = DataBudget(self.root, clock=clock)
        self._lock = threading.RLock()
        self._tunnel_lock = threading.RLock()
        self._tunnel_state = "stopped"
        self._tunnel_error = ""
        self._tunnel_last_ok = ""
        self._stop_event: Optional[threading.Event] = None
        self._tunnel_thread: Optional[threading.Thread] = None

    # -- state ------------------------------------------------------------
    def _load_state(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, self.state_path)
        state = _empty_state()
        if isinstance(raw, Mapping) and raw.get("version") == SCHEMA_VERSION:
            state["relay_url"] = str(raw.get("relay_url") or "")
            state["channel"] = str(raw.get("channel") or "")
            state["hub_token"] = str(raw.get("hub_token") or "")
            state["client_token"] = str(raw.get("client_token") or "")
            state["lan_endpoint"] = str(raw.get("lan_endpoint") or "")
            state["local_base_url"] = str(raw.get("local_base_url") or "")
            raw_paths = raw.get("allowed_paths")
            if isinstance(raw_paths, list):
                cleaned: List[str] = []
                for item in raw_paths:
                    try:
                        cleaned.extend(
                            _clean_allowed_paths([item], check_forbidden=True)
                        )
                    except RemoteAccessError:
                        continue
                state["allowed_paths"] = cleaned
            state["video_explicit_only"] = True
        return state

    def _save_state(self, state: Mapping[str, Any]) -> None:
        write_private_json(
            self.root,
            self.state_path,
            dict(state),
            error_cls=RemoteAccessError,
            invalid_message="The remote-access state file path is not safe.",
            failure_prefix="Could not save remote-access state",
        )

    def configure(
        self,
        *,
        relay_url: Optional[str] = None,
        channel: Optional[str] = None,
        hub_token: Optional[str] = None,
        client_token: Optional[str] = None,
        lan_endpoint: Optional[str] = None,
        local_base_url: Optional[str] = None,
        allowed_paths: Optional[List[str]] = None,
        plan: Optional[str] = None,
        daily_bytes: Optional[int] = None,
        monthly_bytes: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Save tunnel, LAN and budget settings.  Tokens are generated if omitted."""

        with self._lock:
            state = self._load_state()
            if relay_url is not None:
                state["relay_url"] = validate_relay_url(relay_url)
            if channel is not None:
                state["channel"] = _clean_channel(channel) if str(channel).strip() else ""
            if lan_endpoint is not None:
                state["lan_endpoint"] = _validate_private_url(lan_endpoint, "local network address")
            if local_base_url is not None:
                state["local_base_url"] = _validate_private_url(
                    local_base_url, "local hub address"
                )
            if allowed_paths is not None:
                state["allowed_paths"] = _clean_allowed_paths(allowed_paths)
            if hub_token is not None:
                state["hub_token"] = _clean_token(hub_token, "hub tunnel token")
            if client_token is not None:
                state["client_token"] = _clean_token(client_token, "phone tunnel token")
            if state["channel"]:
                if not state["hub_token"]:
                    state["hub_token"] = secrets.token_urlsafe(24)
                if not state["client_token"]:
                    state["client_token"] = secrets.token_urlsafe(24)
            if state["hub_token"] and state["client_token"] and hmac.compare_digest(
                state["hub_token"], state["client_token"]
            ):
                raise RemoteAccessError("The hub and phone tunnel tokens must be different.")
            if (plan is not None or daily_bytes is not None or monthly_bytes is not None):
                self.budget.configure(
                    plan=plan, daily_bytes=daily_bytes, monthly_bytes=monthly_bytes
                )
            self._save_state(state)
        return self.snapshot()

    def setup_info(self) -> Dict[str, Any]:
        """Owner-only setup details, including tokens.  Never show these in a snapshot."""

        with self._lock:
            state = self._load_state()
        return {
            "relay_url": state["relay_url"],
            "channel": state["channel"],
            "hub_token": state["hub_token"],
            "client_token": state["client_token"],
            "lan_endpoint": state["lan_endpoint"],
            "local_base_url": state["local_base_url"],
            "allowed_paths": list(state["allowed_paths"]),
        }

    def _mesh_status(self) -> Dict[str, Any]:
        try:
            status = Convoy(self.root).status()
        except ConvoyError as exc:
            return {"ready": False, "reason": str(exc)}
        except Exception:  # noqa: BLE001 - status must not break remote access
            return {"ready": False, "reason": "The convoy radio state could not be read."}
        if not status.get("in_convoy"):
            return {
                "ready": False,
                "reason": "Meshtastic fallback needs a joined convoy with alerts sharing on.",
            }
        if not status.get("share_alerts"):
            return {
                "ready": False,
                "reason": "Meshtastic fallback needs alerts sharing on: offgrid convoy share alerts on.",
            }
        return {"ready": True, "reason": ""}

    def snapshot(self) -> Dict[str, Any]:
        """Public state for a dashboard.  Tokens and keys never appear here."""

        with self._lock:
            state = self._load_state()
        budget = self.budget.snapshot()
        mesh = self._mesh_status()
        with self._tunnel_lock:
            tunnel_state = self._tunnel_state
            tunnel_error = self._tunnel_error
            tunnel_last_ok = self._tunnel_last_ok
        return {
            "relay_configured": bool(state["relay_url"] and state["channel"]),
            "relay_url": state["relay_url"],
            "channel": state["channel"],
            "lan_configured": bool(state["lan_endpoint"]),
            "local_base_url": state["local_base_url"],
            "allowed_paths": list(state["allowed_paths"]),
            "tunnel": {
                "state": tunnel_state,
                "last_error": tunnel_error,
                "last_ok_at": tunnel_last_ok,
                "mode": "outbound poll",
                "inbound_ports": 0,
            },
            "alerts": {
                "wire_limit_bytes": MAX_ALERT_BYTES,
                "title_limit_chars": MAX_ALERT_TITLE,
                "text_limit_chars": MAX_ALERT_TEXT,
                "default_kind": "text",
                "video_in_alert_queue": False,
                "pending_local": self._outbox_count(),
            },
            "video": {
                "explicit_only": True,
                "automatic": False,
                "in_alert_queue": False,
                "chunk_limit_bytes": budget["video_chunk_limit_bytes"],
            },
            "fallback": {
                "local_network_configured": bool(state["lan_endpoint"]),
                "meshtastic": mesh,
                "local_outbox": True,
            },
            "budget": budget,
            "note": ALERT_WIRE_NOTE,
        }

    # -- tiny text alerts -------------------------------------------------
    def _outbox_count(self) -> int:
        raw = read_private_json(self.root, self.outbox_path)
        return len(raw) if isinstance(raw, list) else 0

    def _load_outbox(self) -> List[Dict[str, Any]]:
        raw = read_private_json(self.root, self.outbox_path)
        if not isinstance(raw, list):
            return []
        return [dict(item) for item in raw if isinstance(item, Mapping)][-MAX_OUTBOX:]

    def _save_outbox(self, rows: List[Dict[str, Any]]) -> None:
        rows = rows[-MAX_OUTBOX:]
        if not rows:
            write_private_json(
                self.root,
                self.outbox_path,
                [],
                error_cls=RemoteAccessError,
                invalid_message="The alert outbox path is not safe.",
                failure_prefix="Could not save the alert outbox",
            )
            return
        write_private_json(
            self.root,
            self.outbox_path,
            rows,
            error_cls=RemoteAccessError,
            invalid_message="The alert outbox path is not safe.",
            failure_prefix="Could not save the alert outbox",
        )

    def pending_alerts(self) -> List[Dict[str, Any]]:
        return self._load_outbox()

    def _try_lan(self, state: Mapping[str, Any], frame: Mapping[str, Any]) -> bool:
        endpoint = state.get("lan_endpoint") or ""
        if not endpoint:
            return False
        request = urllib.request.Request(
            endpoint,
            data=_json_bytes(frame),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "OffGrid-remote/1",
            },
            method="POST",
        )
        try:
            with local_http_opener().open(request, timeout=2.0) as response:
                status = int(getattr(response, "status", 200) or 200)
                response.read(2048)
        except Exception:  # noqa: BLE001 - any LAN problem falls through to the tunnel
            return False
        return 200 <= status < 300

    def _mesh_send(self, frame: Mapping[str, Any]) -> Tuple[bool, str]:
        ready = self._mesh_status()
        if not ready["ready"]:
            return False, ready["reason"]
        level = str(frame.get("level") or "notice")
        title = str(frame.get("title") or "")
        text = str(frame.get("text") or "")
        message = f"[{level.upper()}] {title}: {text}".strip()
        if len(message) > 180:
            message = message[:179] + "…"
        try:
            Convoy(self.root).send_alert(message)
        except ConvoyError as exc:
            return False, str(exc)
        except Exception:  # noqa: BLE001 - a radio problem must not lose the fallback
            return False, "The convoy radio queue could not take the alert."
        return True, ""

    def _tunnel_push_alert(self, state: Mapping[str, Any], frame: Mapping[str, Any]) -> None:
        base = state["relay_url"]
        if not base or not state["channel"] or not state["hub_token"]:
            raise TunnelError("The tunnel is not set up.")
        url = f"{base}/v1/tunnel/{state['channel']}/alert"
        data = _http_json(
            url,
            payload=frame,
            token=state["hub_token"],
            timeout=self.relay_timeout,
            max_bytes=4096,
        )
        if not isinstance(data, dict) or not data.get("accepted"):
            raise TunnelError("The tunnel relay did not accept the alert.")

    def send_alert(self, title: Any, text: Any = "", level: Any = "notice") -> Dict[str, Any]:
        """Send one tiny text alert: LAN first, then tunnel, then mesh or outbox.

        A tunnel send is charged to the hard data budget first.  When the budget
        is spent the tunnel is skipped, never trimmed.  Video is never queued.
        """

        frame, raw, trimmed = _build_alert_frame(title, text, level, self.clock)
        with self._lock:
            state = self._load_state()
        base_result: Dict[str, Any] = {
            "ok": True,
            "kind": "alert",
            "bytes": len(raw),
            "truncated": trimmed,
            "note": ALERT_WIRE_NOTE,
        }
        if self._try_lan(state, frame):
            base_result.update(
                {
                    "path": "lan",
                    "queued": False,
                    "charged_bytes": 0,
                    "message": "Alert sent on the local network. No WAN data was used.",
                }
            )
            return base_result
        tunnel_problem = ""
        charged_bytes = 0
        if state["relay_url"] and state["channel"] and state["hub_token"]:
            cost = len(raw) + POST_OVERHEAD_BYTES
            try:
                self.budget.charge(cost, kind="alert")
            except BudgetExceeded as exc:
                tunnel_problem = str(exc)
            else:
                charged_bytes = cost
                try:
                    self._tunnel_push_alert(state, frame)
                except TunnelError as exc:
                    tunnel_problem = str(exc)
                else:
                    base_result.update(
                        {
                            "path": "tunnel",
                            "queued": False,
                            "charged_bytes": charged_bytes,
                            "message": (
                                "Alert accepted by the tunnel relay. The phone has not "
                                "confirmed it yet."
                            ),
                        }
                    )
                    return base_result
        else:
            tunnel_problem = "The tunnel is not set up."
        mesh_ok, mesh_reason = self._mesh_send(frame)
        if mesh_ok:
            base_result.update(
                {
                    "path": "mesh",
                    "queued": True,
                    "charged_bytes": charged_bytes,
                    "message": (
                        "The tunnel is down. Alert went to the Meshtastic convoy "
                        "radio queue; radio delivery is not confirmed."
                    ),
                }
            )
            if tunnel_problem:
                base_result["tunnel_problem"] = tunnel_problem
            return base_result
        with self._lock:
            rows = self._load_outbox()
            rows.append(
                {
                    "id": secrets.token_hex(6),
                    "frame": frame,
                    "queued_at": utc_stamp(self.clock),
                }
            )
            self._save_outbox(rows)
        base_result.update(
            {
                "path": "queued",
                "queued": True,
                "charged_bytes": charged_bytes,
                "message": (
                    "No path is up. Alert is saved in the local outbox only."
                ),
                "tunnel_problem": tunnel_problem,
                "mesh_problem": mesh_reason,
            }
        )
        return base_result

    def flush_pending_alerts(self) -> Dict[str, Any]:
        """Try the LAN, then the tunnel, for alerts waiting in the local outbox."""

        sent_lan = 0
        sent_tunnel = 0
        sent_ids: set[str] = set()
        skipped_ids: set[str] = set()
        with self._lock:
            state = self._load_state()
            rows = self._load_outbox()
        if not rows:
            return {"ok": True, "sent_lan": 0, "sent_tunnel": 0, "remaining": 0}
        for row in rows:
            frame = row.get("frame")
            row_id = str(row.get("id") or "")
            if not isinstance(frame, Mapping):
                if row_id:
                    skipped_ids.add(row_id)
                continue
            if self._try_lan(state, frame):
                sent_lan += 1
                if row_id:
                    sent_ids.add(row_id)
                continue
            raw = _json_bytes(frame)
            cost = len(raw) + POST_OVERHEAD_BYTES
            if state["relay_url"] and state["channel"] and state["hub_token"]:
                try:
                    self.budget.charge(cost, kind="alert")
                    self._tunnel_push_alert(state, frame)
                except (BudgetExceeded, TunnelError):
                    pass
                else:
                    sent_tunnel += 1
                    if row_id:
                        sent_ids.add(row_id)
        with self._lock:
            current = self._load_outbox()
            keep = [
                row
                for row in current
                if str(row.get("id") or "") not in sent_ids
                and str(row.get("id") or "") not in skipped_ids
            ]
            self._save_outbox(keep)
            remaining_count = len(keep)
        return {
            "ok": True,
            "sent_lan": sent_lan,
            "sent_tunnel": sent_tunnel,
            "remaining": remaining_count,
        }

    # -- video on explicit request only -----------------------------------
    def send_video(self, data: bytes, *, name: Any = "video", explicit: bool = False) -> Dict[str, Any]:
        """Send one video chunk.  Refused unless the caller asks explicitly.

        Video is never trimmed, queued, or put in the alert path.  The chunk is
        charged to the hard data budget before it leaves the hub.
        """

        if explicit is not True:
            raise PolicyError(
                "Video is sent only when you ask for it explicitly; it is never queued."
            )
        if not isinstance(data, (bytes, bytearray)):
            raise RemoteAccessError("The video chunk must be bytes.")
        raw = bytes(data)
        if not raw:
            raise RemoteAccessError("The video chunk is empty.")
        limit = self.budget.snapshot()["video_chunk_limit_bytes"]
        if len(raw) > limit:
            raise PolicyError(
                f"This video chunk is {len(raw)} bytes; the hard limit is {limit} bytes."
            )
        with self._lock:
            state = self._load_state()
        if not (state["relay_url"] and state["channel"] and state["hub_token"]):
            raise TunnelError("Video needs the tunnel, and the tunnel is not set up. It was not queued.")
        payload = {
            "explicit": True,
            "name": _clean(name, 80) or "video",
            "data_b64": base64.b64encode(raw).decode("ascii"),
        }
        wire = _json_bytes(payload)
        cost = len(wire) + POST_OVERHEAD_BYTES
        snap = self.budget.charge(cost, kind="video")
        url = f"{state['relay_url']}/v1/tunnel/{state['channel']}/video"
        data = _http_json(
            url,
            payload=payload,
            token=state["hub_token"],
            timeout=self.relay_timeout,
            max_bytes=4096,
        )
        if not isinstance(data, dict) or not data.get("ok"):
            raise TunnelError("The tunnel relay did not accept the video chunk.")
        return {
            "ok": True,
            "kind": "video",
            "path": "tunnel",
            "queued": False,
            "bytes": len(raw),
            "charged_bytes": cost,
            "remaining_day_bytes": snap["day_remaining_bytes"],
            "message": (
                "Video chunk sent once, on request only. It never enters the alert queue."
            ),
        }

    # -- hub-side tunnel worker -------------------------------------------
    def _set_tunnel(self, state: str, error: str = "", ok: bool = False) -> None:
        with self._tunnel_lock:
            self._tunnel_state = state
            self._tunnel_error = _clean(error, 200)
            if ok:
                self._tunnel_last_ok = utc_stamp(self.clock)

    def _budget_reply(self) -> Dict[str, Any]:
        body = _json_bytes(
            {"error": "OffGrid data budget reached. Remote tunnel requests are paused."}
        )
        return {"status": 429, "headers": {"content-type": "application/json"}, "body": body}

    def _small_reply(self, status: int, message: str) -> Dict[str, Any]:
        return {
            "status": status,
            "headers": {"content-type": "application/json"},
            "body": _json_bytes({"error": message}),
        }

    def _forward_request(
        self, state: Mapping[str, Any], request: Mapping[str, Any]
    ) -> Dict[str, Any]:
        base = state.get("local_base_url") or ""
        if not base:
            return self._small_reply(503, "The local hub address is not set.")
        method = str(request.get("method") or "").upper()
        if method not in ALLOWED_METHODS:
            return self._small_reply(400, "Only GET and POST tunnel requests are allowed.")
        try:
            path = _clean_request_path(request.get("path"))
            raw_body = _decode_b64(request.get("body_b64", ""), MAX_REQUEST_BYTES, "request")
        except RemoteAccessError as exc:
            return self._small_reply(400, str(exc))
        if not _path_allowed(path, state.get("allowed_paths")):
            return self._small_reply(
                403, "That path is not allowed through the tunnel."
            )
        request_bytes = len(method) + len(path) + len(raw_body) + REQUEST_OVERHEAD_BYTES
        try:
            self.budget.charge(request_bytes, kind="tunnel_request")
        except BudgetExceeded:
            return self._budget_reply()
        headers = _clean_headers(request.get("headers"))
        headers["user-agent"] = "OffGrid-remote/1"
        target = base + path
        outgoing = urllib.request.Request(
            target,
            data=raw_body if method == "POST" else None,
            headers=headers,
            method=method,
        )
        opener = local_http_opener()
        try:
            with opener.open(outgoing, timeout=10.0) as response:
                status = int(getattr(response, "status", 200) or 200)
                content_type = str(response.headers.get("Content-Type") or "application/octet-stream")
                body = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = int(exc.code or 0)
            content_type = str(exc.headers.get("Content-Type") or "application/octet-stream") if exc.headers else "application/octet-stream"
            try:
                body = exc.read(MAX_RESPONSE_BYTES + 1)
            except Exception:  # noqa: BLE001
                body = b""
            finally:
                exc.close()
        except Exception as exc:  # noqa: BLE001 - keep the tunnel reply plain
            return self._small_reply(502, f"The local hub did not answer: {exc}")
        if len(body) > MAX_RESPONSE_BYTES:
            return self._small_reply(502, "The local answer is too large for the tunnel.")
        response_bytes = len(body) + POST_OVERHEAD_BYTES
        try:
            self.budget.charge(response_bytes, kind="tunnel_response")
        except BudgetExceeded:
            return self._budget_reply()
        headers_out: Dict[str, str] = {}
        if content_type:
            headers_out["content-type"] = _clean(content_type, 200)
        return {"status": status, "headers": headers_out, "body": body}

    def handle_poll_once(self, *, wait: float = DEFAULT_POLL_WAIT) -> bool:
        """Poll the relay once through an outbound call; forward one request.

        The poll itself is charged to the hard budget before it is sent.  When
        the budget cannot cover the poll, the tunnel pauses instead of sending
        uncharged traffic.
        """

        with self._lock:
            state = self._load_state()
        if not (state["relay_url"] and state["channel"] and state["hub_token"]):
            self._set_tunnel("down", "The tunnel is not set up.")
            raise TunnelError("The tunnel is not set up.")
        try:
            waited = max(0.0, min(float(wait), 25.0))
        except (TypeError, ValueError):
            waited = DEFAULT_POLL_WAIT
        try:
            self.budget.charge(POLL_COST_BYTES, kind="tunnel_poll")
        except BudgetExceeded as exc:
            self._set_tunnel("paused_budget", str(exc))
            raise
        base = state["relay_url"]
        channel = state["channel"]
        try:
            body = _http_json(
                f"{base}/v1/tunnel/{channel}/poll",
                payload={"wait": waited},
                token=state["hub_token"],
                timeout=waited + self.relay_timeout + 2.0,
                max_bytes=(MAX_REQUEST_BYTES * 4) // 3 + 8192,
            )
        except TunnelError as exc:
            self._set_tunnel("down", str(exc))
            raise
        request = body.get("request") if isinstance(body, dict) else None
        if request is None:
            self._set_tunnel("up", "", ok=True)
            return False
        if not isinstance(request, dict) or not isinstance(request.get("id"), str):
            self._set_tunnel("down", "The relay sent an unreadable request.")
            raise TunnelError("The relay sent an unreadable request.")
        reply = self._forward_request(state, request)
        body_b64 = base64.b64encode(reply["body"]).decode("ascii")
        try:
            _http_json(
                f"{base}/v1/tunnel/{channel}/reply",
                payload={
                    "id": request["id"],
                    "status": int(reply["status"]),
                    "headers": dict(reply.get("headers") or {}),
                    "body_b64": body_b64,
                },
                token=state["hub_token"],
                timeout=self.relay_timeout,
                max_bytes=4096,
            )
        except TunnelError as exc:
            self._set_tunnel("down", str(exc))
            raise
        self._set_tunnel("up", "", ok=True)
        return True

    def run_tunnel(
        self,
        stop_event: threading.Event,
        *,
        poll_wait: float = DEFAULT_POLL_WAIT,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Keep the outbound tunnel alive with 1, 2, 4 ... up to 60 second backoff.

        It stops polling when the hard data budget cannot cover the next poll.
        """

        backoff = 1.0
        while not stop_event.is_set():
            try:
                handled = self.handle_poll_once(wait=poll_wait)
            except BudgetExceeded as exc:
                self._set_tunnel("paused_budget", str(exc))
                if on_error is not None:
                    try:
                        on_error(str(exc))
                    except Exception:  # noqa: BLE001 - a callback must not stop the worker
                        pass
                return
            except TunnelError as exc:
                self._set_tunnel("down", str(exc))
                if on_error is not None:
                    try:
                        on_error(str(exc))
                    except Exception:  # noqa: BLE001 - a callback must not stop the worker
                        pass
                if stop_event.wait(backoff):
                    break
                backoff = min(backoff * 2.0, 60.0)
                continue
            except Exception as exc:  # noqa: BLE001 - keep the worker alive
                self._set_tunnel("down", f"The tunnel worker hit a problem: {exc}")
                if stop_event.wait(backoff):
                    break
                backoff = min(backoff * 2.0, 60.0)
                continue
            backoff = 1.0
            if not handled and stop_event.is_set():
                break
        self._set_tunnel("stopped", "")

    def start_tunnel(self, *, poll_wait: float = DEFAULT_POLL_WAIT) -> threading.Thread:
        with self._tunnel_lock:
            if self._tunnel_thread is not None and self._tunnel_thread.is_alive():
                return self._tunnel_thread
            stop = threading.Event()
            thread = threading.Thread(
                target=self.run_tunnel,
                args=(stop,),
                kwargs={"poll_wait": poll_wait},
                name="offgrid-tunnel-hub",
                daemon=True,
            )
            self._stop_event = stop
            self._tunnel_thread = thread
            self._set_tunnel("starting", "")
        thread.start()
        return thread

    def stop_tunnel(self, timeout: float = 5.0) -> None:
        with self._tunnel_lock:
            stop = self._stop_event
            thread = self._tunnel_thread
        if stop is not None:
            stop.set()
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._tunnel_lock:
            self._stop_event = None
            self._tunnel_thread = None
            if self._tunnel_state not in ("down", "paused_budget"):
                self._tunnel_state = "stopped"


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------
def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "setup", "alert", "video", "flush", "serve-tunnel"],
        help="action to run (default: status)",
    )
    parser.add_argument(
        "value", nargs="?", default="", help="alert title, or the path of a video file"
    )
    parser.add_argument("--text", default="", help="alert text (tiny text by default)")
    parser.add_argument(
        "--level", default="notice", choices=list(ALERT_LEVELS), help="alert level"
    )
    parser.add_argument("--relay-url", default=None, help="relay base URL (https off loopback)")
    parser.add_argument("--channel", default=None, help="tunnel channel name")
    parser.add_argument(
        "--local-base-url", default=None, help="private local hub address to forward to"
    )
    parser.add_argument(
        "--lan-endpoint", default=None, help="private LAN alert endpoint tried first"
    )
    parser.add_argument(
        "--allowed-path",
        action="append",
        default=None,
        help="path prefix allowed through the tunnel; may be repeated",
    )
    parser.add_argument("--plan", choices=list(PLANS), default=None, help="data plan")
    parser.add_argument("--daily-bytes", type=int, default=None, help="hard daily byte limit")
    parser.add_argument("--monthly-bytes", type=int, default=None, help="hard monthly byte limit")
    parser.add_argument("--name", default="", help="video name")
    parser.add_argument(
        "--explicit", action="store_true", help="confirm that you ask for this video chunk now"
    )
    parser.add_argument(
        "--poll-wait", type=float, default=DEFAULT_POLL_WAIT, help="tunnel long-poll wait in seconds"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def _print_snapshot(data: Mapping[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(data, indent=2, sort_keys=True))
        return
    print("Remote access: " + ("set up" if data["relay_configured"] else "not set up"))
    tunnel = data["tunnel"]
    print(
        f"Tunnel: {tunnel['state']} ({tunnel['mode']}, {tunnel['inbound_ports']} inbound ports)"
    )
    if tunnel.get("last_error"):
        print(f"  Last tunnel problem: {tunnel['last_error']}")
    budget = data["budget"]
    print(
        f"Data plan: {budget['plan']} - used {budget['day_used_bytes']} of "
        f"{budget['daily_limit_bytes']} bytes today, {budget['month_used_bytes']} of "
        f"{budget['monthly_limit_bytes']} this month"
    )
    if budget["blocked_count"]:
        print(f"  Blocked over budget: {budget['blocked_count']}")
    alerts = data["alerts"]
    print(
        f"Alerts: tiny text, up to {alerts['wire_limit_bytes']} bytes; "
        f"{alerts['pending_local']} waiting in the local outbox"
    )
    print("Video: explicit request only; never enters the alert queue")
    mesh = data["fallback"]["meshtastic"]
    if mesh.get("ready"):
        print("Meshtastic fallback: ready")
    else:
        print("Meshtastic fallback: not ready - " + str(mesh.get("reason") or ""))


def handle_cli(args: Any) -> int:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser()
    access = RemoteAccess(root)
    action = str(getattr(args, "action", "status") or "status")
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "status":
            _print_snapshot(access.snapshot(), as_json=as_json)
        elif action == "setup":
            options: Dict[str, Any] = {}
            relay_url = getattr(args, "relay_url", None)
            channel = getattr(args, "channel", None)
            local_base = getattr(args, "local_base_url", None)
            lan_endpoint = getattr(args, "lan_endpoint", None)
            allowed = getattr(args, "allowed_path", None)
            if relay_url is not None:
                options["relay_url"] = relay_url
            if channel is not None:
                options["channel"] = channel
            if local_base is not None:
                options["local_base_url"] = local_base
            if lan_endpoint is not None:
                options["lan_endpoint"] = lan_endpoint
            if allowed is not None:
                options["allowed_paths"] = list(allowed)
            if getattr(args, "plan", None) is not None:
                options["plan"] = args.plan
            if getattr(args, "daily_bytes", None) is not None:
                options["daily_bytes"] = args.daily_bytes
            if getattr(args, "monthly_bytes", None) is not None:
                options["monthly_bytes"] = args.monthly_bytes
            snapshot = access.configure(**options)
            info = access.setup_info()
            if as_json:
                print(json.dumps({"snapshot": snapshot, "setup": info}, indent=2, sort_keys=True))
            else:
                _print_snapshot(snapshot)
                if info["relay_url"]:
                    print(f"Relay: {info['relay_url']}")
                if info["channel"]:
                    print(f"Channel: {info['channel']}")
                    print(f"Hub token: {info['hub_token']}")
                    print(f"Phone token: {info['client_token']}")
                    print("Keep these tokens private; put them on the phone by hand.")
                print("Allowed tunnel paths: " + ", ".join(info["allowed_paths"]))
        elif action == "alert":
            data = access.send_alert(
                getattr(args, "value", ""),
                getattr(args, "text", ""),
                getattr(args, "level", "notice"),
            )
            if as_json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                print(data["message"])
                print(f"Path: {data['path']}")
                if data.get("truncated"):
                    print("The text was trimmed to keep the alert tiny.")
        elif action == "video":
            location = str(getattr(args, "value", "") or "").strip()
            if not location:
                raise RemoteAccessError("Give the path of a video file to send.")
            path = Path(location).expanduser()
            if not path.is_file():
                raise RemoteAccessError(f"Video file not found: {location}")
            if path.stat().st_size > MAX_VIDEO_CHUNK_BYTES:
                raise PolicyError(
                    f"That video file is larger than the {MAX_VIDEO_CHUNK_BYTES}-byte chunk limit."
                )
            data = access.send_video(
                path.read_bytes(),
                name=getattr(args, "name", "") or path.name,
                explicit=bool(getattr(args, "explicit", False)),
            )
            if as_json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                print(data["message"])
                print(f"Bytes sent: {data['bytes']}; charged: {data['charged_bytes']}")
        elif action == "flush":
            data = access.flush_pending_alerts()
            if as_json:
                print(json.dumps(data, indent=2, sort_keys=True))
            else:
                print(
                    f"Sent over LAN: {data['sent_lan']}; over tunnel: {data['sent_tunnel']}; "
                    f"still waiting: {data['remaining']}"
                )
        elif action == "serve-tunnel":
            stop = threading.Event()
            print("Serving the outbound tunnel. Press Ctrl-C to stop.")
            try:
                access.run_tunnel(stop, poll_wait=float(getattr(args, "poll_wait", DEFAULT_POLL_WAIT)))
            except KeyboardInterrupt:
                stop.set()
            snapshot = access.snapshot()
            print("Tunnel: " + snapshot["tunnel"]["state"])
            if snapshot["tunnel"].get("last_error"):
                print(snapshot["tunnel"]["last_error"])
        else:
            print("Unknown remote action.")
            return 2
    except RemoteAccessError as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"Remote access: {exc}")
        return 1
    return 0


__all__ = [
    "ALERT_LEVELS",
    "ALERT_WIRE_NOTE",
    "BudgetExceeded",
    "DataBudget",
    "HARD_MAX_DAILY_BYTES",
    "HARD_MAX_MONTHLY_BYTES",
    "MAX_ALERT_BYTES",
    "MAX_ALERT_TEXT",
    "MAX_ALERT_TITLE",
    "MAX_REQUEST_BYTES",
    "MAX_RESPONSE_BYTES",
    "MAX_VIDEO_CHUNK_BYTES",
    "PLAN_LIMITS",
    "PLANS",
    "PolicyError",
    "RemoteAccess",
    "RemoteAccessError",
    "TunnelClient",
    "TunnelError",
    "TunnelRelay",
    "validate_relay_url",
]
