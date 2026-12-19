"""Read-only flight telemetry for the OffGrid drone preflight.

This module only reads a small JSON snapshot from a private-LAN or loopback
HTTP(S) address.  It never sends commands, never uploads a mission, never arms
or takes off a vehicle, and never changes drone state by itself.  Redirects,
proxies, credentials in URLs, public addresses, oversized answers and invalid
field values are refused.

Expected snapshot
-----------------
The endpoint should answer one JSON object.  Flat fields are preferred::

    {
      "battery_percent": 78.5,
      "gps_satellites": 11,
      "link_ok": true,
      "link_quality": 86,
      "home_set": true,
      "lat": 40.015,
      "lon": -105.270,
      "altitude_m": 24.0,
      "heading": 135,
      "timestamp": "2026-12-18T12:00:00Z"
    }

A wrapper ``{"telemetry": {...}}`` and common nested or short aliases are
accepted (for example ``battery.percent``, ``gps.satellites``,
``link.quality``, ``home.set``, ``position.lat`` and ``attitude.heading``).
Unknown fields are ignored.  A local read-only bridge can translate MAVLink or
other radio data into this JSON shape; this module does not parse radio frames
or open a radio connection.

Only ``fetch_telemetry`` touches the network, and it sends one GET request.
All other helpers work on already-read data.
"""

from __future__ import annotations

import copy
import ipaddress
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .lan_http import is_lan_url, pinned_http_opener, resolve_lan_url

DEFAULT_TIMEOUT = 3.0
MIN_TIMEOUT = 0.05
MAX_TIMEOUT = 10.0
DEFAULT_MAX_BYTES = 64 * 1024
MIN_MAX_BYTES = 256
MAX_MAX_BYTES = 1024 * 1024
MAX_URL_CHARS = 500
MIN_GPS_SATELLITES = 0
MAX_GPS_SATELLITES = 40
MIN_ALTITUDE_M = 0.0
MAX_ALTITUDE_M = 1000.0
MAX_DISTANCE_M = 100000.0
MAX_TIMESTAMP = 4102444800.0  # 2100-01-01T00:00:00Z
MIN_LINK_QUALITY = 50.0

PREFLIGHT_FIELDS = ("battery_percent", "gps_satellites", "link_ok", "home_set")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_SECRET_RE = re.compile(
    r"(?i)(bearer\s+\S+|(?:token|password|passwd|secret|api[_-]?key|access[_-]?key)"
    r"\s*[:=]\s*\S+)"
)
_URL_USERINFO_RE = re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@")


class DroneTelemetryError(ValueError):
    """A read-only telemetry request or snapshot was refused."""


def _redact_text(value: Any, limit: int = 240) -> str:
    text = _CONTROL_RE.sub(" ", str(value or "")).strip()
    text = _URL_USERINFO_RE.sub(lambda m: m.group(1) + "[redacted]@", text)
    text = _SECRET_RE.sub("[redacted]", text)
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _safe_source(value: Any) -> str:
    """Return a short, secret-free label for a telemetry source."""
    text = _CONTROL_RE.sub("", str(value or "")).strip()
    if not text:
        return "local"
    try:
        parsed = urllib.parse.urlparse(text)
    except ValueError:
        return _redact_text(text, 200)
    if parsed.scheme in ("http", "https") and parsed.hostname:
        host = parsed.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        try:
            port = parsed.port
        except ValueError:
            port = None
        path = parsed.path if parsed.path.startswith("/") else "/" + parsed.path
        rebuilt = f"{parsed.scheme}://{host}"
        if port is not None:
            rebuilt += f":{port}"
        rebuilt += path
        return _redact_text(rebuilt, 300)
    return _redact_text(text, 200)


def validate_snapshot_url(value: Any) -> str:
    """Validate and return a private-LAN read-only telemetry URL.

    Credentials, query strings, fragments, public addresses and control
    characters are refused.  The error text never repeats the given URL, so a
    mistyped secret is not echoed into logs or reports.
    """
    if not isinstance(value, str):
        raise DroneTelemetryError("telemetry URL must be text")
    text = value.strip()
    if not text:
        raise DroneTelemetryError("telemetry URL is required")
    if len(text) > MAX_URL_CHARS:
        raise DroneTelemetryError("telemetry URL is too long")
    if _CONTROL_RE.search(text) or any(ch.isspace() for ch in text):
        raise DroneTelemetryError("telemetry URL must not contain spaces or control characters")
    try:
        parsed = urllib.parse.urlparse(text)
    except ValueError:
        raise DroneTelemetryError("telemetry URL is not valid") from None
    if parsed.scheme not in ("http", "https"):
        raise DroneTelemetryError("telemetry URL must use http:// or https://")
    if parsed.username or parsed.password:
        raise DroneTelemetryError("telemetry URL must not contain a username or password")
    if parsed.query or parsed.fragment:
        raise DroneTelemetryError("telemetry URL must not contain a query or fragment")
    host = parsed.hostname or ""
    if not host:
        raise DroneTelemetryError("telemetry URL needs a private LAN or loopback host")
    try:
        port = parsed.port
    except ValueError:
        raise DroneTelemetryError("telemetry URL has an invalid port") from None
    if port is not None and not (1 <= port <= 65535):
        raise DroneTelemetryError("telemetry URL has an invalid port")
    if host.lower() in ("0.0.0.0", "::", "[::]"):
        raise DroneTelemetryError("telemetry URL must be a private LAN or loopback address")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        mapped = getattr(address, "ipv4_mapped", None)
        if mapped is not None:
            address = mapped
        if address.is_unspecified or address.is_multicast:
            raise DroneTelemetryError("telemetry URL must be a private LAN or loopback address")
    if not is_lan_url(text):
        raise DroneTelemetryError("telemetry URL must be a private LAN or loopback address")
    return text


def _bounded_timeout(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        raise DroneTelemetryError("timeout must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise DroneTelemetryError("timeout must be a number") from None
    if not math.isfinite(number):
        raise DroneTelemetryError("timeout must be a finite number")
    if number < MIN_TIMEOUT or number > MAX_TIMEOUT:
        raise DroneTelemetryError(
            f"timeout must be between {MIN_TIMEOUT:g} and {MAX_TIMEOUT:g} seconds"
        )
    return number


def _bounded_bytes(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise DroneTelemetryError("response size limit must be a whole number")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise DroneTelemetryError("response size limit must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise DroneTelemetryError("response size limit must be a whole number") from None
    if isinstance(value, str) and str(number) != value.strip():
        raise DroneTelemetryError("response size limit must be a whole number")
    if number < MIN_MAX_BYTES or number > MAX_MAX_BYTES:
        raise DroneTelemetryError(
            f"response size limit must be between {MIN_MAX_BYTES} and {MAX_MAX_BYTES} bytes"
        )
    return number


def _lookup(data: Dict[str, Any], paths: Sequence[Tuple[str, ...]]) -> Any:
    for path in paths:
        current: Any = data
        found = True
        for key in path:
            if not isinstance(current, dict) or key not in current:
                found = False
                break
            current = current[key]
        if found and current is not None:
            if isinstance(current, dict):
                continue
            return current
    return None


def _number_value(value: Any, field: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DroneTelemetryError(f"{field} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise DroneTelemetryError(f"{field} must be a finite number")
    if number < minimum or number > maximum:
        raise DroneTelemetryError(f"{field} must be between {minimum:g} and {maximum:g}")
    return number


def _integer_value(value: Any, field: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise DroneTelemetryError(f"{field} must be a whole number")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise DroneTelemetryError(f"{field} must be a whole number")
        number = int(value)
    elif isinstance(value, int):
        number = value
    else:
        raise DroneTelemetryError(f"{field} must be a whole number")
    if number < minimum or number > maximum:
        raise DroneTelemetryError(f"{field} must be between {minimum} and {maximum}")
    return number


def _bool_value(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value in (0, 1):
            return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "yes", "on", "1"):
            return True
        if lowered in ("false", "no", "off", "0"):
            return False
    raise DroneTelemetryError(f"{field} must be true or false")


def _parse_timestamp(value: Any) -> Optional[float]:
    """Return an epoch timestamp, or None when the value cannot be used."""
    if value is None or isinstance(value, bool):
        return None
    number: Optional[float] = None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text or len(text) > 80:
            return None
        try:
            number = float(text)
        except ValueError:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            number = parsed.timestamp()
    if number is None or not math.isfinite(number):
        return None
    if number < 0 or number > MAX_TIMESTAMP:
        return None
    return number


def _iso_utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_telemetry(
    payload: Any,
    *,
    source: str = "local",
    clock: Callable[[], float] = time.time,
) -> Dict[str, Any]:
    """Validate a JSON telemetry snapshot without any network access.

    Unknown fields are ignored.  Missing preflight fields are reported in
    ``warnings`` and ``missing``; invalid values for known fields are refused
    with ``DroneTelemetryError`` so a bad reading cannot silently pass
    preflight.
    """
    if not isinstance(payload, dict):
        raise DroneTelemetryError("telemetry snapshot must be a JSON object")
    inner = payload.get("telemetry")
    data: Dict[str, Any] = dict(inner) if isinstance(inner, dict) else dict(payload)
    if isinstance(inner, dict):
        for key in ("timestamp", "time", "captured_at"):
            if key not in data and key in payload and not isinstance(payload[key], dict):
                data[key] = payload[key]
    if not data:
        raise DroneTelemetryError("telemetry snapshot is empty")
    try:
        fetched_at = float(clock())
    except Exception:
        fetched_at = time.time()
    if not math.isfinite(fetched_at) or fetched_at < 0:
        fetched_at = time.time()

    snapshot: Dict[str, Any] = {
        "read_only": True,
        "source": _safe_source(source),
        "fetched_at": fetched_at,
        "warnings": [],
    }
    warnings: List[str] = []

    raw_battery = _lookup(
        data,
        (
            ("battery_percent",),
            ("battery",),
            ("battery", "percent"),
            ("battery", "percentage"),
            ("battery", "pct"),
        ),
    )
    if raw_battery is not None:
        snapshot["battery_percent"] = round(
            _number_value(raw_battery, "battery_percent", minimum=0.0, maximum=100.0), 1
        )

    raw_satellites = _lookup(
        data,
        (
            ("gps_satellites",),
            ("satellites",),
            ("gps_sats",),
            ("gps", "satellites"),
            ("gps", "satellite_count"),
            ("gps", "sats"),
        ),
    )
    if raw_satellites is not None:
        snapshot["gps_satellites"] = _integer_value(
            raw_satellites,
            "gps_satellites",
            minimum=MIN_GPS_SATELLITES,
            maximum=MAX_GPS_SATELLITES,
        )

    raw_link_ok = _lookup(
        data,
        (
            ("link_ok",),
            ("link_up",),
            ("link",),
            ("link", "ok"),
            ("link", "up"),
            ("link", "connected"),
        ),
    )
    raw_link_quality = _lookup(
        data,
        (
            ("link_quality",),
            ("signal_quality",),
            ("link", "quality"),
            ("link", "percent"),
        ),
    )
    link_ok: Optional[bool] = None
    if raw_link_ok is not None:
        link_ok = _bool_value(raw_link_ok, "link_ok")
        snapshot["link_ok"] = link_ok
    if raw_link_quality is not None:
        quality = _number_value(
            raw_link_quality, "link_quality", minimum=0.0, maximum=100.0
        )
        snapshot["link_quality"] = round(quality, 1)
        if link_ok is None:
            link_ok = quality >= MIN_LINK_QUALITY
            snapshot["link_ok"] = link_ok
            warnings.append("link_ok was missing; estimated from link_quality")
        elif link_ok != (quality >= MIN_LINK_QUALITY):
            warnings.append("link_ok and link_quality disagree; link_ok was kept")

    raw_home = _lookup(
        data,
        (
            ("home_set",),
            ("home",),
            ("home", "set"),
            ("home", "valid"),
            ("home", "is_set"),
        ),
    )
    if raw_home is not None:
        snapshot["home_set"] = _bool_value(raw_home, "home_set")

    raw_lat = _lookup(
        data,
        (
            ("lat",),
            ("latitude",),
            ("position", "lat"),
            ("position", "latitude"),
            ("gps", "lat"),
            ("gps", "latitude"),
        ),
    )
    raw_lon = _lookup(
        data,
        (
            ("lon",),
            ("lng",),
            ("longitude",),
            ("position", "lon"),
            ("position", "lng"),
            ("position", "longitude"),
            ("gps", "lon"),
            ("gps", "lng"),
            ("gps", "longitude"),
        ),
    )
    if raw_lat is not None:
        snapshot["lat"] = round(
            _number_value(raw_lat, "lat", minimum=-90.0, maximum=90.0), 7
        )
    if raw_lon is not None:
        snapshot["lon"] = round(
            _number_value(raw_lon, "lon", minimum=-180.0, maximum=180.0), 7
        )
    if ("lat" in snapshot) != ("lon" in snapshot):
        warnings.append("only one of lat and lon was present; position is incomplete")

    raw_altitude = _lookup(
        data,
        (
            ("altitude_m",),
            ("altitude",),
            ("position", "altitude_m"),
            ("position", "altitude"),
            ("gps", "altitude_m"),
            ("gps", "altitude"),
        ),
    )
    if raw_altitude is not None:
        snapshot["altitude_m"] = round(
            _number_value(
                raw_altitude,
                "altitude_m",
                minimum=MIN_ALTITUDE_M,
                maximum=MAX_ALTITUDE_M,
            ),
            1,
        )

    raw_heading = _lookup(
        data,
        (
            ("heading",),
            ("heading_deg",),
            ("yaw",),
            ("attitude", "heading"),
            ("attitude", "yaw"),
        ),
    )
    if raw_heading is not None:
        heading = _number_value(raw_heading, "heading", minimum=-360.0, maximum=360.0)
        snapshot["heading_deg"] = round(heading % 360.0, 1)

    raw_distance = _lookup(
        data,
        (
            ("distance_m",),
            ("distance",),
            ("position", "distance_m"),
        ),
    )
    if raw_distance is not None:
        snapshot["distance_m"] = round(
            _number_value(raw_distance, "distance_m", minimum=0.0, maximum=MAX_DISTANCE_M),
            1,
        )

    raw_timestamp = _lookup(
        data,
        (
            ("timestamp",),
            ("time",),
            ("captured_at",),
            ("updated_at",),
            ("ts",),
        ),
    )
    captured_at: Optional[float] = None
    if raw_timestamp is not None:
        captured_at = _parse_timestamp(raw_timestamp)
        if captured_at is None:
            warnings.append("timestamp was not valid and the local fetch time was used")
    if captured_at is None:
        captured_at = fetched_at

    preflight_values = (
        "battery_percent",
        "gps_satellites",
        "link_ok",
        "home_set",
        "lat",
        "lon",
        "altitude_m",
        "heading_deg",
        "distance_m",
        "link_quality",
    )
    if not any(key in snapshot for key in preflight_values):
        raise DroneTelemetryError("telemetry snapshot has no supported fields")
    missing = [field for field in PREFLIGHT_FIELDS if field not in snapshot]
    for field in missing:
        warnings.append(f"{field} was missing; preflight needs a stored value or a new reading")
    snapshot["missing"] = missing
    snapshot["warnings"] = warnings
    snapshot["updated_at"] = captured_at
    snapshot["timestamp"] = _iso_utc(captured_at)
    return snapshot


def fetch_telemetry(
    url: Any,
    *,
    timeout: Any = DEFAULT_TIMEOUT,
    max_bytes: Any = DEFAULT_MAX_BYTES,
    opener: Any = None,
    clock: Callable[[], float] = time.time,
) -> Dict[str, Any]:
    """Read one JSON telemetry snapshot with a single private-LAN GET.

    No other request is made.  Redirects, proxies, credentials, public hosts,
    large replies and invalid values are refused before they reach preflight.
    """
    clean_url = validate_snapshot_url(url)
    target = resolve_lan_url(clean_url)
    if target is None:
        raise DroneTelemetryError(
            "telemetry host does not resolve to a private LAN or loopback address"
        )
    seconds = _bounded_timeout(timeout)
    limit = _bounded_bytes(max_bytes)
    request = urllib.request.Request(
        clean_url,
        headers={
            "Accept": "application/json",
            "User-Agent": "OffGrid-read-only-telemetry/1",
        },
        method="GET",
    )
    active = opener if opener is not None else pinned_http_opener(target)
    try:
        response = active.open(request, timeout=seconds)
    except urllib.error.HTTPError as exc:
        status = int(getattr(exc, "code", 0) or 0)
        try:
            exc.close()
        except Exception:
            pass
        if 300 <= status < 400:
            raise DroneTelemetryError("telemetry endpoint redirected; redirects are refused") from None
        raise DroneTelemetryError(f"telemetry endpoint answered HTTP {status}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise DroneTelemetryError(
            "telemetry endpoint did not answer: " + _redact_text(reason, 160)
        ) from None
    try:
        try:
            status = int(getattr(response, "status", None) or response.getcode())
        except Exception:
            status = 0
        if not (200 <= status < 300):
            if 300 <= status < 400:
                raise DroneTelemetryError(
                    "telemetry endpoint redirected; redirects are refused"
                )
            raise DroneTelemetryError(f"telemetry endpoint answered HTTP {status}")
        final_url = ""
        get_url = getattr(response, "geturl", None)
        if callable(get_url):
            try:
                final_url = str(get_url() or "")
            except Exception:
                final_url = ""
        if final_url and final_url.rstrip("/") != clean_url.rstrip("/"):
            raise DroneTelemetryError("telemetry endpoint redirected; redirects are refused")
        headers = getattr(response, "headers", None)
        length = None
        if headers is not None and hasattr(headers, "get"):
            try:
                length = headers.get("Content-Length")
            except Exception:
                length = None
        if length is not None:
            try:
                declared = int(str(length).strip())
            except (TypeError, ValueError):
                declared = None
            if declared is not None and declared > limit:
                raise DroneTelemetryError("telemetry answer is too large")
        try:
            body = response.read(limit + 1)
        except (TimeoutError, OSError) as exc:
            raise DroneTelemetryError(
                "telemetry answer could not be read: " + _redact_text(exc, 160)
            ) from None
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    if not isinstance(body, (bytes, bytearray)):
        raise DroneTelemetryError("telemetry answer was not bytes")
    if len(body) > limit:
        raise DroneTelemetryError("telemetry answer is too large")
    try:
        payload = json.loads(bytes(body).decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise DroneTelemetryError("telemetry answer was not valid UTF-8 JSON") from None
    return normalize_telemetry(payload, source=clean_url, clock=clock)


def preflight_inputs(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Return only the validated fields that DroneCenter preflight uses."""
    if not isinstance(snapshot, dict):
        raise DroneTelemetryError("telemetry snapshot must be an object")
    keys = (
        "battery_percent",
        "gps_satellites",
        "link_ok",
        "home_set",
        "altitude_m",
        "distance_m",
    )
    return {key: snapshot[key] for key in keys if key in snapshot}


def to_drone_center_telemetry(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a snapshot to the shape DroneCenter stores for telemetry."""
    if not isinstance(snapshot, dict):
        raise DroneTelemetryError("telemetry snapshot must be an object")
    result: Dict[str, Any] = {}
    for key in (
        "battery_percent",
        "gps_satellites",
        "link_ok",
        "home_set",
        "altitude_m",
        "distance_m",
    ):
        if key in snapshot:
            result[key] = snapshot[key]
    result["mode"] = "read-only"
    result["source"] = _safe_source(snapshot.get("source"))
    updated = snapshot.get("updated_at")
    if isinstance(updated, (int, float)) and not isinstance(updated, bool) and math.isfinite(updated):
        result["updated_at"] = float(updated)
    return result


def merge_into_preflight(report: Dict[str, Any], snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Attach read-only telemetry notes to a preflight report copy.

    This helper never marks a failed check as passed.  Apply
    ``preflight_inputs(snapshot)`` to the saved telemetry, then run the normal
    DroneCenter preflight so every safety rule is checked in one place.
    """
    if not isinstance(report, dict):
        raise DroneTelemetryError("preflight report must be an object")
    if not isinstance(snapshot, dict):
        raise DroneTelemetryError("telemetry snapshot must be an object")
    merged = copy.deepcopy(report)
    existing = merged.get("warnings")
    warnings: List[str] = list(existing) if isinstance(existing, list) else []
    for item in snapshot.get("warnings") or []:
        text = str(item)
        if text and text not in warnings:
            warnings.append(text)
    if warnings:
        merged["warnings"] = warnings
    merged["telemetry"] = {
        "read_only": True,
        "source": _safe_source(snapshot.get("source")),
        "timestamp": str(snapshot.get("timestamp") or ""),
        "updated_at": snapshot.get("updated_at"),
        "inputs": preflight_inputs(snapshot),
        "missing": list(snapshot.get("missing") or []),
        "warnings": list(snapshot.get("warnings") or []),
    }
    return merged


__all__ = [
    "DroneTelemetryError",
    "PREFLIGHT_FIELDS",
    "DEFAULT_TIMEOUT",
    "DEFAULT_MAX_BYTES",
    "validate_snapshot_url",
    "normalize_telemetry",
    "fetch_telemetry",
    "preflight_inputs",
    "to_drone_center_telemetry",
    "merge_into_preflight",
]
