"""Runtime immunity for OffGrid's local HTTP surfaces.

The file scanner in :mod:`offgrid.audit` looks at the workspace.  This module
watches the doors: Studio, phone access, fleet, sync and first-run setup all
report request metadata here.  It keeps a small, private evidence log, builds
repeat-offender profiles, raises alerts, and contains hostile clients with
escalating application-layer blocks.

This is deliberately defensive.  It does not scan the internet, does not
retaliate, and does not try to reach an attacker's machine.  A block is a
local ``429`` response plus an expiry time; the owner can remove it with
``offgrid security sentinel --unblock IP``.

Privacy choices:

* never store Authorization, Cookie, Set-Cookie, request bodies or query values;
* strip query strings and fragments from stored paths and referrers;
* keep the raw source address only for active defence and short-lived history;
* keep a salted fingerprint for correlating repeat clients without publishing
  the salt;
* cap both the event log and the offender table.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from . import private

EVENT_FILE = "events.jsonl"
ALERT_FILE = "alerts.jsonl"
OFFENDER_FILE = "offenders.json"
SALT_FILE = "salt"

MAX_EVENT_MEMORY = 1000
MAX_EVENT_FILE = 5000
MAX_ALERT_MEMORY = 200
MAX_ALERT_FILE = 1000
MAX_OFFENDERS = 500
PROFILE_RETENTION = 90 * 24 * 60 * 60

RATE_WINDOW = 60.0
RATE_ALERT = 90
RATE_BLOCK = 180
AUTH_WINDOW = 300.0
AUTH_ALERT = 4
AUTH_BLOCK = 8
PROBE_WINDOW = 600.0
PROBE_ALERT = 2
PROBE_BLOCK = 4
BLOCK_LADDER = (300, 900, 3600, 21600, 86400, 604800)

PROBE_PATTERNS = re.compile(
    r"(?:^|/)\.\.(?:/|$)"
    r"|%2e%2e"
    r"|(?:^|/)\.env(?:$|/)"
    r"|(?:^|/)\.git(?:$|/)"
    r"|(?:^|/)(?:wp-admin|wp-login|xmlrpc\.php|phpmyadmin|adminer)(?:$|/)"
    r"|(?:^|/)(?:etc/passwd|proc/self|server-status|cgi-bin)(?:$|/)"
    r"|(?:^|/)actuator(?:$|/)"
    r"|shell\.php"
    r"|union\s+select"
    r"|<script"
    r"|%00",
    re.IGNORECASE,
)

SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _severity_max(*values: str) -> str:
    best = "info"
    for value in values:
        if SEVERITY_ORDER.get(value, 0) > SEVERITY_ORDER[best]:
            best = value
    return best


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def _clip(value: Any, limit: int) -> str:
    text = str(value or "")
    text = "".join(ch if ch == "\t" or 32 <= ord(ch) < 127 else "?" for ch in text)
    return text[:limit]


def normalize_source(value: Any) -> str:
    """Return a plain IP address without a port or IPv6 scope suffix."""
    text = str(value or "").split("%", 1)[0].strip()
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return "unknown"
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return str(address)


def is_loopback(source: str) -> bool:
    try:
        return ipaddress.ip_address(source).is_loopback
    except ValueError:
        return False


def is_blockable(source: str) -> bool:
    return source not in ("", "unknown") and not is_loopback(source)


def _strip_url(value: Any, limit: int = 300) -> str:
    """Keep a URL's origin and path, but drop userinfo, query and fragment.

    Origin and Referer are attacker-controlled.  A URL such as
    ``http://user:password@host/path`` must never put that password in the
    private evidence log.
    """
    raw = _clip(value, limit * 2)
    if not raw:
        return ""
    # Drop userinfo even if urlsplit rejects the rest of the authority.
    raw = re.sub(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^/\s@]+@", r"\1", raw)
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return _clip(raw.split("?", 1)[0].split("#", 1)[0], limit)
    path = parsed.path or ""
    host = parsed.hostname or ""
    if host:
        try:
            port = parsed.port
        except ValueError:
            port = None
        netloc = f"[{host}]" if ":" in host else host
        if port is not None:
            netloc += f":{port}"
        result = f"{parsed.scheme}://{netloc}{path}"
    else:
        result = path
    return _clip(result, limit)


def _safe_header(handler: Any, name: str, limit: int = 300) -> str:
    headers = getattr(handler, "headers", None)
    if headers is None:
        return ""
    try:
        return _clip(headers.get(name, ""), limit)
    except Exception:
        return ""


def _strip_host(value: Any, limit: int = 255) -> str:
    """Keep a Host spelling but never its optional userinfo."""
    raw = _clip(value, limit)
    if "@" in raw:
        raw = raw.rsplit("@", 1)[1]
    return raw


def _request_path(handler: Any) -> str:
    raw = str(getattr(handler, "path", "/") or "/")
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return _clip(raw.split("?", 1)[0], 500)
    return _clip(parsed.path or "/", 500)


def probe_path(raw_path: str) -> bool:
    """True when a path looks like vulnerability scanning rather than app use."""
    try:
        decoded = urllib.parse.unquote(urllib.parse.unquote(raw_path or ""))
    except Exception:
        decoded = raw_path or ""
    if "\x00" in decoded:
        return True
    return bool(PROBE_PATTERNS.search(decoded))


def origin_mismatch(origin: str, host: str) -> bool:
    if not origin or not host:
        return False
    if origin.strip().lower() == "null":
        return True
    try:
        parsed = urllib.parse.urlsplit(origin)
        origin_host = parsed.netloc.lower()
    except ValueError:
        return True
    return bool(origin_host) and origin_host != host.lower()


@dataclass
class RequestInfo:
    service: str
    source: str
    method: str
    path: str
    host: str = ""
    origin: str = ""
    referer: str = ""
    user_agent: str = ""
    content_length: int = 0
    probe: bool = False
    blocked: bool = False
    fingerprint: str = ""
    received: float = field(default_factory=time.time)

    @classmethod
    def from_handler(cls, handler: Any, service: str) -> "RequestInfo":
        source = normalize_source(
            (getattr(handler, "client_address", ("", 0)) or ("", 0))[0]
        )
        raw_path = str(getattr(handler, "path", "/") or "/")[:4000]
        try:
            length = int(_safe_header(handler, "Content-Length", 32) or 0)
        except (TypeError, ValueError):
            length = 0
        return cls(
            service=_clip(service or "unknown", 40),
            source=source,
            method=_clip(getattr(handler, "command", "") or "GET", 16).upper(),
            path=_request_path(handler),
            host=_strip_host(_safe_header(handler, "Host", 255), 255),
            origin=_strip_url(_safe_header(handler, "Origin", 255), 255),
            referer=_strip_url(_safe_header(handler, "Referer", 500), 300),
            user_agent=_safe_header(handler, "User-Agent", 300),
            content_length=max(0, length),
            probe=probe_path(raw_path),
            received=time.time(),
        )

    def event(self, now: float, status: int, reasons: List[str], severity: str, action: str) -> Dict[str, Any]:
        return {
            "ts": _iso(now),
            "epoch": round(now, 3),
            "service": self.service,
            "source": self.source,
            "method": self.method,
            "path": self.path,
            "status": int(status),
            "severity": severity,
            "reasons": list(reasons),
            "action": action,
            "host": self.host,
            "origin": self.origin,
            "referer": self.referer,
            "user_agent": self.user_agent,
            "content_length": self.content_length,
            "fingerprint": self.fingerprint,
        }


@dataclass
class Decision:
    allowed: bool
    status: int = 200
    retry_after: int = 0
    reason: str = ""


def classify(info: RequestInfo, status: int) -> Tuple[List[str], str]:
    """Map one response to evidence labels and a severity."""
    reasons: List[str] = []
    severity = "info"
    if info.blocked:
        return ["blocked"], "high"
    if info.probe:
        reasons.append("probe")
        severity = "high"
    if origin_mismatch(info.origin, info.host):
        reasons.append("cross_origin")
        severity = _severity_max(severity, "high")
    if info.method in ("TRACE", "TRACK", "CONNECT", "PROPFIND", "PUT", "DELETE", "PATCH"):
        reasons.append("unusual_method")
        severity = _severity_max(severity, "medium")
    if info.content_length > 2_000_000:
        reasons.append("oversized_request")
        severity = _severity_max(severity, "medium")
    if status == 401:
        reasons.append("auth_failure")
        severity = _severity_max(severity, "high")
    elif status == 403:
        reasons.append("forbidden")
        severity = _severity_max(severity, "medium")
    elif status == 429:
        reasons.append("rate_limited")
        severity = _severity_max(severity, "medium")
    elif status in (400, 413, 414, 431):
        reasons.append("malformed_request")
        severity = _severity_max(severity, "medium")
    elif status >= 500:
        reasons.append("server_error")
        severity = _severity_max(severity, "low")
    elif status == 404 and not info.probe:
        severity = _severity_max(severity, "low")
    if not reasons:
        reasons.append("normal" if status < 400 else "error")
    return reasons, severity


class Sentinel:
    """Per-workspace immune system with private, bounded evidence storage."""

    def __init__(
        self,
        state_dir: Optional[Path] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.state_dir = Path(state_dir).expanduser() if state_dir is not None else None
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._events: Deque[Dict[str, Any]] = deque(maxlen=MAX_EVENT_MEMORY)
        self._alerts: Deque[Dict[str, Any]] = deque(maxlen=MAX_ALERT_MEMORY)
        self._offenders: Dict[str, Dict[str, Any]] = {}
        self._offenders_mtime = 0
        self._offenders_size = 0
        self._offenders_generation = 0
        self._event_count = 0
        self._alert_count = 0
        self._salt = ""
        self._rate: Dict[Tuple[str, str], Deque[float]] = {}
        self._auth: Dict[Tuple[str, str], Deque[float]] = {}
        self._probes: Dict[Tuple[str, str], Deque[float]] = {}
        self._last_alert: Dict[Tuple[str, str, str], float] = {}
        self._load()

    # -- persistence -----------------------------------------------------
    def _path(self, name: str) -> Optional[Path]:
        return self.state_dir / name if self.state_dir is not None else None

    def _ensure_state(self) -> None:
        if self.state_dir is None:
            return
        private.ensure_private_dir(self.state_dir)

    def _load(self) -> None:
        if self.state_dir is None:
            self._salt = secrets.token_hex(32)
            return
        self._ensure_state()
        salt_path = self._path(SALT_FILE)
        assert salt_path is not None
        try:
            if salt_path.is_file():
                self._salt = salt_path.read_text(encoding="utf-8").strip()
                private.harden_file(salt_path)
            else:
                self._salt = secrets.token_hex(32)
                private.write_private_text(salt_path, self._salt + "\n")
        except OSError:
            self._salt = secrets.token_hex(32)
        event_path = self._path(EVENT_FILE)
        assert event_path is not None
        self._event_count = self._load_jsonl(event_path, self._events)
        alert_path = self._path(ALERT_FILE)
        assert alert_path is not None
        self._alert_count = self._load_jsonl(alert_path, self._alerts)
        offender_path = self._path(OFFENDER_FILE)
        assert offender_path is not None
        try:
            if offender_path.is_file():
                raw = json.loads(offender_path.read_text(encoding="utf-8"))
                items = raw.get("offenders") if isinstance(raw, dict) else None
                if isinstance(items, dict):
                    self._offenders = {
                        str(key): dict(value)
                        for key, value in items.items()
                        if isinstance(value, dict)
                    }
                self._offenders_generation = (
                    _as_int(raw.get("generation")) if isinstance(raw, dict) else 0
                )
                stat = offender_path.stat()
                self._offenders_mtime = stat.st_mtime_ns
                self._offenders_size = stat.st_size
                private.harden_file(offender_path)
        except (OSError, ValueError):
            self._offenders = {}
        with self._lock:
            self._prune_locked(float(self._clock()))

    @staticmethod
    def _load_jsonl(path: Path, target: Deque[Dict[str, Any]]) -> int:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return 0
        total = len(lines)
        for line in lines[-target.maxlen or 0 :]:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                target.append(item)
        return total

    def _append_jsonl(self, path: Optional[Path], item: Dict[str, Any]) -> None:
        if path is None:
            return
        try:
            private.append_private_text(
                path, json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n"
            )
        except OSError as exc:
            print(f"[OffGrid immune] could not write evidence: {exc}", file=sys.stderr)

    def _compact_jsonl(self, path: Optional[Path], limit: int) -> int:
        if path is None:
            return 0
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return 0
        kept = lines[-limit:]
        if len(lines) == len(kept):
            return len(lines)
        try:
            private.write_private_text(path, "\n".join(kept) + ("\n" if kept else ""))
        except OSError:
            return len(lines)
        return len(kept)

    def _refresh_offenders_locked(self) -> None:
        """Pick up blocks written by another OffGrid process."""
        path = self._path(OFFENDER_FILE)
        if path is None:
            return
        try:
            stat = path.stat()
            mtime = stat.st_mtime_ns
            size = stat.st_size
        except OSError:
            return
        if mtime <= self._offenders_mtime and size == self._offenders_size:
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            items = raw.get("offenders") if isinstance(raw, dict) else None
        except (OSError, ValueError):
            self._offenders_mtime = mtime
            self._offenders_size = size
            return
        if not isinstance(items, dict):
            self._offenders_mtime = mtime
            self._offenders_size = size
            return
        generation = _as_int(raw.get("generation")) if isinstance(raw, dict) else 0
        if generation and generation < self._offenders_generation:
            self._offenders_mtime = mtime
            self._offenders_size = size
            return
        for source, remote in items.items():
            if not isinstance(remote, dict):
                continue
            source = str(source)
            local = self._offenders.get(source)
            if local is None:
                self._offenders[source] = dict(remote)
                continue
            # The on-disk block is the shared authority, so an unblock from
            # another process takes effect here too.
            local["blocked_until"] = _as_float(remote.get("blocked_until"))
            local["block_seconds"] = _as_int(remote.get("block_seconds"))
            for key in (
                "events",
                "suspicious",
                "auth_failures",
                "probes",
                "forbidden",
                "rate_limited",
                "blocks",
                "risk",
            ):
                local[key] = max(_as_int(local.get(key)), _as_int(remote.get(key)))
            local_epoch = _as_float(local.get("last_seen_epoch"))
            remote_epoch = _as_float(remote.get("last_seen_epoch"))
            local["last_seen_epoch"] = max(local_epoch, remote_epoch)
            if remote_epoch > local_epoch:
                local["last_seen"] = remote.get("last_seen", local.get("last_seen", ""))
            for key in ("services", "user_agents", "paths", "fingerprints"):
                current = local.get(key)
                if not isinstance(current, list):
                    current = []
                incoming = remote.get(key)
                if isinstance(incoming, list):
                    for value in incoming:
                        if value and value not in current:
                            current.append(value)
                local[key] = current[:5]
            if SEVERITY_ORDER.get(str(remote.get("severity") or "info"), 0) > SEVERITY_ORDER.get(
                str(local.get("severity") or "info"), 0
            ):
                local["severity"] = remote.get("severity")
        self._offenders_mtime = mtime
        self._offenders_size = size
        self._offenders_generation = max(self._offenders_generation, generation)

    def _flush_offenders_locked(self) -> None:
        path = self._path(OFFENDER_FILE)
        if path is None:
            return
        self._offenders_generation += 1
        payload = {
            "version": 1,
            "generation": self._offenders_generation,
            "updated": _iso(float(self._clock())),
            "offenders": self._offenders,
        }
        try:
            private.write_private_text(
                path, json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
            )
            try:
                # Windows file timestamps come from a coarse system clock, so
                # two fast writes can share an mtime.  Keep the shared file's
                # mtime strictly forward so other processes see the change.
                current = max(self._offenders_mtime, path.stat().st_mtime_ns)
                stamp = max(time.time_ns(), current + 1_000_000)
                os.utime(path, ns=(stamp, stamp))
            except OSError:
                pass
            stat = path.stat()
            self._offenders_mtime = stat.st_mtime_ns
            self._offenders_size = stat.st_size
        except OSError as exc:
            print(f"[OffGrid immune] could not write offenders: {exc}", file=sys.stderr)

    # -- detection -------------------------------------------------------
    def _fingerprint(self, info: RequestInfo) -> str:
        material = f"{self._salt}\x00{info.source}\x00{info.user_agent}".encode(
            "utf-8", errors="replace"
        )
        return hashlib.sha256(material).hexdigest()[:16]

    def _profile_locked(self, source: str) -> Dict[str, Any]:
        now = float(self._clock())
        profile = self._offenders.get(source)
        if profile is None:
            profile = {
                "source": source,
                "first_seen": _iso(now),
                "last_seen": _iso(now),
                "last_seen_epoch": now,
                "events": 0,
                "suspicious": 0,
                "auth_failures": 0,
                "probes": 0,
                "forbidden": 0,
                "rate_limited": 0,
                "blocks": 0,
                "blocked_until": 0.0,
                "block_seconds": 0,
                "last_reason": "",
                "severity": "info",
                "services": [],
                "user_agents": [],
                "paths": [],
                "fingerprints": [],
            }
            self._offenders[source] = profile
        return profile

    @staticmethod
    def _remember(values: List[Any], value: Any, limit: int = 5) -> None:
        if not value:
            return
        text = str(value)
        if text in values:
            values.remove(text)
        values.insert(0, text)
        del values[limit:]

    def _update_profile_locked(
        self, info: RequestInfo, reasons: List[str], severity: str
    ) -> Dict[str, Any]:
        profile = self._profile_locked(info.source)
        now = float(self._clock())
        profile["last_seen"] = _iso(now)
        profile["last_seen_epoch"] = now
        profile["events"] = _as_int(profile.get("events")) + 1
        suspicious = [reason for reason in reasons if reason not in ("normal", "error")]
        if suspicious:
            profile["suspicious"] = _as_int(profile.get("suspicious")) + 1
        if "auth_failure" in reasons:
            profile["auth_failures"] = _as_int(profile.get("auth_failures")) + 1
        if "probe" in reasons:
            profile["probes"] = _as_int(profile.get("probes")) + 1
        if "forbidden" in reasons:
            profile["forbidden"] = _as_int(profile.get("forbidden")) + 1
        if "rate_limited" in reasons:
            profile["rate_limited"] = _as_int(profile.get("rate_limited")) + 1
        profile["last_reason"] = suspicious[0] if suspicious else "normal"
        profile["severity"] = _severity_max(
            str(profile.get("severity") or "info"), severity
        )
        for key in ("services", "user_agents", "paths", "fingerprints"):
            if not isinstance(profile.get(key), list):
                profile[key] = []
        self._remember(profile.setdefault("services", []), info.service)
        self._remember(profile.setdefault("user_agents", []), info.user_agent, 3)
        self._remember(profile.setdefault("paths", []), info.path, 5)
        self._remember(profile.setdefault("fingerprints", []), info.fingerprint, 3)
        risk = (
            _as_int(profile.get("auth_failures")) * 8
            + _as_int(profile.get("probes")) * 20
            + _as_int(profile.get("forbidden")) * 5
            + _as_int(profile.get("rate_limited")) * 3
            + _as_int(profile.get("blocks")) * 25
            + _as_int(profile.get("suspicious"))
        )
        profile["risk"] = min(100, risk)
        return profile

    def _blocked_until_locked(self, source: str) -> float:
        profile = self._offenders.get(source)
        if not profile:
            return 0.0
        until = _as_float(profile.get("blocked_until"))
        if until <= float(self._clock()):
            if until:
                profile["blocked_until"] = 0.0
                profile["block_seconds"] = 0
            return 0.0
        return until

    def _alert_locked(
        self,
        source: str,
        service: str,
        reason: str,
        severity: str,
        action: str,
        *,
        status: int = 0,
        path: str = "",
        seconds: int = 0,
    ) -> None:
        now = float(self._clock())
        key = (source, reason, action)
        previous = self._last_alert.get(key, 0.0)
        if action != "block" and now - previous < 30:
            return
        self._last_alert[key] = now
        alert = {
            "ts": _iso(now),
            "epoch": round(now, 3),
            "source": source,
            "service": service,
            "reason": reason,
            "severity": severity,
            "action": action,
            "status": int(status),
            "path": path,
            "block_seconds": int(seconds),
        }
        self._alerts.append(alert)
        self._alert_count += 1
        self._append_jsonl(self._path(ALERT_FILE), alert)
        if self._alert_count > MAX_ALERT_FILE + 200:
            self._alert_count = self._compact_jsonl(self._path(ALERT_FILE), MAX_ALERT_FILE)
        if severity in ("high", "critical"):
            print(
                f"[OffGrid immune] {severity}: {reason} from {source} "
                f"on {service} ({action})",
                file=sys.stderr,
                flush=True,
            )

    def _apply_block_locked(
        self,
        source: str,
        service: str,
        seconds: int,
        reason: str,
        severity: str = "high",
        *,
        manual: bool = False,
    ) -> Dict[str, Any]:
        now = float(self._clock())
        profile = self._profile_locked(source)
        if manual:
            duration = max(1, int(seconds))
        else:
            prior = _as_int(profile.get("blocks"))
            rung = BLOCK_LADDER[min(prior, len(BLOCK_LADDER) - 1)]
            duration = max(int(seconds), rung)
        until = now + duration
        profile["blocks"] = _as_int(profile.get("blocks")) + 1
        profile["risk"] = min(
            100, max(_as_int(profile.get("risk")), _as_int(profile.get("blocks")) * 25)
        )
        profile["blocked_until"] = until
        profile["block_seconds"] = duration
        profile["last_reason"] = reason
        profile["severity"] = _severity_max(
            str(profile.get("severity") or "info"), severity
        )
        self._alert_locked(
            source,
            service,
            reason,
            severity,
            "block",
            seconds=duration,
        )
        self._flush_offenders_locked()
        return {
            "source": source,
            "service": service,
            "reason": reason,
            "seconds": duration,
            "until": _iso(until),
            "until_epoch": until,
        }

    def _prune_windows_locked(self, now: float) -> None:
        for table, cutoff in (
            (self._rate, now - RATE_WINDOW),
            (self._auth, now - AUTH_WINDOW),
            (self._probes, now - PROBE_WINDOW),
        ):
            if len(table) <= 2000:
                continue
            for key, values in list(table.items()):
                if not values or values[-1] < cutoff:
                    table.pop(key, None)
        if len(self._last_alert) > 2000:
            cutoff = now - 300
            for key, stamp in list(self._last_alert.items()):
                if stamp < cutoff:
                    self._last_alert.pop(key, None)

    def _prune_locked(self, now: float) -> None:
        self._prune_windows_locked(now)
        cutoff = now - PROFILE_RETENTION
        for source, profile in list(self._offenders.items()):
            until = self._blocked_until_locked(source)
            last = _as_float(profile.get("last_seen_epoch"))
            if not until and last < cutoff:
                self._offenders.pop(source, None)
        if len(self._offenders) > MAX_OFFENDERS:
            ranked = sorted(
                self._offenders.values(),
                key=lambda item: (
                    _as_float(item.get("blocked_until")) > now,
                    _as_int(item.get("risk")),
                    _as_float(item.get("last_seen_epoch")),
                ),
                reverse=True,
            )
            self._offenders = {
                str(item.get("source")): item for item in ranked[:MAX_OFFENDERS]
            }

    # -- request path ----------------------------------------------------
    def blocked(self, source: str) -> bool:
        with self._lock:
            self._refresh_offenders_locked()
            return self._blocked_until_locked(normalize_source(source)) > float(
                self._clock()
            )

    def block(
        self,
        source: str,
        seconds: int = 3600,
        reason: str = "manual block",
        service: str = "manual",
    ) -> Dict[str, Any]:
        normalized = normalize_source(source)
        if normalized == "unknown":
            raise ValueError("a valid IP address is required")
        with self._lock:
            self._refresh_offenders_locked()
            return self._apply_block_locked(
                normalized, service, max(1, int(seconds)), reason, "high", manual=True
            )

    def unblock(self, source: str) -> bool:
        normalized = normalize_source(source)
        with self._lock:
            self._refresh_offenders_locked()
            profile = self._offenders.get(normalized)
            if not profile:
                return False
            was_blocked = self._blocked_until_locked(normalized) > 0
            profile["blocked_until"] = 0.0
            profile["block_seconds"] = 0
            self._flush_offenders_locked()
            return was_blocked

    def gate(self, handler: Any, service: str) -> bool:
        """Inspect a parsed request and optionally stop it before dispatch."""
        info = RequestInfo.from_handler(handler, service)
        info.fingerprint = self._fingerprint(info)
        handler._immune_recorded = False  # type: ignore[attr-defined]
        now = float(self._clock())
        with self._lock:
            self._refresh_offenders_locked()
            until = self._blocked_until_locked(info.source)
            if until > now:
                info.blocked = True
                handler._immune_info = info  # type: ignore[attr-defined]
                self._deny(handler, max(1, math.ceil(until - now)))
                return False
            key = (info.source, info.service)
            window = self._rate.setdefault(key, deque())
            window.append(now)
            self._prune_windows_locked(now)
            cutoff = now - RATE_WINDOW
            while window and window[0] < cutoff:
                window.popleft()
            if len(window) == RATE_ALERT:
                self._alert_locked(
                    info.source,
                    info.service,
                    "request_rate",
                    "medium",
                    "throttle",
                    path=info.path,
                )
            if len(window) >= RATE_BLOCK and is_blockable(info.source):
                self._apply_block_locked(
                    info.source,
                    info.service,
                    300,
                    "request_rate",
                    "high",
                )
                info.blocked = True
                handler._immune_info = info  # type: ignore[attr-defined]
                self._deny(handler, 300)
                return False
            handler._immune_info = info  # type: ignore[attr-defined]
            return True

    @staticmethod
    def _deny(handler: Any, retry_after: int) -> None:
        wait = max(1, int(retry_after))
        if wait >= 120:
            minutes = max(1, math.ceil(wait / 60))
            wait_text = f"{minutes} minutes"
        else:
            wait_text = f"{wait} seconds"
        body = (
            "This device sent too many requests or failed sign-ins. "
            f"Access is blocked for {wait_text}. Wait, then try again.\n"
        ).encode("utf-8")
        try:
            handler.send_response(429)
            handler.send_header("Content-Type", "text/plain; charset=utf-8")
            handler.send_header("Retry-After", str(wait))
            handler.send_header("Content-Length", str(len(body)))
            handler.send_header("Connection", "close")
            handler.end_headers()
            handler.wfile.write(body)
        except OSError:
            pass
        handler.close_connection = True  # type: ignore[attr-defined]

    def observe(self, info: RequestInfo, status: int) -> Dict[str, Any]:
        """Record a completed response and apply any warranted containment."""
        with self._lock:
            self._refresh_offenders_locked()
            now = float(self._clock())
            if not info.probe and probe_path(info.path):
                info.probe = True
            reasons, severity = classify(info, status)
            action = "blocked" if info.blocked else "observed"
            blocked_now = False
            if not info.blocked:
                key = (info.source, info.service)
                if status in (401, 403) and not (
                    status == 403 and "cross_origin" in reasons
                ):
                    failures = self._auth.setdefault(key, deque())
                    failures.append(now)
                    self._prune_windows_locked(now)
                    cutoff = now - AUTH_WINDOW
                    while failures and failures[0] < cutoff:
                        failures.popleft()
                    count = len(failures)
                    if count >= AUTH_ALERT:
                        self._alert_locked(
                            info.source,
                            info.service,
                            "authentication_failures",
                            "high" if count >= AUTH_BLOCK else "medium",
                            "alert",
                            status=status,
                            path=info.path,
                        )
                    if count >= AUTH_BLOCK and is_blockable(info.source):
                        self._apply_block_locked(
                            info.source,
                            info.service,
                            900,
                            "authentication_failures",
                            "high",
                        )
                        action = "block"
                        blocked_now = True
                if "probe" in reasons:
                    probes = self._probes.setdefault(key, deque())
                    probes.append(now)
                    self._prune_windows_locked(now)
                    cutoff = now - PROBE_WINDOW
                    while probes and probes[0] < cutoff:
                        probes.popleft()
                    count = len(probes)
                    if count >= PROBE_ALERT:
                        self._alert_locked(
                            info.source,
                            info.service,
                            "vulnerability_probe",
                            "high" if count >= PROBE_BLOCK else "medium",
                            "alert",
                            status=status,
                            path=info.path,
                        )
                    if count >= PROBE_BLOCK and is_blockable(info.source):
                        self._apply_block_locked(
                            info.source,
                            info.service,
                            3600,
                            "vulnerability_probe",
                            "high",
                        )
                        action = "block"
                        blocked_now = True
            self._update_profile_locked(info, reasons, severity)
            event = info.event(now, status, reasons, severity, action)
            self._events.append(event)
            self._event_count += 1
            self._append_jsonl(self._path(EVENT_FILE), event)
            if self._event_count > MAX_EVENT_FILE + 500:
                self._event_count = self._compact_jsonl(
                    self._path(EVENT_FILE), MAX_EVENT_FILE
                )
            if (
                severity in ("high", "critical")
                or action == "block"
                or blocked_now
            ):
                self._alert_locked(
                    info.source,
                    info.service,
                    reasons[0],
                    severity,
                    action,
                    status=status,
                    path=info.path,
                )
            suspicious = int(
                self._offenders.get(info.source, {}).get("suspicious") or 0
            )
            if (suspicious and suspicious % 5 == 0) or action == "block":
                self._flush_offenders_locked()
            return event

    def respond(self, handler: Any, status: int) -> None:
        info = getattr(handler, "_immune_info", None)
        if info is None or getattr(handler, "_immune_recorded", False):
            return
        handler._immune_recorded = True  # type: ignore[attr-defined]
        self.observe(info, int(status))

    # -- reporting -------------------------------------------------------
    @staticmethod
    def _read_jsonl_file(path: Optional[Path], limit: int) -> List[Dict[str, Any]]:
        if path is None:
            return []
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        items: List[Dict[str, Any]] = []
        for line in lines[-limit:]:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                items.append(item)
        return items

    def export_report(self) -> Dict[str, Any]:
        """Return the full retained evidence set for a private export."""
        with self._lock:
            self._refresh_offenders_locked()
            now = float(self._clock())
            self._prune_locked(now)
            events = self._read_jsonl_file(self._path(EVENT_FILE), MAX_EVENT_FILE)
            alerts = self._read_jsonl_file(self._path(ALERT_FILE), MAX_ALERT_FILE)
            active = []
            for source, profile in self._offenders.items():
                until = self._blocked_until_locked(source)
                if until > now:
                    active.append(
                        {
                            "source": source,
                            "blocked_until": _iso(until),
                            "retry_after": max(1, math.ceil(until - now)),
                            "reason": profile.get("last_reason", ""),
                            "blocks": _as_int(profile.get("blocks")),
                            "risk": _as_int(profile.get("risk")),
                        }
                    )
            active.sort(key=lambda item: item["retry_after"], reverse=True)
            return {
                "state_dir": str(self.state_dir) if self.state_dir else "",
                "generated": _iso(now),
                "events_recorded": self._event_count,
                "alerts_recorded": self._alert_count,
                "active_blocks": active,
                "offenders": [dict(item) for item in self._offenders.values()],
                "events": events,
                "alerts": alerts,
                "limits": {
                    "event_file": MAX_EVENT_FILE,
                    "alert_file": MAX_ALERT_FILE,
                    "offenders": MAX_OFFENDERS,
                    "profile_days": PROFILE_RETENTION // 86400,
                },
            }

    def snapshot(self, limit: int = 20) -> Dict[str, Any]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            self._refresh_offenders_locked()
            now = float(self._clock())
            self._prune_locked(now)
            active = []
            for source, profile in self._offenders.items():
                until = self._blocked_until_locked(source)
                if until > now:
                    active.append(
                        {
                            "source": source,
                            "blocked_until": _iso(until),
                            "retry_after": max(1, math.ceil(until - now)),
                            "reason": profile.get("last_reason", ""),
                            "blocks": _as_int(profile.get("blocks")),
                            "risk": _as_int(profile.get("risk")),
                        }
                    )
            active.sort(key=lambda item: item["retry_after"], reverse=True)
            offenders = sorted(
                self._offenders.values(),
                key=lambda item: (
                    _as_float(item.get("blocked_until")) > now,
                    _as_int(item.get("risk")),
                    _as_float(item.get("last_seen_epoch")),
                ),
                reverse=True,
            )[:limit]
            return {
                "state_dir": str(self.state_dir) if self.state_dir else "",
                "generated": _iso(now),
                "events_recorded": self._event_count,
                "alerts_recorded": self._alert_count,
                "active_blocks": active,
                "offenders": [dict(item) for item in offenders],
                "events": list(self._events)[-limit:],
                "alerts": list(self._alerts)[-limit:],
                "limits": {
                    "event_file": MAX_EVENT_FILE,
                    "alert_file": MAX_ALERT_FILE,
                    "offenders": MAX_OFFENDERS,
                    "profile_days": PROFILE_RETENTION // 86400,
                },
            }


def summary_for(workspace: Optional[Path]) -> str:
    """Read-only one-line status for `offgrid trust`; never creates state."""
    if workspace is None:
        return ""
    state = Path(workspace).expanduser() / ".offgrid" / "immune"
    if not state.is_dir():
        return ""
    now = time.time()
    active = 0
    try:
        raw = json.loads((state / OFFENDER_FILE).read_text(encoding="utf-8"))
        items = raw.get("offenders") if isinstance(raw, dict) else None
        if isinstance(items, dict):
            for item in items.values():
                if isinstance(item, dict) and _as_float(item.get("blocked_until")) > now:
                    active += 1
    except (OSError, ValueError):
        pass
    alerts = 0
    try:
        alerts = len(
            (state / ALERT_FILE).read_text(encoding="utf-8", errors="replace").splitlines()
        )
    except OSError:
        pass
    return (
        f"runtime defence {active} active block(s), {alerts} alert(s); "
        "offgrid security sentinel"
    )


_SENTINELS: Dict[str, Sentinel] = {}
_SENTINELS_LOCK = threading.Lock()


def sentinel_for(workspace: Optional[Path]) -> Sentinel:
    """Return the shared sentinel for a workspace (or an in-memory one)."""
    key = ""
    state_dir: Optional[Path] = None
    if workspace is not None:
        try:
            root = Path(workspace).expanduser().resolve()
        except OSError:
            root = Path(workspace).expanduser()
        key = str(root)
        state_dir = root / ".offgrid" / "immune"
    with _SENTINELS_LOCK:
        sentinel = _SENTINELS.get(key)
        if sentinel is None:
            try:
                sentinel = Sentinel(state_dir)
            except OSError:
                # A read-only or full workspace must not stop the server.  The
                # in-memory sentinel still detects and contains for this run.
                sentinel = Sentinel(None)
            _SENTINELS[key] = sentinel
        return sentinel


def protect(handler_cls: Any) -> Any:
    """Wrap a BaseHTTPRequestHandler class so every request feeds the sentinel.

    The sentinel is read from ``self.server.immune`` and the service name from
    ``self.server.immune_service``.  Servers without those attributes are left
    unchanged, which keeps tests and embedded use opt-in.
    """
    if getattr(handler_cls, "_immune_protected", False):
        return handler_cls
    original_parse = handler_cls.parse_request
    original_send = handler_cls.send_response

    def parse_request(self: Any) -> bool:
        self._immune_info = None
        self._immune_recorded = False
        if not original_parse(self):
            return False
        sentinel = getattr(self.server, "immune", None)
        if sentinel is None:
            return True
        return sentinel.gate(self, getattr(self.server, "immune_service", "unknown"))

    def send_response(self: Any, code: int, message: Optional[str] = None) -> None:
        result = original_send(self, code, message)
        sentinel = getattr(self.server, "immune", None)
        if sentinel is not None:
            sentinel.respond(self, code)
        return result

    handler_cls.parse_request = parse_request
    handler_cls.send_response = send_response
    handler_cls._immune_protected = True
    return handler_cls


def attach(server: Any, workspace: Optional[Path], service: str) -> Sentinel:
    """Attach the workspace sentinel to a ThreadingHTTPServer instance."""
    sentinel = sentinel_for(workspace)
    server.immune = sentinel
    server.immune_service = str(service)
    return sentinel
